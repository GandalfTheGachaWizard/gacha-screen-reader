"""Seed a demo inventory (synthetic, seeded RNG) so screenshots / demos never show anyone's real account.

    from demo_data import seed; seed(Database())      # needs builds.db with set names / echoes
"""
import random
from typing import Dict, List

from gacha_screen_reader import artifacts as A, multigame as M


def _subs(rng: random.Random, game: str, main: str, n: int, rolls: int) -> List[List]:
    pool = [s for s in (A.SUBSTATS if game == "gi" else M.substats(game)) if s != main and s != main.rstrip("%")]
    out = []
    for st in rng.sample(pool, n):
        tiers = A.sub_tiers(st, 5) if game == "gi" else M.tiers(game, st)
        out.append([st, round(sum(rng.choice(tiers) for _ in range(1 + (rolls > 0 and rng.random() < 0.45))), 1)])
    return out


def seed(db, rng_seed: int = 7) -> Dict[str, int]:
    rng = random.Random(rng_seed)
    made = {"gi": 0, "zzz": 0, "ww": 0}
    # Genshin artifacts: 6 sets x 5 slots x 2
    for set_name in [s for s in ("Gladiator's Finale", "Wanderer's Troupe", "Noblesse Oblige", "Emblem of Severed Fate",
                                 "Marechaussee Hunter", "Deepwood Memories") if s in db.set_names("gi")][:6]:
        for slot in A.SLOTS:
            for _ in range(2):
                main = rng.choice(A.main_options(slot))
                lo, hi = A.main_range(slot, main, 5)
                lvl = rng.choice([0, 4, 12, 16, 20, 20, 20])
                val = hi if lvl == 20 else lo
                art = {"slot": slot, "set_name": set_name, "rarity": 5, "level": lvl, "main_stat": main,
                       "main_value": val, "subs": _subs(rng, "gi", main, 4, lvl // 4), "extra": {}}
                made["gi"] += db.add_artifact(art, "gi", "demo")[0] > 0
    # ZZZ drive discs: 5 sets x 6 slots x 2
    for set_name in db.set_names("zzz")[:5]:
        for slot in M.slots("zzz"):
            for _ in range(2):
                main = rng.choice(M.main_options("zzz", slot))
                art = {"slot": slot, "set_name": set_name, "rarity": 5, "level": 15, "main_stat": main,
                       "main_value": M.main_range("zzz", slot, main)[1], "subs": _subs(rng, "zzz", main, 4, 3),
                       "extra": {}}
                made["zzz"] += db.add_artifact(art, "zzz", "demo")[0] > 0
    # WW echoes: real echo names from the Prydwen catalog, sets they can actually carry
    echoes = [e for e in db.echoes() if e.get("sets") and e.get("cost")]
    for cost, n in ((4, 9), (3, 12), (1, 12)):
        pool = [e for e in echoes if e["cost"] == cost]
        for e in rng.sample(pool, min(n, len(pool))):
            slot = f"Cost {cost}"
            main = rng.choice(M.main_options("ww", slot))
            sec = ["ATK", 150.0] if cost == 4 else (["ATK", 100.0] if cost == 3 else ["HP", 2280.0])
            art = {"slot": slot, "set_name": rng.choice(e["sets"]), "rarity": 5, "level": 25, "main_stat": main,
                   "main_value": M.main_range("ww", slot, main)[1], "subs": _subs(rng, "ww", main, 5, 5),
                   "extra": {"piece": e["name"], "main2": sec}}
            made["ww"] += db.add_artifact(art, "ww", "demo")[0] > 0
    return made
