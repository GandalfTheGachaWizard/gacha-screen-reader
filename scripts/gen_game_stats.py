"""Generate data/zzz_disc_stats.json and data/ww_echo_stats.json from the saved source pages.

ZZZ sub-stats: Prydwen "Drive Disks Stats" (per-roll value; columns are B / A / S rank).
ZZZ main stats: S-rank Lv15 maxima agreed by genshinlab.com and the ZZZ knowledge base; A and B ranks are
  2/3 and 1/3 of S (verified against Prydwen's HP row: 734 / 1468 / 2200). Level-0 value = max / 4.
WW: wutheringwaves.fandom.com/wiki/Echo/Stats (saved markdown).
Usage: python3 scripts/gen_game_stats.py <zzz_stats.html> <ww_echo_stats.md>
"""
import json, re, sys
from pathlib import Path
from bs4 import BeautifulSoup

OUT = Path(__file__).resolve().parent.parent / "gacha_screen_reader" / "data"
ELEM_ZZZ = ["Physical", "Fire", "Ice", "Electric", "Ether"]


def num(t):
    return float(re.sub(r"[^\d.]", "", t))


def zzz(html):
    soup = BeautifulSoup(open(html).read(), "html.parser")
    sub = {}
    for t in soup.find_all("table"):
        for tr in t.find_all("tr"):
            c = [x.get_text(" ", strip=True) for x in tr.find_all(["td", "th"])]
            if len(c) == 4 and re.search(r"\d", c[1]) and c[0] not in ("HP",) or (len(c) == 4 and c[0] == "HP" and c[1] == "39"):
                name = {"CRIT Rate%": "CRIT Rate%", "CRIT DMG%": "CRIT DMG%"}.get(c[0], c[0])
                sub[name] = {"B": num(c[1]), "A": num(c[2]), "S": num(c[3])}
    main_s = {  # S rank, Lv15 maximum  (slot -> stat -> max)
        "1": {"HP": 2200}, "2": {"ATK": 316}, "3": {"DEF": 184},
        "4": {"ATK%": 30, "HP%": 30, "DEF%": 48, "CRIT Rate%": 24, "CRIT DMG%": 48, "Anomaly Proficiency": 92},
        "5": {"ATK%": 30, "HP%": 30, "DEF%": 48, "PEN Ratio%": 24, **{f"{e} DMG%": 30 for e in ELEM_ZZZ}},
        "6": {"ATK%": 30, "HP%": 30, "DEF%": 48, "Anomaly Mastery%": 30, "Impact%": 18, "Energy Regen%": 60},
    }
    main = {}
    for slot, d in main_s.items():
        main[slot] = {}
        for stat, mx in d.items():
            main[slot][stat] = {"S": [round(mx / 4, 2), mx], "A": [round(mx / 6, 2), round(mx * 2 / 3, 2)],
                                "B": [round(mx / 12, 2), round(mx / 3, 2)]}
    return {"source": "prydwen.gg/zenless/guides/disk-drives-stats (sub stats); genshinlab.com (main stats)",
            "max_level": {"S": 15, "A": 12, "B": 9}, "upgrades": {"S": 5, "A": 4, "B": 3},
            "sub_per_roll": sub, "main": main}


def clean(cell):
    cell = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cell)
    return re.sub(r"[*\\]", "", cell).strip()


def ww(md):
    lines = open(md).read().split("\n")
    main, cost = {}, None
    for ln in lines[95:124]:
        m = re.match(r"\|\s*(\d)-Cost Echo\s*\|", ln)
        if m:
            cost = m.group(1)
            main[cost] = {}
            continue
        c = [clean(x) for x in ln.strip().strip("|").split("|")]
        if cost and len(c) == 5 and re.search(r"\d", c[4]):
            name = canon_ww(c[0])
            rng = {}
            for r, cell in zip((2, 3, 4, 5), c[1:]):
                m2 = re.findall(r"[\d.]+", cell)
                if len(m2) >= 2:
                    rng[str(r)] = [float(m2[0]), float(m2[1])]
                elif len(m2) == 1:
                    rng[str(r)] = [0.0, float(m2[0])]
            main[cost][name] = rng
    sub = {}
    for ln in lines[200:232]:
        c = [clean(x) for x in ln.strip().strip("|").split("|")]
        if len(c) >= 5 and c[0] and not c[0].startswith(("Substat", "Chance", "---")):
            vals = [float(re.sub(r"[^\d.]", "", x)) for x in c[1:] if re.search(r"\d", x)]
            if len(vals) in (4, 8):
                sub[canon_ww(c[0] + ("%" if "%" in c[1] else ""))] = vals
    return {"source": "wutheringwaves.fandom.com/wiki/Echo/Stats", "max_level": {"5": 25, "4": 20, "3": 15, "2": 10},
            "max_subs": 5, "sub_tiers": sub, "main": main}


def canon_ww(n):
    n = n.strip()
    pct = n.endswith("%")
    base = n.rstrip("%").strip()
    m = {"Crit. Rate": "CRIT Rate", "Crit. DMG": "CRIT DMG", "Energy Regen": "Energy Regen",
         "Healing Bonus": "Healing Bonus"}
    base = m.get(base, base)
    base = re.sub(r"\s*DMG Bonus$", " DMG", base) if re.search(r"(Attack|Skill|Liberation|Glacio|Fusion|Electro|Aero|Spectro|Havoc) .*DMG Bonus$|^(Glacio|Fusion|Electro|Aero|Spectro|Havoc) DMG", base) else base
    pctstats = {"CRIT Rate", "CRIT DMG", "Energy Regen", "Healing Bonus"}
    if base in pctstats or base.endswith("DMG") or pct:
        return base + "%"
    return base


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    json.dump(zzz(sys.argv[1]), open(OUT / "zzz_disc_stats.json", "w"), indent=1)
    json.dump(ww(sys.argv[2]), open(OUT / "ww_echo_stats.json", "w"), indent=1)
    print("written")
