# Changelog

## 0.3.1
- `install.sh` now installs missing system packages (pacman / apt / dnf / zypper) and Python packages; `--dry-run`, `--yes`, `--no-system`.
- `gacha-reader doctor` health check.
- Removed a hard-coded re-exec into `/usr/bin/python3` that bypassed the private `.venv`.
- Screenshots / demos use a synthetic inventory (`scripts/demo_data.py`) instead of a real account.

## 0.3.0
- Build calculator for Zenless Zone Zero (Drive Discs) and Wuthering Waves (Echoes), driven by the Prydwen guide: substat priority, preferred mains per slot / cost, target sets with piece counts.
- Resolution independent screen reading: geometry in fractions of the game frame, OCR scale from frame height, letterbox / pillarbox trimming, `calibrate` command and `layout.json` override.
- Wuthering Waves echo reader: both echo windows (management + equip), Sonata set from its icon, echo name from the Prydwen catalog, white-text OCR for bright backgrounds.
- Portable install: `install.sh`, `pack.sh`, private `.venv` only when needed.

## 0.2.0
- Inventory for Genshin artifacts, ZZZ Drive Discs and WW Echoes (tile grid), Scan button and Hyprland hotkey.
- Genshin artifact calculator and rating.

## 0.1.0
- Character lookup with builds and best teammates from prydwen.gg and game8.co.
