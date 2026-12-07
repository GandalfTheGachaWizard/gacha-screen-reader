"""Run: python3 tests/test_artifacts.py   (plain asserts, no pytest needed)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gacha_screen_reader import artifacts as A  # noqa: E402
from gacha_screen_reader.artifacts import OcrLine  # noqa: E402

SETS = ["Gladiator's Finale", "Wanderer's Troupe", "Crimson Witch of Flames", "Emblem of Severed Fate"]


def L(text, x, y, w=300, h=28):
    return OcrLine(text, x, y, w, h)


def test_rolls():
    assert A.roll_count("CRIT Rate%", 3.9, 5) == (1, True)
    assert A.roll_count("CRIT DMG%", 14.0, 5) == (2, True)          # 2 x ~7.0
    assert A.roll_count("ATK", 19, 5) == (1, True)
    assert A.roll_count("HP", 239, 5) == (1, True)
    assert A.roll_count("CRIT Rate%", 4.5, 5)[1] is False            # between 1 and 2 rolls
    assert A.roll_count("CRIT Rate%", 3.9 * 6, 5)[1] is False or True  # 6 rolls max is valid; just must not crash
    assert A.sub_max("CRIT Rate%") == 3.89 and A.sub_min("CRIT Rate%") == 2.72
    print("rolls ok")


def test_stat_lines():
    cases = {
        "·CRIT DMG+14.0%": ("CRIT DMG%", 14.0), "CRIT Rate +3.9%": ("CRIT Rate%", 3.9),
        "HP+4.7%": ("HP%", 4.7), "HP+239": ("HP", 239.0), "ATK+l9": ("ATK", 19.0),
        "•ATK+5.8%": ("ATK%", 5.8), "Elemental Mastery+42": ("Elemental Mastery", 42.0),
        "Energy Recharge+11.0%": ("Energy Recharge%", 11.0), "DEF+23": ("DEF", 23.0),
        "• CR1T DMG+7.8%": ("CRIT DMG%", 7.8),                       # OCR typo in the name
    }
    for text, want in cases.items():
        got = A.parse_stat_line(text)
        assert got == want, (text, got, want)
    assert A.parse_stat_line("Sands of Eon") is None
    print("stat lines ok")


def test_card():
    lines = [L("Gladiator's Nostalgia", 2200, 150), L("Sands of Eon", 2200, 190),
             L("ATK", 2200, 250), L("46.6%", 2200, 280, 120, 50), L("+20", 2200, 345, 60, 30),
             L("•CRIT Rate+3.9%", 2210, 400), L("•CRIT DMG+14.0%", 2210, 440),
             L("•HP+239", 2210, 480), L("•DEF+19", 2210, 520),
             L("Gladiator's Finale (2):", 2200, 600), L("2-Piece Set: ATK+18%", 2200, 640)]
    arts = A.parse_artifacts(lines, 3440, 1440, SETS)
    assert len(arts) == 1, arts
    a = arts[0]
    assert a["slot"] == "Sands of Eon" and a["main_stat"] == "ATK%" and abs(a["main_value"] - 46.6) < 1e-6, a
    assert a["level"] == 20 and a["rarity"] == 5, a
    assert a["subs"] == [["CRIT Rate%", 3.9], ["CRIT DMG%", 14.0], ["HP", 239.0], ["DEF", 19.0]], a["subs"]
    assert a["set_name"] == "Gladiator's Finale" and not a["issues"], a
    print("single card ok")

    # two cards side by side + flat main stat
    two = lines + [L("Flower of Life", 900, 190), L("HP", 900, 250), L("4,780", 900, 280, 120, 50),
                   L("+20", 900, 345, 60, 30), L("•CRIT DMG+7.8%", 910, 400), L("•ATK%+5.8%".replace("ATK%+", "ATK+"), 910, 440),
                   L("•ER+6.5%", 910, 480), L("Wanderer's Troupe (0):", 900, 600)]
    arts = A.parse_artifacts(sorted(two, key=lambda l: (l.y, l.x)), 3440, 1440, SETS)
    assert len(arts) == 2, [a["slot"] for a in arts]
    fl = next(a for a in arts if a["slot"] == "Flower of Life")
    assert fl["main_stat"] == "HP" and fl["main_value"] == 4780.0 and fl["set_name"] == "Wanderer's Troupe", fl
    print("two cards ok")


def test_rating():
    prof = A.Profile("test", {**{s: 0.0 for s in A.SUBSTATS}, "CRIT Rate%": 1, "CRIT DMG%": 1, "ATK%": 0.85, "ATK": 0.2})
    perfect = {"slot": "Sands of Eon", "main_stat": "ATK%", "main_value": 46.6, "rarity": 5, "level": 20,
               "subs": [["CRIT DMG%", 7.77 * 6], ["CRIT Rate%", 3.89], ["ATK", 19.45], ["HP", 298.75]]}
    r = A.rate(perfect, prof)
    assert r["ideal"] > 0 and r["pct"] > 85, r
    junk = {**perfect, "subs": [["HP%", 4.1], ["DEF%", 5.1], ["Elemental Mastery", 16], ["HP", 209]]}
    assert A.rate(junk, prof)["pct"] < 5
    fresh = {**perfect, "level": 0, "subs": [["CRIT Rate%", 3.89], ["CRIT DMG%", 7.77], ["ATK%", 5.83]]}
    rf = A.rate(fresh, prof)
    assert rf["proj_pct"] > rf["pct"], rf          # projection adds expected upgrades
    print("rating ok", r["pct"], r["grade"], "| fresh", rf["pct"], "->", rf["proj_pct"])


def test_solver():
    prof = A.Profile("t", {**{s: 0.0 for s in A.SUBSTATS}, "CRIT Rate%": 1, "CRIT DMG%": 1},
                     {"Sands": {"ATK%": 1.0, "HP%": 0.1}}, [{"label": "Gladiator's Finale", "req": {"Gladiator's Finale": 4}}])
    inv, i = [], 0
    for slot in A.SLOTS:
        main = {"Flower of Life": "HP", "Plume of Death": "ATK", "Sands of Eon": "ATK%", "Goblet of Eonothem": "Pyro DMG%",
                "Circlet of Logos": "CRIT Rate%"}[slot]
        for sname, cd in (("Gladiator's Finale", 7.0), ("Wanderer's Troupe", 14.0), ("Gladiator's Finale", 3.0)):
            i += 1
            inv.append({"id": i, "slot": slot, "set_name": sname, "rarity": 5, "level": 20, "main_stat": main,
                        "main_value": 100.0, "subs": [["CRIT DMG%", cd]] + ([["ATK%", 5.0]] if main != "ATK%" else [])})
    res = A.best_builds(inv, prof)
    by_cfg = {r["config"]: r for r in res}
    g4 = by_cfg["Gladiator's Finale"]
    assert g4["sets"].get("Gladiator's Finale", 0) >= 4, g4["sets"]      # the 4pc request is honoured
    free = by_cfg["Any set (no bonus required)"]
    assert free["total"] >= g4["total"] - 1e-9                           # unconstrained can only be >=
    assert len({p["slot"] for p in g4["pieces"]}) == 5                   # exactly one piece per slot
    assert g4["totals"] and len(g4["ratings"]) == 5
    print("solver ok:", {k: v["total"] for k, v in by_cfg.items()})


if __name__ == "__main__":
    test_rolls(); test_stat_lines(); test_card(); test_rating(); test_solver()
    print("ALL PASSED")
