"""On-disk image cache for portraits and icons (fetched from cdn.prydwen.gg)."""

import hashlib
import io
import os
import threading
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

from .scraper import UA

MAX_SIDE = 512


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    d = Path(base) / "gacha-screen-reader" / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


class ImageStore:
    """URL -> local PNG. Downloads once, converts WebP to PNG, remembers failures."""

    def __init__(self):
        self.dir = cache_dir()
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Referer": "https://www.prydwen.gg/"})
        self._bad = set()
        self._lock = threading.Lock()

    def path_for(self, url: str) -> Path:
        return self.dir / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".png")

    def cached(self, url: str) -> Optional[Path]:
        p = self.path_for(url)
        return p if p.exists() else None

    def get(self, url: str) -> Optional[Path]:
        """Return the cached file, downloading it if needed. None on failure."""
        if not url or not url.startswith("http"):
            return None
        p = self.path_for(url)
        if p.exists():
            return p
        with self._lock:
            if url in self._bad:
                return None
        try:
            r = self.session.get(url, timeout=20)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGBA")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            tmp = p.with_suffix(".tmp")
            img.save(tmp, "PNG")
            tmp.replace(p)
            return p
        except Exception:
            with self._lock:
                self._bad.add(url)
            return None
