"""Bildverarbeitung: Graustufen, Anpassungen, Schwellwert, Dithering, Halftone.

Alle Funktionen arbeiten auf 8-bit-Graustufen (0 = schwarz, 255 = weiss) und
liefern fuer die Gravur reine Schwarz/Weiss-Werte (0 oder 255) zurueck.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from PIL import Image, ImageFilter

# --------------------------------------------------------------------------
# Graustufen & Anpassungen
# --------------------------------------------------------------------------


def to_gray(img: Image.Image) -> Image.Image:
    """Beliebiges Bild -> Graustufen (Transparenz wird auf Weiss gelegt)."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        img = bg
    if img.mode in ("I;16", "I"):
        arr = np.asarray(img, dtype=np.float32)
        arr = arr / (65535.0 if arr.max() > 255 else 255.0) * 255.0
        return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "L")
    return img.convert("L")  # Pillow nutzt ITU-R 601 Luminanz


def adjust(
    gray: np.ndarray,
    *,
    auto: bool = False,
    brightness: float = 0.0,  # -100..100
    contrast: float = 0.0,  # -100..100
    gamma: float = 1.0,  # 0.2..3
    sharpen: float = 0.0,  # 0..100
    invert: bool = False,
    dpi: float = 300.0,
) -> np.ndarray:
    g = gray.astype(np.float32)

    if auto:  # Tonwertspreizung (1%/99%-Perzentil)
        lo, hi = np.percentile(g, (1, 99))
        if hi - lo > 8:
            g = (g - lo) * (255.0 / (hi - lo))
        g = np.clip(g, 0, 255)

    if gamma and abs(gamma - 1.0) > 1e-3:
        g = 255.0 * np.power(np.clip(g, 0, 255) / 255.0, 1.0 / max(gamma, 0.05))

    if brightness:
        g = g + brightness * 2.55

    if contrast:
        c = contrast * 2.55
        f = (259.0 * (c + 255.0)) / (255.0 * (259.0 - c))
        g = f * (g - 128.0) + 128.0

    g = np.clip(g, 0, 255)

    if sharpen > 0:
        radius = max(0.6, 1.2 * dpi / 300.0)
        im = Image.fromarray(g.astype(np.uint8), "L").filter(
            ImageFilter.UnsharpMask(radius=radius, percent=int(sharpen * 3), threshold=0)
        )
        g = np.asarray(im, dtype=np.float32)

    if invert:
        g = 255.0 - g
    return np.clip(g + 0.5, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------
# Schwellwert
# --------------------------------------------------------------------------


def threshold(gray: np.ndarray, thr: float = 128.0) -> np.ndarray:
    return np.where(gray >= thr, 255, 0).astype(np.uint8)


# --------------------------------------------------------------------------
# Fehlerdiffusion (Floyd-Steinberg, Jarvis-Judice-Ninke, Stucki)
# --------------------------------------------------------------------------

# (dx, dy, gewicht) - Gewichte werden unten normiert
_KERNELS = {
    "floyd": ([(1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1)], 16.0),
    "jarvis": (
        [(1, 0, 7), (2, 0, 5)]
        + [(-2, 1, 3), (-1, 1, 5), (0, 1, 7), (1, 1, 5), (2, 1, 3)]
        + [(-2, 2, 1), (-1, 2, 3), (0, 2, 5), (1, 2, 3), (2, 2, 1)],
        48.0,
    ),
    "stucki": (
        [(1, 0, 8), (2, 0, 4)]
        + [(-2, 1, 2), (-1, 1, 4), (0, 1, 8), (1, 1, 4), (2, 1, 2)]
        + [(-2, 2, 1), (-1, 2, 2), (0, 2, 4), (1, 2, 2), (2, 2, 1)],
        42.0,
    ),
}


@njit(cache=True, nogil=True)
def _diffuse(g, kdx, kdy, kw, thr, strength):
    h, w = g.shape
    buf = g.astype(np.float32)
    out = np.empty((h, w), np.uint8)
    n = kdx.shape[0]
    for y in range(h):
        rtl = (y & 1) == 1  # Serpentinen-Scan gegen Streifenmuster
        for i in range(w):
            x = w - 1 - i if rtl else i
            old = buf[y, x]
            if old >= thr:
                new = 255.0
                out[y, x] = 255
            else:
                new = 0.0
                out[y, x] = 0
            err = (old - new) * strength
            if err == 0.0:
                continue
            for k in range(n):
                dx = -kdx[k] if rtl else kdx[k]
                xx = x + dx
                yy = y + kdy[k]
                if xx >= 0 and xx < w and yy < h:
                    buf[yy, xx] += err * kw[k]
    return out


def diffuse(gray: np.ndarray, method: str, thr: float = 128.0, strength: float = 1.0) -> np.ndarray:
    taps, div = _KERNELS[method]
    kdx = np.array([t[0] for t in taps], dtype=np.int64)
    kdy = np.array([t[1] for t in taps], dtype=np.int64)
    kw = np.array([t[2] / div for t in taps], dtype=np.float32)
    return _diffuse(np.ascontiguousarray(gray), kdx, kdy, kw, float(thr), float(strength))


# --------------------------------------------------------------------------
# Halftone (Rasterpunkte / Linien / Rauten mit Winkel)
# --------------------------------------------------------------------------


def halftone(
    gray: np.ndarray,
    dpi: float,
    lpi: float = 60.0,
    angle: float = 45.0,
    shape: str = "dot",
    origin: tuple[float, float] = (0.0, 0.0),
) -> np.ndarray:
    """Amplitudenmoduliertes Raster. `lpi` = Linien pro Zoll, `origin` = Pixelversatz
    (damit Ausschnitte dasselbe Raster wie das Gesamtbild nutzen)."""
    h, w = gray.shape
    cell = max(2.0, dpi / max(lpi, 1.0))  # Zellgroesse in Pixeln
    th = np.deg2rad(angle)
    c, s = np.cos(th), np.sin(th)

    # Mittelwert je Zelle: vorher glaetten, damit Punkte nicht rauschen
    sm = Image.fromarray(gray, "L").filter(ImageFilter.GaussianBlur(radius=cell * 0.35))
    smv = np.asarray(sm, dtype=np.float32)

    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    xs += origin[0]
    ys += origin[1]
    u = xs * c + ys * s
    v = -xs * s + ys * c
    iu = np.floor(u / cell)
    iv = np.floor(v / cell)
    lu = (u / cell - iu) - 0.5  # lokale Koordinaten -0.5..0.5
    lv = (v / cell - iv) - 0.5

    # Zellmittelpunkt zurueck in Bildkoordinaten -> Grauwert abtasten
    cu = (iu + 0.5) * cell
    cv = (iv + 0.5) * cell
    cx = cu * c - cv * s - origin[0]
    cy = cu * s + cv * c - origin[1]
    cxi = np.clip(cx, 0, w - 1).astype(np.int32)
    cyi = np.clip(cy, 0, h - 1).astype(np.int32)
    darkness = 1.0 - smv[cyi, cxi] / 255.0

    if shape == "line":
        spot = 0.5 + 0.5 * np.cos(2 * np.pi * lv)
    elif shape == "diamond":
        spot = 1.0 - (np.abs(lu) + np.abs(lv))
    else:  # dot
        spot = 0.5 + 0.25 * (np.cos(2 * np.pi * lu) + np.cos(2 * np.pi * lv))

    black = spot > (1.0 - darkness)
    return np.where(black, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------
# Gesamtpipeline
# --------------------------------------------------------------------------

METHODS = ("threshold", "halftone", "floyd", "jarvis", "stucki")


def adjust_from_proc(gray: np.ndarray, proc: dict, dpi: float) -> np.ndarray:
    return adjust(
        gray,
        auto=bool(proc.get("auto", False)),
        brightness=float(proc.get("brightness", 0)),
        contrast=float(proc.get("contrast", 0)),
        gamma=float(proc.get("gamma", 1.0)),
        sharpen=float(proc.get("sharpen", 0)),
        invert=bool(proc.get("invert", False)),
        dpi=dpi,
    )


def convert(
    gray: np.ndarray,
    proc: dict,
    dpi: float,
    origin: tuple[float, float] = (0.0, 0.0),
    skip_binarize: bool = False,
) -> np.ndarray:
    """Anpassungen + Umwandlung nach Schwarz/Weiss gemaess `proc`."""
    g = adjust_from_proc(gray, proc, dpi)
    if skip_binarize:
        return g
    return binarize(g, proc, dpi, origin)


def binarize(g: np.ndarray, proc: dict, dpi: float, origin: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """Nur die Umwandlung nach Schwarz/Weiss (Bild ist bereits angepasst)."""
    method = proc.get("method", "floyd")
    if method == "halftone":
        return halftone(
            g,
            dpi,
            lpi=float(proc.get("lpi", 60)),
            angle=float(proc.get("angle", 45)),
            shape=str(proc.get("shape", "dot")),
            origin=origin,
        )
    if method in ("floyd", "jarvis", "stucki"):
        return diffuse(g, method, float(proc.get("threshold", 128)), float(proc.get("strength", 1.0)))
    return threshold(g, float(proc.get("threshold", 128)))
