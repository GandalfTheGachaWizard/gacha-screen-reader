"""Inventory + calculator operations shared by the CLI and the GUI."""

import time
from typing import Dict, List, Optional, Tuple

from . import artifacts as A
from . import multigame as M
from . import panel as P
from . import screen
from .database import Database


def set_names(db: Database) -> List[str]:
    return [c["name"] for c in db.catalog("gi", "artifact_set")]


def scan_inventory(db: Database, source: str = "window", save: bool = True, img=None,
                   debug: bool = False) -> Dict:
    """Read every artifact card on screen. Returns parsed cards with their save status."""
    pan = None
    for attempt in range(1 if img is not None else 3):          # a button press: retry while the panel animates
        frame = img or screen.capture(source, "gi")
        pan = scan_panel(db, "gi", source, save=save, img=frame, debug=debug)   # the selected item's detail panel
        if pan["cards"]:
            return pan
        img = frame if attempt == 2 else None
        time.sleep(0.5)
    img = img or frame
    found, size = screen.read_artifacts(source, "gi", set_names(db), img=img)   # else: any artifact cards visible
    out = {"size": size, "cards": []}
    for a in found:
        card = dict(a)
        card["older"] = db.older_version(a)
        if save and not a["issues"]:
            card["id"], card["status"] = db.add_artifact(a, source="scan")
        else:
            card["id"], card["status"] = None, "needs review" if a["issues"] else "not saved"
        out["cards"].append(card)
    return out


def character_profile(db: Database, slug: str) -> Optional[A.Profile]:
    row = db.get("gi", slug)
    if not row or not row.get("data"):
        return None
    return A.profile_for_character(row["data"], row["name"])


def find_profile(db: Database, query: str) -> Optional[Tuple[Dict, A.Profile]]:
    row = db.find("gi", query)
    if not row or not row.get("data"):
        return None
    return row, A.profile_for_character(row["data"], row["name"])


def observed_ranges(arts: List[Dict]) -> Dict[str, Tuple[float, float, int]]:
    """Per substat: (min, max, count) seen across the saved inventory."""
    seen: Dict[str, List[float]] = {}
    for a in arts:
        for s, v in a["subs"]:
            seen.setdefault(s, []).append(v)
    return {s: (min(v), max(v), len(v)) for s, v in seen.items()}


def artifact_text(a: Dict, r: Optional[Dict] = None) -> str:
    short = A.SLOT_SHORT.get(a["slot"], a["slot"])
    head = f"{short:<7} {a.get('set_name') or '?':<26} {a['rarity']}★ +{a['level']:<2} {A.disp(a['main_stat'])} {A.fmt(a['main_stat'], a['main_value'])}"
    if r:
        head += f"   [{r['grade']}] {r['pct']:.0f}%" + (f" → {r['proj_pct']:.0f}%" if a["level"] < 20 else "") + f"  CV {r['cv']}"
    lines = [head]
    for s, v in a["subs"]:
        n, ok = A.roll_count(s, v, a["rarity"])
        pct = 100 * v / (A.sub_max(s) * max(n, 1)) if A.sub_max(s) else 0
        lines.append(f"          {A.disp(s):<18} {A.fmt(s, v):>8}   {n} roll{'s' if n != 1 else ''}"
                     f"{'' if ok else ' (?)'}  {pct:.0f}% of max")
    return "\n".join(lines)


def set_icon_files(db: Database, game: str):
    """Local files of the set icons (from the image cache; downloaded once). Used to recognise sets shown as icons."""
    if game != "ww":
        return None
    from .images import ImageStore
    st = ImageStore()
    return {n: p for n, u in db.set_icons(game).items() if (p := st.get(u))}


def scan_panel(db: Database, game: str, source: str = "window", save: bool = True, img=None,
               debug: bool = False, tries: int = 3) -> Dict:
    """Read the single detail panel on screen (any game). Retries fresh frames while the read has problems
    (animated backgrounds make OCR flaky); keeps the best read."""
    icons = set_icon_files(db, game)
    echoes = db.echoes(ensure=True) if game == "ww" else None
    best, size, skipped, dbg = None, None, None, None
    for attempt in range(1 if img is not None else tries):
        frame = img or screen.capture(source, game)
        size = frame.size
        art = P.read_panel(game, frame, db.set_names(game), want_debug=debug, icons=icons, echoes=echoes)
        if art and not art.get("skipped"):
            if best is None or len(art["issues"]) < len(best["issues"]):
                best = art
            if not art["issues"]:
                break
        elif art:
            skipped, dbg = art["skipped"], art.get("debug")
        if attempt + 1 < tries and img is None:
            time.sleep(0.4)
    out = {"size": size, "cards": [], "skipped": None if best else skipped, "debug": (best or {}).get("debug") or dbg}
    if not best:
        return out
    card = dict(best)
    card["older"] = db.older_version(best, game)
    if save and not best["issues"]:
        card["id"], card["status"] = db.add_artifact(best, game, source="scan")
    else:
        card["id"], card["status"] = None, "needs review" if best["issues"] else "not saved"
    out["cards"].append(card)
    return out


def item_text(game: str, a: Dict, r: Optional[Dict] = None) -> str:
    """Display text for a ZZZ disc / WW echo (Genshin uses artifact_text)."""
    name = (a.get("extra") or {}).get("piece") or a.get("piece") or ""
    head = (f"{name + '  ' if name else ''}" f"{M.slot_short(game, a['slot']):<7} {a.get('set_name') or '?':<26} +{a['level']:<2} "
            f"{M.disp(game, a['main_stat'])} {M.fmt(game, a['main_stat'], a['main_value'])}")
    m2 = (a.get("extra") or {}).get("main2")
    if m2:
        head += f" / {M.disp(game, m2[0])} {M.fmt(game, m2[0], m2[1])}"
    if r:
        head += f"   [{r['grade']}] {r['pct']:.0f}%  CV {r['cv']}"
    lines = [head]
    for s, v in a["subs"]:
        n, ok = M.roll_count(game, s, v)
        mx = M.max_roll(game, s)
        pct = 100 * v / (mx * max(n, 1)) if mx else 0
        lines.append(f"          {M.disp(game, s):<18} {M.fmt(game, s, v):>8}   {n} roll{'s' if n != 1 else ''}"
                     f"{'' if ok else ' (?)'}  {pct:.0f}% of max")
    return "\n".join(lines)
