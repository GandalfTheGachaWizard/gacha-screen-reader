"""End-to-end: render an artifact panel image -> tesseract -> parser -> inventory DB.
Run: python3 tests/test_scan_pipeline.py"""
import glob, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont
from gacha_screen_reader import screen, artifacts as A
from gacha_screen_reader.database import Database

SETS = ["Gladiator's Finale", "Wanderer's Troupe", "Crimson Witch of Flames"]
def _find_font():
    for name in ("NotoSans-Regular.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"):
        for root in ("/usr/share/fonts", "/usr/local/share/fonts", str(Path.home() / ".fonts"), "/Library/Fonts"):
            hit = next(iter(glob.glob(f"{root}/**/{name}", recursive=True)), None)
            if hit:
                return hit
    return None


font_path = _find_font()
if font_path is None:
    import unittest
    raise unittest.SkipTest("no TrueType font found (install fonts-dejavu-core / noto-fonts)")
F = lambda s: ImageFont.truetype(font_path, s)

def panel(x0, lines, img, d):
    d.rounded_rectangle((x0-30, 60, x0+560, 800), 18, fill=(48, 52, 66))
    for dy, text, size, col in lines:
        d.text((x0, 90+dy), text, font=F(size), fill=col)

img = Image.new('RGB', (1920, 1080), (30, 33, 44)); d = ImageDraw.Draw(img)
W, G = (236, 229, 216), (190, 190, 190)
panel(1250, [(0, "Gladiator's Nostalgia", 34, W), (50, "Sands of Eon", 24, G), (130, "ATK", 28, G), (165, "46.6%", 54, W),
             (270, "+20", 30, W), (330, "\u00b7CRIT Rate+3.9%", 30, W), (385, "\u00b7CRIT DMG+14.0%", 30, W),
             (440, "\u00b7HP+239", 30, W), (495, "\u00b7DEF+19", 30, W),
             (600, "Gladiator's Finale (2):", 26, (140, 200, 120)), (640, "2-Piece Set: ATK +18%", 24, G)], img, d)
panel(600, [(0, "Heart of Depth", 34, W), (50, "Goblet of Eonothem", 24, G), (130, "Hydro DMG Bonus", 28, G), (165, "46.6%", 54, W),
            (270, "+20", 30, W), (330, "\u00b7ATK+5.8%", 30, W), (385, "\u00b7CRIT Rate+7.0%", 30, W),
            (440, "\u00b7Energy Recharge+11.7%", 30, W), (495, "\u00b7Elemental Mastery+42", 30, W),
            (600, "Wanderer's Troupe (0):", 26, (140, 200, 120))], img, d)
img.save(Path(tempfile.gettempdir()) / 'synthetic_artifacts.png') if False else None

found, size = screen.read_artifacts('window', None, SETS, img=img)
print('found', len(found), 'cards in', size)
for a in found: print('  ', a['slot'], '| set', a['set_name'], '| main', a['main_stat'], a['main_value'], '| +%d' % a['level'], '|', a['subs'], '| issues', a['issues'])
by = {a['slot']: a for a in found}
assert set(by) == {'Sands of Eon', 'Goblet of Eonothem'}, set(by)
s = by['Sands of Eon']
assert (s['main_stat'], s['main_value'], s['level'], s['set_name']) == ('ATK%', 46.6, 20, "Gladiator's Finale"), s
assert s['subs'] == [['CRIT Rate%', 3.9], ['CRIT DMG%', 14.0], ['HP', 239.0], ['DEF', 19.0]], s['subs']
g = by['Goblet of Eonothem']
assert g['main_stat'] == 'Hydro DMG%' and g['main_value'] == 46.6 and g['set_name'] == "Wanderer's Troupe", g
assert [x[0] for x in g['subs']] == ['ATK%', 'CRIT Rate%', 'Energy Recharge%', 'Elemental Mastery'], g['subs']

db = Database(Path(tempfile.mkdtemp()) / 't.db')
ids = [db.add_artifact(a) for a in found]; again = [db.add_artifact(a) for a in found]
assert [s for _, s in ids] == ['new', 'new'] and [s for _, s in again] == ['duplicate', 'duplicate'], (ids, again)
lvl = dict(found[0], level=0, subs=found[0]['subs'][:2]); lvl2 = dict(found[0], level=20)
db.add_artifact(lvl)
print('older_version hint ->', (db.older_version(lvl2) or {}).get('level'))
assert len(db.artifacts()) == 3
print('PIPELINE OK')
