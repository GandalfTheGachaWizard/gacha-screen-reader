"""Supported games and alias resolution."""

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class Game:
    key: str                 # short key used everywhere (db, CLI)
    name: str                # display name
    path: str                # path segment on prydwen.gg
    aliases: Tuple[str, ...]
    window_hints: Tuple[str, ...]  # substrings of hyprland class/title


GAMES = {
    "zzz": Game("zzz", "Zenless Zone Zero", "zenless",
                ("zzz", "zenless", "zenless-zone-zero", "zenlesszonezero"),
                ("zenless", "zenlesszonezero", "zzz")),
    "ww": Game("ww", "Wuthering Waves", "wuthering-waves",
               ("ww", "wuwa", "wuthering", "wuthering-waves", "wutheringwaves"),
               ("wuthering", "wutheringwaves", "client-win64-shipping")),
    "gi": Game("gi", "Genshin Impact", "genshin-impact",
               ("gi", "genshin", "genshin-impact", "genshinimpact"),
               ("genshin", "genshinimpact", "yuanshen")),
}


def resolve_game(name: str) -> Game:
    """Map any alias (zzz, zenless, ww, wuwa, gi, genshin...) to a Game."""
    n = (name or "").strip().lower()
    for g in GAMES.values():
        if n == g.key or n in g.aliases:
            return g
    raise ValueError(
        f"Unknown game '{name}'. Use one of: "
        + ", ".join(f"{g.key} ({g.name})" for g in GAMES.values()))
