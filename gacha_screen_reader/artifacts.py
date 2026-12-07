"""Genshin artifacts: stat tables, OCR parsing, roll analysis, ratings, build solver.

Static tables live in data/genshin_artifact_stats.json (generated from the wiki's
Artifact/Stats page, see the file's "source" field).
"""

import difflib
import functools
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

DATA = json.loads((Path(__file__).parent / "data" / "genshin_artifact_stats.json").read_text())
SLOTS: List[str] = DATA["slots"]
SLOT_SHORT = {"Flower of Life": "Flower", "Plume of Death": "Plume", "Sands of Eon": "Sands",
              "Goblet of Eonothem": "Goblet", "Circlet of Logos": "Circlet"}
SHORT_TO_SLOT = {v: k for k, v in SLOT_SHORT.items()}
SUBSTATS: List[str] = list(DATA["sub"])
ELEMENTS = ["Pyro", "Hydro", "Anemo", "Electro", "Dendro", "Cryo", "Geo"]
MAX_LEVEL = {int(k): v for k, v in DATA["max_level"].items()}
UPGRADES = 5                 # a 5-star artifact gets 5 upgrade events (+4,+8,+12,+16,+20)
AVG_ROLL = 0.85              # mean of the four roll tiers (70/80/90/100% of max)

FLAT_OF = {"ATK%": "ATK", "HP%": "HP", "DEF%": "DEF"}


# ------------------------------------------------------------- stat tables
def is_pct(stat: str) -> bool:
    return stat.endswith("%")


def main_key(stat: str) -> str:
    """Map '<Element> DMG%' to the wiki's 'Elemental DMG%' row."""
    return "Elemental DMG%" if stat.endswith("DMG%") and stat.split()[0] in ELEMENTS else stat


def sub_tiers(stat: str, rarity: int = 5) -> List[float]:
    return DATA["sub"].get(stat, {}).get(str(rarity), [])


def sub_max(stat: str, rarity: int = 5) -> float:
    t = sub_tiers(stat, rarity)
    return t[-1] if t else 0.0


def sub_min(stat: str, rarity: int = 5) -> float:
    t = sub_tiers(stat, rarity)
    return t[0] if t else 0.0


def main_range(slot: str, stat: str, rarity: int = 5) -> Optional[Tuple[float, float]]:
    row = DATA["main"].get(slot, {}).get(main_key(stat))
    return tuple(row[str(rarity)]) if row and str(rarity) in row else None


def main_options(slot: str) -> List[str]:
    out = []
    for k in DATA["main"].get(slot, {}):
        out += [f"{e} DMG%" for e in ELEMENTS] if k == "Elemental DMG%" else [k]
    return out


def fmt(stat: str, v: float) -> str:
    if is_pct(stat):
        return f"{v:.1f}%"
    return f"{int(round(v)):,}"


def disp(stat: str) -> str:
    """Display name: keep the % on HP%/ATK%/DEF% (to tell them from flat), drop it elsewhere."""
    return stat if stat in ("HP%", "ATK%", "DEF%") else stat.rstrip("%")


def stat_table() -> List[Dict]:
    """Min / max per statistic: roll range as a substat and range as a main stat (5-star)."""
    rows = []
    for s in SUBSTATS:
        t5, t4 = sub_tiers(s, 5), sub_tiers(s, 4)
        mains = [m for sl in SLOTS for m in DATA["main"][sl] if main_key(m) == s or m == s]
        mr = None
        for sl in SLOTS:
            r = main_range(sl, s)
            if r:
                mr = r
                break
        rows.append({"stat": s, "roll_min": t5[0], "roll_max": t5[-1], "roll_min_4": t4[0] if t4 else None,
                     "roll_max_4": t4[-1] if t4 else None, "max_total": round(t5[-1] * (1 + UPGRADES), 2),
                     "main_min": mr[0] if mr else None, "main_max": mr[1] if mr else None})
    for extra in ("Elemental DMG%", "Physical DMG%", "Healing Bonus%"):
        for sl in SLOTS:
            r = main_range(sl, extra)
            if r:
                rows.append({"stat": extra, "roll_min": None, "roll_max": None, "roll_min_4": None,
                             "roll_max_4": None, "max_total": None, "main_min": r[0], "main_max": r[1]})
                break
    return rows


# ------------------------------------------------------------ roll analysis
@functools.lru_cache(maxsize=8192)
def roll_count(stat: str, value: float, rarity: int = 5) -> Tuple[int, bool]:
    """How many rolls explain `value`? Returns (n, achievable).

    Displayed values are rounded (1 decimal for %, integer for flat), so allow that tolerance.
    """
    tiers = sub_tiers(stat, rarity) or sub_tiers(stat, 5)
    if not tiers:
        return 0, False
    tol = 0.06 if is_pct(stat) else 0.6
    for n in range(1, UPGRADES + 2):
        sums = {round(sum(c), 3) for c in itertools.combinations_with_replacement(tiers, n)}
        if any(abs(s - value) <= tol + 1e-9 for s in sums):
            return n, True
    return max(1, round(value / (sum(tiers) / len(tiers)))), False


def guess_rarity(slot: str, main: str, value: float, level: int) -> Tuple[int, bool]:
    """Rarity from main-stat value and level. Returns (rarity, confident)."""
    best, best_err, errs = 5, 9.0, {}
    for r in (5, 4, 3):
        rng = main_range(slot, main, r)
        if not rng or level > MAX_LEVEL[r]:
            continue
        lo, hi = rng
        if value < lo - 0.06 * hi or value > hi + 0.06 * hi:
            continue
        expect = lo + (hi - lo) * level / MAX_LEVEL[r]
        errs[r] = abs(value - expect) / hi
    if not errs:
        return 5, False
    best = min(errs, key=errs.get)
    ordered = sorted(errs.values())
    confident = len(ordered) == 1 or (ordered[1] - ordered[0]) > 0.08
    return best, confident


# -------------------------------------------------------- OCR text parsing
ALIASES = {
    "hp": "HP", "atk": "ATK", "attack": "ATK", "def": "DEF", "defense": "DEF", "defence": "DEF",
    "elemental mastery": "Elemental Mastery", "energy recharge": "Energy Recharge%",
    "crit rate": "CRIT Rate%", "crit dmg": "CRIT DMG%", "critical rate": "CRIT Rate%",
    "critical dmg": "CRIT DMG%", "healing bonus": "Healing Bonus%",
    "physical dmg bonus": "Physical DMG%", "physical dmg": "Physical DMG%",
}
for _e in ELEMENTS:
    ALIASES[f"{_e.lower()} dmg bonus"] = f"{_e} DMG%"
    ALIASES[f"{_e.lower()} dmg"] = f"{_e} DMG%"

_OCR_DIGITS = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})


def parse_number(tok: str) -> Optional[float]:
    t = tok.strip()
    if not t or not re.fullmatch(r"[0-9.,%OolI|SB]+", t) or not re.search(r"\d", t):
        return None
    t = t.translate(_OCR_DIGITS).replace("%", "").replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def canon_stat(name: str, pct: bool) -> Optional[str]:
    key = re.sub(r"[^a-z ]", "", name.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    if not key:
        return None
    hit = ALIASES.get(key)
    if hit is None:
        m = difflib.get_close_matches(key, list(ALIASES), n=1, cutoff=0.84)
        hit = ALIASES[m[0]] if m else None
    if hit in ("HP", "ATK", "DEF") and pct:
        hit += "%"
    return hit


_STAT_VALUE = re.compile(r"^[^A-Za-z]*([A-Za-z][A-Za-z .]*?)\s*[+:]?\s*([0-9OolI|SB][0-9OolI|SB.,]*)\s*(%?)\s*[^A-Za-z0-9]*$")   # trailing OCR junk ('>', '¢') is ignored
_NAME_ONLY = re.compile(r"^[^A-Za-z]*([A-Za-z][A-Za-z .]*?)\s*$")


def parse_stat_line(text: str) -> Optional[Tuple[str, float]]:
    """'·CRIT DMG+14.0%' -> ('CRIT DMG%', 14.0). HP/ATK/DEF: % if the number has a '%' or a decimal."""
    t = re.sub(r"(?<=[A-Za-z])([015])(?=[A-Za-z])", lambda g: {"0": "O", "1": "I", "5": "S"}[g.group(1)],
               text.strip())                       # digit between letters is an OCR slip ('CR1T')
    m = _STAT_VALUE.match(t)
    if not m:
        return None
    raw = m.group(2)
    val = parse_number(raw)
    if val is None:
        return None
    pct = bool(m.group(3)) or ("." in raw.translate(_OCR_DIGITS) and val < 100)
    stat = canon_stat(m.group(1), pct)
    return (stat, val) if stat else None


def match_slot(text: str) -> Optional[str]:
    t = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if len(t) < 8:
        return None
    best, score = None, 0.0
    for s in SLOTS:
        r = difflib.SequenceMatcher(None, t, s.lower()).ratio()
        if r > score:
            best, score = s, r
    return best if score >= 0.8 else None


def match_set(text: str, set_names: Sequence[str]) -> Optional[str]:
    t = re.sub(r"\(\s*\d\s*\)|\d-?piece.*|[:：].*", "", text, flags=re.I)
    t = re.sub(r"[^a-z' ]", "", t.lower()).strip()
    if len(t) < 5:
        return None
    best, score = None, 0.0
    for s in set_names:
        r = difflib.SequenceMatcher(None, t, re.sub(r"[^a-z' ]", "", s.lower())).ratio()
        if r > score:
            best, score = s, r
    return best if score >= 0.86 else None


@dataclass
class OcrLine:
    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def cy(self):
        return self.y + self.h / 2


def words_to_lines(words: List[Dict]) -> List[OcrLine]:
    """Merge tesseract word boxes that sit on the same baseline into text lines.

    A word joins a line when its vertical centre matches and it is horizontally adjacent
    (either side) to that line's box; order of arrival does not matter.
    """
    boxes: List[Dict] = []
    for w in sorted(words, key=lambda w: (w["y"], w["x"])):
        cy = w["y"] + w["h"] / 2
        for ln in boxes:
            lh = max(w["h"], ln["h"])
            if abs(cy - ln["cy"]) > 0.6 * lh:
                continue
            gap = max(w["x"] - ln["x1"], ln["x0"] - (w["x"] + w["w"]))
            if gap <= 1.6 * lh:
                ln["words"].append(w)
                ln["x0"], ln["x1"] = min(ln["x0"], w["x"]), max(ln["x1"], w["x"] + w["w"])
                ln["y0"], ln["y1"] = min(ln["y0"], w["y"]), max(ln["y1"], w["y"] + w["h"])
                ln["h"], ln["cy"] = ln["y1"] - ln["y0"], (ln["y0"] + ln["y1"]) / 2
                break
        else:
            boxes.append({"words": [w], "x0": w["x"], "x1": w["x"] + w["w"], "y0": w["y"],
                          "y1": w["y"] + w["h"], "h": w["h"], "cy": w["y"] + w["h"] / 2})
    out = []
    for ln in boxes:
        ws = sorted(ln["words"], key=lambda w: w["x"])
        out.append(OcrLine(" ".join(w["text"] for w in ws), ln["x0"], ln["y0"], ln["x1"] - ln["x0"], ln["y1"] - ln["y0"]))
    return sorted(out, key=lambda l: (l.y, l.x))


def parse_artifacts(lines: List[OcrLine], width: int, height: int,
                    set_names: Sequence[str] = ()) -> List[Dict]:
    """Find every artifact detail card in the OCR lines and parse it."""
    anchors = [(l, match_slot(l.text)) for l in lines]
    anchors = [(l, s) for l, s in anchors if s]
    results = []
    for i, (a, slot) in enumerate(anchors):
        x0, x1 = a.x - 0.03 * width, a.x + 0.34 * width
        y0, y1 = a.y - 0.10 * height, a.y + 0.65 * height
        for j, (b, _) in enumerate(anchors):
            if j == i:
                continue
            if b.x > a.x + 0.10 * width and abs(b.y - a.y) < 0.4 * height:
                x1 = min(x1, b.x - 0.01 * width)           # card to the right
            elif abs(b.x - a.x) <= 0.10 * width and b.y > a.y:
                y1 = min(y1, b.y - 0.08 * height)          # card below
        region = [l for l in lines if x0 <= l.x <= x1 and y0 <= l.cy <= y1]
        art = _parse_card(a, slot, region, set_names)
        if art:
            results.append(art)
    return results


def _parse_card(anchor: OcrLine, slot: str, region: List[OcrLine], set_names) -> Optional[Dict]:
    below = [l for l in region if l.y > anchor.y + 0.4 * anchor.h]
    below.sort(key=lambda l: (l.y, l.x))
    above = [l for l in region if l.y < anchor.y - 2]
    piece = max(above, key=lambda l: l.y).text if above else ""
    issues: List[str] = []
    main_stat = main_val = None
    level = None
    subs: List[Tuple[str, float]] = []
    set_name = None
    n_main_seen = False
    used = set()                       # indexes of lines already consumed as a main-stat value
    for k, l in enumerate(below):
        txt = l.text.strip()
        if not txt or k in used or "unactivated" in txt.lower():
            continue
        if set_name is None and (s := match_set(txt, set_names)):
            set_name = s
            continue
        lv = re.fullmatch(r"\+\s?(\d{1,2})", txt)
        if lv and level is None:
            level = int(lv.group(1))
            continue
        sv = parse_stat_line(txt)
        if main_stat is None and not n_main_seen and "+" in txt and sv:
            n_main_seen = True            # substat before any main stat => main label was unreadable
        if main_stat is None and not n_main_seen:
            # main stat: label on its own line (value on the next numeric line) or label+value together
            if sv:
                main_stat, main_val = sv
                n_main_seen = True
                continue
            nm = _NAME_ONLY.match(txt)
            if nm and (st := canon_stat(nm.group(1), False)):
                n_main_seen = True
                label_stat = st
                for off, nxt in enumerate(below[k + 1:k + 4], 1):
                    v = parse_number(nxt.text.strip())
                    if v is not None:
                        main_val = v
                        if label_stat in ("HP", "ATK", "DEF") and (
                                "%" in nxt.text or "." in nxt.text.translate(_OCR_DIGITS)):
                            label_stat += "%"
                        main_stat = label_stat
                        used.add(k + off)
                        break
                continue
        if sv and main_stat is not None and len(subs) < 4:
            if lv is None and (sv[0] not in [s for s, _ in subs]):
                subs.append(sv)
    if main_stat is None:
        return None
    if not main_val:
        issues.append("main stat value not read")
    if level is None:
        # fallback: a bare 1-2 digit number between main value and first sub
        for l in below:
            m = re.fullmatch(r"\+?\s?(\d{1,2})", l.text.strip())
            if m and int(m.group(1)) <= 20:
                level = int(m.group(1))
                break
    if level is None:
        level, _ = 0, issues.append("level not read (assumed +0)")
    rarity, conf = guess_rarity(slot, main_stat, main_val or 0, level)
    if not conf:
        issues.append(f"rarity guessed as {rarity}★ from main stat; check")
    if not main_range(slot, main_stat, rarity):
        issues.append(f"{main_stat} is not a valid main stat for {SLOT_SHORT[slot]}")
    for s, v in subs:
        n, ok = roll_count(s, v, rarity)
        if not ok:
            issues.append(f"{s} {fmt(s, v)} is not a possible roll value (OCR error?)")
    if not subs:
        issues.append("no substats read")
    if not set_name:
        issues.append("set not recognised")
    return {"slot": slot, "set_name": set_name or "", "rarity": rarity, "level": level,
            "main_stat": main_stat, "main_value": main_val or 0.0, "subs": [[s, v] for s, v in subs],
            "piece": piece, "issues": issues}


# --------------------------------------------------------------- profiles
@dataclass
class Profile:
    name: str
    weights: Dict[str, float]
    main_prefs: Dict[str, Dict[str, float]] = field(default_factory=dict)   # slot short -> main -> 0..1
    sets: List[Dict] = field(default_factory=list)       # [{"label":..., "req": {"Set": 4}}]
    notes: List[str] = field(default_factory=list)


def generic_profile() -> Profile:
    w = {s: 0.0 for s in SUBSTATS}
    w["CRIT Rate%"] = w["CRIT DMG%"] = 1.0
    return Profile("CRIT value (generic)", w, notes=["Counts only CRIT Rate and CRIT DMG."])


def _canon_usage_main(name: str) -> Optional[str]:
    n = name.strip()
    if re.fullmatch(r"(Pyro|Hydro|Anemo|Electro|Dendro|Cryo|Geo|Physical) DMG", n):
        return n + "%"
    if n in ("ATK%", "HP%", "DEF%", "Elemental Mastery", "Energy Recharge", "CRIT Rate", "CRIT DMG", "Healing Bonus"):
        return n if n.endswith("%") or n == "Elemental Mastery" else n + "%"
    return None


def parse_set_config(name: str) -> Dict:
    """'Wanderer's Troupe' -> 4pc; 'A [2PC] + B [2PC]' -> 2pc+2pc."""
    parts = [p.strip() for p in re.split(r"\s*\+\s*", name)]
    req: Dict[str, int] = {}
    for p in parts:
        nm = re.sub(r"\s*\[\d?PC\]", "", p).strip()
        if nm:
            req[nm] = 2 if len(parts) > 1 else 4
    return {"label": name, "req": req}


def profile_for_character(char_data: Dict, name: str) -> Profile:
    """Weights and main-stat preferences derived from the character's Prydwen/Enka usage data."""
    usage = (char_data or {}).get("usage") or {}
    mains = usage.get("main_stats") or {}
    prefs: Dict[str, Dict[str, float]] = {}
    totals: Dict[str, float] = {}
    for slot, entries in mains.items():
        vals = []
        for e in entries:
            st = _canon_usage_main(e["name"])
            try:
                pct = float(e["score"].strip("%"))
            except ValueError:
                continue
            if st:
                vals.append((st, pct))
                totals[st] = totals.get(st, 0) + pct
        top = max((p for _, p in vals), default=0)
        if top:
            prefs[slot] = {st: round(p / top, 3) for st, p in vals}
    w = {s: 0.0 for s in SUBSTATS}
    notes = []
    crit_use = totals.get("CRIT Rate%", 0) + totals.get("CRIT DMG%", 0)
    w["CRIT Rate%"] = w["CRIT DMG%"] = 1.0 if crit_use >= 30 or not totals else 0.5
    scaling = max(("ATK%", "HP%", "DEF%"), key=lambda s: totals.get(s, 0)) if totals else "ATK%"
    if totals.get(scaling, 0) < 10:
        scaling = "ATK%"
    w[scaling] = 0.85
    w[FLAT_OF[scaling]] = 0.2
    er = totals.get("Energy Recharge%", 0)
    w["Energy Recharge%"] = 0.7 if er >= 30 else 0.45 if er >= 10 else 0.25
    em = totals.get("Elemental Mastery", 0)
    w["Elemental Mastery"] = 0.8 if em >= 40 else 0.4 if em >= 15 else 0.1
    notes.append(f"Scales with {scaling[:-1]}; CRIT weight {w['CRIT Rate%']:.1f}; "
                 f"ER {w['Energy Recharge%']:.2f}; EM {w['Elemental Mastery']:.2f} (from player usage data).")
    sets = [parse_set_config(e["name"]) for e in (char_data or {}).get("sets", [])[:5]]
    return Profile(name, w, prefs, sets, notes)


# ---------------------------------------------------------------- rating
def _eligible(main: str) -> List[str]:
    return [s for s in SUBSTATS if s != main]


def ideal_score(main: str, weights: Dict[str, float]) -> float:
    top = sorted((weights.get(s, 0.0) for s in _eligible(main)), reverse=True)[:4]
    if not top or top[0] <= 0:
        return 0.0
    return top[0] * (1 + UPGRADES) + sum(top[1:])


def grade(pct: float) -> str:
    return "S" if pct >= 75 else "A" if pct >= 60 else "B" if pct >= 45 else "C" if pct >= 30 else "D"


def rate(art: Dict, profile: Profile) -> Dict:
    """Score an artifact for a profile.

    score = sum(weight * value / max_roll_5star) over substats (1.0 = one perfect roll of a weight-1 stat).
    pct   = score / best possible at +20 for this slot/main stat.
    proj  = expected pct once leveled to +20 (remaining upgrades land on random substats at 85% of max).
    """
    w = profile.weights
    main = art["main_stat"]
    subs = [(s, v) for s, v in art["subs"]]
    score = sum(w.get(s, 0.0) * v / sub_max(s) for s, v in subs if sub_max(s))
    ideal = ideal_score(main, w)
    rar = art.get("rarity", 5)
    remaining = max(0, (MAX_LEVEL.get(rar, 20) - art.get("level", 0)) // 4) if art.get("level", 0) < MAX_LEVEL.get(rar, 20) else 0
    present = [s for s, _ in subs]
    exp = 0.0
    if remaining:
        pool = [s for s in _eligible(main) if s not in present]
        mean_new = sum(w.get(s, 0) for s in pool) / len(pool) if pool else 0.0
        n_new = 1 if len(present) < 4 else 0          # first upgrade unlocks the 4th substat
        cur = [w.get(s, 0) for s in present] + ([mean_new] if n_new else [])
        mean_after = sum(cur) / len(cur) if cur else 0.0
        exp = AVG_ROLL * (n_new * mean_new + (remaining - n_new) * mean_after)
    proj = score + exp
    pct = 100 * score / ideal if ideal else 0.0
    proj_pct = 100 * proj / ideal if ideal else 0.0
    cv = sum(2 * v if s == "CRIT Rate%" else v for s, v in subs if s in ("CRIT Rate%", "CRIT DMG%"))
    rolls = [(s, *roll_count(s, v, rar)) for s, v in subs]
    fit = None
    slot_short = SLOT_SHORT.get(art["slot"], art["slot"])
    if slot_short in profile.main_prefs:
        fit = profile.main_prefs[slot_short].get(main, 0.0)
    return {"score": round(score, 3), "ideal": round(ideal, 3), "pct": round(pct, 1),
            "proj_score": round(proj, 3), "proj_pct": round(proj_pct, 1),
            "grade": grade(proj_pct if art.get("level", 0) < 20 else pct) if ideal else "-",
            "cv": round(cv, 1), "rolls": rolls, "main_fit": fit,
            "total_rolls": sum(n for _, n, _ in rolls)}


# ---------------------------------------------------------------- solver
def _piece_value(art: Dict, profile: Profile, use_projected: bool, main_weight: float) -> float:
    r = rate(art, profile)
    v = r["proj_score"] if use_projected else r["score"]
    if r["main_fit"] is not None:
        v += main_weight * r["main_fit"] - main_weight * 0.5      # centre: 0 = off-meta, +0.5w = ideal
    return v


def set_counts(pieces: Iterable[Optional[Dict]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for p in pieces:
        if p and p.get("set_name"):
            out[p["set_name"]] = out.get(p["set_name"], 0) + 1
    return out


def best_builds(arts: List[Dict], profile: Profile, top: int = 6, use_projected: bool = False,
                main_weight: float = 3.0) -> List[Dict]:
    """Best 5-piece loadouts (one per slot) from the inventory, honouring target set bonuses."""
    by_slot: Dict[str, List[Tuple[float, Dict]]] = {s: [] for s in SLOTS}
    for a in arts:
        if a["slot"] in by_slot:
            by_slot[a["slot"]].append((_piece_value(a, profile, use_projected, main_weight), a))
    for s in by_slot:
        by_slot[s].sort(key=lambda t: -t[0])
    configs = list(profile.sets) + [{"label": "Any set (no bonus required)", "req": {}}]
    seen, results = set(), []
    for cfg in configs:
        keys = list(cfg["req"])
        for assign in itertools.product([None] + keys, repeat=5):
            cnt = {k: assign.count(k) for k in keys}
            if any(cnt[k] < cfg["req"][k] for k in keys):
                continue
            picks, total, ok = [], 0.0, True
            for slot, cat in zip(SLOTS, assign):
                cand = [(v, a) for v, a in by_slot[slot] if cat is None or a["set_name"] == cat]
                if not cand:
                    ok = False
                    break
                picks.append(cand[0][1])
                total += cand[0][0]
            if not ok:
                continue
            ids = tuple(p["id"] for p in picks)
            if ids in seen:
                continue
            seen.add(ids)
            results.append({"config": cfg["label"], "pieces": picks, "total": round(total, 2),
                            "sets": set_counts(picks)})
    results.sort(key=lambda r: -r["total"])
    best_per_config: Dict[str, Dict] = {}
    for r in results:                                   # best loadout for EACH target set config
        best_per_config.setdefault(r["config"], r)
    results = sorted(best_per_config.values(), key=lambda r: -r["total"])
    out = []
    for r in results[:top]:
        r["totals"] = stat_totals(r["pieces"])
        r["ratings"] = [rate(p, profile) for p in r["pieces"]]
        out.append(r)
    return out


def stat_totals(pieces: Iterable[Dict]) -> Dict[str, float]:
    t: Dict[str, float] = {}
    for p in pieces:
        t[p["main_stat"]] = t.get(p["main_stat"], 0) + p["main_value"]
        for s, v in p["subs"]:
            t[s] = t.get(s, 0) + v
    return {k: round(v, 1) for k, v in t.items()}


def fingerprint(a: Dict) -> str:
    import hashlib
    key = "|".join([a["slot"], a.get("set_name", ""), str(a.get("rarity", 5)), a["main_stat"],
                    str(a.get("level", 0)), ";".join(f"{s}={v:.2f}" for s, v in sorted(a["subs"]))])
    return hashlib.sha1(key.encode()).hexdigest()[:16]
