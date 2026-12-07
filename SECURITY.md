# Security

The app reads screenshots and talks only to `prydwen.gg`, `cdn.prydwen.gg` and `game8.co`. It never reads game memory, injects, or sends input; `python3 main.py safety` verifies this.

Found a way around those guarantees, or a problem in `install.sh` / `pack.sh` / the hotkey installer (which edits `~/.config/hypr/user.lua` between marked lines)? Please report it privately through GitHub's "Report a vulnerability" (Security tab) instead of a public issue.
