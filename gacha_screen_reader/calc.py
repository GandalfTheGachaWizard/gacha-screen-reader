"""Build calculator for Zenless Zone Zero (Drive Discs) and Wuthering Waves (Echoes).

Everything is derived from the Prydwen guide already scraped for the character: substat priority line,
main-stat recommendations per disc slot / echo cost, and the recommended sets. The solver picks the best
loadout from the saved inventory for every target set configuration, honouring set piece requirements.
"""

import difflib
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from . import multigame as M

WW_SETS = json.loads((Path(__file__).parent / "data" / "ww_sets.json").read_text())
MAIN_WEIGHT = 3.0
WW_COST_LIMIT = 12


@dataclass
class GProfile:
    game: str
    name: str
    weights: Dict[str, float]
    main_prefs: Dict[str, Dict[str, float]] = field(default_factory=dict)     # slot -> main stat -> 0..1
    sets: List[Dict] = field(default_factory=list)                            # [{"label", "req": {set: pieces}}]
    notes: List[str] = field(default_factory=list)


# ----------------------------------------------------------------------- stat names
_ELEMS = {"zzz": ["Physical", "Fire", "Ice", "Electric", "Ether"],
          "ww": ["Glacio", "Fusion", "Electro", "Aero", "Spectro", "Havoc"]}


def _norm(text: str) -> str:
    t = re.sub(r"\([^)]*\)", " ", text)
    t = re.sub(r"\b(flat|until satisfied|top priorities|bonus)\b", " ", t, flags=re.I)
    return re.sub(r"[^a-z]", "", t.lower())


def canon(game: str, text: str, role: str) -> Optional[str]:
    """Guide wording -> the stat names the inventory uses. role: 'sub' (bare ATK/HP/DEF = flat) or 'main' (= %)."""
    raw = text.strip()
    flat = bool(re.search(r"\bflat\b", raw, re.I))
    pct = "%" in raw
    k = _norm(raw)
    if not k:
        return None
    base = {"atk": "ATK", "hp": "HP", "def": "DEF"}.get(k)
    if base:
        if pct or (role == "main" and not flat):
            return base + "%"
        return base if (role == "sub" or flat) else base + "%"
    table = {"critrate": "CRIT Rate%", "critdmg": "CRIT DMG%", "critdamage": "CRIT DMG%", "critical": None,
             "pen": "PEN", "penratio": "PEN Ratio%", "anomalyproficiency": "Anomaly Proficiency",
             "ap": "Anomaly Proficiency", "anomalymastery": "Anomaly Mastery%", "am": "Anomaly Mastery%",
             "impact": "Impact%", "energyregen": "Energy Regen%", "er": "Energy Regen%",
             "healing": "Healing Bonus%", "healingbonus": "Healing Bonus%",
             "basicattackdmg": "Basic Attack DMG%", "heavyattackdmg": "Heavy Attack DMG%",
             "resonanceskilldmg": "Resonance Skill DMG%", "skilldmg": "Resonance Skill DMG%",
             "resonanceliberationdmg": "Resonance Liberation DMG%", "liberationdmg": "Resonance Liberation DMG%"}
    if k in table and table[k]:
        out = table[k]
        if role == "main" and out == "PEN":
            out = "PEN Ratio%"
        return out
    for e in _ELEMS.get(game, []):
        if k in (e.lower() + "dmg", e.lower()):
            return f"{e} DMG%"
    allowed = set(M.substats(game)) | {m for sl in M.slots(game) for m in M.main_options(game, sl)}
    keymap = {_norm(a): a for a in allowed}
    hit = difflib.get_close_matches(k, list(keymap), n=1, cutoff=0.86)
    return keymap[hit[0]] if hit else None


def _tokens(text: str) -> List[Tuple[str, str]]:
    """[(separator-before, token)]: separators are '>', '=', '/', '>=' (>= and ≥ are "a bit lower")."""
    parts = re.split(r"\s*(>=|≥|>|=|/|,|\bor\b)\s*", text.replace("≥", ">=").strip())
    out, sep = [], ">"
    for p in parts:
        if p in (">", ">=", "=", "/", ",", "or"):
            sep = p
        elif p.strip():
            out.append((sep, p.strip()))
            sep = ">"
    return out


def _ranked(tokens: List[Tuple[str, str]]) -> List[Tuple[str, float]]:
    """token -> rank (0 = best). '=' and '/' share the rank, '>=' adds half a step, '>' a full one."""
    rank, out = 0.0, []
    for i, (sep, tok) in enumerate(tokens):
        if i:
            rank += {"=": 0, "/": 0, ",": 0, "or": 0, ">=": 0.5}.get(sep, 1)
        out.append((tok, rank))
    return out


# ------------------------------------------------------------------------- profiles
def _slot_key(game: str, label: str) -> Optional[str]:
    m = re.search(r"(\d)", label)
    if not m:
        return None
    n = m.group(1)
    return f"Disc {n}" if game == "zzz" else f"Cost {n}"


def _match_set(name: str, known: List[str]) -> Optional[str]:
    key = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    for k in known:
        if key(k) == key(name):
            return k
    hit = difflib.get_close_matches(key(name), [key(k) for k in known], n=1, cutoff=0.8)
    return next((k for k in known if key(k) == hit[0]), None) if hit else None


def profile_for(game: str, char_row: Dict, known_sets: List[str]) -> GProfile:
    data = (char_row or {}).get("data") or {}
    guide = data.get("guide") or {}
    notes: List[str] = []
    # substat weights from the priority line
    weights = {s: 0.0 for s in M.substats(game)}
    line = guide.get("substats") or ""
    parsed = 0
    for tok, rank in _ranked(_tokens(line)):
        st = canon(game, tok, "sub")
        if not st or st not in weights:
            continue
        w = max(0.1, 1.0 - 0.22 * rank)
        if re.search(r"until satisfied|until ability cap", tok, re.I):
            w = min(w, 0.65)                           # a threshold stat: valuable only until the cap is met
        weights[st] = max(weights[st], round(w, 2))
        parsed += 1
    if not parsed:
        weights = dict(M.generic_weights(game))
        notes.append("No substat priority in the guide: using generic CRIT-based weights.")
    else:
        notes.append("Substat priority: " + line)
    # main stats per slot
    prefs: Dict[str, Dict[str, float]] = {}
    for label, text in guide.get("main_stats") or []:
        slot = _slot_key(game, label)
        if not slot or slot not in M.slots(game):
            continue
        cur = prefs.setdefault(slot, {})
        for tok, rank in _ranked(_tokens(text)):
            st = canon(game, tok, "main")
            if st and st in M.main_options(game, slot):
                cur[st] = max(cur.get(st, 0.0), round(max(0.2, 1.0 - 0.3 * rank), 2))
    # target sets
    sets: List[Dict] = []
    rec = []
    for s in data.get("sets") or []:
        base = _match_set((s.get("base") or re.sub(r"\s*\(\d\s*pc\)", "", s["name"], flags=re.I)).strip(), known_sets)
        if base and base not in [b for b, _ in rec]:
            rec.append((base, s.get("score") or ""))
    if game == "zzz":
        for a, score in rec:
            sets.append({"label": f"{a} 4pc" + (f"  ({score})" if score else ""), "req": {a: 4}})
        for a, _ in rec[:3]:
            for b, _s in rec:
                if a != b:
                    sets.append({"label": f"{a} 4pc + {b} 2pc", "req": {a: 4, b: 2}})
    else:
        three = set(WW_SETS["three_piece"])
        for a, _ in rec:
            n = 3 if a in three else 5
            sets.append({"label": f"{a} {n}pc", "req": {a: n}})
        two = [a for a, _ in rec if a not in three]
        for a, b in itertools.combinations(two, 2):
            sets.append({"label": f"{a} 2pc + {b} 2pc", "req": {a: 2, b: 2}})
    if not sets:
        notes.append("The guide lists no sets for this character: only 'any set' builds are possible.")
    return GProfile(game, char_row.get("name", "") if char_row else "", weights, prefs, sets, notes)


# --------------------------------------------------------------------------- solver
def slot_positions(game: str) -> List[List[str]]:
    """Slot layouts to try: ZZZ is six fixed discs; WW is any echo costs with <= 5 echoes and total cost <= 12."""
    if game == "zzz":
        return [M.slots("zzz")]
    out = []
    for n in range(1, 6):
        for combo in itertools.combinations_with_replacement((4, 3, 1), n):
            if sum(combo) <= WW_COST_LIMIT and (n == 5 or sum(combo) == WW_COST_LIMIT):
                out.append([f"Cost {c}" for c in sorted(combo, reverse=True)])
    return out


def piece_rating(game: str, art: Dict, prof: GProfile) -> Dict:
    return M.rate(game, art, weights=prof.weights)


def piece_value(game: str, art: Dict, prof: GProfile) -> float:
    r = piece_rating(game, art, prof)
    v = r["score"]
    prefs = prof.main_prefs.get(art["slot"])
    if prefs is not None:
        fit = prefs.get(art["main_stat"], 0.0)
        v += MAIN_WEIGHT * fit - MAIN_WEIGHT * 0.5
    return v


def _name(a: Dict) -> str:
    return ((a.get("extra") or {}).get("piece") or "").strip().lower()


def stat_totals(game: str, pieces: Iterable[Dict]) -> Dict[str, float]:
    t: Dict[str, float] = {}
    for p in pieces:
        t[p["main_stat"]] = t.get(p["main_stat"], 0) + p["main_value"]
        m2 = (p.get("extra") or {}).get("main2")
        if m2:
            t[m2[0]] = t.get(m2[0], 0) + m2[1]
        for s, v in p["subs"]:
            t[s] = t.get(s, 0) + v
    return {k: round(v, 1) for k, v in t.items()}


def best_builds(game: str, items: List[Dict], prof: GProfile, top: int = 6) -> List[Dict]:
    """Best loadout for each target set configuration (plus 'any set'), most valuable first."""
    vals = {a["id"]: piece_value(game, a, prof) for a in items}
    by_slot: Dict[str, List[Dict]] = {}
    for a in items:
        by_slot.setdefault(a["slot"], []).append(a)
    for s in by_slot:
        by_slot[s].sort(key=lambda a: -vals[a["id"]])
    layouts = slot_positions(game)
    configs = list(prof.sets) + [{"label": "Any set (no bonus required)", "req": {}}]
    best: Dict[str, Dict] = {}
    for cfg in configs:
        keys = list(cfg["req"])
        for layout in layouts:
            for assign in itertools.product([None] + keys, repeat=len(layout)):
                cnt = {k: assign.count(k) for k in keys}
                if any(cnt[k] < cfg["req"][k] for k in keys):
                    continue
                used, names, picks, total = set(), set(), [], 0.0
                for slot, cat in zip(layout, assign):
                    for a in by_slot.get(slot, []):
                        if a["id"] in used or (cat is not None and a["set_name"] != cat):
                            continue
                        n = _name(a)
                        if game == "ww" and n and n in names:
                            continue
                        used.add(a["id"])
                        names.add(n)
                        picks.append(a)
                        total += vals[a["id"]]
                        break
                if not picks:
                    continue
                # a requirement can only be met by the pieces actually found
                counts: Dict[str, int] = {}
                for p in picks:
                    if p.get("set_name"):
                        counts[p["set_name"]] = counts.get(p["set_name"], 0) + 1
                if any(counts.get(k, 0) < cfg["req"][k] for k in keys):
                    continue
                cur = best.get(cfg["label"])
                key = (len(picks), total)
                if cur is None or key > cur["_key"]:
                    best[cfg["label"]] = {"config": cfg["label"], "pieces": picks, "total": round(total, 2),
                                          "sets": counts, "layout": layout, "_key": key}
    res = sorted(best.values(), key=lambda r: (-len(r["pieces"]), -r["total"]))
    out = []
    for r in res[:top]:
        r.pop("_key", None)
        r["totals"] = stat_totals(game, r["pieces"])
        r["ratings"] = [piece_rating(game, p, prof) for p in r["pieces"]]
        r["empty"] = len(r["layout"]) - len(r["pieces"])
        out.append(r)
    out.sort(key=lambda r: (r["empty"], -r["total"]))
    return out
