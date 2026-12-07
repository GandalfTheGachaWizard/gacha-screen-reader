"""Re-read saved game screenshots at other resolutions / with letterbox bars and compare with the original read.

usage: python3 scripts/resolution_check.py game=gi|ww image.png [image2.png ...]
The first read (original size) is the reference; every variant must produce the same item.
"""
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gacha_screen_reader import inventory as inv, panel as P  # noqa: E402
from gacha_screen_reader.database import Database  # noqa: E402


def key(a):
    if not a or a.get("skipped"):
        return ("skipped", (a or {}).get("skipped"))
    return (a["slot"], a["set_name"], a["level"], a["main_stat"], round(a["main_value"], 1),
            tuple(sorted((s, round(v, 1)) for s, v in a["subs"])), tuple(a["issues"]))


def variants(img):
    W, H = img.size
    for h in (720, 900, 1080, 1440, 1800, 2160):
        w = round(W * h / H)
        yield f"{w}x{h}", img.resize((w, h), Image.LANCZOS)
    # the same frame centred in a 16:9 canvas (letterbox) and a 4:3 canvas
    for cw, ch in ((1920, 1080), (2560, 1920)):
        s = min(cw / W, ch / H)
        small = img.resize((round(W * s), round(H * s)), Image.LANCZOS)
        canvas = Image.new("RGB", (cw, ch), (0, 0, 0))
        canvas.paste(small, ((cw - small.width) // 2, (ch - small.height) // 2))
        yield f"bars {cw}x{ch}", canvas


def main():
    game = sys.argv[1].split("=")[1]
    db = Database()
    icons = inv.set_icon_files(db, game)
    echoes = db.echoes() if game == "ww" else None
    bad = 0
    for f in sys.argv[2:]:
        img = Image.open(f)
        ref = key(P.read_panel(game, img, db.set_names(game), icons=icons, echoes=echoes))
        print(f"{Path(f).name}: reference {ref[:5]} issues={ref[-1] if len(ref) > 5 else ''}")
        for name, v in variants(img):
            got = key(P.read_panel(game, v, db.set_names(game), icons=icons, echoes=echoes))
            ok = got == ref
            bad += not ok
            print(f"   {name:>16}: {'same' if ok else 'DIFF ' + str(got)}")
    print("all variants match" if not bad else f"{bad} variant(s) differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
