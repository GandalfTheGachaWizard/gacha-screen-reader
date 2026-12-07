"""Global "scan artifact" hotkey: a keybind in the user's own Hyprland file that runs the CLI scan.

This only writes a marked block into ~/.config/hypr/user.lua (the user-owned override file Hyprland
loads last; it auto-reloads on save). The app never sends keys or input anywhere; the compositor runs
`gacha-reader inventory scan --notify` when you press the combination.
"""

import re
import shutil
from pathlib import Path
from typing import Optional

USER_LUA = Path.home() / ".config/hypr/user.lua"
BEGIN = "-- gacha-reader hotkey begin (managed by Gacha Screen Reader)"
END = "-- gacha-reader hotkey end"
_BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.S)

_MODS = {"ctrl": "CTRL", "shift": "SHIFT", "alt": "ALT", "meta": "SUPER", "super": "SUPER", "win": "SUPER"}
_KEYS = {"return": "RETURN", "enter": "RETURN", "esc": "ESCAPE", "escape": "ESCAPE", "space": "SPACE",
         "tab": "TAB", "backspace": "BACKSPACE", "del": "DELETE", "ins": "INSERT", "pgup": "PRIOR",
         "pgdown": "NEXT", "home": "HOME", "end": "END", "left": "LEFT", "right": "RIGHT", "up": "UP",
         "down": "DOWN", "print": "PRINT", "pause": "PAUSE", "-": "minus", "=": "equal", ",": "comma",
         ".": "period", "/": "slash", ";": "semicolon", "'": "apostrophe", "[": "bracketleft",
         "]": "bracketright", "\\": "backslash", "`": "grave"}


def to_hypr(seq: str) -> Optional[str]:
    """Qt portable text ('Ctrl+Shift+F9', 'F9', 'Meta+X') -> Hyprland bind string ('CTRL + SHIFT + F9')."""
    seq = (seq or "").strip()
    if not seq:
        return None
    parts = [p.strip() for p in re.split(r"\+(?!$)", seq) if p.strip()]
    if seq.endswith("++"):
        parts = parts[:-1] + ["+"]
    key = parts[-1]
    mods = []
    for m in parts[:-1]:
        mm = _MODS.get(m.lower())
        if not mm:
            return None
        if mm not in mods:
            mods.append(mm)
    k = _KEYS.get(key.lower(), key.upper() if len(key) == 1 or re.fullmatch(r"F\d{1,2}", key, re.I) else key)
    if key == "+":
        k = "plus"
    return " + ".join(mods + [k])


def command() -> str:
    exe = shutil.which("gacha-reader") or str(Path.home() / ".local/bin/gacha-reader")
    return f"{exe} inventory scan --notify"


def current() -> Optional[str]:
    """The Hyprland combo currently bound, or None."""
    try:
        txt = USER_LUA.read_text()
    except OSError:
        return None
    m = _BLOCK.search(txt)
    if not m:
        return None
    b = re.search(r'hl\.bind\("([^"]+)"', m.group(0))
    return b.group(1) if b else None


def set_binding(seq: str) -> str:
    """Bind `seq` (Qt text) to the scan; returns the Hyprland combo. Raises ValueError if unusable."""
    combo = to_hypr(seq)
    if not combo:
        raise ValueError(f"can't use '{seq}' as a global shortcut")
    block = f'{BEGIN}\nhl.bind("{combo}", hl.dsp.exec_cmd("{command()}"))\n{END}\n'
    USER_LUA.parent.mkdir(parents=True, exist_ok=True)
    txt = USER_LUA.read_text() if USER_LUA.exists() else ""
    txt = _BLOCK.sub("", txt).rstrip("\n")
    USER_LUA.write_text((txt + "\n\n" if txt else "") + block)
    return combo


def clear_binding() -> bool:
    if not USER_LUA.exists():
        return False
    txt = USER_LUA.read_text()
    new = _BLOCK.sub("", txt).rstrip("\n") + "\n"
    if new == txt:
        return False
    USER_LUA.write_text(new)
    return True
