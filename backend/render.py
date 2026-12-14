"""Setzt ein Projekt (Format + Elemente) zu einem Schwarz/Weiss-Bild zusammen.

Eine einzige Pipeline fuer Vorschau und Export -> was man sieht, wird graviert.
Koordinaten im Projekt sind in cm, Elementpositionen sind Mittelpunkte.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from . import imaging

MAX_PIXELS = 400_000_000  # Schutz gegen versehentlich riesige Formate


def _blit_min(canvas: Image.Image, img: Image.Image, left: int, top: int) -> None:
    """Legt `img` dunkelster-Wert-gewinnt auf die Leinwand (Schwarz ueberlagert Weiss)."""
    cw, ch = canvas.size
    x0, y0 = max(0, left), max(0, top)
    x1, y1 = min(cw, left + img.width), min(ch, top + img.height)
    if x1 <= x0 or y1 <= y0:
        return
    src = img.crop((x0 - left, y0 - top, x1 - left, y1 - top))
    dst = canvas.crop((x0, y0, x1, y1))
    canvas.paste(ImageChops.darker(dst, src), (x0, y0))


# --------------------------------------------------------------------------
# Text
# --------------------------------------------------------------------------


def render_text(el: dict, ppc: float, font_path: Callable[[str], Path | None]) -> Image.Image:
    text = str(el.get("text", ""))
    size = max(4, round(float(el.get("size_mm", 10)) / 10.0 * ppc))
    path = font_path(el.get("font", "segoeui"))
    try:
        font = ImageFont.truetype(str(path), size) if path else ImageFont.load_default(size)
    except OSError:
        font = ImageFont.load_default(size)

    ls = float(el.get("letter_spacing", 0)) / 10.0 * ppc  # mm -> px
    asc, desc = font.getmetrics()
    line_h = (asc + desc) * float(el.get("line_spacing", 1.1))
    lines = text.split("\n") if text else [""]

    def width(line: str) -> float:
        if not line:
            return 0.0
        if ls == 0:
            return font.getlength(line)
        return sum(font.getlength(ch) for ch in line) + ls * (len(line) - 1)

    widths = [width(l) for l in lines]
    maxw = max(widths + [size * 0.5])
    pad = math.ceil(size * 0.18)  # Schreibschriften ragen ueber
    W = math.ceil(maxw) + 2 * pad
    H = math.ceil(line_h * (len(lines) - 1) + asc + desc) + 2 * pad
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    align = {"left": 0.0, "center": 0.5, "right": 1.0}.get(el.get("align", "center"), 0.5)
    for i, line in enumerate(lines):
        x = pad + (maxw - widths[i]) * align
        y = pad + i * line_h
        if ls == 0:
            d.text((x, y), line, font=font, fill=0)
        else:
            for ch in line:
                d.text((x, y), ch, font=font, fill=0)
                x += font.getlength(ch) + ls

    rot = float(el.get("rot", 0)) % 360
    if rot:
        img = img.rotate(-rot, expand=True, resample=Image.BICUBIC, fillcolor=255)  # Uhrzeigersinn
    return img


# --------------------------------------------------------------------------
# Hauptfunktion
# --------------------------------------------------------------------------


def render(
    project: dict,
    *,
    load_gray: Callable[[str], Image.Image | None],
    font_path: Callable[[str], Path | None],
    max_px: int | None = None,
    crop: dict | None = None,
    preview_original: str | None = None,
    dpi_override: float | None = None,
) -> tuple[Image.Image, list[dict], dict]:
    """Rendert das Projekt.

    max_px:   Uebersichtsvorschau, laengste Seite hoechstens so viele Pixel (genaehert).
    crop:     {"x_cm","y_cm","w_px","h_px"} -> Ausschnitt in ECHTER Zielaufloesung.
    Rueckgabe: (1-bit-Bild, Layout je Element in cm, Info)
    """
    wcm = float(project["width_cm"])
    hcm = float(project["height_cm"])
    dpi = float(dpi_override or project.get("dpi", 300))
    full_w, full_h = wcm / 2.54 * dpi, hcm / 2.54 * dpi

    eff = dpi
    if not crop and max_px:
        eff = dpi * min(1.0, max_px / max(full_w, full_h))
    ppc = eff / 2.54  # Pixel pro cm
    W, H = max(1, round(wcm * ppc)), max(1, round(hcm * ppc))
    if W * H > MAX_PIXELS:
        raise ValueError(f"Format zu gross ({W}x{H} px). Bitte DPI oder Format verkleinern.")

    if crop:
        x0 = min(max(0, round(float(crop["x_cm"]) * ppc)), W - 1)
        y0 = min(max(0, round(float(crop["y_cm"]) * ppc)), H - 1)
        cw = max(1, min(int(crop["w_px"]), W - x0))
        ch = max(1, min(int(crop["h_px"]), H - y0))
    else:
        x0 = y0 = 0
        cw, ch = W, H

    canvas = Image.new("L", (cw, ch), 255)
    layout: list[dict] = []

    for el in project.get("elements", []):
        if el.get("hidden"):
            continue
        cx = float(el.get("x_cm", wcm / 2)) * ppc
        cy = float(el.get("y_cm", hcm / 2)) * ppc

        if el.get("type") == "text":
            img = render_text(el, ppc, font_path)
            left, top = round(cx - img.width / 2), round(cy - img.height / 2)
            _blit_min(canvas, img, left - x0, top - y0)
            layout.append({"id": el["id"], "x_cm": cx / ppc, "y_cm": cy / ppc,
                           "w_cm": img.width / ppc, "h_cm": img.height / ppc})

        elif el.get("type") == "image":
            src = load_gray(el.get("image_id", ""))
            if src is None:
                continue
            proc = el.get("proc", {})
            wpx = max(1, round(float(el.get("w_cm", 5)) * ppc))
            hpx = max(1, round(wpx * src.height / src.width))
            if wpx * hpx > MAX_PIXELS:
                raise ValueError("Bild zu gross fuer diese Aufloesung.")
            resample = Image.LANCZOS if wpx < src.width else Image.BICUBIC
            g = src.resize((wpx, hpx), resample, reducing_gap=3.0 if wpx < src.width else None)
            adj = imaging.adjust_from_proc(np.asarray(g), proc, eff)
            gi = Image.fromarray(adj, "L")
            rot = float(el.get("rot", 0)) % 360
            if rot:
                gi = gi.rotate(-rot, expand=True, resample=Image.BICUBIC, fillcolor=255)
            rw, rh = gi.size
            left, top = round(cx - rw / 2), round(cy - rh / 2)
            layout.append({"id": el["id"], "x_cm": cx / ppc, "y_cm": cy / ppc,
                           "w_cm": rw / ppc, "h_cm": rh / ppc})

            ex0, ey0 = max(0, x0 - left), max(0, y0 - top)
            ex1, ey1 = min(rw, x0 + cw - left), min(rh, y0 + ch - top)
            if ex1 <= ex0 or ey1 <= ey0:
                continue
            sub = np.asarray(gi.crop((ex0, ey0, ex1, ey1)))
            if preview_original and el["id"] == preview_original:
                out = sub
            else:
                out = imaging.binarize(sub, proc, eff, origin=(float(ex0), float(ey0)))
            _blit_min(canvas, Image.fromarray(out, "L"), left + ex0 - x0, top + ey0 - y0)

    bw = canvas.point(lambda p: 255 if p >= 128 else 0).convert("1")
    info = {"width_px": W, "height_px": H, "eff_dpi": eff, "dpi": dpi,
            "crop": [x0, y0, cw, ch], "px_per_cm": ppc}
    return bw, layout, info
