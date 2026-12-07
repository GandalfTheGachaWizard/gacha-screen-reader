# Contributing

Thanks for helping. The project is small, plain Python, and has one hard rule: **it stays read-only**. It may take screenshots and run OCR; it must never touch the game process, memory, input, or network traffic. `python3 main.py safety` enforces this (command allow-list in `screen._run` plus an AST scan), and CI runs it. A change that needs to loosen it will not be accepted.

## Setup
    git clone <your fork> && cd gacha-screen-reader
    ./install.sh --venv          # or: pip install -r requirements.txt
    python3 -m unittest discover -s tests
    python3 main.py safety

System tools: `grim`, `tesseract` (+ English data). Game-window capture needs Hyprland; everything else (calculators, parsers, tests, GUI) runs anywhere.

## Layout
| path | what |
|---|---|
| `gacha_screen_reader/panel.py` | OCR readers for the item detail panel (Genshin, ZZZ, WW) and resolution handling |
| `gacha_screen_reader/multigame.py`, `artifacts.py` | stat tables, roll counting, ratings |
| `gacha_screen_reader/calc.py` | ZZZ / WW build calculator (guide parsing + set-aware solver); Genshin's is in `artifacts.py` |
| `gacha_screen_reader/gui*.py` | PyQt6 interface |
| `gacha_screen_reader/scraper.py`, `catalog.py`, `game8.py` | data scraping into the local SQLite database |
| `scripts/resolution_check.py` | re-reads a screenshot at other resolutions; reads must be identical |
| `scripts/screenshots.py` | regenerates `docs/screenshots` |

## Good first contributions
- **Calibrate a layout**: ZZZ Drive Discs have never been checked against a live screen. Run `gacha-reader inventory scan --game zzz --debug` with a disc open and send the debug output + a screenshot (blur nothing important; no account ID is read or needed).
- **Other resolutions / aspect ratios**: run `gacha-reader calibrate <game>` and report the panel box that works for you.
- **Other compositors / X11** capture backends (`screen.py`).
- More games: add a stat table in `multigame.py` and a reader in `panel.py`.

## Pull requests
- Add or update a test in `tests/` for parser / solver changes. OCR changes: include the `resolution_check.py` result.
- Keep screenshots of your own accounts out of the repo unless you are fine with them being public.
- One topic per PR; match the surrounding style.
