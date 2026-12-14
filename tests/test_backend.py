import io
import os
import tempfile

os.environ["LASERFORGE_DATA"] = tempfile.mkdtemp()

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from backend import imaging
from backend.main import app

client = TestClient(app)


def ramp(w=256, h=64):
    return np.tile(np.linspace(0, 255, w, dtype=np.uint8), (h, 1))


def test_diffusion_binary_and_mean_preserved():
    g = np.full((200, 200), 100, np.uint8)
    for m in ("floyd", "jarvis", "stucki"):
        out = imaging.diffuse(g, m)
        assert set(np.unique(out)) <= {0, 255}
        assert abs(out.mean() - 100) < 4, (m, out.mean())


def test_halftone_binary_and_mean():
    g = np.full((400, 400), 128, np.uint8)
    for shape in ("dot", "line", "diamond"):
        out = imaging.halftone(g, 300, lpi=50, angle=45, shape=shape)
        assert set(np.unique(out)) <= {0, 255}
        assert 80 < out.mean() < 175, (shape, out.mean())


def test_halftone_extremes():
    assert imaging.halftone(np.full((100, 100), 255, np.uint8), 300).min() == 255
    assert imaging.halftone(np.full((100, 100), 0, np.uint8), 300).mean() < 20


def test_adjust_invert_and_auto():
    g = ramp()
    assert imaging.adjust(g, invert=True)[0, 0] == 255
    low = (g // 4 + 60).astype(np.uint8)
    out = imaging.adjust(low, auto=True)
    assert out.max() - out.min() > 200


def test_render_size_and_export():
    img = Image.fromarray(ramp(300, 200), "L")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    r = client.post("/api/upload", files={"file": ("t.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    iid = r.json()["image_id"]
    project = {
        "width_cm": 10, "height_cm": 5, "dpi": 300,
        "elements": [
            {"id": "t1", "type": "text", "text": "Weinbox", "font": "segoeui",
             "size_mm": 8, "x_cm": 5, "y_cm": 1},
            {"id": "i1", "type": "image", "image_id": iid, "x_cm": 5, "y_cm": 3.2, "w_cm": 4,
             "rot": 10, "proc": {"method": "stucki"}},
        ],
    }
    r = client.post("/api/render", json={"project": project, "max_px": 600})
    assert r.status_code == 200
    im = Image.open(io.BytesIO(r.content))
    assert im.mode == "1" and max(im.size) == 600
    assert len(__import__("json").loads(r.headers["x-meta"])["layout"]) == 2

    out = os.path.join(tempfile.mkdtemp(), "x.png")
    r = client.post("/api/export", json={"project": project, "path": out, "format": "png"})
    assert r.status_code == 200, r.text
    ex = Image.open(out)
    assert ex.mode == "1" and ex.size == (1181, 591)  # 10cm/5cm @300dpi
    assert round(ex.info["dpi"][0]) == 300


def test_crop_matches_true_resolution():
    project = {"width_cm": 10, "height_cm": 10, "dpi": 600, "elements": []}
    r = client.post("/api/render", json={"project": project, "crop":
                    {"x_cm": 1, "y_cm": 1, "w_px": 500, "h_px": 300}})
    assert Image.open(io.BytesIO(r.content)).size == (500, 300)


def test_presets_roundtrip():
    assert client.put("/api/presets/Weinbox", json={"data": {"width_cm": 20}}).status_code == 200
    names = [p["name"] for p in client.get("/api/presets").json()]
    assert "Weinbox" in names
    client.delete("/api/presets/Weinbox")
    assert "Weinbox" not in [p["name"] for p in client.get("/api/presets").json()]


def test_bad_upload():
    r = client.post("/api/upload", files={"file": ("x.png", b"nope", "image/png")})
    assert r.status_code == 400


def test_fonts_available():
    styles = client.get("/api/fonts").json()
    assert any(s["id"] == "modern" for s in styles)
