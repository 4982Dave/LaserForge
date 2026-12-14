"""LaserForge-Backend (FastAPI). Startet mit:  python -m backend.main"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from . import fonts, imaging, render, secrets_store
from .providers import higgsfield, higgsfield_mcp

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("LASERFORGE_DATA", ROOT / "data"))
IMG_DIR = DATA / "images"
FONT_DIR = DATA / "fonts"
for d in (IMG_DIR, FONT_DIR):
    d.mkdir(parents=True, exist_ok=True)

Image.MAX_IMAGE_PIXELS = 300_000_000

app = FastAPI(title="LaserForge")

# ---------------------------------------------------------------- Schriften
STYLES, FONT_PATHS = fonts.catalog(FONT_DIR)


def font_path(fid: str) -> Path | None:
    return FONT_PATHS.get(fid) or next(iter(FONT_PATHS.values()), None)


@app.get("/api/fonts")
def get_fonts():
    return STYLES


@app.get("/api/fontfile/{fid}")
def fontfile(fid: str):
    p = FONT_PATHS.get(fid)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="font/ttf")


# ---------------------------------------------------------------- Bilder
_cache: "OrderedDict[str, Image.Image]" = OrderedDict()
ALLOWED = {"PNG", "JPEG", "TIFF", "WEBP", "BMP", "GIF"}


def load_gray(image_id: str) -> Image.Image | None:
    if not image_id.isalnum():
        return None
    if image_id in _cache:
        _cache.move_to_end(image_id)
        return _cache[image_id]
    p = IMG_DIR / image_id
    if not p.exists():
        return None
    g = imaging.to_gray(Image.open(p))
    _cache[image_id] = g
    while len(_cache) > 6:
        _cache.popitem(last=False)
    return g


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        im = Image.open(io.BytesIO(raw))
        fmt = im.format
        im.load()
    except Exception:
        raise HTTPException(400, "Datei ist kein lesbares Bild (erlaubt: PNG, JPG, TIFF, WebP, BMP, GIF).")
    if fmt not in ALLOWED:
        raise HTTPException(400, f"Format {fmt} wird noch nicht unterstuetzt.")
    iid = uuid.uuid4().hex
    (IMG_DIR / iid).write_bytes(raw)
    # Bild-DPI (falls vorhanden) -> sinnvolle Startgroesse
    dpi = im.info.get("dpi", (None,))[0] if isinstance(im.info.get("dpi"), tuple) else None
    return {"image_id": iid, "width": im.width, "height": im.height,
            "dpi": dpi, "name": file.filename}


# ---------------------------------------------------------------- Rendern
class RenderReq(BaseModel):
    project: dict
    max_px: int | None = 1400
    crop: dict | None = None
    preview_original: str | None = None


@app.post("/api/render")
def api_render(req: RenderReq):
    try:
        img, layout, info = render.render(
            req.project, load_gray=load_gray, font_path=font_path,
            max_px=req.max_px, crop=req.crop, preview_original=req.preview_original)
    except ValueError as e:
        raise HTTPException(400, str(e))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=1)
    meta = json.dumps({"layout": layout, "info": info})  # ASCII-sicher
    return Response(buf.getvalue(), media_type="image/png", headers={"X-Meta": meta})


class ExportReq(BaseModel):
    project: dict
    path: str = ""  # leer -> data/exports/<name>
    format: str = "png"


@app.post("/api/export")
def api_export(req: ExportReq):
    fmt = req.format.lower()
    if fmt not in ("png", "tiff"):
        raise HTTPException(400, "Format nicht unterstuetzt")
    if req.path:
        out = Path(req.path)
    else:
        safe = "".join(c for c in str(req.project.get("name") or "gravur") if c.isalnum() or c in " _-") or "gravur"
        (DATA / "exports").mkdir(exist_ok=True)
        out = DATA / "exports" / f"{safe.strip()}_{int(req.project.get('dpi', 300))}dpi"
    if out.suffix.lower() not in (".png", ".tif", ".tiff"):
        out = out.with_suffix(".png" if fmt == "png" else ".tif")
    try:
        img, _, info = render.render(req.project, load_gray=load_gray, font_path=font_path)
        dpi = int(req.project.get("dpi", 300))
        if fmt == "png":
            img.save(out, "PNG", dpi=(dpi, dpi))
        else:
            img.save(out, "TIFF", dpi=(dpi, dpi), compression="group4")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f"Speichern fehlgeschlagen: {e}")
    return {"path": str(out), "width_px": info["width_px"], "height_px": info["height_px"],
            "bytes": out.stat().st_size}


# ---------------------------------------------------------------- Presets
_db = sqlite3.connect(DATA / "laserforge.db", check_same_thread=False)
_db.execute("CREATE TABLE IF NOT EXISTS presets (name TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL)")
_db.commit()


class PresetReq(BaseModel):
    data: dict


@app.get("/api/presets")
def list_presets():
    rows = _db.execute("SELECT name, data FROM presets ORDER BY name COLLATE NOCASE").fetchall()
    return [{"name": n, "data": json.loads(d)} for n, d in rows]


@app.put("/api/presets/{name}")
def put_preset(name: str, req: PresetReq):
    name = name.strip()
    if not name:
        raise HTTPException(400, "Name fehlt")
    _db.execute("INSERT INTO presets(name,data,updated) VALUES(?,?,strftime('%s','now')) "
                "ON CONFLICT(name) DO UPDATE SET data=excluded.data, updated=excluded.updated",
                (name, json.dumps(req.data)))
    _db.commit()
    return {"ok": True}


@app.delete("/api/presets/{name}")
def del_preset(name: str):
    _db.execute("DELETE FROM presets WHERE name=?", (name,))
    _db.commit()
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------- KI-Anbieter
_db.execute("CREATE TABLE IF NOT EXISTS usage (id INTEGER PRIMARY KEY, ts REAL, provider TEXT, model TEXT, "
            "images INTEGER, usd REAL, prompt TEXT)")
_db.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
_db.commit()

GRAVUR_SUFFIX = ("black and white engraving artwork, clean bold line art, high contrast, pure white background, "
                 "no grayscale, no shading gradients, no color, centered, suitable for laser engraving")


def _setting(k: str, default: str = "") -> str:
    row = _db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def _set(k: str, v: str) -> None:
    _db.execute("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    _db.commit()


def _mode() -> str:
    return "mcp" if _setting("higgsfield_mode", "api") == "mcp" else "api"


def _mcp_logged_in() -> bool:
    return bool(secrets_store.get(higgsfield_mcp.TOK))


def make_higgsfield():
    if _mode() == "mcp":
        if not _mcp_logged_in():
            raise HTTPException(400, "Higgsfield-Zugangsdaten fehlen. Bitte unter Einstellungen anmelden.")
        pay = _setting("higgsfield_mcp_pay", "")
        return higgsfield_mcp.McpClient(secrets_store, use_unlim={"unlim": True, "credits": False}.get(pay))
    kid, sec = secrets_store.get("higgsfield_key_id"), secrets_store.get("higgsfield_key_secret")
    if not kid or not sec:
        raise HTTPException(400, "Higgsfield-Zugangsdaten fehlen. Bitte unter Einstellungen eintragen.")
    return higgsfield.Client(kid, sec)  # in Tests ersetzt


def _usage_summary() -> dict:
    import time as _t
    now = _t.localtime()
    month0 = _t.mktime((now.tm_year, now.tm_mon, 1, 0, 0, 0, 0, 0, -1))
    day0 = _t.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
    q = lambda t0: _db.execute("SELECT COALESCE(SUM(usd),0), COALESCE(SUM(images),0) FROM usage "
                               "WHERE provider='higgsfield' AND ts>=?", (t0,)).fetchone()
    (m_usd, m_img), (d_usd, d_img) = q(month0), q(day0)
    budget = float(_setting("higgsfield_budget_usd", "0") or 0)
    return {"month_usd": round(m_usd, 4), "month_images": m_img, "today_usd": round(d_usd, 4),
            "today_images": d_img, "budget_usd": budget,
            "remaining_usd": round(budget - m_usd, 4) if budget else None}


@app.get("/api/providers")
def providers():
    return {"higgsfield": {
        "mode": _mode(), "pay": _setting("higgsfield_mcp_pay", ""), "mcp_logged_in": _mcp_logged_in(),
        "configured": _mcp_logged_in() if _mode() == "mcp" else bool(
            secrets_store.get("higgsfield_key_id") and secrets_store.get("higgsfield_key_secret")),
        "model": _setting("higgsfield_model", higgsfield.DEFAULT_MODEL),
        "resolution": _setting("higgsfield_resolution", "2K"),
        "usage": _usage_summary()}}


class KeysReq(BaseModel):
    key_id: str
    key_secret: str


@app.put("/api/providers/higgsfield/keys")
def put_keys(req: KeysReq):
    if not req.key_id.strip() or not req.key_secret.strip():
        raise HTTPException(400, "Key-ID und Secret werden beide benötigt.")
    try:
        secrets_store.put("higgsfield_key_id", req.key_id.strip())
        secrets_store.put("higgsfield_key_secret", req.key_secret.strip())
    except Exception as e:
        raise HTTPException(500, f"Windows-Tresor nicht verfügbar: {e}")
    return {"ok": True}


@app.delete("/api/providers/higgsfield/keys")
def del_keys():
    secrets_store.delete("higgsfield_key_id")
    secrets_store.delete("higgsfield_key_secret")
    return {"ok": True}


class SettingsReq(BaseModel):
    budget_usd: float | None = None
    model: str | None = None
    resolution: str | None = None
    mode: str | None = None  # "api" | "mcp"
    pay: str | None = None   # "" (fragen) | "credits" | "unlim"


@app.post("/api/providers/higgsfield/mcp/login")
def mcp_login():
    """Oeffnet den Browser zur Higgsfield-Anmeldung (OAuth) und wartet bis zu 4 Min."""
    try:
        n = higgsfield_mcp.McpClient(secrets_store).login()
    except higgsfield.HiggsfieldError as e:
        raise HTTPException(502, str(e))
    _set("higgsfield_mode", "mcp")
    return {"ok": True, "tools": n}


@app.delete("/api/providers/higgsfield/mcp")
def mcp_logout():
    secrets_store.delete(higgsfield_mcp.TOK)
    secrets_store.delete(higgsfield_mcp.CLI)
    return {"ok": True}


@app.put("/api/providers/higgsfield/settings")
def put_settings(req: SettingsReq):
    if req.mode in ("api", "mcp"):
        _set("higgsfield_mode", req.mode)
    if req.pay in ("", "credits", "unlim"):
        _set("higgsfield_mcp_pay", req.pay)
    if req.budget_usd is not None:
        _set("higgsfield_budget_usd", str(max(0.0, req.budget_usd)))
    if req.model is not None and req.model.strip():
        m = req.model.strip().strip("/")
        if ".." in m or not all(c.isalnum() or c in "-_/." for c in m):
            raise HTTPException(400, "Ungültiger Modellpfad.")
        _set("higgsfield_model", m)
    if req.resolution in ("2K", "4K"):
        _set("higgsfield_resolution", req.resolution)
    return {"ok": True}


class GenReq(BaseModel):
    prompt: str
    num_images: int = 2
    aspect_ratio: str | None = None  # None -> aus Format abgeleitet
    width_cm: float = 20
    height_cm: float = 15
    engraving_hint: bool = True
    estimate_only: bool = False


@app.post("/api/generate/higgsfield")
def generate_higgsfield(req: GenReq):
    prompt = req.prompt.strip()
    if not prompt:
        raise HTTPException(400, "Bitte einen Prompt eingeben.")
    if req.engraving_hint:
        prompt = f"{prompt}. {GRAVUR_SUFFIX}"
    model = _setting("higgsfield_model", higgsfield.DEFAULT_MODEL)
    body = {"prompt": prompt, "num_images": max(1, min(4, req.num_images)),
            "aspect_ratio": req.aspect_ratio or higgsfield.nearest_aspect(req.width_cm, req.height_cm),
            "resolution": _setting("higgsfield_resolution", "2K")}
    client = make_higgsfield()
    if req.estimate_only:
        e = client.estimate(model, body)
        if _mode() == "mcp":
            return {"usd": None, "credits": e, "aspect_ratio": body["aspect_ratio"], "model": "auto"}
        return {"usd": e, "aspect_ratio": body["aspect_ratio"], "model": model}
    est = client.estimate(model, body) if _mode() == "api" else None
    try:
        blobs = client.generate(model, body)
    except higgsfield.HiggsfieldError as e:
        raise HTTPException(502, str(e))
    out = []
    for i, raw in enumerate(blobs):
        try:
            im = Image.open(io.BytesIO(raw)); im.load()
        except Exception:
            continue
        iid = uuid.uuid4().hex
        (IMG_DIR / iid).write_bytes(raw)
        out.append({"image_id": iid, "width": im.width, "height": im.height, "name": f"KI: {req.prompt[:28]}"})
    if not out:
        raise HTTPException(502, "Die gelieferten Bilder waren nicht lesbar.")
    import time as _t
    _db.execute("INSERT INTO usage(ts,provider,model,images,usd,prompt) VALUES(?,?,?,?,?,?)",
                (_t.time(), "higgsfield", model if _mode() == "api" else "mcp:auto", len(out), est or 0.0, req.prompt[:200]))
    _db.commit()
    return {"images": out, "usd": est, "usage": _usage_summary(), "aspect_ratio": body["aspect_ratio"]}


@app.get("/api/imagefile/{image_id}")
def imagefile(image_id: str):
    p = IMG_DIR / image_id
    if not image_id.isalnum() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


# ---------------------------------------------------------------- Frontend
RENDERER = ROOT / "app" / "renderer"
if RENDERER.exists():
    app.mount("/", StaticFiles(directory=RENDERER, html=True), name="ui")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("LASERFORGE_PORT", 8765)),
                log_level="warning")
