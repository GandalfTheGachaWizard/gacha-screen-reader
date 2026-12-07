"""Read the DETAIL PANEL on the right side of the game screen (5-star / gold items only).

Read-only: works on a screenshot (grim) and OCR (tesseract), nothing else.
"""

import colorsys
import contextvars
import io
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

from . import artifacts as A
from . import screen

GOLD_HUE = (14.0, 58.0)       # degrees; Genshin's gold header is ~24 degrees, saturated
GOLD_SAT = 0.45


# ----------------------------------------------------------------- geometry
# ------------------------------------------------------------ resolution handling
# Every geometry below is a fraction of the (bar-trimmed) frame, calibrated on a 3440x1440 capture. Text size
# follows the window HEIGHT, so OCR upscaling is chosen from it: the glyphs reach tesseract at the same size
# whatever the display resolution.
REF_H = 1440
_K: contextvars.ContextVar = contextvars.ContextVar("ui_k", default=1.0)    # frame height / REF_H


def ui_k() -> float:
    return _K.get()


def _scale(s: int) -> int:
    """OCR upscale factor for the current resolution (s is the factor that suits a 1440-high frame)."""
    return max(1, min(6, int(round(s / max(_K.get(), 0.25)))))


def trim_bars(img: Image.Image) -> Image.Image:
    """Crop pure-black letterbox / pillarbox bars (a 16:9 game fullscreen on a 21:9 display, etc.)."""
    g = np.asarray(img.convert("L").resize((max(1, img.width // 4), max(1, img.height // 4))))
    cols = np.where(g.max(axis=0) > 12)[0]
    rows = np.where(g.max(axis=1) > 12)[0]
    if not len(cols) or not len(rows):
        return img
    x0, x1, y0, y1 = cols[0] * 4, (cols[-1] + 1) * 4, rows[0] * 4, (rows[-1] + 1) * 4
    W, H = img.size
    if (x0 < 0.02 * W and W - x1 < 0.02 * W and y0 < 0.02 * H and H - y1 < 0.02 * H):
        return img
    return img.crop((x0, y0, min(W, x1), min(H, y1)))


def layout_override(key: str) -> Optional[List[float]]:
    """User calibration: ~/.config/gacha-screen-reader/layout.json, {"gi": [x0, y0, x1, y1], "ww_A": ...} as
    fractions of the game frame. Written by `gacha-reader calibrate`; empty/missing = built-in geometry."""
    try:
        cfg = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
                          / "gacha-screen-reader" / "layout.json").read_text())
        v = cfg.get(key)
        return [float(x) for x in v] if v and len(v) == 4 else None
    except (OSError, ValueError, TypeError):
        return None


def panel_box(game: str, size: Tuple[int, int], override: Optional[List[float]] = None) -> Tuple[int, int, int, int]:
    """Pixel box of the right-hand detail panel.

    Genshin: the panel is anchored to the right edge and its width scales with window HEIGHT
    (~0.66 H), measured on a 3440x1440 capture. ZZZ/WW: a wider right-hand strip (not verified on
    a real screen); override with fractions [x0, y0, x1, y1] from settings if it misses.
    """
    W, H = size
    override = override or layout_override(game)
    if override and len(override) == 4:
        return int(override[0] * W), int(override[1] * H), int(override[2] * W), int(override[3] * H)
    if game == "gi":
        return int(W - 0.66 * H), int(0.09 * H), W, int(0.97 * H)
    return int(0.55 * W), int(0.04 * H), W, int(0.97 * H)


# --------------------------------------------------------------------- OCR
def _white_text(im: Image.Image, thr: int) -> Image.Image:
    """Keep only near-white pixels (black on white out). Robust for white UI text over bright, uneven backgrounds
    where plain autocontrast blurs the low rows into the sky."""
    a = np.asarray(im.convert("RGB")).min(axis=2)
    return Image.fromarray(np.where(a > thr, 0, 255).astype("uint8"))


def ocr_lines(im: Image.Image, psm: int = 6, scale: int = 2, invert: bool = False,
              whitelist: Optional[str] = None, white: Optional[int] = None) -> List[str]:
    scale = _scale(scale)
    g = _white_text(im, white) if white else ImageOps.autocontrast(im.convert("L"))
    if invert and not white:
        g = ImageOps.invert(g)
    if scale != 1:
        g = g.resize((g.width * scale, g.height * scale), Image.LANCZOS)
    buf = io.BytesIO()
    g.save(buf, "PNG")
    cmd = ["tesseract", "stdin", "stdout", "--psm", str(psm), "-l", "eng"]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    out = screen._run(cmd, timeout=60, inp=buf.getvalue()).decode(errors="replace")
    return [l.strip() for l in out.splitlines() if l.strip()]


# ------------------------------------------------------------ colour checks
def _hsv_pixels(arr: np.ndarray) -> np.ndarray:
    flat = arr.reshape(-1, 3)[::5] / 255.0
    return np.array([colorsys.rgb_to_hsv(*p) for p in flat]) if len(flat) else np.zeros((0, 3))


def gold_fraction(region: Image.Image) -> float:
    hsv = _hsv_pixels(np.asarray(region.convert("RGB")))
    if not len(hsv):
        return 0.0
    hue = hsv[:, 0] * 360
    gold = (hue >= GOLD_HUE[0]) & (hue <= GOLD_HUE[1]) & (hsv[:, 1] > GOLD_SAT) & (hsv[:, 2] > 0.5)
    return float(gold.mean())


def header_gold(panel: Image.Image, game: str) -> Tuple[bool, float]:
    """Is the item gold (5-star / S-rank)? Returns (is_gold, evidence)."""
    pw, ph = panel.size
    if game == "gi":      # the title bar is a solid rarity-coloured band
        band = panel.crop((int(0.50 * pw), int(0.03 * ph), int(0.66 * pw), int(0.085 * ph)))
        frac = gold_fraction(band)
        return frac > 0.5, frac
    top = panel.crop((0, 0, pw, int(0.30 * ph)))
    frac = gold_fraction(top)
    return frac > 0.01, frac


def count_gold_stars(panel: Image.Image) -> int:
    pw, ph = panel.size
    reg = np.asarray(panel.crop((int(0.03 * pw), int(0.25 * ph), int(0.50 * pw), int(0.34 * ph))).convert("RGB")) / 255.0
    yel = (reg[..., 0] > 0.8) & (reg[..., 1] > 0.6) & (reg[..., 2] < 0.45)
    if not yel.any():
        return 0
    row = yel[yel.sum(1).argmax()]
    idx = np.where(row)[0]
    return int(1 + np.sum(np.diff(idx) > 3))


def read_level_badge(panel: Image.Image) -> Optional[int]:
    """The level sits in a dark pill (white text) left of the star row: isolate it, invert, OCR digits."""
    import cv2
    pw, ph = panel.size
    y0, y1 = int(0.28 * ph), int(0.46 * ph)
    reg = np.asarray(panel.convert("RGB"))[y0:y1, : int(0.35 * pw)]
    dark = (reg.max(2) < 100).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    best = None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        k = ui_k()
        if area > 600 * k * k and 1.3 <= w / max(h, 1) <= 4 and 18 * k <= h <= 90 * k:
            if best is None or area > best[4]:
                best = (x, y, w, h, area)
    if not best:
        return None
    x, y, w, h, _ = best
    pill = panel.crop((x + 3, y0 + y + 2, x + w - 3, y0 + y + h - 2))
    for inv in (True, False):
        txt = " ".join(ocr_lines(pill, psm=7, scale=4, invert=inv, whitelist="+0123456789"))
        m = re.search(r"(\d{1,2})", txt)
        if m and int(m.group(1)) <= 20:
            return int(m.group(1))
    return None


# ----------------------------------------------------------------- Genshin
_BULLET = re.compile(r"^[\s\-\*\u00b7\u2022\u2018\u2019'`.:~=]+")
_NUM = re.compile(r"(\d[\d,]*\.?\d*)\s*(%?)")


def _lead_stat(line: str) -> Optional[str]:
    """Canonical stat for the first 1-3 words of a line ('HP - ™' -> 'HP'), ignoring lines with '+value'."""
    if "+" in line:
        return None
    words = re.findall(r"[A-Za-z]+", line)
    for n in (3, 2, 1):
        if len(words) >= n:
            st = A.canon_stat(" ".join(words[:n]), False)
            if st and (n > 1 or words[0].upper() in ("HP", "ATK", "DEF") or len(words[0]) >= 4):
                return st
    return None


def _bin(region: Image.Image, th: int) -> Image.Image:
    """Near-white text -> black on white (the main stat is big white text on a coloured gradient)."""
    a = np.asarray(region.convert("RGB")).astype(int)
    return Image.fromarray(np.where(a.min(axis=2) > th, 0, 255).astype("uint8"))


def read_main_block(panel: Image.Image, slot: str) -> Tuple[Optional[str], Optional[float], bool]:
    """Genshin main stat label + value from the big white block under the slot name.

    Plain OCR of the whole panel misses it (white text over the artifact art), so crop it and vote over
    several thresholds/scales, keeping only values that are possible for this slot (A.main_range).
    Returns (label, value, pct_seen).
    """
    from collections import Counter
    pw, ph = panel.size
    box = (int(0.04 * pw), int(0.17 * ph), int(0.42 * pw), int(0.29 * ph))
    reg = panel.crop(box)
    votes: Counter = Counter()
    for th in (185, 200, 215, 230, 240):
        b = ImageOps.expand(_bin(reg, th), 20, 255)
        for sc in (3, 4, 5):
            for l in ocr_lines(b, psm=6, scale=sc, whitelist="0123456789.,%"):
                m = _NUM.search(l.replace(" ", ""))
                if m:
                    txt, pc = m.group(1), bool(m.group(2))
                    v = A.parse_number(txt)
                    if v:
                        votes[(v, pc)] += 1
                    for i, ch in enumerate(txt):      # a stray glyph is often read as an extra digit ("71.0%" for 7.0%)
                        if ch.isdigit():
                            v2 = A.parse_number(txt[:i] + txt[i + 1:])
                            if v2:
                                votes[(v2, pc)] += 0.4
    label = None
    for th in (200, 170):
        lab = ImageOps.expand(_bin(panel.crop((box[0], int(0.17 * ph), box[2], int(0.215 * ph))), th), 20, 255)
        for l in ocr_lines(lab, psm=7, scale=3):
            label = _lead_stat(l) or label
        if label:
            break
    opts = A.main_options(slot)
    if label:                                    # only values possible for this label (HP 717 vs ATK% 7.0 vs EM 71)
        opts = [o for o in opts if o.rstrip("%") == label.rstrip("%")] or opts
    ranges = [(o, A.main_range(slot, o, 5)) for o in opts]
    ok = [(c, k, o) for k, c in votes.items() for o, r in ranges
          if r and r[0] * 0.999 <= k[0] <= r[1] * 1.001 and (k[1] == o.endswith("%") or len(ranges) == 1)]
    ok.sort(key=lambda t: (-t[0], -t[1][0]))
    val, pct = ((ok[0][1][0], ok[0][2].endswith("%")) if ok else (None, False))
    if label is None and ok and len({o for _, _, o in ok if _ == ok[0][0]}) == 1:
        label = ok[0][2].rstrip("%")
    return label, val, pct


def read_gi(img: Image.Image, set_names: List[str], box=None, want_debug: bool = False) -> Optional[Dict]:
    """Parse the artifact detail panel. Only 5-star (gold) artifacts are returned."""
    box = box or panel_box("gi", img.size)
    panel = img.convert("RGB").crop(box)
    gold, ev = header_gold(panel, "gi")
    dbg = {"box": box, "gold_evidence": round(ev, 2)}
    if not gold:
        return {"skipped": "not a 5-star artifact (title bar is not gold)", "debug": dbg} if want_debug else \
            {"skipped": "not a 5-star artifact (title bar is not gold)"}
    lines_a = ocr_lines(panel, psm=6, scale=2)
    left = panel.crop((0, 0, int(0.72 * panel.width), panel.height))
    lines_b = ocr_lines(left, psm=4, scale=2)
    dbg["ocr_full"], dbg["ocr_left"] = lines_a, lines_b
    slot = idx = None
    for i, l in enumerate(lines_a[:6]):
        s = A.match_slot(re.sub(r"^\W*\w{0,2}\W+(?=[A-Za-z]{3})", "", l)) or A.match_slot(l)
        if s:
            slot, idx = s, i
            break
    if not slot:
        return {"skipped": "no artifact slot name found in the right panel", "debug": dbg}
    title = lines_a[idx - 1] if idx > 0 else ""
    after = lines_a[idx + 1:]
    main_stat = None
    for l in after[:4]:
        main_stat = _lead_stat(l)
        if main_stat:
            break
    main_val, pct_seen = None, False
    for l in lines_b + after[:6]:
        if _lead_stat(l) or "+" in l or A.match_slot(l):
            continue
        m = _NUM.match(_BULLET.sub("", l))
        if m and re.fullmatch(r"[\d.,%\s]*", _BULLET.sub("", l).strip()[:12]) is not None:
            v = A.parse_number(m.group(1))
            if v is not None and v > 0:
                main_val, pct_seen = v, bool(m.group(2))
                break
    def _main_ok(stat, val, pct):
        if not stat or not val:
            return False
        st = stat + "%" if (stat in ("HP", "ATK", "DEF") and pct and A.main_range(slot, stat + "%", 5)) else stat
        r = A.main_range(slot, st, 5)
        return bool(r) and r[0] * 0.999 <= val <= r[1] * 1.001
    if not _main_ok(main_stat, main_val, pct_seen):      # missing, or a value no main stat can have: use the block reader
        lb, vb, pb = read_main_block(panel, slot)
        main_stat = main_stat or lb
        if vb:
            main_val, pct_seen = vb, pb
        if main_stat is None and main_val:       # flat-only slots have one possible main stat
            opts = A.main_options(slot)
            if len(opts) == 1:
                main_stat = opts[0]
    if main_stat in ("HP", "ATK", "DEF") and main_val is not None and (pct_seen or (main_val < 100 and "." in str(main_val))):
        if A.main_range(slot, main_stat + "%", 5):           # only slots that can roll the % version (not Flower/Plume)
            main_stat += "%"
    subs, set_name, equipped = [], None, ""
    # the second OCR pass (left part only) often keeps a stat line the full-width pass dropped
    for l in after + [x for x in lines_b if x not in after]:
        if "unactivated" in l.lower():
            continue
        m = re.search(r"Equipped:\s*(.+)", l)
        if m:
            equipped = m.group(1).strip()
            continue
        if set_name is None and l.rstrip().endswith(":") and not re.search(r"\d", l):
            set_name = A.match_set(l, set_names)
            continue
        sv = A.parse_stat_line(l) if "+" in l else None
        if sv and len(subs) < 4 and sv[0] not in [s for s, _ in subs]:
            subs.append(list(sv))
    level = read_level_badge(panel)
    stars = count_gold_stars(panel)
    issues = []
    if main_stat is None:
        issues.append("main stat label not read")
    if not main_val:
        issues.append("main stat value not read")
    if level is None:
        issues.append("level not read")
        level = 0
    elif len(subs) < (3 if level < 4 else 4):
        issues.append(f"only {len(subs)} substats read for +{level}")
    if main_stat and not A.main_range(slot, main_stat, 5):
        issues.append(f"{main_stat} is not a valid main stat for {A.SLOT_SHORT[slot]}")
    for s, v in subs:
        if not A.roll_count(s, round(v, 2), 5)[1]:
            issues.append(f"{s} {A.fmt(s, v)} is not a possible roll (OCR error?)")
    if not set_name:
        issues.append("set not recognised")
    art = {"game": "gi", "slot": slot, "set_name": set_name or "", "rarity": 5, "level": level,
           "main_stat": main_stat or "", "main_value": main_val or 0.0, "subs": subs, "piece": title,
           "equipped": equipped, "stars_seen": stars, "issues": issues}
    if want_debug:
        art["debug"] = dbg
    return art if main_stat else {"skipped": "main stat not recognised", "debug": dbg, "issues": issues}


# ------------------------------------------------------------- ZZZ and WW
# These two readers follow the same recipe as Genshin but the real ZZZ / Wuthering Waves panels were not
# available to calibrate against: they are driven by stat names + values, so they tolerate layout shifts, but
# expect to use "Debug view" / a custom panel region the first time.
_ZZZ_ALIAS = {
    "hp": "HP", "atk": "ATK", "def": "DEF", "crit rate": "CRIT Rate%", "crit dmg": "CRIT DMG%", "pen": "PEN",
    "pen ratio": "PEN Ratio%", "anomaly proficiency": "Anomaly Proficiency", "anomaly mastery": "Anomaly Mastery%",
    "impact": "Impact%", "energy regen": "Energy Regen%",
    **{f"{e.lower()} dmg": f"{e} DMG%" for e in ("Physical", "Fire", "Ice", "Electric", "Ether")},
}
_WW_ALIAS = {
    "hp": "HP", "atk": "ATK", "def": "DEF", "crit rate": "CRIT Rate%", "crit dmg": "CRIT DMG%",
    "energy regen": "Energy Regen%", "healing bonus": "Healing Bonus%",
    "basic attack dmg bonus": "Basic Attack DMG%", "heavy attack dmg bonus": "Heavy Attack DMG%",
    "resonance skill dmg bonus": "Resonance Skill DMG%", "resonance liberation dmg bonus": "Resonance Liberation DMG%",
    **{f"{e.lower()} dmg bonus": f"{e} DMG%" for e in ("Glacio", "Fusion", "Electro", "Aero", "Spectro", "Havoc")},
}
_GEN_LINE = re.compile(r"^[^A-Za-z]*([A-Za-z][A-Za-z .]*?)\s*[:+]?\s*(\d[\d,]*\.?\d*)\s*(%?)\s*[^A-Za-z0-9]*(?:\+\d+)?\s*$")


def _canon_generic(game: str, name: str, pct: bool) -> Optional[str]:
    import difflib
    alias = _ZZZ_ALIAS if game == "zzz" else _WW_ALIAS
    key = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", "", name.lower().replace("crit.", "crit"))).strip()
    hit = alias.get(key)
    if hit is None:
        m = difflib.get_close_matches(key, list(alias), n=1, cutoff=0.86)
        hit = alias[m[0]] if m else None
    if hit in ("HP", "ATK", "DEF") and pct:
        hit += "%"
    return hit


def _generic_stat(game: str, line: str):
    m = _GEN_LINE.match(line.strip())
    if not m:
        return None
    val = A.parse_number(m.group(2))
    if val is None:
        return None
    st = _canon_generic(game, m.group(1), bool(m.group(3)))
    return (st, val) if st else None


def read_generic(game: str, img: Image.Image, set_names: List[str], box=None, want_debug: bool = False) -> Dict:
    """ZZZ Drive Disc / WW Echo detail panel (unverified layout, see note above)."""
    from . import multigame as M
    box = box or panel_box(game, img.size)
    panel = img.convert("RGB").crop(box)
    gold, ev = header_gold(panel, game)
    lines = ocr_lines(panel, psm=6, scale=2) + ocr_lines(panel, psm=4, scale=2)
    dbg = {"box": box, "gold_fraction": round(ev, 3), "ocr": lines}
    seen, stats = set(), []
    for l in lines:
        st = _generic_stat(game, l)
        key = (l.strip().lower())
        if st and key not in seen:
            seen.add(key)
            if st[0] not in [s for s, _ in stats] or len(stats) < 2:
                stats.append(list(st))
    limit = M.LIMITS[game][0] + (2 if game == "ww" else 1)
    stats = stats[:limit]
    if not stats:
        return {"skipped": "no stat lines found in the right panel", "debug": dbg}
    level, set_name, slot, title = None, None, None, ""
    for l in lines:
        m = re.search(r"(?:Lv\.?|Level)\s*(\d{1,2})|\+\s*(\d{1,2})\b", l, re.I)
        if m and level is None:
            level = int(m.group(1) or m.group(2))
        if set_name is None:
            set_name = A.match_set(re.sub(r"\[\d\]", "", l), set_names)
        if game == "zzz" and slot is None:
            m2 = re.search(r"\[(\d)\]", l)
            if m2:
                slot, title = f"Disc {m2.group(1)}", l
        if game == "ww" and slot is None:
            m2 = re.search(r"cost\D{0,3}(\d)|(\d)\s*cost", l, re.I)
            if m2:
                slot = f"Cost {m2.group(1) or m2.group(2)}"
    main = stats[0]
    extra = {}
    subs = stats[1:]
    if game == "ww" and len(stats) >= 2 and stats[1][0] in ("ATK", "HP"):
        extra["main2"] = stats[1]                         # the fixed flat secondary main stat
        subs = stats[2:]
        if slot is None:
            slot = {"HP": "Cost 1"}.get(stats[1][0]) or ("Cost 4" if stats[1][1] > 105 else "Cost 3")
    if game == "zzz" and slot is None:
        slot = next((f"Disc {n}" for n, flat in (("1", "HP"), ("2", "ATK"), ("3", "DEF")) if main[0] == flat), None)
    issues = []
    if not slot:
        issues.append("slot/cost not read")
        slot = M.slots(game)[0]
    if level is None:
        issues.append("level not read")
        level = 0
    if not set_name:
        issues.append("set not recognised")
    if not gold:
        issues.append("colour does not look gold (S-rank / 5-star only is supported)")
    if not M.main_range(game, slot, main[0]):
        issues.append(f"{main[0]} is not a known main stat for {slot}")
    for s, v in subs:
        if s not in M.substats(game) or not M.roll_count(game, s, v)[1]:
            issues.append(f"{s} {A.fmt(s, v)} is not a possible substat value (OCR error?)")
    art = {"game": game, "slot": slot, "set_name": set_name or "", "rarity": 5, "level": level,
           "main_stat": main[0], "main_value": main[1], "subs": subs, "piece": title, "extra": extra,
           "issues": issues}
    if want_debug:
        art["debug"] = dbg
    return art


def read_panel(game: str, img: Image.Image, set_names: List[str], box=None, want_debug: bool = False, icons=None,
               echoes=None) -> Optional[Dict]:
    """Read the item detail panel of any supported game from a screenshot of any resolution / aspect ratio."""
    img = trim_bars(img)
    tok = _K.set(img.height / REF_H)
    try:
        if game == "gi":
            return _read_gi_adaptive(img, set_names, box, want_debug)
        if game == "ww":
            return read_ww(img, set_names, box, want_debug, icons=icons, echoes=echoes)
        return read_generic(game, img, set_names, box, want_debug)
    finally:
        _K.reset(tok)


def _read_gi_adaptive(img, set_names, box, want_debug):
    """Genshin panel at the calibrated size; if it is not found there (other aspect ratio / UI scale), try a few
    neighbouring panel widths and keep the best read."""
    best = read_gi(img, set_names, box, want_debug)
    if box is not None or layout_override("gi"):
        return best
    def bad(a):
        return a is None or a.get("skipped") or len(a.get("issues", [])) >= 2
    if not bad(best):
        return best
    W, H = img.size
    for f in (0.58, 0.75, 0.52, 0.85):
        alt = read_gi(img, set_names, (int(W - f * H), int(0.09 * H), W, int(0.97 * H)), want_debug)
        if alt and not alt.get("skipped") and (bad(best) and (not best or best.get("skipped") or
                                                            len(alt["issues"]) < len(best.get("issues", [9])))):
            best = alt
            if not bad(best):
                break
    return best


# ----------------------------------------------------- Wuthering Waves (calibrated on a live 3440x1440 capture)
# Echo panel (right): name, "+25" + sonata-set icon, "COST n", then rows "Stat ..... value":
# main stat, fixed flat secondary (ATK/HP), then up to 5 substats. The sonata set is an icon, not text, so it
# is matched against the Prydwen set icons.
def ocr_rows(im: Image.Image, scale: int = 2, psm: int = 6, whitelist: Optional[str] = None,
             white: Optional[int] = None) -> List[Dict]:
    """OCR as text lines with their vertical position and word list (tesseract TSV)."""
    scale = _scale(scale)
    g = _white_text(im, white) if white else ImageOps.autocontrast(im.convert("L"))
    g = g.resize((g.width * scale, g.height * scale), Image.LANCZOS)
    buf = io.BytesIO()
    g.save(buf, "PNG")
    cmd = ["tesseract", "stdin", "stdout", "--psm", str(psm), "-l", "eng"]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    out = screen._run(cmd + ["tsv"], timeout=60, inp=buf.getvalue()).decode(errors="replace")
    rows: Dict[tuple, Dict] = {}
    for ln in out.splitlines()[1:]:
        f = ln.split("\t")
        if len(f) < 12 or not f[11].strip() or float(f[10]) < 0:
            continue
        key = tuple(f[1:5])
        r = rows.setdefault(key, {"y": 0, "x": 1e9, "n": 0, "words": []})
        r["words"].append((int(f[6]) // scale, f[11].strip()))
        r["y"] += (int(f[7]) + int(f[9]) // 2) // scale
        r["n"] += 1
        r["x"] = min(r["x"], int(f[6]) // scale)
    out_rows = []
    for r in rows.values():
        r["y"] //= r["n"]
        r["words"].sort()
        r["text"] = " ".join(w for _, w in r["words"])
        out_rows.append(r)
    return sorted(out_rows, key=lambda r: r["y"])


_VAL_RE = re.compile(r"^[+]?(\d[\d,]*(?:\.\d+)?)(%?)$")


def _ww_value(game: str, stat: str, raw: str, pct: bool):
    """Repair common OCR damage in a value so it is a possible roll ('105%' -> 10.5, '8.65' -> 8.6)."""
    from . import multigame as M
    cands = []
    v = A.parse_number(raw.replace("%", ""))
    if v is not None:
        cands.append(v)
    digits = re.sub(r"[^\d]", "", raw)
    if pct and digits and "." not in raw:
        cands.append(float(digits[:-1] + "." + digits[-1]) if len(digits) > 1 else float(digits))
    for i in range(len(raw)):                        # drop one stray character
        t = (raw[:i] + raw[i + 1:]).replace("%", "")
        vv = A.parse_number(t) if t else None
        if vv is not None:
            cands.append(vv)
    for c in cands:
        if M.roll_count(game, stat, c)[1] or M.main_range(game, "Cost 4", stat) and M.main_range(game, "Cost 4", stat)[0] <= c:
            return c
    return v


def _ww_score(game: str, stats: List[List]) -> float:
    """How trustworthy a parse is: stats that are known names with possible values count."""
    from . import multigame as M
    sc = 0.0
    for i, (st, v) in enumerate(stats):
        if st not in M.substats(game) and not any(M.main_range(game, c, st) for c in M.slots(game)):
            continue
        if i == 0:
            sc += 1
        elif i == 1 and st in ("ATK", "HP"):
            sc += 1 if (st, round(v)) in (("ATK", 150), ("ATK", 100), ("HP", 2280)) else 0   # fixed secondary values
        elif M.roll_count(game, st, v)[1]:
            sc += 1
    return sc - 0.5 * (len(stats) - sc)


def read_ww_stats(panel: Image.Image, span=(0.30, 0.90), quick: bool = False, want: Optional[int] = None) -> List[List]:
    """All stat rows in order, read with several crops / scales; the parse with the most plausible rows wins.
    `want` = rows expected (main + fixed secondary + level//5 substats): stop as soon as a pass delivers them all."""
    best, best_sc = [], -99.0
    t0, t1 = span
    variants = [(2, t0, t1, 175), (3, t0, t1, None), (2, t0, t1, 195), (2, t0, t1, None), (3, t0 + 0.04, t1, 175),
                (4, t0, t1, None), (2, t0 + 0.04, t1, None), (3, t0 + 0.08, t1, None),
                (3, t0, min(0.97, t1 + 0.05), 175), (2, max(0.0, t0 - 0.03), t1, None)]
    for scale, top, bottom, white in variants:
        try:
            got = _read_ww_stats_once(panel, scale, top, bottom, white)
        except Exception:
            continue
        sc = _ww_score("ww", got)
        if sc > best_sc or (sc == best_sc and len(got) > len(best)):
            best, best_sc = got, sc
        if quick:
            break
        if want and len(best) >= want and best_sc >= len(best):       # every row present and plausible
            break
        if not want and len(best) >= 7 and best_sc >= len(best):
            break
    return best


def _read_ww_stats_once(panel: Image.Image, scale: int, top: float, bottom: float = 0.90,
                        white: Optional[int] = None) -> List[List]:
    pw, ph = panel.size
    reg = panel.crop((0, int(top * ph), pw, int(bottom * ph)))
    rows = ocr_rows(reg, scale=scale, white=white)
    stats, pending = [], None
    for r in rows:
        words = r["words"]
        val = None
        for i in range(len(words) - 1, -1, -1):
            tok = words[i][1].replace("O", "0")
            if _VAL_RE.match(tok.replace(",", "")):
                val, vi = tok, i
                break
        label_words = [w for _, w in (words[:vi] if val is not None else words)]
        label = " ".join(label_words)
        if val is None:
            if pending is not None and stats:        # wrapped label ("DMG Bonus"): finish the previous row
                st = _canon_generic("ww", pending[0] + " " + label, pending[2])
                if st:
                    stats[-1][0] = st
            continue
        pct = val.endswith("%")
        label = re.sub(r"^[^A-Za-z]+", "", label)
        st = _canon_generic("ww", label, pct)
        lw = label.split()
        while not st and len(lw) > 1 and len(lw[0]) <= 2:      # the row icon is often read as a stray 1-2 letter word
            lw = lw[1:]
            label = " ".join(lw)
            st = _canon_generic("ww", label, pct)
        if st:
            stats.append([st, _ww_value("ww", st, val, pct or st.endswith("%"))])
            pending = (label, st, pct)
        elif label and stats is not None:
            stats.append([label, _ww_value("ww", label, val, pct)])    # unknown label, kept so it gets flagged
            pending = (label, label, pct)
    return stats


def match_set_icon(panel: Image.Image, icons: Dict[str, "Path"], region=(0.0, 0.07, 0.45, 0.17),
                   diam: int = 42) -> Tuple[Optional[str], float]:
    """Which Sonata set icon sits next to the level? Template match against the Prydwen icons."""
    import cv2
    pw, ph = panel.size
    x0, y0, x1, y1 = int(region[0] * pw), int(region[1] * ph), int(region[2] * pw), int(region[3] * ph)
    hay = cv2.cvtColor(np.asarray(panel.convert("RGB").crop((x0, y0, x1, y1))), cv2.COLOR_RGB2BGR)
    best, best_s = None, 9.0
    for name, path in icons.items():
        try:
            ic = Image.open(path).convert("RGBA")
        except Exception:
            continue
        for dd in (diam - 3, diam, diam + 3):
            t = ic.resize((dd, dd), Image.LANCZOS)
            arr = np.asarray(t)
            mask = (arr[:, :, 3] > 200).astype(np.uint8) * 255
            tpl = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
            if hay.shape[0] < dd or hay.shape[1] < dd:
                continue
            res = cv2.matchTemplate(hay, tpl, cv2.TM_SQDIFF_NORMED, mask=cv2.merge([mask] * 3))
            sc = float(res.min())
            if sc < best_s:
                best, best_s = name, sc
    return best, best_s


# Two windows show an echo: "Echo Management" (A, big panel) and the character's echo loadout (B, compact panel).
# Fractions are of the panel crop; boxes scale with the window height H.
WW_LAYOUTS = {
    "A": {"box": lambda W, H: (int(W - 0.585 * H), int(0.09 * H), W, int(0.99 * H)),
          "title": (0.0, 0.01, 1.0, 0.095), "level": (0.0, 0.08, 0.35, 0.20), "cost": (0.0, 0.08, 0.35, 0.20),
          "stats": (0.30, 0.90), "icon": (0.0, 0.07, 0.45, 0.17), "icon_h": 0.0292},
    "B": {"box": lambda W, H: (int(W - 0.458 * H), int(0.104 * H), W, int(0.93 * H)),
          "title": (0.0, 0.0, 0.72, 0.075), "level": (0.60, 0.02, 0.88, 0.10), "cost": (0.05, 0.075, 0.40, 0.125),
          "stats": (0.14, 0.43), "icon": (0.74, 0.02, 0.98, 0.11), "icon_h": 0.0208},
}


def _ww_box(cfg: Dict, lay: str, W: int, H: int) -> Tuple[int, int, int, int]:
    ov = layout_override(f"ww_{lay}")
    return (int(ov[0] * W), int(ov[1] * H), int(ov[2] * W), int(ov[3] * H)) if ov else cfg["box"](W, H)


def ww_box(size: Tuple[int, int], layout: str = "A") -> Tuple[int, int, int, int]:
    return WW_LAYOUTS[layout]["box"](*size)


def _crop(panel: Image.Image, fr) -> Image.Image:
    pw, ph = panel.size
    return panel.crop((int(fr[0] * pw), int(fr[1] * ph), int(fr[2] * pw), int(fr[3] * ph)))


def match_echo_name(text: str, echoes: List[Dict], cost: Optional[int] = None) -> Tuple[Optional[Dict], float]:
    """OCR'd title -> catalog echo (fuzzy; restricted to the echo's cost when known)."""
    import difflib
    import unicodedata
    key = lambda t: re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower())
    pool = [e for e in echoes if not cost or not e.get("cost") or e["cost"] == cost] or echoes
    k = key(text)
    if len(k) < 3 or not pool:
        return None, 0.0
    best, best_r = None, 0.0
    for e in pool:
        n = key(e["name"])
        r = difflib.SequenceMatcher(None, k, n).ratio()
        if n and n in k and len(n) >= 6:
            r = max(r, 0.9 + 0.1 * min(len(n), len(k)) / max(len(n), len(k)))
        if r > best_r:
            best, best_r = e, r
    short = len(k) < 5                                 # a 3-4 letter name ("Jué") must match almost exactly
    return (best, best_r) if best_r >= (0.8 if short else 0.6) else (None, best_r)


def _read_ww_layout(img: Image.Image, lay: str, icons, echoes, want_debug: bool, stats=None) -> Dict:
    from . import multigame as M
    cfg = WW_LAYOUTS[lay]
    W, H = img.size
    box = _ww_box(cfg, lay, W, H)
    panel = img.convert("RGB").crop(box)
    pw, ph = panel.size
    dbg = {"layout": lay, "box": box}
    # level + cost: digits only, in their own small crops; stray digits from nearby icons are tolerated and the
    # most frequent "+NN" reading wins
    from collections import Counter
    votes: Counter = Counter()
    cost = None
    tight = (cfg["level"][0] + 0.02, cfg["level"][1] + 0.005, cfg["level"][2] - 0.08, cfg["level"][3] - 0.015)
    for fr in (cfg["level"], tight):
        c = _crop(panel, fr)
        for sc in (3, 2, 4):
            for psm in (6, 11):
                for l in ocr_lines(c, psm=psm, scale=sc, whitelist="+0123456789"):
                    m = re.search(r"\+\s*(\d{1,2})", l)
                    if m and 0 <= int(m.group(1)) <= 25:
                        votes[int(m.group(1))] += 1
    level = votes.most_common(1)[0][0] if votes else None
    c = _crop(panel, cfg["cost"])
    for sc in (3, 4, 2):
        for l in ocr_lines(c, psm=6, scale=sc, whitelist="+0123456789"):
            if re.fullmatch(r"[134]", l.replace(" ", "")) and cost is None:
                cost = int(l.strip())
        if cost is not None:
            break
    for l in ocr_lines(_crop(panel, cfg["cost"]), psm=7, scale=3):
        m = re.search(r"cost\D{0,3}(\d)", l, re.I)
        if m and int(m.group(1)) in (1, 3, 4):
            cost = int(m.group(1))
    # title (may wrap onto two lines)
    best_t, titles = "", []
    tx0, ty0, tx1, ty1 = cfg["title"]
    # the name sits over the echo artwork, which fools OCR; try the full line and shorter ones (short names
    # such as "Jué" end well before the artwork) and keep the reading that matches a catalog echo best
    for x1 in sorted({tx1, min(tx1, 0.45), min(tx1, 0.7)}, reverse=True):
        for sc in (2, 3):
            lines = [l for l in ocr_lines(_crop(panel, (tx0, ty0, x1, ty1)), psm=6, scale=sc)
                     if len(re.findall(r"[A-Za-z]", l)) >= 3]
            t = " ".join(lines[:2] if lay == "B" else lines[:1])
            if t:
                titles.append(t)
            if len(re.findall(r"[A-Za-z]", t)) > len(re.findall(r"[A-Za-z]", best_t)):
                best_t = t
    dbg["title"] = best_t
    want = 2 + min(5, level // 5) if level is not None else None
    stats = stats if stats is not None else read_ww_stats(panel, cfg["stats"], want=want)
    dbg["stats"] = stats
    if not stats:
        return {"skipped": "no echo stats found (select an echo so its panel is visible)", "debug": dbg, "issues": ["no stats"]}
    main, extra, subs = stats[0], {}, stats[1:]
    if subs and subs[0][0] in ("ATK", "HP"):
        extra["main2"] = subs[0]
        cost = 1 if subs[0][0] == "HP" else (4 if subs[0][1] >= 125 else 3)   # fixed secondary: ATK 150 / ATK 100 / HP 2280
        subs = subs[1:]
    echo, er = None, 0.0
    for t in titles or [best_t]:
        e2, r2 = match_echo_name(t, echoes or [], cost)
        if e2 and r2 > er:
            echo, er, best_t = e2, r2, t
    dbg["echo_match"] = None if not echo else (echo["name"], round(er, 2))
    # set: icon next to the level, restricted to the sets this echo can carry when its entry is known
    set_name, score = None, None
    if icons:
        cand = {n: p for n, p in icons.items() if not echo or not echo["sets"] or n in echo["sets"]}
        nm, score = match_set_icon(panel, cand or icons, cfg["icon"], max(20, int(round(cfg["icon_h"] * H))))
        dbg["set_score"] = None if score is None else round(score, 3)
        if nm and score < 0.45:
            set_name = nm
    if not set_name and echo and len(echo["sets"]) == 1:
        set_name = echo["sets"][0]                       # the only set this echo can have
    issues = []
    slot = f"Cost {cost}" if cost else None
    if not slot:
        issues.append("echo cost not read")
        slot = M.slots("ww")[0]
    if level is None:
        issues.append("level not read")
        level = 0
    if not set_name:
        issues.append("sonata set not recognised")
    if not echo:
        issues.append("echo name not recognised")
    if not M.main_range("ww", slot, main[0]):
        issues.append(f"{main[0]} is not a known main stat for {slot}")
    subs = subs[:5]
    if len(subs) < min(5, level // 5):                  # an echo has one substat per 5 levels (5 at +25)
        issues.append(f"only {len(subs)} substats read for +{level}")
    for st, v in subs:
        if st not in M.substats("ww") or not M.roll_count("ww", st, v)[1]:
            issues.append(f"{st} {M.fmt('ww', st, v) if st in M.substats('ww') else v} is not a possible substat value (OCR error?)")
    art = {"game": "ww", "slot": slot, "set_name": set_name or "", "rarity": 5, "level": level,
           "main_stat": main[0], "main_value": main[1], "subs": subs, "piece": echo["name"] if echo else best_t,
           "extra": extra, "issues": issues, "layout": lay}
    if want_debug:
        art["debug"] = dbg
    return art


def read_ww(img: Image.Image, set_names: List[str], box=None, want_debug: bool = False, icons=None,
            echoes=None) -> Dict:
    """Read a Wuthering Waves echo from either window; the layout whose stat rows parse best is used."""
    W, H = img.size
    scored = []
    for lay, cfg in WW_LAYOUTS.items():
        panel = img.convert("RGB").crop(_ww_box(cfg, lay, W, H))
        quick = read_ww_stats(panel, cfg["stats"], quick=True)
        scored.append((_ww_score("ww", quick), lay))
    scored.sort(reverse=True)
    arts = [_read_ww_layout(img, scored[0][1], icons, echoes, want_debug)]
    if arts[0].get("skipped") or len(arts[0]["issues"]) > 1:       # unsure: also try the other window layout
        arts.append(_read_ww_layout(img, scored[1][1], icons, echoes, want_debug))
    good = [a for a in arts if not a.get("skipped")]
    if not good:
        return arts[0]
    return min(good, key=lambda a: len(a["issues"]))
