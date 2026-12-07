"""Render a stored character entry as plain text or HTML."""

import html
import re
import time
from typing import Dict, Optional

from .games import resolve_game
from .scraper import pretty_slug


def _nm(names: Dict[str, str], slug: str) -> str:
    return names.get(slug) or pretty_slug(slug)


def _ago(ts) -> str:
    if not ts:
        return "never"
    s = time.time() - ts
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{int(s // n)}{unit} ago"
    return "just now"


def sections(game: str, row: Dict, names: Dict[str, str]):
    """Yield (title, [lines]) blocks. Shared by the text and HTML renderers."""
    g = resolve_game(game)
    d = row.get("data")
    head = [f"{row['name']}  ({g.name})"]
    meta = " · ".join(x for x in (
        (row.get("rarity") or "") and f"{row['rarity']}★" if str(row.get("rarity", "")).isdigit()
        else row.get("rarity") or "", row.get("element") or "", row.get("role") or "") if x)
    if d is None:
        yield "", [*head, meta, "No build data yet. Press 'Update database'."]
        return
    info = d.get("info") or {}
    if g.key == "ww" and d.get("role"):
        meta += f" · {d['role']}"
    if info:
        meta += " · " + " · ".join(str(v) for k, v in info.items()
                                    if k in ("weapon_type", "organization", "title"))
    if d.get("tiers"):
        meta += "   Tier: " + ", ".join(d["tiers"])
    yield "", [*head, meta.strip(" ·")]

    if d.get("stats"):
        yield "Base stats", ["  ".join(f"{k} {v}" for k, v in d["stats"].items())]

    guide = d.get("guide") or {}
    wlabel = {"zzz": "Best W-Engines", "ww": "Best Weapons", "gi": "Most used weapons"}[g.key]
    slabel = {"zzz": "Best Drive Disc sets", "ww": "Best Echo sets", "gi": "Most used artifact sets"}[g.key]
    if d.get("weapons"):
        yield wlabel, [f"{e.get('score', ''):>8}  {e['name']}" + (f" — {e['note']}" if e.get("note") else "")
                       for e in d["weapons"][:8]]
    if d.get("sets"):
        yield slabel, [f"{e.get('score', ''):>8}  {e['name']}" + (f" — {e['note']}" if e.get("note") else "")
                       for e in d["sets"][:8]]
    if d.get("echoes"):
        yield "Main echoes", [e["name"] for e in d["echoes"]]
    if guide.get("main_stats"):
        yield ("Drive Disc main stats" if g.key == "zzz" else "Echo main stats"), \
            [f"{a}: {b}" for a, b in guide["main_stats"]]
    if guide.get("substats"):
        yield "Substat priority", [guide["substats"]]
    if guide.get("endgame"):
        yield "Endgame stat targets", ["  ".join(f"{a} {b}" for a, b in guide["endgame"])]
    if guide.get("skills"):
        yield "Skill priority", [" > ".join(guide["skills"])]
    for n in guide.get("notes", []):
        yield "Note", [n]

    usage = (d.get("usage") or {})
    if usage.get("main_stats"):
        yield "Main stat usage", [f"{slot}: " + ", ".join(f"{e['name']} {e['score']}" for e in v)
                                  for slot, v in usage["main_stats"].items()]
    if usage.get("constellations"):
        yield "Constellation ownership", ["  ".join(f"{e['name']} {e['score']}" for e in usage["constellations"])]
    if usage.get("sample"):
        yield "Source", [f"Enka profile statistics, sample {usage['sample']}, updated {usage.get('updated', '?')}"]

    for t in d.get("teams", [])[:6]:
        parts = []
        for s in t.get("slots", []):
            p = _nm(names, s["main"])
            if s.get("alts"):
                p += " (or " + "/".join(_nm(names, a) for a in s["alts"]) + ")"
            parts.append(p)
        line = " + ".join(parts)
        extra = " ".join(x for x in (t.get("stats"), t.get("note")) if x)
        yield t.get("title") or "Team", [line + (f"   [{extra}]" if extra else "")]


def _short(ln: str, n: int = 170) -> str:
    return ln if len(ln) <= n else ln[:n].rsplit(" ", 1)[0] + "…"


def to_text(game: str, row: Dict, names: Dict[str, str], teammates=None) -> str:
    out = []
    for title, lines in sections(game, row, names):
        if title:
            out.append(f"\n{title}")
        out.extend(("  " if title else "") + _short(ln) for ln in lines if ln)
    if teammates:
        out.append("\nBest teammates")
        for m in teammates:
            why = []
            if m["own_total"]:
                why.append(f"{m['own']}/{m['own_total']} of its teams")
            if m["others"]:
                why.append(f"+{m['others']} other guides")
            out.append(f"  {m['score']:>3}%  {m['name']:<22} {' · '.join(why)}")
    d = row.get("data") or {}
    out.append(f"\nSource: {d.get('url', 'prydwen.gg')}  (scraped {_ago(row.get('build_updated'))})")
    return "\n".join(out)


def to_html(game: str, row: Dict, names: Dict[str, str]) -> str:
    e = html.escape
    out = ['<body style="font-family:sans-serif">']
    for title, lines in sections(game, row, names):
        if not title:
            out.append(f"<h2 style='margin-bottom:2px'>{e(lines[0])}</h2>")
            for ln in lines[1:]:
                if ln:
                    out.append(f"<div style='color:#9aa'>{e(ln)}</div>")
            continue
        out.append(f"<h3 style='margin:14px 0 4px;color:#7fb2ff'>{e(title)}</h3>")
        for ln in lines:
            out.append(f"<div>{_link_team(e(ln), names)}</div>")
    d = row.get("data") or {}
    if d.get("url"):
        out.append(f"<p style='color:#788'>Source: <a href='{e(d['url'])}'>{e(d['url'])}</a> · "
                   f"scraped {_ago(row.get('build_updated'))}</p>")
    out.append("</body>")
    return "\n".join(out)


def _link_team(line: str, names: Dict[str, str]) -> str:
    """Make character names inside a line clickable (char:<slug>)."""
    if "+" not in line:
        return line
    for slug, name in sorted(names.items(), key=lambda kv: -len(kv[1])):
        esc = html.escape(name)
        if esc in line:
            line = line.replace(esc, f"\x00{slug}\x01{esc}\x02")
    return re.sub(r"\x00([^\x01]+)\x01([^\x02]*)\x02", r"<a href='char:\1'>\2</a>", line)
