"""SQLite store for scraped Prydwen data + live update routine."""

import difflib
import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .games import GAMES, resolve_game
from .catalog import CatalogScraper, EchoCatalog
from .store import Inventory
from .game8 import Game8Scraper
from .scraper import PrydwenScraper, ScrapeError, pretty_slug

Progress = Callable[[int, int, str], None]


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    d = Path(base) / "gacha-screen-reader"
    d.mkdir(parents=True, exist_ok=True)
    return d


SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog (
    game TEXT NOT NULL, kind TEXT NOT NULL, slug TEXT NOT NULL, name TEXT NOT NULL,
    image TEXT, data TEXT, updated REAL,
    PRIMARY KEY (game, kind, slug)
);
CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, game TEXT NOT NULL, slot TEXT NOT NULL,
    set_name TEXT, rarity INTEGER, level INTEGER, main_stat TEXT, main_value REAL,
    subs TEXT, fingerprint TEXT UNIQUE, source TEXT, created REAL, updated REAL, note TEXT
);
CREATE TABLE IF NOT EXISTS characters (
    game TEXT NOT NULL, slug TEXT NOT NULL, name TEXT NOT NULL,
    rarity TEXT, element TEXT, role TEXT, image TEXT,
    data TEXT, list_updated REAL, build_updated REAL,
    PRIMARY KEY (game, slug)
);
"""


class Database:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else data_dir() / "builds.db"
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.executescript(SCHEMA)
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(characters)")}
            if "image" not in cols:                       # migrate pre-image databases
                self.conn.execute("ALTER TABLE characters ADD COLUMN image TEXT")
            self.conn.commit()

    # ---------------------------------------------------------------- reads
    def characters(self, game: str) -> List[Dict]:
        g = resolve_game(game).key
        with self._lock:
            rows = self.conn.execute(
                "SELECT game,slug,name,rarity,element,role,image,build_updated FROM characters "
                "WHERE game=? ORDER BY name COLLATE NOCASE", (g,)).fetchall()
        return [dict(r) for r in rows]

    def names(self, game: str) -> Dict[str, str]:
        return {c["slug"]: c["name"] for c in self.characters(game)}

    def counts(self, game: str) -> Dict:
        g = resolve_game(game).key
        with self._lock:
            r = self.conn.execute(
                "SELECT COUNT(*) n, COUNT(build_updated) built, MAX(build_updated) last "
                "FROM characters WHERE game=?", (g,)).fetchone()
        return {"total": r["n"], "with_builds": r["built"], "last_update": r["last"]}

    def get(self, game: str, slug: str) -> Optional[Dict]:
        g = resolve_game(game).key
        with self._lock:
            r = self.conn.execute("SELECT * FROM characters WHERE game=? AND slug=?",
                                  (g, slug)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["data"] = json.loads(d["data"]) if d["data"] else None
        return d

    def find(self, game: str, query: str) -> Optional[Dict]:
        """Resolve a user-typed name/slug to a character (exact, prefix, fuzzy)."""
        q = query.strip().lower().replace(" ", "-")
        chars = self.characters(game)
        for c in chars:
            if q in (c["slug"], c["name"].lower().replace(" ", "-")):
                return self.get(game, c["slug"])
        for c in chars:
            if c["slug"].startswith(q) or c["name"].lower().startswith(query.strip().lower()):
                return self.get(game, c["slug"])
        keys = {c["slug"]: c for c in chars}
        m = difflib.get_close_matches(q, list(keys), n=1, cutoff=0.7)
        return self.get(game, m[0]) if m else None

    def suggest(self, game: str, query: str, n: int = 5) -> List[str]:
        names = [c["name"] for c in self.characters(game)]
        return difflib.get_close_matches(query, names, n=n, cutoff=0.4)

    # ------------------------------------------------------------ inventory
    # Items live in their own inventory.db (see store.py) so re-scraping never touches them.
    @property
    def inv(self) -> Inventory:
        if not hasattr(self, "_inv"):
            self._inv = Inventory(self.path.parent / "inventory.db")
        return self._inv

    def artifacts(self, game: str = "gi") -> List[Dict]:
        return self.inv.items(resolve_game(game).key)

    def add_artifact(self, a: Dict, game: str = "gi", source: str = "scan") -> Tuple[int, str]:
        return self.inv.add(a, resolve_game(game).key, source)

    def older_version(self, a: Dict, game: str = "gi") -> Optional[Dict]:
        return self.inv.older_version(a, resolve_game(game).key)

    def replace_artifact(self, art_id: int, a: Dict, game: str = "gi"):
        self.inv.replace(art_id, a, resolve_game(game).key)

    def delete_artifact(self, art_id: int):
        self.inv.delete(art_id)

    def set_names(self, game: str) -> List[str]:
        """Set names for a game, for matching OCR text (Genshin: catalog; ZZZ/WW: from the scraped guides)."""
        g = resolve_game(game).key
        if g == "gi":
            return [c["name"] for c in self.catalog("gi", "artifact_set")]
        return list(self.set_icons(g))

    def set_icons(self, game: str) -> Dict[str, str]:
        """set name -> icon URL (ZZZ drive discs / WW echo sets come from the character guides)."""
        g = resolve_game(game).key
        if g == "gi":
            return {c["name"]: c["image"] for c in self.catalog("gi", "artifact_set")}
        out: Dict[str, str] = {}
        for slug, d in self._all_data(g).items():
            for e in d.get("sets", []):
                nm = (e.get("base") or e["name"]).strip()
                if nm and e.get("icon") and nm not in out:
                    out[nm] = e["icon"]
        return out

    # -------------------------------------------------------------- catalog
    def catalog(self, game: str, kind: str) -> List[Dict]:
        g = resolve_game(game).key
        with self._lock:
            rows = self.conn.execute("SELECT slug,name,image,data FROM catalog WHERE game=? AND kind=? "
                                     "ORDER BY name COLLATE NOCASE", (g, kind)).fetchall()
        return [{**dict(r), "data": json.loads(r["data"]) if r["data"] else {}} for r in rows]

    @staticmethod
    def _key(name: str) -> str:
        import re
        return re.sub(r"[^a-z0-9]+", "", name.lower())

    def catalog_images(self, game: str, kind: str) -> Dict[str, str]:
        """normalised name -> image url"""
        return {self._key(c["name"]): c["image"] for c in self.catalog(game, kind) if c["image"]}

    def update_catalog(self, game: str, progress: Optional[Progress] = None) -> Dict:
        """Genshin artifact sets (with 2/4pc bonuses) and weapons, live from Prydwen."""
        g = resolve_game(game)
        if g.key == "ww":
            return {"echoes": self.update_echoes()}
        if g.key != "gi":
            return {"sets": 0, "weapons": 0}
        say = progress or (lambda d, t, m: None)
        cs = CatalogScraper()
        say(0, 1, "Genshin: downloading artifact sets…")
        sets = cs.artifact_sets()
        done = 0
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(lambda s: CatalogScraper().artifact_set_bonuses(s["slug"]), s): s for s in sets}
            for f in as_completed(futs):
                s = futs[f]
                try:
                    s["bonuses"] = f.result()
                except Exception:
                    pass          # icon + name still useful without bonus text
                done += 1
                say(done, len(sets), f"Genshin: artifact set {s['name']} ({done}/{len(sets)})")
        say(0, 1, "Genshin: downloading weapons…")
        weapons = cs.weapons()
        now = time.time()
        with self._lock:
            for kind, items in (("artifact_set", sets), ("weapon", weapons)):
                for it in items:
                    extra = {k: v for k, v in it.items() if k not in ("slug", "name", "image")}
                    self.conn.execute(
                        "INSERT INTO catalog (game,kind,slug,name,image,data,updated) VALUES (?,?,?,?,?,?,?) "
                        "ON CONFLICT(game,kind,slug) DO UPDATE SET name=excluded.name, image=excluded.image, "
                        "data=excluded.data, updated=excluded.updated",
                        (g.key, kind, it["slug"], it["name"], it["image"], json.dumps(extra), now))
            self.conn.commit()
        return {"sets": len(sets), "weapons": len(weapons)}

    # ------------------------------------------------------------ WW echoes
    def update_echoes(self) -> int:
        """Echo names + icons + cost + possible Sonata sets, live from Prydwen (one request)."""
        echoes = EchoCatalog().echoes()
        now = time.time()
        with self._lock:
            for e in echoes:
                extra = {k: v for k, v in e.items() if k not in ("slug", "name", "image")}
                self.conn.execute(
                    "INSERT INTO catalog (game,kind,slug,name,image,data,updated) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT(game,kind,slug) DO UPDATE SET name=excluded.name, image=excluded.image, "
                    "data=excluded.data, updated=excluded.updated",
                    ("ww", "echo", e["slug"], e["name"], e["image"], json.dumps(extra), now))
            self.conn.commit()
        return len(echoes)

    def echoes(self, ensure: bool = False) -> List[Dict]:
        """[{name, image, cost, sets: [set names it can carry]}]; ensure=True downloads the list once if missing."""
        rows = self.catalog("ww", "echo")
        if not rows and ensure:
            try:
                self.update_echoes()
                rows = self.catalog("ww", "echo")
            except Exception:
                return []
        by_url = {u.rsplit("/", 1)[-1]: n for n, u in self.set_icons("ww").items()}
        return [{"name": r["name"], "image": r["image"], "cost": r["data"].get("cost", 0),
                 "sets": [by_url[u.rsplit("/", 1)[-1]] for u in r["data"].get("set_icons", [])
                          if u.rsplit("/", 1)[-1] in by_url]} for r in rows]

    # ------------------------------------------------------------ teammates
    def _all_data(self, game: str) -> Dict[str, Dict]:
        g = resolve_game(game).key
        with self._lock:
            rows = self.conn.execute("SELECT slug, data FROM characters WHERE game=? AND data IS NOT NULL",
                                     (g,)).fetchall()
        return {r["slug"]: json.loads(r["data"]) for r in rows}

    @staticmethod
    def _team_people(team: Dict):
        """[(slug, is_main)] for everyone named in a team."""
        out = []
        for s in team.get("slots", []):
            out.append((s["main"], True))
            out += [(a, False) for a in s.get("alts", [])]
        return out

    def best_teammates(self, game: str, slug: str, limit: int = 8) -> List[Dict]:
        """Rank teammates for `slug`.

        Evidence: (1) the character's own recommended teams (earlier = better,
        main pick > alternate), (2) other characters' guides that list this
        character in a team (weaker, but shows mutual synergy).
        """
        data = self._all_data(game)
        score: Dict[str, float] = {}
        own_n: Dict[str, int] = {}
        other_n: Dict[str, int] = {}
        own_teams = (data.get(slug) or {}).get("teams", [])
        for i, t in enumerate(own_teams):
            w = 1.0 / (1 + 0.12 * i)
            for mate, is_main in self._team_people(t):
                if mate == slug:
                    continue
                score[mate] = score.get(mate, 0) + w * (1.0 if is_main else 0.45)
                own_n[mate] = own_n.get(mate, 0) + 1
        for other, d in data.items():
            if other == slug:
                continue
            for i, t in enumerate(d.get("teams", [])):
                people = self._team_people(t)
                if slug not in [p for p, _ in people]:
                    continue
                w = 0.5 / (1 + 0.12 * i)
                for mate, is_main in people:
                    if mate in (slug,):
                        continue
                    f = 1.0 if mate == other else 0.5   # the guide's own subject counts most
                    score[mate] = score.get(mate, 0) + w * f * (1.0 if is_main else 0.45)
                    other_n[mate] = other_n.get(mate, 0) + 1
        if not score:
            return []
        top = max(score.values())
        names = self.names(game)
        out = [{"slug": s, "name": names.get(s, pretty_slug(s)), "score": round(100 * v / top),
                "own": own_n.get(s, 0), "others": other_n.get(s, 0), "own_total": len(own_teams)}
               for s, v in sorted(score.items(), key=lambda kv: -kv[1])[:limit] if s in names]
        return out

    def teams_featuring(self, game: str, slug: str, limit: int = 4) -> List[Dict]:
        """Teams from OTHER characters' guides that include `slug`."""
        found = []
        for other, d in self._all_data(game).items():
            if other == slug:
                continue
            for i, t in enumerate(d.get("teams", [])):
                if slug in [p for p, _ in self._team_people(t)]:
                    found.append((i, other, {**t, "from": other}))
        found.sort(key=lambda x: x[0])
        return [t for _, _, t in found[:limit]]

    # --------------------------------------------------------------- writes
    def _save_list(self, game: str, entries: List[Dict]):
        now = time.time()
        with self._lock:
            for e in entries:
                self.conn.execute(
                    "INSERT INTO characters (game,slug,name,rarity,element,role,image,list_updated) "
                    "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(game,slug) DO UPDATE SET "
                    "name=excluded.name, rarity=excluded.rarity, element=excluded.element, "
                    "role=excluded.role, image=excluded.image, list_updated=excluded.list_updated",
                    (game, e["slug"], e["name"], e["rarity"], e["element"], e["role"],
                     e.get("image", ""), now))
            # drop characters Prydwen no longer lists
            slugs = [e["slug"] for e in entries]
            if slugs:
                q = ",".join("?" * len(slugs))
                self.conn.execute(
                    f"DELETE FROM characters WHERE game=? AND slug NOT IN ({q})", (game, *slugs))
            self.conn.commit()

    def _save_build(self, game: str, slug: str, data: Dict):
        with self._lock:
            self.conn.execute("UPDATE characters SET data=?, build_updated=? WHERE game=? AND slug=?",
                              (json.dumps(data, ensure_ascii=False), time.time(), game, slug))
            self.conn.commit()

    def update_game(self, game: str, progress: Optional[Progress] = None,
                    cancel: Optional[threading.Event] = None, workers: int = 3) -> Dict:
        """Scrape prydwen.gg live: character list, then every character page."""
        g = resolve_game(game)
        say = progress or (lambda d, t, m: None)
        say(0, 1, f"{g.name}: fetching character list…")
        entries = PrydwenScraper().list_characters(g)
        if not entries:
            raise ScrapeError(f"{g.name}: character list came back empty")
        self._save_list(g.key, entries)
        total = len(entries)
        done, failed = 0, []
        say(0, total, f"{g.name}: {total} characters, downloading builds…")

        tls = threading.local()  # one scraper (requests session) per worker thread

        # Genshin: Prydwen has no teams, so pull them from Game8 (own throttle).
        g8_index = {}
        if g.key == "gi":
            say(0, total, f"{g.name}: indexing Game8 team guides…")
            try:
                g8_index = Game8Scraper().index(entries)
            except Exception as e:
                say(0, total, f"{g.name}: Game8 unavailable ({e}); continuing without teams")

        def job(entry):
            if cancel is not None and cancel.is_set():
                return entry, None, "cancelled"
            if not hasattr(tls, "s"):
                tls.s = PrydwenScraper()
            try:
                data = tls.s.fetch_character(g, entry["slug"])
                if entry["slug"] in g8_index:
                    if not hasattr(tls, "g8"):
                        tls.g8 = Game8Scraper()
                    try:
                        data.update(tls.g8.teams(g8_index[entry["slug"]], entries))
                    except Exception as e:      # teams are a bonus; never fail the character
                        data["teams_error"] = str(e)
                return entry, data, None
            except Exception as e:  # keep going, report at the end
                return entry, None, str(e)

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(job, e) for e in entries]
            for f in as_completed(futs):
                entry, data, err = f.result()
                done += 1
                if data:
                    self._save_build(g.key, entry["slug"], data)
                elif err != "cancelled":
                    failed.append((entry["slug"], err))
                say(done, total, f"{g.name}: {entry['name']} ({done}/{total})")
        if g.key == "gi" and not (cancel and cancel.is_set()):
            try:
                self.update_catalog("gi", progress)
            except Exception as e:      # catalog is extra; characters are already saved
                say(done, total, f"Genshin: catalog failed ({e})")
        if g.key == "ww" and not (cancel and cancel.is_set()):
            try:
                say(done, total, "Wuthering Waves: downloading echoes…")
                self.update_echoes()
            except Exception as e:
                say(done, total, f"Wuthering Waves: echo list failed ({e})")
        # second pass: whatever failed (usually rate limits), slowly and sequentially
        if failed and not (cancel and cancel.is_set()):
            by_slug = {e["slug"]: e for e in entries}
            still = []
            for slug, _err in failed:
                if cancel is not None and cancel.is_set():
                    still.append((slug, "cancelled"))
                    continue
                say(done, total, f"{g.name}: retrying {by_slug[slug]['name']}…")
                time.sleep(1.0)
                try:
                    self._save_build(g.key, slug, PrydwenScraper().fetch_character(g, slug))
                except Exception as e:
                    still.append((slug, str(e)))
            failed = still
        return {"game": g.key, "total": total, "ok": total - len(failed), "failed": failed,
                "cancelled": bool(cancel and cancel.is_set())}

    def update_all(self, progress: Optional[Progress] = None,
                   cancel: Optional[threading.Event] = None) -> List[Dict]:
        return [self.update_game(k, progress, cancel) for k in GAMES]
