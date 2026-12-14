"""Schriftstile -> Schriftdateien. Etappe 1 nutzt die Windows-Systemschriften,
plus eigene Schriften aus data/fonts (ttf/otf)."""
from __future__ import annotations

import os
from pathlib import Path

WIN_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

# Stil -> [(id, Anzeigename, Datei)]
_STYLES: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    ("modern", "Modern", [
        ("segoeui", "Segoe UI", "segoeui.ttf"),
        ("segoeuil", "Segoe UI Light", "segoeuil.ttf"),
        ("segoeuib", "Segoe UI Bold", "segoeuib.ttf"),
        ("calibri", "Calibri", "calibri.ttf"),
        ("arialn", "Arial Narrow", "ARIALN.TTF"),
    ]),
    ("elegant", "Elegant", [
        ("georgiai", "Georgia Italic", "georgiai.ttf"),
        ("palai", "Palatino Italic", "palai.ttf"),
        ("bookosi", "Book Antiqua Italic", "BOOKOSI.TTF"),
        ("cambriai", "Cambria Italic", "cambriai.ttf"),
    ]),
    ("verschnoerkelt", "Verschnörkelt", [
        ("vivaldi", "Vivaldi", "VIVALDII.TTF"),
        ("kunstler", "Kunstler Script", "KUNSTLER.TTF"),
        ("frscript", "French Script", "FRSCRIPT.TTF"),
        ("gabriola", "Gabriola", "Gabriola.ttf"),
    ]),
    ("kreativ", "Kreativ", [
        ("ravie", "Ravie", "RAVIE.TTF"),
        ("inkfree", "Ink Free", "Inkfree.ttf"),
        ("gabriola2", "Gabriola", "Gabriola.ttf"),
        ("impact", "Impact", "impact.ttf"),
    ]),
    ("handschrift", "Selbst geschrieben", [
        ("inkfree2", "Ink Free", "Inkfree.ttf"),
        ("segoepr", "Segoe Print", "segoepr.ttf"),
        ("segoesc", "Segoe Script", "segoesc.ttf"),
        ("lhandw", "Lucida Handwriting", "LHANDW.TTF"),
        ("brushsci", "Brush Script", "BRUSHSCI.TTF"),
        ("scriptbl", "Script MT Bold", "SCRIPTBL.TTF"),
    ]),
    ("professionell", "Professionell", [
        ("calibri2", "Calibri", "calibri.ttf"),
        ("cambria", "Cambria", "cambria.ttc"),
        ("arial", "Arial", "arial.ttf"),
        ("arialbd", "Arial Bold", "arialbd.ttf"),
    ]),
    ("klassisch", "Klassisch", [
        ("times", "Times New Roman", "times.ttf"),
        ("georgia", "Georgia", "georgia.ttf"),
        ("pala", "Palatino", "pala.ttf"),
        ("bookos", "Book Antiqua", "BOOKOS.TTF"),
    ]),
    ("gotisch", "Gotisch", [
        ("oldengl", "Old English", "OLDENGL.TTF"),
    ]),
    ("plakat", "Plakat", [
        ("impact2", "Impact", "impact.ttf"),
        ("arialbd2", "Arial Bold", "arialbd.ttf"),
        ("segoeuib2", "Segoe UI Bold", "segoeuib.ttf"),
    ]),
]


def _resolve(file: str, custom_dir: Path) -> Path | None:
    for base in (WIN_FONTS, custom_dir):
        p = base / file
        if p.exists():
            return p
    return None


def catalog(custom_dir: Path) -> tuple[list[dict], dict[str, Path]]:
    """Liefert (Stil-Liste fuers Frontend, id -> Pfad)."""
    paths: dict[str, Path] = {}
    styles: list[dict] = []
    for sid, label, fonts in _STYLES:
        entries = []
        for fid, flabel, file in fonts:
            p = _resolve(file, custom_dir)
            if p:
                paths[fid] = p
                entries.append({"id": fid, "label": flabel})
        if entries:
            styles.append({"id": sid, "label": label, "fonts": entries})
    own = []
    if custom_dir.exists():
        for f in sorted(custom_dir.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf"):
                fid = "own_" + f.stem.lower().replace(" ", "_")
                paths[fid] = f
                own.append({"id": fid, "label": f.stem})
    if own:
        styles.append({"id": "eigene", "label": "Eigene", "fonts": own})
    return styles, paths
