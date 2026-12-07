#!/usr/bin/env python3
"""Gacha Screen Reader (Zenless Zone Zero, Wuthering Waves, Genshin Impact).

  main.py                      open the GUI
  main.py update [game|all]    scrape prydwen.gg live into the local database
  main.py list <game>          list characters
  main.py lookup <game> <name> show build + teams
  main.py scan [game]          read the screen once and show detected characters
  main.py monitor [game]       keep scanning until Ctrl+C
  main.py safety               show + verify the read-only guarantees
  main.py doctor               check dependencies / setup on this machine
  main.py calibrate [game]     show / adjust where the item panel is looked for
  main.py inventory scan|list|stats|add|rm   artifact / drive disc / echo inventory (--game gi|zzz|ww)
  main.py calc <character> [--game gi|zzz|ww]   best loadout from your inventory
Games: zzz, ww, gi (aliases: zenless, wuwa, genshin, ...)
"""

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gacha_screen_reader.database import Database  # noqa: E402
from gacha_screen_reader.formatting import to_text  # noqa: E402
from gacha_screen_reader.games import GAMES, resolve_game  # noqa: E402
from gacha_screen_reader import screen, artifacts as A  # noqa: E402


def cmd_update(args):
    db = Database()
    keys = list(GAMES) if args.game in (None, "all") else [resolve_game(args.game).key]
    last = [0.0]

    def progress(done, total, msg):
        if done in (0, total) or time.time() - last[0] > 0.5:
            last[0] = time.time()
            print(f"\r\033[K{msg}", end="", flush=True)

    for k in keys:
        r = db.update_game(k, progress)
        print(f"\r\033[K{GAMES[k].name}: {r['ok']}/{r['total']} characters updated")
        for slug, err in r["failed"]:
            print(f"  failed {slug}: {err}")


def _need_data(db, game):
    if not db.counts(game)["total"]:
        sys.exit(f"No data for {resolve_game(game).name}. Run: main.py update {game}")


def cmd_list(args):
    db = Database()
    _need_data(db, args.game)
    for c in db.characters(args.game):
        print(f"{c['name']:<26} {c['rarity'] or '':<3} {c['element'] or '':<10} {c['role'] or ''}")


def cmd_lookup(args):
    db = Database()
    _need_data(db, args.game)
    q = " ".join(args.name)
    row = db.find(args.game, q)
    if not row:
        sug = db.suggest(args.game, q)
        sys.exit(f"No character '{q}' in {resolve_game(args.game).name}."
                 + (f" Did you mean: {', '.join(sug)}?" if sug else ""))
    print(to_text(args.game, row, db.names(args.game), db.best_teammates(args.game, row["slug"], 8)))


def _parse_sub(text):
    from gacha_screen_reader import artifacts as A
    name, _, val = text.partition("=")
    name = name.strip()
    if name not in A.SUBSTATS:
        sys.exit(f"Unknown substat '{name}'. Use one of: {', '.join(A.SUBSTATS)}")
    return [name, float(val)]


def cmd_inventory(args):
    if getattr(args, "notify", False) and args.action == "scan":
        return _scan_notify(args)
    return _cmd_inventory(args)


def _scan_notify(args):
    """Hotkey entry point: scan the artifact on screen, report only via a notification."""
    from gacha_screen_reader import inventory as inv, multigame as M, screen
    db = Database()
    try:
        game = args.game
        if game == "gi" and not (args.source == "screen"):
            w = screen.find_game_window(None)       # hotkey: pick whichever supported game is open
            game = w["game"] if w and w.get("game") else game
        res = (inv.scan_inventory(db, args.source, save=True) if game == "gi"
               else inv.scan_panel(db, game, args.source, save=True))
    except Exception as e:
        return screen.notify("Scan failed", str(e)[:200])
    if not res["cards"]:
        return screen.notify("No artifact found", res.get("skipped") or "Select an artifact in game and press the hotkey again.")
    c = res["cards"][0]
    from gacha_screen_reader import artifacts as A
    main = f"{A.disp(c['main_stat'])} {A.fmt(c['main_stat'], c['main_value'])}" if game == "gi" else \
        f"{M.disp(game, c['main_stat'])} {M.fmt(game, c['main_stat'], c['main_value'])}"
    body = f"{c.get('set_name') or '?'} +{c['level']}  {main}"
    if c["issues"]:
        body += "\n" + "; ".join(c["issues"][:2])
    screen.notify({"new": "Saved", "duplicate": "Already saved"}.get(c["status"], "Needs review: open the app"), body)


def _cmd_inventory(args):
    from gacha_screen_reader import artifacts as A, inventory as inv
    db = Database()
    act = args.action
    if args.game != "gi":
        return _inventory_other(args, db)
    if act == "scan":
        if not db.catalog("gi", "artifact_set"):
            print("Note: no artifact-set catalog yet (run 'update gi') so sets can't be recognised.")
        res = inv.scan_inventory(db, args.source, save=not args.no_save)
        if not res["cards"]:
            print(f"No artifact cards found on screen ({res['size'][0]}x{res['size'][1]}). Open an artifact "
                  "detail panel in the game (Backpack > Artifacts or the character's Artifacts tab) and retry.")
            if args.debug:
                words = screen.ocr_words(screen.capture(args.source, "gi"))
                anchors = [l.text for l in A.words_to_lines(words) if A.match_slot(l.text)]
                print(f"debug: {len(words)} words read; slot names recognised: {anchors or 'none'}")
        for c in res["cards"]:
            r = A.rate(c, A.generic_profile())
            print(f"[{c['status']}]" + (f" id {c['id']}" if c["id"] else ""))
            print(inv.artifact_text(c, r))
            for i in c["issues"]:
                print(f"   ! {i}")
            if c["older"]:
                print(f"   ? may be a levelled-up copy of #{c['older']['id']} (+{c['older']['level']})")
        return
    if act == "list":
        arts = db.artifacts("gi")
        prof = (inv.find_profile(db, args.character)[1] if args.character else A.generic_profile())
        if not arts:
            print("Inventory is empty. Use 'inventory scan' with an artifact panel open, or 'inventory add'.")
        rated = sorted(((A.rate(a, prof), a) for a in arts), key=lambda t: -t[0]["proj_pct"])
        print(f"{len(arts)} artifacts, rated for: {prof.name}")
        for r, a in rated:
            print(f"#{a['id']:<4}" + inv.artifact_text(a, r).replace("\n", "\n     "))
        return
    if act == "stats":
        obs = inv.observed_ranges(db.artifacts("gi"))

        def num(v):
            return "" if v is None else (f"{v:,.0f}" if v >= 100 else f"{v:.2f}")
        print(f"{'stat':<18}{'roll min':>10}{'roll max':>10}{'max @+20':>10}  {'main min':>9}{'main max':>9}   in your inventory")
        for row in A.stat_table():
            s = row["stat"]
            o = obs.get(s)
            mm = (lambda v: "" if v is None else A.fmt(s, v))
            print(f"{A.disp(s):<18}{num(row['roll_min']):>10}{num(row['roll_max']):>10}{num(row['max_total']):>10}  "
                  f"{mm(row['main_min']):>9}{mm(row['main_max']):>9}   "
                  + (f"{A.fmt(s, o[0])} to {A.fmt(s, o[1])} (n={o[2]})" if o else ""))
        print("Per single roll of a 5-star artifact (displayed values are rounded in game). "
              "'max @+20' = 1 initial + 5 upgrade rolls, all at max.")
        return
    if act == "rm":
        db.delete_artifact(args.id)
        print(f"removed #{args.id}")
        return
    if act == "add":
        slot = A.SHORT_TO_SLOT.get(args.slot.capitalize()) or args.slot
        if slot not in A.SLOTS:
            sys.exit(f"slot must be one of {', '.join(A.SLOT_SHORT.values())}")
        subs = [_parse_sub(s) for s in args.sub]
        art = {"slot": slot, "set_name": args.set or "", "rarity": args.rarity, "level": args.level,
               "main_stat": args.main, "main_value": args.value, "subs": subs}
        bad = [f"{s} {v} is not a possible roll" for s, v in subs if not A.roll_count(s, v, args.rarity)[1]]
        for b in bad:
            print("warning:", b)
        i, status = db.add_artifact(art, source="manual")
        print(f"{status} #{i}")


def _inventory_other(args, db):
    """Inventory for ZZZ Drive Discs / WW Echoes (generic rating; no per-character calculator yet)."""
    from gacha_screen_reader import inventory as inv, multigame as M
    g = args.game
    act = args.action
    if act == "scan":
        res = inv.scan_panel(db, g, args.source, save=not args.no_save, debug=args.debug)
        if res["skipped"] or not res["cards"]:
            print(res["skipped"] or f"No {M.ITEM_NAMES[g]} panel found. Open one in game and retry.")
        if args.debug and res["debug"]:
            print("debug:", res["debug"])
        for c in res["cards"]:
            print(f"[{c['status']}]" + (f" id {c['id']}" if c["id"] else ""))
            print(inv.item_text(g, c, M.rate(g, c)))
            for i in c["issues"]:
                print(f"   ! {i}")
            if c["older"]:
                print(f"   ? may be a levelled-up copy of #{c['older']['id']} (+{c['older']['level']})")
    elif act == "list":
        items = db.artifacts(g)
        if not items:
            print(f"No {M.ITEM_PLURAL[g]} saved yet.")
        rated = sorted(((M.rate(g, a), a) for a in items), key=lambda t: -t[0]["pct"])
        print(f"{len(items)} {M.ITEM_PLURAL[g]}")
        for r, a in rated:
            print(f"#{a['id']:<4}" + inv.item_text(g, a, r).replace("\n", "\n     "))
    elif act == "stats":
        obs = M.observed(db.artifacts(g))
        print(f"{'stat':<22}{'roll min':>9}{'roll max':>9}   in your inventory")
        for row in M.stat_table(g):
            s = row["stat"]
            o = obs.get(s)
            print(f"{M.disp(g, s):<22}{row.get('roll_min') or '':>9}{row.get('roll_max') or '':>9}   "
                  + (f"{M.fmt(g, s, o[0])} to {M.fmt(g, s, o[1])} (n={o[2]})" if o else ""))
    elif act == "rm":
        db.delete_artifact(args.id)
        print(f"removed #{args.id}")
    elif act == "add":
        sys.exit("Manual add is only supported for Genshin; use 'inventory scan --game %s'." % g)


def _calc_other(args, db):
    """Build calculator for ZZZ Drive Discs / WW Echoes (Prydwen guide data + the saved inventory)."""
    from gacha_screen_reader import calc, inventory as inv, multigame as M
    g = args.game
    row = db.find(g, " ".join(args.character))
    if not row or not row.get("data"):
        sys.exit(f"Unknown {GAMES[g].name} character (or no data). Run 'update {g}' first.")
    prof = calc.profile_for(g, row, db.set_names(g))
    print(f"Build calculator for {row['name']} ({GAMES[g].name})")
    print("  weights: " + ", ".join(f"{M.disp(g, s)} {w:.2f}" for s, w in sorted(prof.weights.items(), key=lambda kv: -kv[1]) if w))
    for slot, prefs in prof.main_prefs.items():
        print(f"  {M.slot_short(g, slot)} main: " + ", ".join(f"{M.disp(g, s)} {int(round(100 * v))}%"
              for s, v in sorted(prefs.items(), key=lambda kv: -kv[1])))
    for n in prof.notes:
        print("  " + n)
    items = db.artifacts(g)
    if not items:
        sys.exit(f"Inventory is empty; scan {M.ITEM_PLURAL[g]} first.")
    builds = calc.best_builds(g, items, prof)
    for i, b in enumerate(builds, 1):
        act = ", ".join(f"{n} x{c}" for n, c in b["sets"].items() if c >= 2) or "no set bonus"
        print(f"\n#{i}  target: {b['config']}   active: {act}   total {b['total']}"
              + (f"   ({b['empty']} slot(s) empty)" if b["empty"] else ""))
        for p_, r in zip(b["pieces"], b["ratings"]):
            print("   #%-4d" % p_["id"] + inv.item_text(g, p_, r).split("\n")[0])
        print("   totals: " + "  ".join(f"{M.disp(g, s)} {M.fmt(g, s, v)}" for s, v in sorted(b["totals"].items())
                                       if prof.weights.get(s, 0) or s in (b["pieces"][0]["main_stat"],)))
    if not builds:
        print("No build could be formed from the saved items.")


def cmd_calc(args):
    from gacha_screen_reader import artifacts as A, inventory as inv
    db = Database()
    if args.game != "gi":
        return _calc_other(args, db)
    hit = inv.find_profile(db, " ".join(args.character))
    if not hit:
        sys.exit("Unknown Genshin character (or no data). Run 'update gi' first.")
    row, prof = hit
    arts = db.artifacts("gi")
    print(f"Build calculator for {row['name']}")
    print("  weights: " + ", ".join(f"{A.disp(s)} {w:.2f}" for s, w in prof.weights.items() if w))
    for n in prof.notes:
        print("  " + n)
    if not arts:
        sys.exit("Inventory is empty; scan or add artifacts first.")
    builds = A.best_builds(arts, prof, use_projected=args.projected)
    sets_info = {c["name"]: c["data"].get("bonuses", {}) for c in db.catalog("gi", "artifact_set")}
    for i, b in enumerate(builds, 1):
        act = ", ".join(f"{n} x{c}" for n, c in b["sets"].items() if c >= 2) or "no set bonus"
        print(f"\n#{i}  target: {b['config']}   active: {act}   total {b['total']}")
        for p, r in zip(b["pieces"], b["ratings"]):
            print("   #%-4d" % p["id"] + inv.artifact_text(p, r).split("\n")[0])
        for name, cnt in b["sets"].items():
            for k in ("2", "4"):
                if cnt >= int(k) and sets_info.get(name, {}).get(k):
                    print(f"   {name} {k}pc: {sets_info[name][k][:110]}")
        t = b["totals"]
        print("   totals: " + "  ".join(f"{A.disp(s)} {A.fmt(s, v)}" for s, v in sorted(t.items(), key=lambda kv: kv[0])))
    if len(builds) and len(arts) < 5:
        print("\nNote: fewer than 5 artifacts saved, builds are incomplete.")


def cmd_doctor(_args):
    """Health check: everything the app needs on this machine, with the fix for each missing piece."""
    import importlib
    import shutil
    ok_all = True

    def line(ok, name, detail="", required=True):
        nonlocal ok_all
        mark = "ok  " if ok else ("FAIL" if required else "warn")
        ok_all &= ok or not required
        print(f"  [{mark}] {name}" + (f": {detail}" if detail else ""))

    print(f"Gacha Screen Reader health check (python {sys.version.split()[0]})")
    line(sys.version_info >= (3, 10), "Python 3.10+", sys.version.split()[0])
    for mod, pkg in (("PyQt6.QtWidgets", "PyQt6"), ("requests", "requests"), ("bs4", "beautifulsoup4"), ("lxml", "lxml"),
                     ("PIL", "Pillow"), ("numpy", "numpy"), ("cv2", "opencv-python-headless")):
        try:
            importlib.import_module(mod)
            line(True, pkg)
        except Exception as e:
            line(False, pkg, f"{type(e).__name__}: {e}  -> ./install.sh (or pip install -r requirements.txt)")
    line(bool(shutil.which("grim")), "grim (screenshots)", "" if shutil.which("grim") else "install grim")
    tess = shutil.which("tesseract")
    langs = ""
    if tess:
        try:
            langs = screen._run(["tesseract", "--list-langs"]).decode(errors="replace")
        except Exception:
            pass
    line(bool(tess), "tesseract (OCR)", "" if tess else "install tesseract")
    line("eng" in langs.split(), "tesseract English data", "" if "eng" in langs.split() else "install tesseract-data-eng / tesseract-ocr-eng")
    hypr = bool(shutil.which("hyprctl"))
    line(hypr, "Hyprland (hyprctl)", "game-window capture + hotkey" if hypr else "not found: only --source screen works", required=False)
    line(bool(shutil.which("notify-send")), "notify-send", "" if shutil.which("notify-send") else "no scan notifications", required=False)
    line(bool(os.environ.get("WAYLAND_DISPLAY")), "Wayland session", os.environ.get("WAYLAND_DISPLAY", "WAYLAND_DISPLAY not set"), required=False)
    try:
        db = Database()
        counts = {g: len(db.characters(g)) for g in GAMES}
        line(any(counts.values()), "game data", ", ".join(f"{g}: {n}" for g, n in counts.items()) if any(counts.values())
             else "empty: press 'Update database' or run `gacha-reader update all`", required=False)
        inv = {g: len(db.artifacts(g)) for g in GAMES}
        print("        inventory: " + ", ".join(f"{g} {n}" for g, n in inv.items()))
    except Exception as e:
        line(False, "database", str(e))
    if hypr:
        try:
            w = screen.find_game_window(None)
            print("        game window: " + (f"{w['game']} {w['size'][0]}x{w['size'][1]}" if w else "none running"))
        except Exception:
            print("        game window: none running")
    print("Everything required is present." if ok_all else "Something required is missing: see the FAIL lines above.")
    sys.exit(0 if ok_all else 1)


def cmd_calibrate(args):
    """Show where the reader looks for the item panel on this display, and let the user move it."""
    import json
    from PIL import ImageDraw
    from gacha_screen_reader import panel as P
    cfgdir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "gacha-screen-reader"
    cfg_file = cfgdir / "layout.json"
    cfg = json.loads(cfg_file.read_text()) if cfg_file.exists() else {}
    if args.reset:
        cfg_file.unlink(missing_ok=True)
        return print("Calibration cleared: built-in geometry (scales with the game's height) is used again.")
    if args.set:
        key, _, vals = args.set.partition("=")
        nums = [float(x) for x in vals.split(",")]
        if key not in ("gi", "zzz", "ww_A", "ww_B") or len(nums) != 4 or not all(0 <= n <= 1 for n in nums):
            sys.exit("usage: calibrate --set KEY=x0,y0,x1,y1   (KEY: gi, zzz, ww_A, ww_B; fractions 0..1 of the game frame)")
        cfg[key] = nums
        cfgdir.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(cfg, indent=1))
        print(f"saved {key} = {nums} in {cfg_file}")
    game = resolve_game(args.game).key if args.game else (screen.find_game_window(None) or {}).get("game")
    if not game:
        sys.exit("error: no supported game window found; start the game or pass a game")
    raw = screen.capture(args.source, game)
    img = P.trim_bars(raw)
    W, H = img.size
    print(f"capture {raw.size[0]}x{raw.size[1]}" + (f", game frame {W}x{H} after removing black bars" if img.size != raw.size else ""))
    draw = ImageDraw.Draw(img)
    boxes = {"gi": [("gi", P.panel_box("gi", img.size))],
             "zzz": [("zzz", P.panel_box("zzz", img.size))],
             "ww": [(f"ww_{l}", P._ww_box(c, l, W, H)) for l, c in P.WW_LAYOUTS.items()]}[game]
    for (name, b), col in zip(boxes, ("#ff5555", "#55aaff")):
        draw.rectangle(b, outline=col, width=max(3, H // 300))
        draw.text((b[0] + 8, b[1] + 8), name, fill=col)
        print(f"  {name}: x {b[0] / W:.3f}-{b[2] / W:.3f}  y {b[1] / H:.3f}-{b[3] / H:.3f}"
              + ("   (user calibration)" if P.layout_override(name) else ""))
    out = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "gacha-screen-reader" / "calibrate.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"annotated screenshot: {out}\nIf the box misses the item panel, move it with e.g.\n"
          f"  gacha-reader calibrate --set {boxes[0][0]}=0.62,0.09,1.0,0.97   (and --reset to undo)")


def cmd_safety(_args):
    """Show, and verify, that the app is read-only with respect to the game."""
    import re
    from gacha_screen_reader import screen
    print("External programs the app is allowed to run (enforced in code):")
    for prog, subs in screen.ALLOWED_COMMANDS.items():
        print(f"  {prog} {' | '.join(sorted(subs)) if subs else ''}")
    print("\nSelf-test: attempts that must be refused")
    ok = True
    for bad in (["hyprctl", "dispatch", "exec", "x"], ["hyprctl", "keyword", "a", "b"],
                ["xdotool", "key", "a"], ["ydotool", "click", "1"], ["gdb", "-p", "1"], ["sh", "-c", "id"]):
        try:
            screen._run(bad)
            print(f"  NOT BLOCKED: {' '.join(bad)}")
            ok = False
        except screen.CaptureError as e:
            print(f"  blocked: {' '.join(bad)}")
    print("\nSource scan (AST: imports and calls, not comments or text):")
    import ast
    banned_mods = {"ctypes", "pynput", "pyautogui", "Xlib", "evdev", "uinput", "keyboard", "mouse",
                   "ptrace", "frida", "pymem", "psutil"}
    banned_calls = {"os.kill", "os.system", "os.popen", "os.ptrace", "os.putenv"}
    root = Path(__file__).resolve().parent / "gacha_screen_reader"
    hits = []
    for f in sorted(list(root.glob("*.py")) + [Path(__file__)]):
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod in banned_mods:
                    hits.append(f"{f.name}:{node.lineno}: imports {mod}")
                if mod == "subprocess" and f.name != "screen.py":
                    hits.append(f"{f.name}:{node.lineno}: subprocess outside screen.py")
            if isinstance(node, ast.Call):
                fn = node.func
                name = f"{fn.value.id}.{fn.attr}" if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) else ""
                if name in banned_calls:
                    hits.append(f"{f.name}:{node.lineno}: calls {name}")
            if (f.name != "main.py" and isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value.startswith("/proc/")):
                hits.append(f"{f.name}:{node.lineno}: touches {node.value}")
    for h in hits:
        print("  FOUND", h)
    print("  clean: no process, memory, input or injection APIs" if not hits else "")
    hosts = sorted({h for f in root.glob("*.py") for h in re.findall(r"https?://([a-z0-9.-]+)", f.read_text())})
    print("Network hosts referenced:", ", ".join(h for h in hosts if "." in h))
    print("\nResult:", "read-only (screenshots + OCR only)" if ok and not hits else "REVIEW NEEDED")


def _scan_once(args):
    from gacha_screen_reader import screen
    db = Database()
    chars = {k: db.characters(k) for k in GAMES}
    game = resolve_game(args.game).key if args.game else None
    return db, screen.scan(chars, game, args.source)


def cmd_scan(args):
    db, res = _scan_once(args)
    if not res["matches"]:
        print(f"No known characters detected ({res['chars']} chars of text read)")
        return
    print(f"Detected in {GAMES[res['game']].name if res['game'] else '?'}: "
          + ", ".join(c["name"] for c in res["matches"]))
    row = db.get(res["game"], res["matches"][0]["slug"])
    print(to_text(res["game"], row, db.names(res["game"])))


def cmd_monitor(args):
    seen = None
    print("Monitoring… Ctrl+C to stop")
    try:
        while True:
            try:
                db, res = _scan_once(args)
                if res["matches"]:
                    top = res["matches"][0]
                    if (res["game"], top["slug"]) != seen:
                        seen = (res["game"], top["slug"])
                        print("\n" + "=" * 60)
                        print(to_text(res["game"], db.get(res["game"], top["slug"]), db.names(res["game"])))
            except Exception as e:
                print(f"scan: {e}")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("gui")
    u = sub.add_parser("update")
    u.add_argument("game", nargs="?")
    u.set_defaults(fn=cmd_update)
    ls = sub.add_parser("list")
    ls.add_argument("game")
    ls.set_defaults(fn=cmd_list)
    lk = sub.add_parser("lookup")
    lk.add_argument("game")
    lk.add_argument("name", nargs="+")
    lk.set_defaults(fn=cmd_lookup)
    sub.add_parser("safety").set_defaults(fn=cmd_safety)
    sub.add_parser("doctor", help="check dependencies and setup on this machine").set_defaults(fn=cmd_doctor)
    cal = sub.add_parser("calibrate", help="show / adjust where the item panel is looked for on this display")
    cal.add_argument("game", nargs="?")
    cal.add_argument("--source", choices=["window", "screen"], default="window")
    cal.add_argument("--set", help="KEY=x0,y0,x1,y1 (fractions): gi, zzz, ww_A, ww_B")
    cal.add_argument("--reset", action="store_true")
    cal.set_defaults(fn=cmd_calibrate)
    iv = sub.add_parser("inventory", help="artifact / drive disc / echo inventory")
    iv.add_argument("action", choices=["scan", "list", "stats", "rm", "add"])
    iv.add_argument("id", nargs="?", type=int)
    iv.add_argument("--game", choices=["gi", "zzz", "ww"], default="gi", help="gi artifacts, zzz drive discs, ww echoes")
    iv.add_argument("--source", choices=["window", "screen"], default="window")
    iv.add_argument("--notify", action="store_true", help="show the result as a desktop notification (for hotkeys)")
    iv.add_argument("--no-save", action="store_true")
    iv.add_argument("--debug", action="store_true")
    iv.add_argument("--character", help="rate artifacts for this character")
    iv.add_argument("--slot"); iv.add_argument("--set"); iv.add_argument("--main"); iv.add_argument("--value", type=float)
    iv.add_argument("--level", type=int, default=20); iv.add_argument("--rarity", type=int, default=5)
    iv.add_argument("--sub", action="append", default=[], help='e.g. --sub "CRIT Rate%%=3.9"')
    iv.set_defaults(fn=cmd_inventory)
    cc = sub.add_parser("calc", help="best loadout (artifacts / drive discs / echoes) for a character")
    cc.add_argument("character", nargs="+")
    cc.add_argument("--game", choices=["gi", "zzz", "ww"], default="gi")
    cc.add_argument("--projected", action="store_true", help="value upgrade potential, not just current rolls")
    cc.set_defaults(fn=cmd_calc)
    for name, fn in (("scan", cmd_scan), ("monitor", cmd_monitor)):
        s = sub.add_parser(name)
        s.add_argument("game", nargs="?")
        s.add_argument("--source", choices=["window", "screen"], default="window")
        s.add_argument("--interval", type=float, default=5)
        s.set_defaults(fn=fn)
    args = p.parse_args()
    if args.cmd in (None, "gui"):
        from gacha_screen_reader.gui import run_gui
        sys.exit(run_gui())
    try:
        args.fn(args)
    except screen.CaptureError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
