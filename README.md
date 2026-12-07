# Gacha Screen Reader

Read your game screen, keep an inventory of your gear and get the best build out of it. For **Genshin Impact**, **Zenless Zone Zero** and **Wuthering Waves**.

![license](https://img.shields.io/badge/license-MIT-blue) ![python](https://img.shields.io/badge/python-3.10%2B-blue) ![read-only](https://img.shields.io/badge/game%20access-read--only%20(screenshots%20%2B%20OCR)-brightgreen)

![Characters](docs/screenshots/characters.png)

- **Characters**: portraits, stats, builds and *best teammates / teams*, scraped live from [prydwen.gg](https://www.prydwen.gg) (all three games) and [game8.co](https://game8.co) (Genshin teams). No API keys.
- **Inventory**: open an item in game, press a button (or a hotkey): artifacts, Drive Discs and Echoes are read from the screen and saved. Set, level, main stat and substats, with roll counts, roll quality, CRIT value and a rating.
- **Build calculator**: picks the best loadout *from the items you actually own*, for every recommended set, using the character's guide (substat priority, main stats per slot, target sets).
- **Any resolution**: nothing is tied to one screen size; letterboxed or windowed games work too.
- **Read-only**: screenshots and OCR only. It never touches the game process, memory, input or network traffic, and it can prove that (`gacha-reader safety`).

| Inventory (Wuthering Waves echoes) | Build calculator (Wuthering Waves) |
|---|---|
| ![](docs/screenshots/inventory-ww.png) | ![](docs/screenshots/calculator-ww.png) |

## Status

| | Characters / teams | Item reader | Calculator |
|---|---|---|---|
| Genshin Impact | yes | verified live | yes |
| Wuthering Waves | yes | verified live (both echo windows) | yes |
| Zenless Zone Zero | yes | **not yet verified on a live screen** | yes (inventory entered by hand or scanned) |

Item panel geometry was calibrated on a 3440x1440 capture and is checked at 720p-2160p and in 16:9 / 4:3 letterbox canvases by re-reading saved screenshots. A different aspect ratio with a different UI placement may need `gacha-reader calibrate` (below). Window capture and the hotkey need **Hyprland**; elsewhere only whole-screen capture works. Reports and calibrations are very welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Install

### 1. One command (recommended)
    git clone https://github.com/GandalfTheGachaWizard/gacha-screen-reader
    cd gacha-screen-reader
    ./install.sh

`install.sh` does everything and asks before using `sudo`:
- installs the **system packages** that are missing, with your package manager (pacman, apt, dnf or zypper): `grim`, `tesseract` + English data, `libnotify`, Python 3.10+ with venv and pip, and on Debian / Ubuntu / Fedora the Qt runtime libraries;
- installs the **Python packages** from [requirements.txt](requirements.txt) (PyQt6, requests, beautifulsoup4, lxml, Pillow, numpy, OpenCV) into a private `.venv`, or uses your system Python if it already has them all;
- links `~/.local/bin/gacha-reader`, adds an app-menu entry, and finishes with a health check (`gacha-reader doctor`).

| option | |
|---|---|
| `--yes` | no questions (scripts / CI) |
| `--dry-run` | print what would be installed, change nothing |
| `--no-system` | never touch system packages, just report them |
| `--venv` / `--system` | force a private `.venv` / the system Python |
| `--check` | only run the health check |
| `--uninstall` | remove launcher and menu entry (your data stays) |

It is safe to rerun, e.g. after moving the folder. Hyprland itself is not installed for you (see below).

### 2. By hand
| distro | system packages |
|---|---|
| Arch / CachyOS | `sudo pacman -S --needed python python-pip grim tesseract tesseract-data-eng libnotify` |
| Debian / Ubuntu | `sudo apt install python3 python3-venv python3-pip grim tesseract-ocr tesseract-ocr-eng libnotify-bin libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libfontconfig1 libdbus-1-3` |
| Fedora | `sudo dnf install python3 python3-pip grim tesseract tesseract-langpack-eng libnotify mesa-libGL mesa-libEGL libxkbcommon-x11 xcb-util-cursor xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util-wm` |
| openSUSE | `sudo zypper install python3 python3-pip grim tesseract-ocr tesseract-ocr-traineddata-english libnotify-tools` |

then
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    ./gacha-reader doctor        # the launcher uses .venv automatically when it exists

### Requirements in short
- Linux with Wayland. `grim` and `tesseract` (English data) are required; `notify-send` is optional (hotkey notifications).
- **Hyprland** (`hyprctl`) for game-window capture and the hotkey installer. On other compositors only whole-screen capture works (`--source screen`).
- Python 3.10+.

### First start
Run `gacha-reader` (or pick **Gacha Screen Reader** in the app menu) and press **Update database** once (about 1-2 minutes per game). `gacha-reader doctor` shows what is installed, what is missing and how to fix it.

### Move to another PC
`./pack.sh` makes `../gacha-screen-reader-<date>.tar.gz`; `./pack.sh --with-data` also bundles your scraped database and saved inventory (**your own items; leave it out when sharing**). Extract it there and run `./install.sh`. Everything is plain source: edit any `.py` and restart.

## Using it
**Scan an item.** Open it in game (inventory / echo screen), then press **Scan screen** on the Inventory page, or bind a key: Inventory page → *Scan hotkey* → press a key → **Bind**. The key is written between marked lines in `~/.config/hypr/user.lua` (Unbind removes it) and runs `gacha-reader inventory scan --notify` on whichever supported game was focused last. Cleanly read items are saved at once; ones with doubts (impossible roll value, unknown set, missing substat) wait for review.

**Calculate a build.** *Build calculator* → pick the game and character. Substat weights, preferred mains and target sets come from the guide and can be adjusted. You get one best loadout per target set (plus an "any set" one), the set bonuses it activates, total stats and your weakest piece.
- Genshin: 5 artifacts; ZZZ: 6 discs; WW: up to 5 echoes with total cost ≤ 12 (4/3/3/1/1, 4/4/3/1 …), never the same echo twice.
- Sets: ZZZ 4pc (+ 2pc pairings); WW 5pc, or 3pc for the few 3-piece Sonatas, plus 2pc + 2pc. Missing slots give a flagged, incomplete build rather than nothing.

### CLI
    gacha-reader update [zzz|ww|gi|all]              # scrape the guides
    gacha-reader list <game>                         # characters
    gacha-reader lookup <game> <name>                # build, teams, ranked teammates
    gacha-reader scan [game]                         # recognise characters on screen
    gacha-reader inventory scan|list|stats|add|rm --game gi|zzz|ww [--debug] [--no-save] [--notify]
    gacha-reader calc [--game gi|zzz|ww] <character> # best loadout from your inventory
    gacha-reader calibrate [game] [--set KEY=x0,y0,x1,y1 | --reset]
    gacha-reader doctor                              # dependency / setup health check
    gacha-reader safety                              # prints and verifies the read-only guarantees

### Troubleshooting
- **Nothing found / half-read items**: the capture is of what is on screen, so the game window must be fully visible: not covered by another window (file manager, chat popups), not partly off the monitor. Windowed mode at any size is fine.
- **`gacha-reader doctor`** lists missing dependencies with the fix for each.
- **Panel in a different place** (unusual aspect ratio / UI scale): `gacha-reader calibrate <game>`, see [Any resolution](#any-resolution).
- **A wrong read** is flagged ("needs review") rather than saved silently; send `gacha-reader inventory scan --game <game> --no-save --debug` output in an issue.

## How it works
Screenshot (`grim`, the game window only) → black bars trimmed → the item panel is cut out with geometry stored as fractions of the frame → several tesseract passes at a scale chosen from the frame height (white-text masking for bright backgrounds, voting between passes, plausibility scoring against the real stat tables) → parsed into slot / set / level / main / substats → checked (is this roll value possible? how many substats should a +N item have?) → rated and stored in SQLite. Wuthering Waves shows its Sonata set only as an icon, so it is matched against Prydwen's set icons; echo names are matched against Prydwen's echo catalog.

**Rating** = Σ weight × value / max 5★ roll over substats, as a % of the best possible piece for that slot and main stat; weights come from the character's guide.

## Any resolution
- Geometry is stored as fractions of the game frame; OCR upscaling is chosen from the frame height, so text reaches tesseract at the same size from 720p to 4K. HiDPI / fractional scaling is fine. Letterbox / pillarbox bars are cropped first.
- `python3 scripts/resolution_check.py game=ww shot1.png shot2.png` re-reads screenshots at 720p, 900p, 1080p, 1440p, 1800p, 2160p and inside 16:9 / 4:3 canvases; every variant must give the same item.
- If your UI places the panel elsewhere: `gacha-reader calibrate <game>` saves an annotated screenshot of the search boxes; move one with `gacha-reader calibrate --set gi=0.62,0.09,1.0,0.97` (keys `gi`, `zzz`, `ww_A`, `ww_B`; fractions of the frame), `--reset` to undo. Stored in `~/.config/gacha-screen-reader/layout.json`.

## Safety: read-only, nothing touches the game
- Screenshots through the compositor (`grim`), window rectangles from `hyprctl clients|monitors`, OCR in memory with `tesseract`.
- Never opens, attaches to, hooks or reads the game process or its memory; no injection; no keyboard or mouse input; no overlay drawn into the game (the GUI is a separate window).
- Enforced in code: `screen._run` executes only an allow-list (`hyprctl clients|monitors`, `grim`, `tesseract`, `notify-send`); `hyprctl dispatch`, `xdotool`, debuggers and shells are refused. `gacha-reader safety` runs that self-test plus an AST scan that bans process / input / memory libraries. CI runs it on every push.

Even so, using any third-party tool alongside an online game is at your own risk; check the game's terms.

## Development
    python3 -m unittest discover -s tests          # parser, calculators, rendered-image → tesseract → DB pipeline
    python3 main.py safety
    QT_QPA_PLATFORM=offscreen python3 scripts/screenshots.py   # regenerate docs/screenshots

Layout, conventions and good first issues: [CONTRIBUTING.md](CONTRIBUTING.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## Data sources and credits
- Character data, guides, set recommendations and icons are fetched on your machine from [prydwen.gg](https://www.prydwen.gg) and [game8.co](https://game8.co) when you press Update; nothing from them is redistributed in this repository. Please be considerate (the scraper is throttled and cached) and credit them.
- Stat tables: Genshin artifact stats from the Genshin Impact Fandom wiki (CC-BY-SA), WW echo stats from the Wuthering Waves Fandom wiki, ZZZ disc substats from Prydwen / genshinlab.com; WW 3-piece Sonata list from playaware.gg (see the `source` field in `gacha_screen_reader/data/*.json`).
- Unofficial fan project, not affiliated with or endorsed by HoYoverse, Kuro Games, Prydwen or Game8. Genshin Impact, Zenless Zone Zero and Wuthering Waves are trademarks of their respective owners.

## License
[MIT](LICENSE)
