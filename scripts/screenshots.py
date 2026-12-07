"""Render the README / GitHub Pages screenshots from the real GUI (offscreen, no game needed).

usage: QT_QPA_PLATFORM=offscreen python3 scripts/screenshots.py
Needs a scraped database (`gacha-reader update all`). The inventory shown is synthetic (scripts/demo_data.py).
"""
import sys
from pathlib import Path

import os
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# never photograph a real account: use a private data dir with a copy of the scraped guides + a synthetic inventory
_real = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "gacha-screen-reader" / "builds.db"
if not _real.exists():
    sys.exit("no scraped data yet: run `gacha-reader update all` first")
_tmp = tempfile.mkdtemp(prefix="gsr-shots-")
os.makedirs(os.path.join(_tmp, "gacha-screen-reader"))
shutil.copy(_real, os.path.join(_tmp, "gacha-screen-reader", "builds.db"))
os.environ["XDG_DATA_HOME"] = _tmp
os.environ["XDG_CONFIG_HOME"] = os.path.join(_tmp, "config")        # no hotkey / calibration from the real setup
OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from gacha_screen_reader import gui  # noqa: E402

from gacha_screen_reader.database import Database  # noqa: E402
import demo_data  # noqa: E402

print("demo items:", demo_data.seed(Database()))
app.setStyleSheet(gui.STYLE)
w = gui.MainWindow()
w.resize(1500, 920)
w.show()


def pump(n=40):
    import time
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


def shot(name):
    pump()
    w.grab().save(str(OUT / name))
    print("saved", name)


# characters
w.set_game("ww")
pump()
w.show_character("jinhsi", "ww")
pump(80)
shot("characters.png")

# inventory (WW echoes, then Genshin artifacts)
w.set_view(1)
ip = w.inv_page
for g, name in (("ww", "inventory-ww.png"), ("gi", "inventory-gi.png")):
    ip.game.setCurrentIndex(ip.game.findData(g))
    pump(20)
    shot(name)

# calculator
w.set_view(2)
cp = w.calc_page
cp.refresh()
for g, who, name in (("ww", "Jinhsi", "calculator-ww.png"), ("zzz", "Ellen", "calculator-zzz.png")):
    cp.game.setCurrentIndex(cp.game.findData(g))
    pump(10)
    cp.char.setCurrentIndex(max(0, cp.char.findText(who)))
    pump(20)
    cp.calculate()
    pump(60)
    shot(name)

shutil.rmtree(_tmp, ignore_errors=True)
