"""Wayland (Hyprland) screen capture + OCR + character-name matching.

Capture uses `grim`, window geometry uses `hyprctl`, OCR uses the `tesseract`
CLI. No X11/Xlib needed, no reading game memory.
"""

import difflib
import io
import json
import re
import shutil
import subprocess
from typing import Dict, List, Optional

from PIL import Image, ImageOps

from .games import GAMES, Game, resolve_game


class CaptureError(RuntimeError):
    pass


# Hard allow-list. These are the ONLY external commands the app can ever run:
#   hyprctl clients / monitors  read-only queries to the compositor (window rectangles)
#   grim                        takes a screenshot through the compositor
#   tesseract                   OCR on an image held in memory
# Anything else (hyprctl dispatch/keyword, key or mouse injection, debuggers...) raises.
ALLOWED_COMMANDS = {"hyprctl": {"clients", "monitors"}, "grim": None, "tesseract": None,
                    "notify-send": None}      # desktop notification of the scan result, nothing else


def _run(cmd: List[str], timeout: int = 20, inp: Optional[bytes] = None) -> bytes:
    prog = cmd[0]
    if prog not in ALLOWED_COMMANDS:
        raise CaptureError(f"blocked: '{prog}' is not on the read-only allow-list")
    subs = ALLOWED_COMMANDS[prog]
    if subs is not None and (len(cmd) < 2 or cmd[1] not in subs):
        raise CaptureError(f"blocked: '{prog} {cmd[1] if len(cmd) > 1 else ''}' is not read-only")
    try:
        r = subprocess.run(cmd, input=inp, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise CaptureError(f"'{cmd[0]}' not found; install it (pacman -S {cmd[0]})")
    except subprocess.TimeoutExpired:
        raise CaptureError(f"'{cmd[0]}' timed out")
    if r.returncode != 0:
        raise CaptureError(f"{cmd[0]} failed: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout


def notify(title: str, body: str = ""):
    try:
        _run(["notify-send", "-a", "Gacha Screen Reader", title, body])
    except CaptureError:
        pass


def _hypr(what: str):
    return json.loads(_run(["hyprctl", what, "-j"]))


def find_game_window(game: Optional[str] = None) -> Optional[Dict]:
    """Find a visible window of a supported game. game=None tries all."""
    games = [resolve_game(game)] if game else list(GAMES.values())
    clients = sorted(_hypr("clients"), key=lambda c: c.get("focusHistoryID", 99))   # most recently focused first
    for client in clients:
        if not client.get("mapped") or client.get("hidden"):
            continue
        hay = f"{client.get('class', '')} {client.get('initialClass', '')} {client.get('title', '')}".lower()
        hay = hay.replace(" ", "")
        for g in games:
            if any(h in hay for h in g.window_hints):
                return {"game": g.key, "class": client.get("class"), "title": client.get("title"),
                        "at": client["at"], "size": client["size"]}
    return None


def focused_monitor() -> Dict:
    mons = _hypr("monitors")
    for m in mons:
        if m.get("focused"):
            return m
    return mons[0]


def capture(source: str = "window", game: Optional[str] = None) -> Image.Image:
    """source: 'window' (the game's window) or 'screen' (focused monitor)."""
    if not shutil.which("hyprctl"):                 # not Hyprland: the whole desktop is the only thing we can grab
        if not shutil.which("grim"):
            raise CaptureError("grim not found; install it (Wayland screenshot tool) - see README, 'Requirements'")
        return Image.open(io.BytesIO(_run(["grim", "-"]))).convert("RGB")
    if source == "window":
        w = find_game_window(game)
        if not w:
            raise CaptureError("no game window found (is the game running?)")
        x, y = w["at"]
        ww, hh = w["size"]
        data = _run(["grim", "-g", f"{x},{y} {ww}x{hh}", "-"])
    else:
        mon = focused_monitor()
        data = _run(["grim", "-o", mon["name"], "-"])
    return Image.open(io.BytesIO(data)).convert("RGB")


def ocr(img: Image.Image) -> str:
    """OCR with tesseract; two passes (normal + inverted) for light/dark UI text."""
    if not shutil.which("tesseract"):
        raise CaptureError("tesseract not found; install it (pacman -S tesseract tesseract-data-eng)")
    w, h = img.size
    if w > 2600:                              # keep OCR time reasonable on 4K
        img = img.resize((2600, int(h * 2600 / w)))
    gray = ImageOps.autocontrast(img.convert("L"))
    out = []
    for variant in (gray, ImageOps.invert(gray)):
        buf = io.BytesIO()
        variant.save(buf, "PNG")
        out.append(_run(["tesseract", "stdin", "stdout", "--psm", "11", "-l", "eng"],
                        timeout=60, inp=buf.getvalue()).decode(errors="replace"))
    return "\n".join(out)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match_characters(text: str, chars: List[Dict]) -> List[Dict]:
    """Find known character names in OCR text. Returns matches best-first."""
    ntext = " " + _norm(text) + " "
    tokens = set(ntext.split())
    found = {}
    for c in chars:
        n = _norm(c["name"])
        if len(n) < 3:
            continue
        if f" {n} " in ntext:
            # short names ('Ben', 'Anna') collide with ordinary words: need >=4 chars
            if len(n) >= 4 or " " in n:
                found[c["slug"]] = (c, 1.0 + len(n) / 100)
            continue
        if " " not in n and len(n) >= 5:     # tolerate OCR typos on single-word names
            m = difflib.get_close_matches(n, tokens, n=1, cutoff=0.86)
            if m:
                found[c["slug"]] = (c, difflib.SequenceMatcher(None, n, m[0]).ratio())
    return [c for c, _ in sorted(found.values(), key=lambda t: -t[1])]


def scan(chars_by_game: Dict[str, List[Dict]], game: Optional[str], source: str) -> Dict:
    """One capture+OCR+match pass. game=None auto-detects from the window."""
    if game is None and source == "window":
        w = find_game_window(None)
        if not w:
            raise CaptureError("no supported game window found")
        game = w["game"]
    img = capture(source, game)
    text = ocr(img)
    if game is None:  # whole-screen with no game chosen: try every game
        res = []
        for k, chars in chars_by_game.items():
            res += [(k, c) for c in match_characters(text, chars)]
        return {"game": res[0][0] if res else None, "matches": [c for _, c in res], "chars": len(text)}
    key = resolve_game(game).key
    return {"game": key, "matches": match_characters(text, chars_by_game.get(key, [])), "chars": len(text)}


# ------------------------------------------------------- artifact reading
def ocr_words(img: Image.Image, invert: bool = False, upscale: float = 1.0) -> List[Dict]:
    """Word boxes via tesseract TSV (positions are mapped back to the original image)."""
    if not shutil.which("tesseract"):
        raise CaptureError("tesseract not found; install it (pacman -S tesseract tesseract-data-eng)")
    gray = ImageOps.autocontrast(img.convert("L"))
    if invert:
        gray = ImageOps.invert(gray)
    if upscale != 1.0:
        gray = gray.resize((int(gray.width * upscale), int(gray.height * upscale)), Image.LANCZOS)
    buf = io.BytesIO()
    gray.save(buf, "PNG")
    raw = _run(["tesseract", "stdin", "stdout", "--psm", "11", "-l", "eng", "tsv"],
               timeout=120, inp=buf.getvalue()).decode(errors="replace")
    words = []
    for row in raw.splitlines()[1:]:
        p = row.split("\t")
        if len(p) != 12 or p[0] != "5" or not p[11].strip():
            continue
        try:
            if float(p[10]) < 0:          # -1 = not a word; low confidence is common for bullet-prefixed
                continue                  # stat lines, and the parser validates every value anyway
            x, y, w, h = (int(float(v) / upscale) for v in p[6:10])
        except ValueError:
            continue
        words.append({"x": x, "y": y, "w": w, "h": h, "text": p[11].strip()})
    return words


def read_artifacts(source: str, game: Optional[str], set_names, img: Optional[Image.Image] = None):
    """Capture the screen (or use `img`) and parse every artifact card visible. Read-only."""
    from . import artifacts as A
    img = img or capture(source, game)
    for invert in (False, True):             # light-on-dark first, then the opposite
        lines = A.words_to_lines(ocr_words(img, invert))
        found = A.parse_artifacts(lines, img.width, img.height, set_names)
        if found:
            return found, img.size
    return [], img.size
