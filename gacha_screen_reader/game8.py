"""Game8 scraper: Genshin Impact team comps (Prydwen has none for Genshin).

Same rules as the Prydwen scraper: HTML only, browser User-Agent, throttled.
"""

import difflib
import re
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

from .scraper import PrydwenScraper, _Throttle, _clean

G8 = "https://game8.co"
INDEX_URL = f"{G8}/games/Genshin-Impact/archives/296707"   # "All Characters"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", s.lower()).strip()


def resolve_name(name: str, chars: List[Dict]) -> Optional[str]:
    """Map a Game8 display name ('Kazuha', 'Hu Tao') to a Prydwen slug."""
    n = _norm(re.sub(r"^Genshin\s*-\s*", "", name))
    if not n:
        return None
    by_name = {_norm(c["name"]): c["slug"] for c in chars}
    if n in by_name:
        return by_name[n]
    toks = set(n.split())
    cands = [c["slug"] for c in chars if toks and toks <= set(_norm(c["name"]).split())]
    if len(cands) == 1:
        return cands[0]
    # 'Traveler (Anemo)' style / typos
    m = difflib.get_close_matches(n, list(by_name), n=1, cutoff=0.82)
    return by_name[m[0]] if m else None


class Game8Scraper(PrydwenScraper):
    throttle = _Throttle(0.5)

    def index(self, chars: List[Dict]) -> Dict[str, str]:
        """slug -> Game8 character page URL, from the All Characters list."""
        soup = self.fetch(INDEX_URL)
        out: Dict[str, str] = {}
        for a in soup.select("a.menuItem-link[href]"):
            if not re.search(r"/archives/\d+$", a["href"]):
                continue
            slug = resolve_name(_clean(a.get_text()), chars)
            if slug and slug not in out:
                href = a["href"]
                out[slug] = href if href.startswith("http") else G8 + href
        return out

    def teams(self, url: str, chars: List[Dict]) -> Dict:
        soup = self.fetch(url)
        h2 = next((h for h in soup.find_all("h2")
                   if re.search(r"Best Team|Team Comp", h.get_text())), None)
        teams, notable = [], []
        if h2 is None:
            return {"teams": teams, "notable": notable, "game8_url": url}
        title = ""
        for sib in h2.find_next_siblings():
            if sib.name == "h2":
                break
            if sib.name == "h3":
                title = _clean(sib.get_text(" "))
                continue
            if sib.name != "table":
                continue
            if re.search(r"Notable Teammates", title, re.I):
                notable += self._notable(sib, chars)
            else:
                teams += self._team_table(sib, title, chars)
        return {"teams": teams, "notable": notable, "game8_url": url}

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _cell_slugs(cell, chars) -> List[str]:
        out = []
        for im in cell.find_all("img", alt=re.compile(r"^Genshin\s*-")):
            s = resolve_name(im["alt"], chars)
            if s and s not in out:
                out.append(s)
        return out

    def _team_table(self, table, title: str, chars) -> List[Dict]:
        teams, current = [], None
        for tr in table.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            th = tr.find_all("th", recursive=False)
            if len(th) == 1 and th[0].get("colspan"):
                title = _clean(th[0].get_text(" ")) or title
                continue
            cells = [self._cell_slugs(td, chars) for td in tds]
            if len(tds) >= 2 and all(cells):                # a row of character cells = a team
                slots = [{"main": c[0], "alts": c[1:]} for c in cells]
                current = {"title": title, "slots": slots, "members": [s["main"] for s in slots],
                           "stats": "", "note": "", "source": "Game8"}
                teams.append(current)
            elif len(tds) == 1 and current is not None:      # summary row under the team
                txt = _clean(tr.get_text(" "))
                txt = re.sub(r"^Team Summary\s*", "", txt)
                current["note"] = txt[:420]
        return teams

    def _notable(self, table, chars) -> List[Dict]:
        out = []
        for tr in table.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 2:
                continue
            slugs = self._cell_slugs(tds[0], chars)
            if slugs:
                out.append({"slug": slugs[0], "note": _clean(tds[-1].get_text(" "))[:300]})
        return out
