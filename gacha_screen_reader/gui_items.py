"""Compact inventory tiles (grid) and the edit dialog, for every supported game."""

from typing import Dict, List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QPushButton,
                             QSpinBox, QVBoxLayout)

from . import artifacts as A
from . import multigame as M
from .gui import ACCENT, MUTED, Portrait, chip, label

TILE_W = 262
GRADE_COLORS = {"S": "#f2c14e", "A": "#7be0a8", "B": "#6ec6ff", "C": "#9aa3b8", "D": "#e07b7b", "-": MUTED}
TEXT_ON = "#e6e9f2"
MAX_LEVEL = {"gi": 20, "zzz": 15, "ww": 25}


def item_tile(win, game: str, a: Dict, r: Dict, weights: Dict[str, float], set_img: Dict[str, str],
              on_edit=None, on_delete=None, echo_img: Optional[Dict[str, str]] = None) -> QFrame:
    """One item as a small card: icon, name / slot + level, grade, main stat, then the substats underneath."""
    f = QFrame()
    f.setObjectName("card")
    f.setFixedWidth(TILE_W)
    v = QVBoxLayout(f)
    v.setContentsMargins(10, 8, 10, 8)
    v.setSpacing(2)

    sname = a.get("set_name") or "Unknown set"
    url = set_img.get(win.db._key(a.get("set_name", "")), "")
    title, sub = M.slot_short(game, a["slot"]), sname
    if game == "ww":                                   # echoes: their own name and icon lead, the set is secondary
        ename = (a.get("extra") or {}).get("piece") or (a.get("piece") or "")
        if ename:
            title = ename
            url = (echo_img or {}).get(win.db._key(ename), url)
            sub = f"{M.slot_short(game, a['slot'])} · {sname}"
    head = QHBoxLayout()
    head.setSpacing(8)
    head.addWidget(Portrait(win.hub, url, 44, 44, 10, top=False, tip=title if game == "ww" else sname),
                   alignment=Qt.AlignmentFlag.AlignTop)
    mid = QVBoxLayout()
    mid.setSpacing(0)
    row = QHBoxLayout()
    tl = label(title if len(title) <= 22 else title[:21] + "…", bold=True, size=13)
    tl.setToolTip(title)
    row.addWidget(tl)
    row.addStretch(1)
    row.addWidget(label(f"+{a['level']}", "muted", size=12))
    mid.addLayout(row)
    sl = label(sub if len(sub) <= 30 else sub[:29] + "…", "muted", size=11)
    sl.setToolTip(sub)
    mid.addWidget(sl)
    head.addLayout(mid, 1)
    g = label(r["grade"], size=22, bold=True, color=GRADE_COLORS.get(r["grade"], MUTED))
    g.setToolTip(f"{r['pct']:.0f}% of a perfect roll set" +
                 (f" (→ {r['proj_pct']:.0f}% when maxed)" if a["level"] < MAX_LEVEL[game] and r["proj_pct"] != r["pct"] else ""))
    head.addWidget(g, alignment=Qt.AlignmentFlag.AlignTop)
    v.addLayout(head)

    fit = r.get("main_fit")
    mcol = ACCENT if fit is None or fit >= 0.5 else "#e0b45b" if fit >= 0.15 else "#e07b7b"
    mrow = QHBoxLayout()
    mrow.addWidget(label(M.disp(game, a["main_stat"]), bold=True, size=12, color=mcol))
    mrow.addStretch(1)
    m2 = (a.get("extra") or {}).get("main2")
    if m2:
        mrow.addWidget(label(f"{M.disp(game, m2[0])} {M.fmt(game, m2[0], m2[1])}", "muted", size=11))
    mrow.addWidget(label(M.fmt(game, a["main_stat"], a["main_value"]), bold=True, size=14, color=mcol))
    v.addLayout(mrow)

    sep = QFrame()
    sep.setFixedHeight(1)
    sep.setStyleSheet("background:#262c3b;")
    v.addWidget(sep)

    for (s, val), (_, n, ok) in zip(a["subs"], r["rolls"]):
        good = weights.get(s, 0) >= 0.5
        sr = QHBoxLayout()
        sr.setSpacing(6)
        sr.addWidget(label(M.disp(game, s), bold=good, size=12, color=TEXT_ON if good else MUTED), 1)
        sr.addWidget(label(f"{n}×" if ok else "?", "muted", size=10))
        vl = label(M.fmt(game, s, val), bold=True, size=12, color=TEXT_ON if good else MUTED)
        vl.setMinimumWidth(54)
        vl.setAlignment(Qt.AlignmentFlag.AlignRight)
        sr.addWidget(vl)
        v.addLayout(sr)

    foot = QHBoxLayout()
    if "id" in a:
        foot.addWidget(label(f"#{a['id']}", "muted", size=10))
    if r.get("cv"):
        foot.addWidget(label(f"CV {r['cv']}", "muted", size=10))
    foot.addStretch(1)
    for text, cb in (("Edit", on_edit), ("Delete", on_delete)):
        if cb:
            b = QPushButton(text)
            b.setObjectName("link")
            b.clicked.connect(lambda _=False, c=cb: c(a))
            foot.addWidget(b)
    v.addLayout(foot)
    return f


class ItemDialog(QDialog):
    """Add / correct a Drive Disc or Echo by hand (also used to fix OCR mistakes)."""

    def __init__(self, parent, game: str, sets: List[str], art: Optional[Dict] = None):
        super().__init__(parent)
        self.game = game
        self.extra = dict((art or {}).get("extra") or {})
        self.setWindowTitle(M.ITEM_NAMES[game])
        self.setMinimumWidth(460)
        f = QFormLayout(self)
        self.slot = QComboBox()
        for s in M.slots(game):
            self.slot.addItem(M.slot_short(game, s), s)
        self.set = QComboBox()
        self.set.setEditable(True)
        self.set.addItems([""] + sets)
        self.level = QSpinBox()
        self.level.setRange(0, MAX_LEVEL[game])
        self.main = QComboBox()
        self.main_val = QDoubleSpinBox()
        self.main_val.setRange(0, 99999)
        self.main_val.setDecimals(1)
        self.subs = []
        for _ in range(M.LIMITS[game][0]):
            c = QComboBox()
            c.addItem("(none)", "")
            for s in M.substats(game):
                c.addItem(M.disp(game, s), s)
            val = QDoubleSpinBox()
            val.setRange(0, 9999)
            val.setDecimals(2)
            st = label("", "muted", size=11)
            self.subs.append((c, val, st))
            c.currentIndexChanged.connect(self._check)
            val.valueChanged.connect(self._check)
        self.slot.currentIndexChanged.connect(self._fill_main)
        f.addRow("Slot" if game == "zzz" else "Cost", self.slot)
        f.addRow("Set", self.set)
        f.addRow("Level", self.level)
        f.addRow("Main stat", self.main)
        f.addRow("Main value", self.main_val)
        for i, (c, val, st) in enumerate(self.subs, 1):
            row = QHBoxLayout()
            row.addWidget(c, 2)
            row.addWidget(val, 1)
            row.addWidget(st, 2)
            f.addRow(f"Substat {i}", row)
        btns = QHBoxLayout()
        ok = QPushButton("Save")
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        f.addRow(btns)
        self._fill_main()
        if art:
            self._load(art)
        self._check()

    def _fill_main(self):
        cur = self.main.currentData()
        self.main.clear()
        for m in M.main_options(self.game, self.slot.currentData()):
            self.main.addItem(M.disp(self.game, m), m)
        i = self.main.findData(cur)
        if i >= 0:
            self.main.setCurrentIndex(i)

    def _load(self, a: Dict):
        self.slot.setCurrentIndex(max(0, self.slot.findData(a["slot"])))
        self._fill_main()
        self.set.setCurrentText(a.get("set_name", ""))
        self.level.setValue(a.get("level", 0))
        self.main.setCurrentIndex(max(0, self.main.findData(a["main_stat"])))
        self.main_val.setValue(a.get("main_value", 0))
        for (c, val, _), (s, x) in zip(self.subs, a.get("subs", [])):
            c.setCurrentIndex(max(0, c.findData(s)))
            val.setValue(x)

    def _check(self):
        for c, val, st in self.subs:
            s = c.currentData()
            if not s:
                st.setText("")
                continue
            n, ok = M.roll_count(self.game, s, round(val.value(), 2))
            st.setText(f"{n} roll{'s' if n != 1 else ''} ✓" if ok else "not a possible value ✗")
            st.setStyleSheet(f"color:{'#7be0a8' if ok else '#e07b7b'}")

    def item(self) -> Dict:
        subs = [[c.currentData(), round(val.value(), 2)] for c, val, _ in self.subs if c.currentData()]
        return {"slot": self.slot.currentData(), "set_name": self.set.currentText().strip(), "rarity": 5,
                "level": self.level.value(), "main_stat": self.main.currentData(),
                "main_value": self.main_val.value(), "subs": subs, "extra": self.extra}
