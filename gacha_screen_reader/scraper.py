"""Live scraper for prydwen.gg (HTML only, no APIs).

Prydwen serves server-rendered pages, but sits behind Cloudflare: clients with
a bare/unknown User-Agent get a 403 "Just a moment" challenge page. A normal
browser-style UA is accepted, so we use that and detect the challenge anyway.
"""

import re
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse
from typing import Callable, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from .games import Game, resolve_game

BASE = "https://www.prydwen.gg"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/91.0.4412.0 Safari/537.36")


class ScrapeError(RuntimeError):
    pass


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _lines(el) -> List[str]:
    return [_clean(x) for x in el.get_text("\n", strip=True).split("\n") if _clean(x)]


def cdn_url(src: str) -> str:
    """Normalise an <img src>: unwrap Next.js /_next/image?url=..., make absolute."""
    if not src:
        return ""
    if "/_next/image" in src:
        q = parse_qs(urlparse(src).query)
        src = unquote(q.get("url", [""])[0]) or src
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return BASE + src
    return src


def first_icon(el, levels: int = 5) -> str:
    """First CDN image at or above `el` (accordion header icons, row icons)."""
    node = el
    for _ in range(levels):
        im = node.find("img") if node is not None else None
        if im is not None and im.get("src"):
            return cdn_url(im["src"])
        node = node.parent if node is not None else None
    return ""


def pretty_slug(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.split("-"))


TIER_RE = re.compile(r"\bT\d(?:\.\d)?\+?")


class _Throttle:
    """Process-wide politeness: min gap between requests + shared cooldown on 429."""

    def __init__(self, min_interval: float = 0.4):
        self.min_interval = min_interval
        self.lock = threading.Lock()
        self.next_ok = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            wait = max(0.0, self.next_ok - now)
            self.next_ok = max(now, self.next_ok) + self.min_interval
        if wait:
            time.sleep(wait)

    def cooldown(self, seconds: float):
        with self.lock:
            self.next_ok = max(self.next_ok, time.monotonic() + seconds)


THROTTLE = _Throttle()


class PrydwenScraper:
    throttle = THROTTLE          # subclasses for other sites get their own

    def __init__(self, delay: float = 0.0):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept-Language": "en"})
        self.delay = delay

    # ------------------------------------------------------------------ http
    def fetch(self, url: str, retries: int = 6) -> BeautifulSoup:
        last = None
        for attempt in range(retries):
            self.throttle.wait()
            try:
                r = self.session.get(url, timeout=30)
            except requests.RequestException as e:
                last = str(e)
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 404:
                raise ScrapeError(f"404 not found: {url}")
            blocked = r.status_code in (403, 429, 503) or "Just a moment" in r.text[:600]
            if blocked:
                try:
                    wait = float(r.headers.get("Retry-After", ""))
                except ValueError:
                    wait = 5.0 * (attempt + 1)
                self.throttle.cooldown(min(wait, 60))   # slow every worker down, not just this one
                last = f"blocked by Cloudflare/rate limit (HTTP {r.status_code})"
                continue
            try:
                r.raise_for_status()
            except requests.RequestException as e:
                last = str(e)
                time.sleep(1.5 * (attempt + 1))
                continue
            return BeautifulSoup(r.text, "lxml") if _has_lxml() else BeautifulSoup(r.text, "html.parser")
        raise ScrapeError(f"{url}: {last}")

    # ------------------------------------------------------------ char lists
    def list_characters(self, game) -> List[Dict]:
        """Return [{slug, name, rarity, element, role}] for a game."""
        g = resolve_game(game) if isinstance(game, str) else game
        prefix = f"/{g.path}/characters/"
        soup = self.fetch(f"{BASE}{prefix}")
        out: Dict[str, Dict] = {}
        for a in soup.find_all("a", href=True):
            href = a["href"].split("?")[0].split("#")[0]
            if not href.startswith(prefix):
                continue
            slug = href[len(prefix):].strip("/")
            if not slug or "/" in slug:
                continue
            img = a.find("img", alt=True)
            card = a.find(class_=re.compile(r"\brarity-"))
            card_cls = " ".join((card.get("class") or []) if card else []) \
                + " " + " ".join(a.get("class") or [])
            is_card = bool(re.search(r"rarity-|avatar", card_cls)) or (img is not None and a.find(class_="emp-name"))
            if not is_card:
                continue  # filter nav / "4-star" filter links
            name = ""
            nm = a.find(class_="emp-name")
            if nm:
                name = _clean(nm.get_text())
            if not name and img is not None:
                name = _clean(img["alt"])
            if not name:
                name = pretty_slug(slug)
            rar = re.search(r"rarity-(\w+)", card_cls)
            ent = out.setdefault(slug, {"slug": slug, "name": name, "rarity": "",
                                         "element": "", "role": "", "image": ""})
            if not ent["image"]:
                for im in a.find_all("img"):
                    src = im.get("src") or ""
                    if src and "/icons/" not in src and "/ui/" not in src:
                        ent["image"] = cdn_url(src)   # first non-icon image = the portrait
                        break
            if rar and not ent["rarity"]:
                ent["rarity"] = rar.group(1)
            el = re.search(r"element-(\w+)", card_cls)
            if el:
                ent["element"] = el.group(1).capitalize()
            for im in a.find_all("img", alt=True):
                alt = _clean(im["alt"])
                m = re.search(r"(\w+) element$", alt)
                if m:
                    ent["element"] = m.group(1)
                m = re.search(r"(\w+) style$", alt)
                if m:
                    ent["role"] = m.group(1)
                if g.key == "ww" and alt and alt != ent["name"] and not ent["element"] \
                        and "element_" in (im.get("src") or ""):
                    ent["element"] = alt
        # genshin cards carry element in class, rarity in class
        return sorted(out.values(), key=lambda c: c["name"].lower())

    # ------------------------------------------------------------- characters
    def fetch_character(self, game, slug: str) -> Dict:
        g = resolve_game(game) if isinstance(game, str) else game
        url = f"{BASE}/{g.path}/characters/{slug}"
        soup = self.fetch(url)
        parser = {"zzz": self._parse_zzz, "ww": self._parse_ww, "gi": self._parse_gi}[g.key]
        data = parser(soup)
        data["url"] = url
        data["slug"] = slug
        h1 = soup.find("h1")
        data["title"] = _clean(h1.get_text(" ")) if h1 else ""
        upd = soup.find(string=re.compile(r"Last updated", re.I))
        if upd:
            data["page_updated"] = _clean(upd.parent.get_text(" "))[:60]
        return data

    # -- shared helpers
    @staticmethod
    def _container(el, cls_hint="accordion"):
        node = el
        for _ in range(5):
            node = node.parent
            if node is None:
                return el.parent
            if cls_hint in " ".join(node.get("class") or []):
                return node
        return el.parent

    @staticmethod
    def _after(text: str, marker: str) -> str:
        i = text.find(marker)
        return _clean(text[i + len(marker):]) if i >= 0 else _clean(text)

    @staticmethod
    def _slugs(el) -> List[str]:
        out = []
        for a in el.find_all("a", href=True):
            m = re.search(r"/characters/([^/?#]+)", a["href"])
            if m and m.group(1) not in out:
                out.append(m.group(1))
        return out

    def _teams(self, soup) -> List[Dict]:
        """Teams as slots: each slot has a main pick and optional alternatives."""
        teams = []
        seen = set()
        for row in soup.select(".team-row"):
            slots = []
            cols = [c for c in row.find_all("div", recursive=False)
                    if "column" in (c.get("class") or [])]
            big_cols = [c for c in cols if c.select_one(".big")]
            if big_cols:                       # WW layout: big = pick, small = alts
                for c in big_cols:
                    main = self._slugs(c.select_one(".big"))
                    alts = self._slugs(c.select_one(".small")) if c.select_one(".small") else []
                    if main:
                        slots.append({"main": main[0], "alts": alts})
            else:                              # ZZZ layout: one flat list of members
                chars = row.select_one(".column.characters") or row
                for slug in self._slugs(chars):
                    slots.append({"main": slug, "alts": []})
            if len(slots) < 2:
                continue
            key = tuple(s["main"] for s in slots)
            if key in seen:
                continue
            seen.add(key)
            hdr = row.find_previous(class_="team-header")
            info = row.select_one(".column.info")
            teams.append({
                "title": _clean(hdr.get_text(" ")) if hdr else "",
                "slots": slots,
                "members": [s["main"] for s in slots],
                "stats": _clean(info.get_text(" ")) if info else "",
                "note": "",
            })
        return teams

    @staticmethod
    def _annotate(entries: List[Dict], lines: List[str]) -> None:
        """Fill score/note on entries using the Build-tab text lines.

        Layout per entry: '105.84%' / 'Name' / ['(S','1',')'] / 'description'.
        """
        pos = 0
        for e in entries:
            name = e["name"].split(" (")[0]
            def scored(i):
                return i > 0 and re.fullmatch(r"[\d.]+%", lines[i - 1]) is not None
            idx = next((i for i in range(pos, len(lines)) if lines[i] == name and scored(i)), None)
            if idx is None:
                idx = next((i for i in range(len(lines)) if lines[i] == name and scored(i)), None)
            if idx is None:
                continue
            pos = idx + 1
            if idx > 0 and re.fullmatch(r"[\d.]+%", lines[idx - 1]):
                e["score"] = lines[idx - 1]
            j = idx + 1
            while j < len(lines) and (lines[j].startswith("(") or lines[j] in (")",)
                                      or re.fullmatch(r"\d|-?PC\)?|\d\s*-?PC\)?", lines[j])):
                j += 1
            desc = []
            while j < len(lines) and len(desc) < 3 and not re.fullmatch(r"[\d.]+%", lines[j]):
                if len(lines[j]) > 25 and not lines[j].startswith(("Best combined", "Below you can find")):
                    desc.append(lines[j])
                else:
                    break
                j += 1
            e["note"] = " ".join(desc)[:500]

    def _tiers(self, soup) -> List[str]:
        found = []
        for box in soup.select(".rating-box"):
            txt = _clean(box.get_text(" "))
            for m in TIER_RE.finditer(txt):
                label = _clean(txt[m.end():m.end() + 40])
                found.append(f"{m.group(0)} {label}".strip())
        return list(dict.fromkeys(found))[:6]

    def _stat_rows(self, soup) -> Dict[str, str]:
        stats = {}
        for row in soup.select(".info-list-row"):
            t = _clean(row.get_text(" "))
            m = re.match(r"^(.*?)\s+(-?[\d.,]+\s*%?)$", t)
            if m and len(stats) < 16:
                stats[m.group(1)] = m.group(2).replace(" %", "%")
        return stats

    @staticmethod
    def _find(lines, prefix, start=0):
        for i in range(start, len(lines)):
            if lines[i].lower().startswith(prefix.lower()):
                return i
        return None

    def _guide(self, lines: List[str], game: str) -> Dict:
        """Main stats, substats, endgame stat targets and skill priority."""
        g = {"main_stats": [], "substats": "", "endgame": [], "skills": [], "notes": []}
        head = "Best Disk Drives Stats" if game == "zzz" else "Best Echo Stats"
        i = self._find(lines, head)
        e = self._find(lines, "Best Endgame Stats", i or 0)
        if i is not None:
            end = e if e is not None else len(lines)
            reg = lines[i + 1:end]
            for k, l in enumerate(reg):
                nxt = reg[k + 1] if k + 1 < len(reg) else ""
                if re.fullmatch(r"(Disk \d|\d cost)", l):
                    g["main_stats"].append([l, nxt])
                elif l.lower().startswith("substats"):
                    g["substats"] = nxt
                elif len(l) > 30 and l not in [x[1] for x in g["main_stats"]] and l != g["substats"]:
                    g["notes"].append(l)
        if e is not None:
            sp = self._find(lines, "Skill priority", e)
            reg = lines[e + 1:sp if sp is not None else len(lines)]
            for k, l in enumerate(reg):
                if l.endswith(":") and len(l) < 25 and k + 1 < len(reg):
                    g["endgame"].append([l.rstrip(":"), reg[k + 1]])
        sp = self._find(lines, "Skill priority", e or 0)
        if sp is not None:
            reg = lines[sp + 1:]
            stop = self._find(reg, "Video guides")
            reg = reg[:stop] if stop is not None else reg
            if game == "ww" and "." in reg:
                reg = reg[reg.index(".") + 1:]
            for l in reg:
                if len(l) > 32:
                    break
                g["skills"].append(l)
        return g

    def _build_lines(self, soup) -> List[str]:
        node = soup.select_one(".build-tips")
        node = node.parent if node else None
        return _lines(node) if node else []

    def _build_text(self, soup) -> str:
        return "\n".join(self._build_lines(soup))

    # -- ZZZ
    def _parse_zzz(self, soup) -> Dict:
        def entries(sel, strip_re):
            out = []
            for el in soup.select(sel):
                name = _clean(el.get_text(" "))
                cont = self._container(el)
                out.append({"name": re.sub(strip_re, "", name).strip(),
                            "label": name, "score": "", "note": "", "icon": first_icon(el)})
            return out

        # NB: Prydwen's class names are swapped: zzz-set-name = W-Engines,
        # zzz-weapon-name = Drive Disc sets.
        engines = entries(".zzz-set-name", r"\s*\(\s*S\s*\d\s*\)")
        discs = entries(".zzz-weapon-name", r"")
        lines = self._build_lines(soup)
        self._annotate(engines, lines)
        for d in discs:
            d["name"] = re.sub(r"\s*\(\s*(\d)\s*-?\s*PC\s*\)", r" (\1pc)", d["label"]).strip()
            d["base"] = re.sub(r"\s*\(.*$", "", d["label"]).strip()
        tmp = [{"name": d["base"], "score": "", "note": ""} for d in discs]
        self._annotate(tmp, lines)
        for d, t in zip(discs, tmp):
            d["score"], d["note"] = t["score"], t["note"]
        return {
            "stats": self._stat_rows(soup),
            "tiers": self._tiers(soup),
            "weapons": engines,       # W-Engines
            "sets": discs,            # Drive Disc sets
            "teams": self._teams(soup),
            "guide": self._guide(lines, "zzz"),
        }

    # -- Wuthering Waves
    def _parse_ww(self, soup) -> Dict:
        role = ""
        r = soup.select_one(".role")
        if r:
            role = _clean(r.get_text(" "))
        weapons = []
        for el in soup.select(".ww-weapon-name"):
            name = _clean(el.get_text(" "))
            weapons.append({"name": re.sub(r"\s*\(\s*R\s*\d\s*\)", "", name),
                            "label": name, "score": "", "note": "", "icon": first_icon(el)})
        lines = self._build_lines(soup)
        self._annotate(weapons, lines)
        sets = []
        for el in soup.select(".ww-set-accordion"):
            sl = _lines(el)
            if sl:
                sets.append({"name": sl[0], "label": sl[0], "score": "", "note": "",
                             "icon": first_icon(el, 2)})
        self._annotate(sets, lines)
        echoes = [{"name": _clean(e.get_text(" ")), "label": "", "score": "", "note": "",
                   "icon": first_icon(e.parent.parent, 1)} for e in soup.select(".ww-echo-name")]
        return {
            "role": role,
            "stats": self._stat_rows(soup),
            "tiers": self._tiers(soup),
            "weapons": weapons,
            "sets": sets,
            "echoes": echoes,
            "teams": self._ww_teams(soup),
            "guide": self._guide(lines, "ww"),
        }

    def _ww_teams(self, soup) -> List[Dict]:
        teams = self._teams(soup)
        # Notes live in .team-notes right after each team block
        notes = [_clean(n.get_text(" ")) for n in soup.select(".team-notes")]
        for i, t in enumerate(teams):
            if i < len(notes):
                t["note"] = notes[i][:400]
        return teams

    # -- Genshin (Prydwen shows Enka usage statistics, not curated builds)
    def _parse_gi(self, soup) -> Dict:
        hero = soup.select_one(".hero-copy")
        htxt = _clean(hero.get_text(" ")) if hero else ""
        info = {}
        m = re.search(r"(\d)-star\s+(\w+)\s+(\w+)", htxt)
        if m:
            info = {"rarity": m.group(1), "element": m.group(2), "weapon_type": m.group(3)}
        for k in ("Title", "Constellation", "Birthday", "Organization", "Release"):
            mm = re.search(rf"{k}\s+(.+?)(?=\s+(?:Title|Constellation|Birthday|Organization|Release|Last updated)\b|$)", htxt)
            if mm:
                info[k.lower()] = mm.group(1).strip()

        usage = {"sample": "", "updated": "", "weapons": [], "sets": [], "main_stats": {},
                 "constellations": []}
        sec = None
        for h in soup.find_all("h3"):
            if "Observed" in h.get_text():
                sec = h.find_parent("section") or h.parent
                break
        if sec is not None:
            lines = _lines(sec)
            blob = " ".join(lines)
            m = re.search(r"Sample:\s*([\d,]+)", blob)
            usage["sample"] = m.group(1) if m else ""
            m = re.search(r"Last statistics update:\s*([\w/]+)", blob)
            usage["updated"] = m.group(1) if m else ""
            mode, slot, parts = None, None, []
            for i, ln in enumerate(lines):
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                if ln == "Top Weapons":
                    mode, parts = "weapons", []
                elif ln == "Most Used Artifact Sets":
                    mode, parts = "sets", []
                elif ln in ("Sands", "Goblet", "Circlet") and nxt.startswith("Main Stat"):
                    mode, slot, parts = "main", ln, []
                    usage["main_stats"][slot] = []
                elif ln.startswith("Main Stat Usage"):
                    continue
                elif ln.startswith("Constellation ownership"):
                    mode, parts = "const", []
                elif ln.startswith("Ownership by"):
                    continue
                elif mode and re.fullmatch(r"[\d.]+%", ln):
                    name = _clean(" ".join(parts))
                    parts = []
                    ent = {"name": name, "score": ln}
                    if mode == "weapons":
                        usage["weapons"].append(ent)
                    elif mode == "sets":
                        usage["sets"].append(ent)
                    elif mode == "main":
                        usage["main_stats"][slot].append(ent)
                    elif mode == "const":
                        usage["constellations"].append(ent)
                elif mode and ln not in ("Weapons", "Artifacts"):
                    parts.append(ln)

        splash = soup.find("img", alt=re.compile(r"splash art", re.I))
        if splash is not None:
            info["splash"] = cdn_url(splash.get("src", ""))
        return {"info": info, "usage": usage, "tiers": [],
                "weapons": usage["weapons"], "sets": usage["sets"], "teams": [],
                "guide": {}}


_LXML = None


def _has_lxml() -> bool:
    global _LXML
    if _LXML is None:
        try:
            import lxml  # noqa: F401
            _LXML = True
        except ImportError:
            _LXML = False
    return _LXML
