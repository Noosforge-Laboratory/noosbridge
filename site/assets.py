"""Makes the two files under static/ that are checked in because they need tools the build does not have.

  uv run --no-project --with fonttools --with brotli python site/assets.py fonts Archivo.ttf   the typeface, cut down to what the pages use
  uv run --no-project --with playwright --with pyyaml python site/assets.py preview [CHROME]   static/preview.png, the picture that link previews show

Archivo.ttf is the variable font from https://github.com/google/fonts/tree/main/ofl/archivo (licence in static/fonts/OFL.txt).
"""
import datetime as dt
import sys
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"


def fonts(source: str) -> None:
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    latin = [*range(0x20, 0x7F), *range(0xA0, 0x100), 0x131, 0x152, 0x153, 0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026, 0x20AC, *range(0x2190, 0x2194), 0x2212]
    vietnamese = [0x102, 0x103, 0x110, 0x111, 0x128, 0x129, 0x168, 0x169, 0x1A0, 0x1A1, 0x1AF, 0x1B0, 0x300, 0x301, 0x303, 0x309, 0x323, 0x20AB, *range(0x1EA0, 0x1EFA)]
    for name, letters in (("latin", latin), ("vietnamese", vietnamese)):
        font = instancer.instantiateVariableFont(TTFont(source), {"wght": (400, 700), "wdth": 85})
        options = subset.Options(layout_features=["kern", "mark", "mkmk", "ccmp", "locl", "tnum"], hinting=False, name_IDs=[0, 1, 2, 3, 4, 5, 6, 13, 14])
        cut = subset.Subsetter(options)
        cut.populate(unicodes=letters)
        cut.subset(font)
        font.flavor = "woff2"
        path = STATIC / f"fonts/archivo-{name}.woff2"
        font.save(path)
        print(path, path.stat().st_size)


STYLE = """
@font-face{font-family:Archivo;src:url(fonts/archivo-latin.woff2);font-weight:400 700}
*{box-sizing:border-box;margin:0}
body{width:1200px;height:630px;background:#ffd91a;color:#14130f;font:400 34px/1.25 Archivo;word-spacing:.05em;font-variant-numeric:tabular-nums;display:grid;grid-template-rows:auto 1fr}
header{padding:44px 56px 30px;display:grid;grid-template-columns:auto 1fr;gap:44px;align-items:end}
h1{font-size:124px;line-height:.86;letter-spacing:-.035em}
p{font-size:29px;line-height:1.25;padding-bottom:4px}
main{background:#0e0f0f;color:#f2f0e6;padding:18px 56px 0}
div{display:grid;grid-template-columns:230px 1fr auto;gap:26px;align-items:center;height:65px;border-bottom:1px solid #2b2d2b;white-space:nowrap}
b{padding:6px 0 4px;text-align:center;font-weight:400;background:linear-gradient(#0e0f0f,#0e0f0f) 0/5px 5px no-repeat,linear-gradient(#0e0f0f,#0e0f0f) 100%/5px 5px no-repeat,linear-gradient(#303231 50%,#1d1f1e 0)}
strong{overflow:hidden;text-overflow:ellipsis}
span{color:#ffd91a}
footer{display:flex;align-items:center;height:62px;font-size:26px;color:#a9a798}
"""


def preview(chrome: str | None = None) -> None:
    """Shows dates only, never days left: a picture cannot count."""
    from playwright.sync_api import sync_playwright
    sys.path.insert(0, str(HERE))
    import build
    today = dt.date.today()
    # Two weeks ahead, because people share the picture for a while. Short names that fit, and a mix that shows how wide the record is
    picked = []
    for p, s in build.board_order([(p, s) for p in build.registry.load_all() for s in p.sunsets if s.days_left(today) >= 14], today):
        if len(s.title) <= 34 and len(p.name) <= 18 and p not in [x for x, _ in picked] and [x.category for x, _ in picked].count(p.category) < 2:
            picked.append((p, s))
    rows = "".join(f"<div><b>{build.show(s.date, 'en')}</b><strong>{escape(s.title)}</strong><span>{escape(p.name)}</span></div>" for p, s in picked[:4])
    page = STATIC / "preview.html"
    page.write_text(f"<!doctype html><meta charset=utf-8><style>{STYLE}</style><header><h1>API<br>departures</h1><p>{build.t('en', 'lead')}</p></header>"
                    f"<main>{rows}<footer>{escape(build.BASE.removeprefix('https://').rstrip('/'))}</footer></main>", "utf-8")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chrome)
            tab = browser.new_page(viewport={"width": 1200, "height": 630})
            tab.goto(page.as_uri())
            tab.evaluate("document.fonts.ready")
            tab.screenshot(path=STATIC / "preview.png")
            browser.close()
    finally:
        page.unlink()
    print(STATIC / "preview.png", (STATIC / "preview.png").stat().st_size)


if __name__ == "__main__":
    {"fonts": fonts, "preview": preview}[sys.argv[1]](*sys.argv[2:])
