"""Local inventory storage: one SQLite file (inventory.db) with every game's items.

Kept separate from builds.db on purpose: "Update database" (the scraper) can never touch it, and you can
delete builds.db to re-scrape without losing your inventory. JSON export/import for backups.
"""

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, game TEXT NOT NULL, slot TEXT NOT NULL, set_name TEXT,
    rarity INTEGER DEFAULT 5, level INTEGER, main_stat TEXT, main_value REAL, subs TEXT, extra TEXT,
    fingerprint TEXT UNIQUE, source TEXT, created REAL, updated REAL, note TEXT
);
CREATE INDEX IF NOT EXISTS items_game ON items(game);
"""
FORMAT_VERSION = 1


def fingerprint(game: str, a: Dict) -> str:
    key = "|".join([game, a["slot"], a.get("set_name", ""), str(a.get("rarity", 5)), a["main_stat"],
                    str(a.get("level", 0)), ";".join(f"{s}={v:.2f}" for s, v in sorted(a["subs"]))])
    return hashlib.sha1(key.encode()).hexdigest()[:16]


class Inventory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    @staticmethod
    def _row(r) -> Dict:
        d = dict(r)
        d["subs"] = json.loads(d["subs"]) if d["subs"] else []
        d["extra"] = json.loads(d["extra"]) if d["extra"] else {}
        return d

    def items(self, game: str) -> List[Dict]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM items WHERE game=? ORDER BY id DESC", (game,)).fetchall()
        return [self._row(r) for r in rows]

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return {r["game"]: r["n"] for r in self.conn.execute("SELECT game, COUNT(*) n FROM items GROUP BY game")}

    def add(self, a: Dict, game: str, source: str = "scan") -> Tuple[int, str]:
        """Insert; exact repeats (same fingerprint) are duplicates. Nothing is ever merged automatically."""
        fp = fingerprint(game, a)
        now = time.time()
        extra = dict(a.get("extra") or {})
        for k in ("equipped", "piece"):
            if a.get(k):
                extra[k] = a[k]
        with self._lock:
            row = self.conn.execute("SELECT id FROM items WHERE fingerprint=?", (fp,)).fetchone()
            if row:
                if extra.get("piece"):                          # a re-scan may know the item's name better
                    cur = self.conn.execute("SELECT extra FROM items WHERE id=?", (row["id"],)).fetchone()
                    ex = json.loads(cur["extra"]) if cur and cur["extra"] else {}
                    if ex.get("piece") != extra["piece"]:
                        ex["piece"] = extra["piece"]
                        self.conn.execute("UPDATE items SET extra=? WHERE id=?", (json.dumps(ex), row["id"]))
                        self.conn.commit()
                return row["id"], "duplicate"
            cur = self.conn.execute(
                "INSERT INTO items (game,slot,set_name,rarity,level,main_stat,main_value,subs,extra,fingerprint,"
                "source,created,updated,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (game, a["slot"], a.get("set_name", ""), a.get("rarity", 5), a.get("level", 0), a["main_stat"],
                 a["main_value"], json.dumps(a["subs"]), json.dumps(extra), fp, source, now, now, a.get("note", "")))
            self.conn.commit()
            return cur.lastrowid, "new"

    def replace(self, item_id: int, a: Dict, game: str):
        extra = dict(a.get("extra") or {})
        with self._lock:
            self.conn.execute(
                "UPDATE items SET slot=?,set_name=?,rarity=?,level=?,main_stat=?,main_value=?,subs=?,extra=?,"
                "fingerprint=?,updated=?,source='edited' WHERE id=?",
                (a["slot"], a.get("set_name", ""), a.get("rarity", 5), a.get("level", 0), a["main_stat"],
                 a["main_value"], json.dumps(a["subs"]), json.dumps(extra), fingerprint(game, a), time.time(), item_id))
            self.conn.commit()

    def delete(self, item_id: int):
        with self._lock:
            self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
            self.conn.commit()

    def older_version(self, a: Dict, game: str) -> Optional[Dict]:
        """A stored item that could be a lower-level copy of `a` (hint only, never merged)."""
        for old in self.items(game):
            if old["slot"] != a["slot"] or old["set_name"] != a.get("set_name", "") \
                    or old["main_stat"] != a["main_stat"] or old["level"] >= a["level"] or not old["subs"]:
                continue
            nv = {s: v for s, v in a["subs"]}
            if all(s in nv and nv[s] >= v - (0.11 if s.endswith("%") else 1.1) for s, v in old["subs"]):
                return old
        return None

    # ------------------------------------------------------------ backup
    def export_json(self, path: Path, game: Optional[str] = None) -> int:
        games = [game] if game else sorted(self.counts())
        data = {"format": "gacha-screen-reader-inventory", "version": FORMAT_VERSION, "exported": time.time(),
                "items": {g: [{k: it[k] for k in ("slot", "set_name", "rarity", "level", "main_stat", "main_value",
                                                  "subs", "extra", "note", "created")} for it in self.items(g)]
                          for g in games}}
        Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False))
        return sum(len(v) for v in data["items"].values())

    def import_json(self, path: Path) -> Dict[str, int]:
        data = json.loads(Path(path).read_text())
        if data.get("format") != "gacha-screen-reader-inventory":
            raise ValueError("not a Gacha Screen Reader inventory export")
        added = {"new": 0, "duplicate": 0}
        for game, items in data["items"].items():
            for it in items:
                _, st = self.add(it, game, source="import")
                added[st] += 1
        return added
