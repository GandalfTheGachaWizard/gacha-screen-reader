"""ZZZ / WW build calculator: guide parsing and the set-aware solver (no network, no database)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gacha_screen_reader import calc, multigame as M  # noqa: E402

GUIDE_ZZZ = {"data": {"name": "T", "guide": {
    "main_stats": [["Disk 4", "CRIT DMG%"], ["Disk 5", "PEN Ratio% > Ice DMG%"], ["Disk 6", "ATK%"]],
    "substats": "CRIT DMG >= CRIT Rate > ATK% > PEN = ATK"},
    "sets": [{"name": "Alpha (4pc)", "base": "Alpha", "score": "100%"}, {"name": "Beta (4pc)", "base": "Beta", "score": "90%"}]},
    "name": "T"}
GUIDE_WW = {"data": {"guide": {
    "main_stats": [["4 cost", "CRIT Rate / CRIT DMG"], ["3 cost", "Spectro DMG ≥ ATK%"], ["1 cost", "ATK%"]],
    "substats": "Energy Regen (Until Satisfied) > CRIT Rate = CRIT DMG > ATK% > ATK"},
    "sets": [{"name": "Celestial Light"}, {"name": "Crown of Valor"}]}, "name": "W"}


def disc(i, slot, set_name, main, mv, subs):
    return {"id": i, "slot": slot, "set_name": set_name, "rarity": 5, "level": 15, "main_stat": main,
            "main_value": mv, "subs": subs, "extra": {}}


class CalcTests(unittest.TestCase):
    def test_stat_names(self):
        self.assertEqual(calc.canon("zzz", "ATK", "sub"), "ATK")
        self.assertEqual(calc.canon("zzz", "ATK%", "sub"), "ATK%")
        self.assertEqual(calc.canon("zzz", "Flat ATK (Top Priorities)", "sub"), "ATK")
        self.assertEqual(calc.canon("zzz", "ATK", "main"), "ATK%")
        self.assertEqual(calc.canon("zzz", "CRIT RATE", "sub"), "CRIT Rate%")
        self.assertEqual(calc.canon("zzz", "Ice DMG%", "main"), "Ice DMG%")
        self.assertEqual(calc.canon("ww", "Spectro DMG", "main"), "Spectro DMG%")
        self.assertEqual(calc.canon("ww", "Liberation DMG%", "sub"), "Resonance Liberation DMG%")
        self.assertEqual(calc.canon("ww", "Energy Regen (Until Satisfied)", "sub"), "Energy Regen%")

    def test_profiles(self):
        p = calc.profile_for("zzz", GUIDE_ZZZ, ["Alpha", "Beta"])
        self.assertEqual(p.weights["CRIT DMG%"], 1.0)
        self.assertGreater(p.weights["CRIT Rate%"], p.weights["ATK%"] > 0 and p.weights["ATK%"])
        self.assertGreater(p.weights["ATK%"], p.weights["PEN"])
        self.assertEqual(p.weights["PEN"], p.weights["ATK"])
        self.assertEqual(p.main_prefs["Disc 5"]["PEN Ratio%"], 1.0)
        self.assertLess(p.main_prefs["Disc 5"]["Ice DMG%"], 1.0)
        self.assertEqual(p.sets[0]["req"], {"Alpha": 4})
        w = calc.profile_for("ww", GUIDE_WW, ["Celestial Light", "Crown of Valor"])
        self.assertLessEqual(w.weights["Energy Regen%"], 0.65)           # "until satisfied" is capped
        self.assertEqual(w.main_prefs["Cost 4"], {"CRIT Rate%": 1.0, "CRIT DMG%": 1.0})
        self.assertEqual(w.main_prefs["Cost 3"]["Spectro DMG%"], 1.0)
        reqs = [c["req"] for c in w.sets]
        self.assertIn({"Celestial Light": 5}, reqs)                      # 5-piece set
        self.assertIn({"Crown of Valor": 3}, reqs)                       # 3-piece set

    def test_zzz_solver_honours_sets(self):
        p = calc.profile_for("zzz", GUIDE_ZZZ, ["Alpha", "Beta"])
        items, n = [], 0
        good = [["CRIT DMG%", 9.6], ["CRIT Rate%", 6.0], ["ATK%", 3.0]]
        for slot in M.slots("zzz"):
            main = {"Disc 1": "HP", "Disc 2": "ATK", "Disc 3": "DEF", "Disc 4": "CRIT DMG%",
                    "Disc 5": "PEN Ratio%", "Disc 6": "ATK%"}[slot]
            mv = M.main_range("zzz", slot, main)[1]
            n += 1
            items.append(disc(n, slot, "Beta", main, mv, good))              # strong, wrong set
            n += 1
            items.append(disc(n, slot, "Alpha", main, mv, [["HP", 112.0]]))   # weak, target set
        builds = calc.best_builds("zzz", items, p)
        by = {b["config"]: b for b in builds}
        alpha = next(b for k, b in by.items() if k.startswith("Alpha 4pc") and "+" not in k)
        self.assertGreaterEqual(alpha["sets"].get("Alpha", 0), 4)           # 4 pieces of the target set forced
        free = by["Any set (no bonus required)"]
        self.assertGreater(free["total"], alpha["total"])                  # unrestricted is better but has no set bonus
        self.assertEqual(len(alpha["pieces"]), 6)

    def test_ww_cost_and_duplicates(self):
        p = calc.profile_for("ww", GUIDE_WW, ["Celestial Light", "Crown of Valor"])
        subs = [["CRIT Rate%", 10.5], ["CRIT DMG%", 21.0], ["ATK%", 11.6]]
        mk = lambda i, slot, name, main: {"id": i, "slot": slot, "set_name": "Celestial Light", "rarity": 5, "level": 25,
                                          "main_stat": main, "main_value": 30.0, "subs": subs,
                                          "extra": {"piece": name, "main2": ["ATK", 100]}}
        items = [mk(1, "Cost 4", "A", "CRIT Rate%"), mk(2, "Cost 3", "B", "Spectro DMG%"),
                 mk(3, "Cost 3", "C", "Spectro DMG%"), mk(4, "Cost 1", "D", "ATK%"), mk(5, "Cost 1", "D", "ATK%")]
        b = calc.best_builds("ww", items, p)
        ids = {x["id"] for bb in b for x in bb["pieces"]}
        self.assertTrue(ids)
        for bb in b:
            self.assertLessEqual(sum(int(x["slot"].split()[-1]) for x in bb["pieces"]), 12)
            names = [x["extra"]["piece"] for x in bb["pieces"]]
            self.assertEqual(len(names), len(set(names)))                   # the same echo is never equipped twice


if __name__ == "__main__":
    unittest.main()
