"""Inventory and Build-calculator pages (Genshin artifacts)."""

import threading
from typing import Dict, List, Optional

from PyQt6.QtGui import QKeySequence
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QKeySequenceEdit, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                             QScrollArea, QSlider, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from . import artifacts as A
from . import inventory as inv
from . import calc as C
from . import multigame as M
from .gui_items import ItemDialog, TILE_W, item_tile
from .gui import (ACCENT, BG, CARD, EDGE, MUTED, Bar, Card, Portrait, chip, clear_layout, flow_of,
                  label, shorten)

GRADE_COLORS = {"S": "#f2c14e", "A": "#7be0a8", "B": "#6ec6ff", "C": "#9aa3b8", "D": "#e07b7b", "-": MUTED}
SLOT_ICON_TEXT = {"Flower": "✿", "Plume": "✒", "Sands": "⌛", "Goblet": "🏆", "Circlet": "♛"}

PAGE_QSS = f"""
QTableWidget {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 10px; gridline-color: {EDGE}; }}
QHeaderView::section {{ background: #20253a; color: {MUTED}; border: none; padding: 6px; font-weight: 600; }}
QSlider::groove:horizontal {{ height: 6px; background: #262c3b; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -5px 0; border-radius: 7px; background: #dfe6ff; }}
QDoubleSpinBox, QSpinBox {{ padding: 5px 8px; }}
"""


def grade_badge(g: str, pct: float, proj: Optional[float] = None) -> QWidget:
    w = QFrame()
    w.setStyleSheet(f"QFrame{{background:#1e2335;border-radius:12px;}}")
    v = QVBoxLayout(w)
    v.setContentsMargins(12, 8, 12, 8)
    v.setSpacing(0)
    big = label(g, size=26, bold=True, color=GRADE_COLORS.get(g, MUTED))
    big.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.addWidget(big)
    t = f"{pct:.0f}%" + (f" → {proj:.0f}%" if proj is not None and abs(proj - pct) >= 1 else "")
    s = label(t, "muted", size=11)
    s.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.addWidget(s)
    w.setFixedWidth(92)
    return w


class ArtifactDialog(QDialog):
    """Add or correct an artifact by hand (also used to fix OCR mistakes)."""

    def __init__(self, parent, sets: List[str], art: Optional[Dict] = None):
        super().__init__(parent)
        self.setWindowTitle("Artifact")
        self.setMinimumWidth(460)
        f = QFormLayout(self)
        self.slot = QComboBox()
        for s in A.SLOTS:
            self.slot.addItem(A.SLOT_SHORT[s], s)
        self.set = QComboBox()
        self.set.setEditable(True)
        self.set.addItems([""] + sets)
        self.rarity = QSpinBox()
        self.rarity.setRange(3, 5)
        self.rarity.setValue(5)
        self.level = QSpinBox()
        self.level.setRange(0, 20)
        self.main = QComboBox()
        self.main_val = QDoubleSpinBox()
        self.main_val.setRange(0, 99999)
        self.main_val.setDecimals(1)
        self.subs = []
        for _ in range(4):
            c = QComboBox()
            c.addItem("(none)", "")
            for s in A.SUBSTATS:
                c.addItem(A.disp(s), s)
            v = QDoubleSpinBox()
            v.setRange(0, 9999)
            v.setDecimals(2)
            st = label("", "muted", size=11)
            self.subs.append((c, v, st))
            c.currentIndexChanged.connect(self._check)
            v.valueChanged.connect(self._check)
        self.slot.currentIndexChanged.connect(self._fill_main)
        self.rarity.valueChanged.connect(self._check)
        f.addRow("Slot", self.slot)
        f.addRow("Set", self.set)
        f.addRow("Rarity ★", self.rarity)
        f.addRow("Level", self.level)
        f.addRow("Main stat", self.main)
        f.addRow("Main value", self.main_val)
        for i, (c, v, st) in enumerate(self.subs, 1):
            row = QHBoxLayout()
            row.addWidget(c, 2)
            row.addWidget(v, 1)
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
        cur = self.main.currentText()
        self.main.clear()
        for m in A.main_options(self.slot.currentData()):
            self.main.addItem(A.disp(m), m)
        i = self.main.findText(cur)
        if i >= 0:
            self.main.setCurrentIndex(i)

    def _load(self, a: Dict):
        self.slot.setCurrentIndex(self.slot.findData(a["slot"]))
        self._fill_main()
        self.set.setCurrentText(a.get("set_name", ""))
        self.rarity.setValue(a.get("rarity", 5))
        self.level.setValue(a.get("level", 0))
        self.main.setCurrentIndex(max(0, self.main.findData(a["main_stat"])))
        self.main_val.setValue(a.get("main_value", 0))
        for (c, v, _), (s, val) in zip(self.subs, a.get("subs", [])):
            c.setCurrentIndex(max(0, c.findData(s)))
            v.setValue(val)

    def _check(self):
        for c, v, st in self.subs:
            s = c.currentData()
            if not s:
                st.setText("")
                continue
            n, ok = A.roll_count(s, round(v.value(), 2), self.rarity.value())
            st.setText(f"{n} roll{'s' if n != 1 else ''} ✓" if ok else "not a possible roll ✗")
            st.setStyleSheet(f"color:{'#7be0a8' if ok else '#e07b7b'}")

    def artifact(self) -> Dict:
        subs = [[c.currentData(), round(v.value(), 2)] for c, v, _ in self.subs if c.currentData()]
        return {"slot": self.slot.currentData(), "set_name": self.set.currentText().strip(),
                "rarity": self.rarity.value(), "level": self.level.value(),
                "main_stat": self.main.currentData(), "main_value": self.main_val.value(), "subs": subs}


def artifact_card(win, a: Dict, r: Dict, prof: A.Profile, set_img: Dict[str, str], on_edit=None,
                  on_delete=None) -> QFrame:
    """One artifact: set image, slot, main stat, substats with roll quality, rating."""
    f = QFrame()
    f.setObjectName("card")
    h = QHBoxLayout(f)
    h.setContentsMargins(14, 12, 14, 12)
    h.setSpacing(14)
    h.addWidget(Portrait(win.hub, set_img.get(win.db._key(a.get("set_name", "")), ""), 72, 72, 14, top=False,
                         tip=a.get("set_name", "")), alignment=Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(3)
    top = QHBoxLayout()
    top.addWidget(label(f"{A.SLOT_SHORT.get(a['slot'], a['slot'])}", bold=True, size=14))
    top.addWidget(label(a.get("set_name") or "Unknown set", "muted"))
    top.addStretch(1)
    top.addWidget(label(f"+{a['level']}", bold=True))
    top.addWidget(chip(f"{a['rarity']}★", "#f2c14e" if a["rarity"] == 5 else "#b07cf0"))
    if "id" in a:
        top.addWidget(label(f"#{a['id']}", "muted", size=11))
    col.addLayout(top)
    fit = r["main_fit"]
    main_col = ACCENT if fit is None or fit >= 0.5 else "#e0b45b" if fit >= 0.15 else "#e07b7b"
    mrow = QHBoxLayout()
    mrow.addWidget(label(A.disp(a["main_stat"]), bold=True, color=main_col))
    mrow.addWidget(label(A.fmt(a["main_stat"], a["main_value"]), bold=True, size=16, color=main_col))
    if fit is not None and fit < 0.15:
        mrow.addWidget(label("off-meta main stat", "muted", size=11))
    mrow.addStretch(1)
    col.addLayout(mrow)
    for (s, v), (_, n, ok) in zip(a["subs"], r["rolls"]):
        w = prof.weights.get(s, 0)
        row = QHBoxLayout()
        row.setSpacing(8)
        name = label(A.disp(s), bold=w >= 0.5, color=TEXT_ON if w >= 0.5 else MUTED)
        name.setFixedWidth(132)
        row.addWidget(name)
        val = label(A.fmt(s, v), bold=True, color=TEXT_ON if w >= 0.5 else MUTED)
        val.setFixedWidth(64)
        row.addWidget(val)
        q = 100 * v / (A.sub_max(s, a["rarity"]) * max(n, 1)) if A.sub_max(s, a["rarity"]) else 0
        bar = Bar(q, ACCENT if w >= 0.5 else "#5a6378", 5)
        bar.setMinimumWidth(90)
        row.addWidget(bar, 1)
        row.addWidget(label(f"{n}× · {q:.0f}%" if ok else "? value", "muted", size=11))
        col.addLayout(row)
    h.addLayout(col, 1)
    side = QVBoxLayout()
    side.addWidget(grade_badge(r["grade"], r["pct"], r["proj_pct"] if a["level"] < 20 else None))
    side.addWidget(label(f"CV {r['cv']}", "muted", size=11), alignment=Qt.AlignmentFlag.AlignHCenter)
    if on_edit or on_delete:
        br = QHBoxLayout()
        for text, cb in (("Edit", on_edit), ("Delete", on_delete)):
            if cb:
                b = QPushButton(text)
                b.setObjectName("link")
                b.clicked.connect(lambda _=False, c=cb: c(a))
                br.addWidget(b)
        side.addLayout(br)
    side.addStretch(1)
    h.addLayout(side)
    return f


TEXT_ON = "#e6e9f2"


class _Sig(QObject):
    scanned = pyqtSignal(object)
    failed = pyqtSignal(str)
    echoes = pyqtSignal()


# ================================================================= inventory
class InventoryPage(QWidget):
    PAGE = 40

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.db = win.db
        self.setObjectName("page")
        self.setStyleSheet(PAGE_QSS)
        self.sig = _Sig()
        self.sig.scanned.connect(self._on_scanned)
        self.sig.failed.connect(self._on_failed)
        self.sig.echoes.connect(lambda: self.refresh() if self.g == "ww" else None)
        self.echo_img: Dict[str, str] = {}
        self.scanning = False
        self.shown = self.PAGE
        self.profile = A.generic_profile()
        self.set_img: Dict[str, str] = {}

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 10)
        v.setSpacing(10)

        # items saved by the hotkey (a separate process) show up without pressing anything
        self._inv_stamp = self._stamp()
        self._counts = self.db.inv.counts()
        self.watch = QTimer(self)
        self.watch.timeout.connect(self._check_external)
        self.watch.start(1000)

        # --- action bar
        bar = QFrame()
        bar.setObjectName("card")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(14, 8, 14, 8)
        self.game = QComboBox()
        for k, n in M.GAME_NAMES.items():
            self.game.addItem(n, k)
        self.game.currentIndexChanged.connect(self._game_changed)
        hb.addWidget(self.game)
        self.title = label("Artifact inventory", "h")
        hb.addWidget(self.title)
        self.count = label("", "muted")
        hb.addWidget(self.count)
        hb.addStretch(1)
        self.source = QComboBox()
        self.source.addItem("Game window", "window")
        self.source.addItem("Whole screen", "screen")
        self.auto_add = QCheckBox("Auto-add")
        self.auto_add.setChecked(True)
        self.auto_add.setToolTip("Save cleanly-read artifacts immediately; ones with problems wait for review")
        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setToolTip("Read the artifact currently shown in game (retries a few times if the panel is still animating)")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.clicked.connect(self.scan_now)
        add = QPushButton("Add manually")
        add.clicked.connect(self.add_manual)
        for w in (self.source, self.auto_add, self.scan_btn, add):
            hb.addWidget(w)
        v.addWidget(bar)

        # --- global hotkey: any key combination, works while the game has focus
        from . import hotkey
        self._hotkey = hotkey
        hk = QHBoxLayout()
        hk.addWidget(label("Scan hotkey", bold=True))
        self.hk_edit = QKeySequenceEdit()
        self.hk_edit.setMaximumSequenceLength(1)
        self.hk_edit.setToolTip("Click, then press any key or combination (F9, Ctrl+Shift+S, ...)")
        self.hk_edit.setMinimumWidth(180)
        hk_set = QPushButton("Bind")
        hk_set.clicked.connect(self._bind_hotkey)
        hk_clear = QPushButton("Unbind")
        hk_clear.clicked.connect(self._unbind_hotkey)
        self.hk_state = label("", "muted", wrap=True, size=12)
        for w in (self.hk_edit, hk_set, hk_clear):
            hk.addWidget(w)
        hk.addWidget(self.hk_state, 1)
        v.addLayout(hk)
        self._show_hotkey()
        self.status = label("Open an artifact in game (Backpack › Artifacts, or a character's Artifacts tab), then press "
                            "Scan artifact. The artifact shown is read once per press; nothing is sent to the game.", "muted", wrap=True)
        v.addWidget(self.status)

        # --- filters
        fr = QHBoxLayout()
        self.f_slot = QComboBox()
        self.f_slot.addItem("All slots", "")
        for s in A.SLOTS:
            self.f_slot.addItem(A.SLOT_SHORT[s], s)
        self.cols = 0
        self.f_set = QComboBox()
        self.f_sort = QComboBox()
        for t, k in (("Best rating", "rating"), ("Highest level", "level"), ("Newest", "new"), ("Slot", "slot")):
            self.f_sort.addItem(t, k)
        self.f_prof = QComboBox()
        self.f_prof.setMinimumWidth(200)
        self.rate_lbl = label("Rate for", "muted")
        for w in (self.f_slot, self.f_set, self.f_sort):
            w.currentIndexChanged.connect(self._filters_changed)
            fr.addWidget(w)
        fr.addStretch(1)
        fr.addWidget(self.rate_lbl)
        fr.addWidget(self.f_prof)
        self.f_prof.currentIndexChanged.connect(self._profile_changed)
        v.addLayout(fr)

        # --- body
        split = QSplitter()
        split.setHandleWidth(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        split.addWidget(self.scroll)
        self.side_scroll = QScrollArea()
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setMinimumWidth(470)
        side = QWidget()
        side.setObjectName("page")
        self.side_v = QVBoxLayout(side)
        self.side_v.setContentsMargins(8, 0, 0, 8)
        self.last_scan = QVBoxLayout()
        self.side_v.addLayout(self.last_scan)
        self.ranges_card = Card("Stat ranges", "min / max per statistic")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Stat", "Roll", "Max +20", "As main", "Yours"])
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(470)
        self.ranges_card.add(self.table)
        self.ranges_card.add(label("Roll = one upgrade of a 5★ artifact (game shows these rounded). Max @+20 = "
                                   "1 initial + 5 upgrade rolls at max. “Yours” = min–max across your saved artifacts.",
                                   "muted", wrap=True, size=11))
        self.side_v.addWidget(self.ranges_card)
        self.side_v.addStretch(1)
        self.side_scroll.setWidget(side)
        split.addWidget(self.side_scroll)
        split.setSizes([800, 520])
        v.addWidget(split, 1)

    # ------------------------------------------------------------ data
    @property
    def g(self) -> str:
        return self.game.currentData() or "gi"

    def _game_changed(self, *_):
        g = self.g
        self.title.setText(f"{M.ITEM_NAMES[g]} inventory")
        self.scan_btn.setText(f"Scan {M.ITEM_NAMES[g].lower()}")
        self.f_slot.blockSignals(True)
        self.f_slot.clear()
        self.f_slot.addItem("All slots" if g != "ww" else "All costs", "")
        for sl in M.slots(g):
            self.f_slot.addItem(M.slot_short(g, sl), sl)
        self.f_slot.blockSignals(False)
        gi = g == "gi"
        self.f_prof.setVisible(gi)
        self.rate_lbl.setVisible(gi)
        self.ranges_card.setVisible(True)
        self.table.setHorizontalHeaderLabels(["Stat", "Roll", "Max +20" if g != "ww" else "Max total", "As main", "Yours"])
        self.shown = self.PAGE
        clear_layout(self.last_scan)
        self.status.setText({"gi": "Select an artifact in game (Backpack › Artifacts, or a character's Artifacts tab), then press Scan.",
                             "zzz": "Select a Drive Disc in game (Bag › Drive Discs), then press Scan. The ZZZ layout is not "
                                    "calibrated on a live screen yet: check what it read.",
                             "ww": "Open Echoes in game and select an echo, then press Scan."}[g] +
                            " Nothing is sent to the game.")
        self.refresh()

    def refresh(self):
        g = self.g
        if g == "gi":
            self.set_img = self.db.catalog_images("gi", "artifact_set")
        else:
            self.set_img = {self.db._key(n): u for n, u in self.db.set_icons(g).items()}
        self.echo_img = self.db.catalog_images("ww", "echo") if g == "ww" else {}
        if g == "ww" and not self.echo_img and not getattr(self, "_echo_fetch", False):
            self._echo_fetch = True                  # first use: download the echo list (names + icons) once

            def fetch():
                try:
                    self.db.update_echoes()
                except Exception:
                    pass
                self._echo_fetch = False
                self.sig.echoes.emit()
            threading.Thread(target=fetch, daemon=True).start()
        cur = self.f_prof.currentData()
        self.f_prof.blockSignals(True)
        self.f_prof.clear()
        self.f_prof.addItem("CRIT value (generic)", "")
        for c in self.db.characters("gi"):
            self.f_prof.addItem(c["name"], c["slug"])
        i = self.f_prof.findData(cur or "")
        self.f_prof.setCurrentIndex(max(0, i))
        self.f_prof.blockSignals(False)
        self._profile_changed()

    def _profile_changed(self, *_):
        slug = self.f_prof.currentData()
        p = inv.character_profile(self.db, slug) if slug else None
        self.profile = p or A.generic_profile()
        self.render()

    def _filters_changed(self, *_):
        self.shown = self.PAGE
        self.render()

    def _arts(self) -> List[Dict]:
        arts = self.db.artifacts(self.g)
        sets = sorted({a["set_name"] for a in arts if a["set_name"]})
        cur = self.f_set.currentData()
        self.f_set.blockSignals(True)
        self.f_set.clear()
        self.f_set.addItem("All sets", "")
        for s in sets:
            self.f_set.addItem(s, s)
        self.f_set.setCurrentIndex(max(0, self.f_set.findData(cur or "")))
        self.f_set.blockSignals(False)
        return arts

    def render(self):
        g = self.g
        arts = self._arts()
        self.count.setText(f"{len(arts)} saved")
        slot, sset = self.f_slot.currentData(), self.f_set.currentData()
        prof = self.profile if g == "gi" else None
        weights = prof.weights if prof else M.generic_weights(g)
        if g == "ww" and arts:                           # show catalog names even for items saved with a noisy OCR name
            from .panel import match_echo_name
            ech = self.db.echoes()
            for a in arts:
                nm = (a.get("extra") or {}).get("piece") or ""
                if nm and ech and nm not in {e["name"] for e in ech}:
                    hit, _ = match_echo_name(nm, ech, int(a["slot"].split()[-1]))
                    if hit:
                        a["extra"]["piece"] = hit["name"]
        rated = [(M.rate(g, a, profile=prof), a) for a in arts
                 if (not slot or a["slot"] == slot) and (not sset or a["set_name"] == sset)]
        key = self.f_sort.currentData()
        order = M.slots(g)
        if key == "rating":
            rated.sort(key=lambda t: -t[0]["proj_pct"])
        elif key == "level":
            rated.sort(key=lambda t: -t[1]["level"])
        elif key == "slot":
            rated.sort(key=lambda t: (order.index(t[1]["slot"]) if t[1]["slot"] in order else 99, -t[0]["proj_pct"]))
        self._tiles = [item_tile(self.win, g, a, r, weights, self.set_img, self.edit, self.delete, self.echo_img)
                       for r, a in rated[:self.shown]]
        self._more = (len(rated) - self.shown) if len(rated) > self.shown else 0
        self._empty = None
        if not rated:
            self._empty = ((f"No {M.ITEM_PLURAL[g]} saved yet.\n\nSelect one in game and press Scan, or add one manually.")
                           if not arts else "Nothing matches these filters.")
        self._place()
        self._fill_ranges(arts)

    def _place(self):
        """Lay the tiles out in as many columns as fit the width."""
        page = QWidget()
        page.setObjectName("page")
        gl = QGridLayout(page)
        gl.setContentsMargins(0, 0, 8, 8)
        gl.setSpacing(10)
        width = max(self.scroll.viewport().width(), TILE_W)
        cols = max(1, (width - 8 + 10) // (TILE_W + 10))
        self.cols = cols
        if self._empty:
            gl.addWidget(label(self._empty, "muted", wrap=True, size=14), 0, 0, 1, cols)
        for i, t in enumerate(self._tiles):
            gl.addWidget(t, i // cols, i % cols, alignment=Qt.AlignmentFlag.AlignTop)
        row = (len(self._tiles) + cols - 1) // cols
        if self._more:
            b = QPushButton(f"Show more ({self._more} left)")
            b.clicked.connect(lambda: (setattr(self, "shown", self.shown + self.PAGE), self.render()))
            gl.addWidget(b, row, 0, 1, cols)
            row += 1
        gl.setColumnStretch(cols, 1)
        gl.setRowStretch(row, 1)
        self.scroll.setWidget(page)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "_tiles", None) is not None and self.scroll.viewport().width() > 0:
            width = max(self.scroll.viewport().width(), TILE_W)
            if max(1, (width - 8 + 10) // (TILE_W + 10)) != self.cols:
                self.render()

    def _fill_ranges(self, arts: List[Dict]):
        g = self.g
        obs = M.observed(arts)
        rows = M.stat_table(g)
        self.table.setRowCount(len(rows))

        def num(v):
            return "–" if v is None else (f"{v:,.0f}" if v >= 100 else f"{v:.2f}")

        for i, row in enumerate(rows):
            st = row["stat"]
            o = obs.get(st)
            roll = f"{num(row['roll_min'])} – {num(row['roll_max'])}" if row["roll_max"] else "–"
            main = f"{M.fmt(g, st, row['main_min'])} – {M.fmt(g, st, row['main_max'])}" if row["main_max"] else "–"
            mine = f"{M.fmt(g, st, o[0])} – {M.fmt(g, st, o[1])} ({o[2]})" if o else ""
            for j, t in enumerate((M.disp(g, st), roll, num(row["max_total"]), main, mine)):
                it = QTableWidgetItem(t)
                if j:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, j, it)
        self.table.resizeRowsToContents()

    # ----------------------------------------------------------- actions
    def _sets(self) -> List[str]:
        return self.db.set_names(self.g)

    def _dialog(self, art: Optional[Dict] = None):
        return (ArtifactDialog(self, self._sets(), art) if self.g == "gi"
                else ItemDialog(self, self.g, self._sets(), art))

    @staticmethod
    def _out(dlg):
        return dlg.artifact() if isinstance(dlg, ArtifactDialog) else dlg.item()

    def edit(self, a: Dict):
        dlg = self._dialog(a)
        if dlg.exec():
            self.db.replace_artifact(a["id"], self._out(dlg), self.g)
            self.render()

    def delete(self, a: Dict):
        if QMessageBox.question(self, "Delete", f"Delete #{a['id']} ({M.slot_short(self.g, a['slot'])}, "
                                f"{a.get('set_name') or '?'})?") == QMessageBox.StandardButton.Yes:
            self.db.delete_artifact(a["id"])
            self.render()

    def add_manual(self):
        dlg = self._dialog()
        if dlg.exec():
            _, st = self.db.add_artifact(self._out(dlg), self.g, source="manual")
            self.status.setText("Added." if st == "new" else "That exact item is already saved.")
            self.render()

    def _stamp(self):
        import os
        try:
            return os.stat(self.db.inv.path).st_mtime_ns
        except OSError:
            return None

    def _check_external(self):
        st = self._stamp()
        if st != self._inv_stamp:
            self._inv_stamp = st
            counts = self.db.inv.counts()
            grew = [k for k, n in counts.items() if n > self._counts.get(k, 0)]
            self._counts = counts
            if grew and self.g not in grew:                  # a hotkey scan of another game: show that game
                self.game.setCurrentIndex(max(0, self.game.findData(grew[0])))
            else:
                self.render()
            self.status.setText("Inventory updated (hotkey scan).")

    def _show_hotkey(self):
        cur = self._hotkey.current()
        self.hk_state.setText(f"Bound: {cur}. Press it in game to scan; the result appears as a notification."
                              if cur else "Not bound. Click the box, press a key, then Bind.")

    def _bind_hotkey(self):
        seq = self.hk_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        try:
            combo = self._hotkey.set_binding(seq)
        except ValueError as e:
            self.hk_state.setText(str(e))
            return
        self._show_hotkey()
        self.status.setText(f"Hotkey {combo} bound in ~/.config/hypr/user.lua (Hyprland reloads it on save). "
                            "It runs the same scan as the button; nothing is sent to the game.")

    def _unbind_hotkey(self):
        self._hotkey.clear_binding()
        self.hk_edit.clear()
        self._show_hotkey()

    def scan_now(self):
        if self.scanning:
            return
        g = self.g
        if g == "gi" and not self.db.catalog("gi", "artifact_set"):
            self.status.setText("No artifact-set catalog yet: run “Update database” on Genshin Impact once so sets "
                                "can be recognised.")
        self.scanning = True
        self.scan_btn.setEnabled(False)
        self.status.setText("Scanning… (screenshot + OCR, read-only)")
        source, save = self.source.currentData(), self.auto_add.isChecked()

        def run():
            try:
                self.sig.scanned.emit((g, inv.scan_inventory(self.db, source, save) if g == "gi"
                                       else inv.scan_panel(self.db, g, source, save)))
            except Exception as e:
                self.sig.failed.emit(str(e))
        threading.Thread(target=run, daemon=True).start()

    def _on_failed(self, err):
        self.scanning = False
        self.scan_btn.setEnabled(True)
        self.status.setText(f"Scan failed: {err}")

    def _on_scanned(self, payload):
        g, res = payload
        self.scanning = False
        self.scan_btn.setEnabled(True)
        cards = res["cards"]
        clear_layout(self.last_scan)
        if not cards:
            self.status.setText(res.get("skipped") or f"No {M.ITEM_NAMES[g].lower()} found on screen "
                                f"({res['size'][0]}×{res['size'][1]}). Select one in game so its detail panel is visible, "
                                "then press Scan again.")
            return
        if g != self.g:
            self.game.setCurrentIndex(self.game.findData(g))
        counts = {}
        for c in cards:
            counts[c["status"]] = counts.get(c["status"], 0) + 1
        self.status.setText("Read " + ", ".join(f"{n} {s}" for s, n in counts.items()))
        card = Card("Last scan", f"{len(cards)} artifact{'s' if len(cards) != 1 else ''} read")
        for c in cards:
            r = M.rate(g, c, profile=self.profile if g == "gi" else None)
            col = {"new": "#7be0a8", "duplicate": MUTED, "needs review": "#e0b45b", "not saved": MUTED}.get(c["status"], MUTED)
            box = QFrame()
            box.setStyleSheet(f"QFrame{{background:#171b27;border-radius:10px;}}")
            bv = QVBoxLayout(box)
            bv.setContentsMargins(10, 8, 10, 8)
            bv.setSpacing(4)
            head = QHBoxLayout()
            head.addWidget(chip(c["status"], col))
            head.addWidget(label(f"{M.slot_short(g, c['slot'])} · {c.get('set_name') or 'unknown set'} · +{c['level']}", bold=True))
            head.addStretch(1)
            head.addWidget(label(f"{r['grade']} {r['pct']:.0f}%", bold=True, color=GRADE_COLORS.get(r["grade"], MUTED)))
            bv.addLayout(head)
            bv.addWidget(label(f"{M.disp(g, c['main_stat'])} {M.fmt(g, c['main_stat'], c['main_value'])}   ·   " +
                               "  ".join(f"{M.disp(g, s)} {M.fmt(g, s, v)}" for s, v in c["subs"]), "muted", wrap=True, size=12))
            for i in c["issues"]:
                bv.addWidget(label("⚠ " + i, wrap=True, size=11, color="#e0b45b"))
            btns = QHBoxLayout()
            if c["status"] in ("needs review", "not saved"):
                b = QPushButton("Review & add")
                b.setObjectName("primary")
                b.clicked.connect(lambda _=False, x=c, gg=g: self._review(x, gg))
                btns.addWidget(b)
            if c.get("older"):
                bv.addWidget(label(f"May be a levelled-up copy of #{c['older']['id']} (+{c['older']['level']}).", "muted", size=11))
                b = QPushButton(f"Replace #{c['older']['id']}")
                b.clicked.connect(lambda _=False, x=c, gg=g: self._replace(x, gg))
                btns.addWidget(b)
            btns.addStretch(1)
            if btns.count() > 1:
                bv.addLayout(btns)
            card.add(box)
        self.last_scan.addWidget(card)
        self.render()

    def _review(self, c: Dict, g: str = "gi"):
        dlg = self._dialog(c)
        if dlg.exec():
            self.db.add_artifact(self._out(dlg), g, source="reviewed")
            self.render()

    def _replace(self, c: Dict, g: str = "gi"):
        old = c["older"]
        art = {k: c[k] for k in ("slot", "set_name", "rarity", "level", "main_stat", "main_value", "subs", "extra") if k in c}
        self.db.replace_artifact(old["id"], art, g)
        if c.get("id"):
            self.db.delete_artifact(c["id"])
        self.render()


# ================================================================ calculator
class CalculatorPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.db = win.db
        self.setObjectName("page")
        self.setStyleSheet(PAGE_QSS)
        self.profile: Optional[A.Profile] = None
        self.sliders: Dict[str, QSlider] = {}
        self.slider_lbl: Dict[str, QLabel] = {}
        self.set_checks: List[tuple] = []
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 12, 16, 10)
        h.setSpacing(12)

        left = QScrollArea()
        left.setWidgetResizable(True)
        left.setFixedWidth(380)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lw = QWidget()
        lw.setObjectName("page")
        self.lv = QVBoxLayout(lw)
        self.lv.setContentsMargins(0, 0, 8, 8)
        self.lv.setSpacing(10)
        left.setWidget(lw)
        h.addWidget(left)

        c1 = Card("Character")
        self.game = QComboBox()
        for k, n in M.GAME_NAMES.items():
            self.game.addItem(n, k)
        self.game.currentIndexChanged.connect(self._game_changed)
        c1.add(self.game)
        self.char = QComboBox()
        self.char.currentIndexChanged.connect(self._load_profile)
        c1.add(self.char)
        self.hero = QHBoxLayout()
        c1.add(self.hero)
        self.notes = label("", "muted", wrap=True, size=11)
        c1.add(self.notes)
        self.lv.addWidget(c1)

        c2 = Card("Stat priorities", "0 = ignore · 100 = essential")
        self.w_box = QVBoxLayout()
        self.w_box.setSpacing(6)
        c2.add(self.w_box)
        self._rebuild_sliders()
        self.lv.addWidget(c2)

        c3 = Card("Preferred main stats", "from player usage")
        self.mains = label("", wrap=True, size=12)
        c3.add(self.mains)
        self.use_mains = QCheckBox("Prefer these main stats")
        self.use_mains.setChecked(True)
        c3.add(self.use_mains)
        self.lv.addWidget(c3)

        c4 = Card("Target sets")
        self.sets_box = QVBoxLayout()
        c4.add(self.sets_box)
        self.projected = QCheckBox("Count upgrade potential of unfinished artifacts")
        c4.add(self.projected)
        self.lv.addWidget(c4)
        go = QPushButton("Calculate best build")
        go.setObjectName("primary")
        go.setMinimumHeight(40)
        go.clicked.connect(self.calculate)
        self.lv.addWidget(go)
        self.lv.addStretch(1)

        self.res_scroll = QScrollArea()
        self.res_scroll.setWidgetResizable(True)
        self.res_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        h.addWidget(self.res_scroll, 1)
        self._msg("Pick a character, adjust priorities if you like, then press “Calculate best build”.")

    @property
    def g(self) -> str:
        return self.game.currentData() or "gi"

    def _rebuild_sliders(self):
        clear_layout(self.w_box)
        self.sliders, self.slider_lbl = {}, {}
        g = self.g
        for st in (A.SUBSTATS if g == "gi" else M.substats(g)):
            row = QHBoxLayout()
            nm = label(A.disp(st) if g == "gi" else M.disp(g, st))
            nm.setFixedWidth(150)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, 100)
            vl = label("0", "muted", size=11)
            vl.setFixedWidth(28)
            sl.valueChanged.connect(lambda val, lb=vl: lb.setText(str(val)))
            row.addWidget(nm)
            row.addWidget(sl, 1)
            row.addWidget(vl)
            self.w_box.addLayout(row)
            self.sliders[st], self.slider_lbl[st] = sl, vl

    def _game_changed(self, *_):
        self.projected.setVisible(self.g == "gi")
        self.profile = None
        self._rebuild_sliders()
        self._msg("Pick a character, adjust priorities if you like, then press “Calculate best build”.")
        self.refresh()

    def refresh(self):
        cur = self.char.currentData()
        self.char.blockSignals(True)
        self.char.clear()
        for c in self.db.characters(self.g):
            self.char.addItem(c["name"], c["slug"])
        self.char.setCurrentIndex(max(0, self.char.findData(cur or "")))
        self.char.blockSignals(False)
        self._load_profile()

    def _msg(self, text: str):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(label(text, "muted", wrap=True, size=14))
        v.addStretch(1)
        self.res_scroll.setWidget(w)

    def _load_profile(self, *_):
        slug = self.char.currentData()
        if not slug:
            return
        g = self.g
        row = self.db.get(g, slug)
        if g == "gi":
            p = inv.character_profile(self.db, slug)
        else:
            p = C.profile_for(g, row, self.db.set_names(g)) if row and row.get("data") else None
        if not p:
            self.notes.setText("No guide data for this character. Run “Update database”.")
            return
        self.profile = p
        clear_layout(self.hero)
        self.hero.addWidget(Portrait(self.win.hub, row.get("image") or "", 64, 86, 12, top=True))
        sub = ((row['data'].get('info') or {}).get('weapon_type', "") if g == "gi" else (row.get("role") or ""))
        self.hero.addWidget(label(f"{row['name']}\n{row.get('element') or ''} · {sub}", bold=True), 1)
        for s, sl in self.sliders.items():
            sl.setValue(int(round(100 * p.weights.get(s, 0))))
        self.notes.setText(" ".join(p.notes))
        lines = []
        for slot, prefs in p.main_prefs.items():
            top = sorted(prefs.items(), key=lambda kv: -kv[1])[:3]
            lines.append(f"{M.slot_short(g, slot)}: " + ", ".join(f"{M.disp(g, s)} ({int(round(100 * v))}%)" for s, v in top))
        self.mains.setText("\n".join(lines) or "No main-stat advice; all main stats treated equally.")
        clear_layout(self.sets_box)
        self.set_checks = []
        for cfg in p.sets:
            cb = QCheckBox(cfg["label"])
            cb.setChecked(True)
            self.sets_box.addWidget(cb)
            self.set_checks.append((cb, cfg))
        free = QCheckBox("Also show best build with any sets")
        free.setChecked(True)
        self.sets_box.addWidget(free)
        self.free_check = free

    def current_profile(self) -> A.Profile:
        p = self.profile
        weights = {s: sl.value() / 100 for s, sl in self.sliders.items()}
        sets = [cfg for cb, cfg in self.set_checks if cb.isChecked()]
        prefs = p.main_prefs if self.use_mains.isChecked() else {}
        if self.g == "gi":
            return A.Profile(p.name, weights, prefs, sets, p.notes)
        return C.GProfile(self.g, p.name, weights, prefs, sets, p.notes)

    def _calculate_other(self):
        from .gui_items import TILE_W, item_tile
        g = self.g
        items = self.db.artifacts(g)
        if not items:
            self._msg(f"Your inventory is empty. Scan {M.ITEM_PLURAL[g]} on the Inventory page first.")
            return
        prof = self.current_profile()
        if not any(prof.weights.values()):
            self._msg("All stat priorities are 0, raise at least one.")
            return
        builds = C.best_builds(g, items, prof)
        if not self.free_check.isChecked():
            builds = [b for b in builds if not b["config"].startswith("Any set")]
        set_img = {self.db._key(n): u for n, u in self.db.set_icons(g).items()}
        echo_img = self.db.catalog_images("ww", "echo") if g == "ww" else {}
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 12)
        v.setSpacing(12)
        if not builds:
            v.addWidget(label("No build could be formed from your saved items for the selected sets. Enable “any sets” "
                              "or collect more pieces.", "muted", wrap=True, size=14))
        cols = max(1, (self.res_scroll.viewport().width() - 40) // (TILE_W + 10))
        for i, b in enumerate(builds, 1):
            card = Card(f"Build {i}", b["config"])
            active = [(n, c) for n, c in b["sets"].items() if c >= 2]
            card.add(flow_of([chip(f"{n} ×{c}", ACCENT) for n, c in active] or [chip("no set bonus", MUTED)]))
            if b["empty"]:
                card.add(label(f"{b['empty']} slot(s) have no saved item: this build is incomplete.", color="#e0b45b", wrap=True))
            grid = QWidget()
            gl = QGridLayout(grid)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(10)
            for j, (p_, r) in enumerate(zip(b["pieces"], b["ratings"])):
                gl.addWidget(item_tile(self.win, g, p_, r, prof.weights, set_img, echo_img=echo_img), j // cols, j % cols,
                             alignment=Qt.AlignmentFlag.AlignTop)
            gl.setColumnStretch(cols, 1)
            card.add(grid)
            card.add(label(f"Total stats from these {len(b['pieces'])} pieces", "muted"))
            keep = [s for s, _ in sorted(b["totals"].items(), key=lambda kv: (-prof.weights.get(kv[0], 0), kv[0]))
                    if prof.weights.get(s, 0) > 0 or s == b["pieces"][0]["main_stat"]]
            card.add(flow_of([chip(f"{M.disp(g, s)}  {M.fmt(g, s, b['totals'][s])}") for s in keep], 6))
            worst = min(zip(b["ratings"], b["pieces"]), key=lambda t: t[0]["pct"])
            card.add(label(f"Weakest piece: {M.slot_short(g, worst[1]['slot'])} (#{worst[1]['id']}, "
                           f"{worst[0]['pct']:.0f}% of the best possible). Farm or reroll this slot first.", wrap=True,
                           color="#e0b45b"))
            avg = sum(r["pct"] for r in b["ratings"]) / len(b["ratings"])
            card.add(label(f"Average rating {avg:.0f}% · build score {b['total']}", "muted", size=11))
            v.addWidget(card)
        v.addStretch(1)
        self.res_scroll.setWidget(page)

    def calculate(self):
        if not self.profile:
            return
        if self.g != "gi":
            return self._calculate_other()
        arts = self.db.artifacts("gi")
        if not arts:
            self._msg("Your inventory is empty. Scan or add artifacts on the Inventory page first.")
            return
        prof = self.current_profile()
        if not any(prof.weights.values()):
            self._msg("All stat priorities are 0, raise at least one.")
            return
        builds = A.best_builds(arts, prof, use_projected=self.projected.isChecked())
        if not self.free_check.isChecked():
            builds = [b for b in builds if not b["config"].startswith("Any set")]
        sets_info = {c["name"]: c["data"].get("bonuses", {}) for c in self.db.catalog("gi", "artifact_set")}
        set_img = self.db.catalog_images("gi", "artifact_set")
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 12)
        v.setSpacing(12)
        missing = [A.SLOT_SHORT[s] for s in A.SLOTS if not any(a["slot"] == s for a in arts)]
        if missing:
            v.addWidget(label("No saved artifact for: " + ", ".join(missing) + ". Builds below are incomplete.",
                              color="#e0b45b", wrap=True))
        if not builds:
            v.addWidget(label("No complete build could be formed from your artifacts for the selected sets. "
                              "Enable “any sets” or collect more pieces.", "muted", wrap=True, size=14))
        ideal_pieces = 0
        for i, b in enumerate(builds, 1):
            card = Card(f"Build {i}", b["config"])
            active = [(n, c) for n, c in b["sets"].items() if c >= 2]
            ch = []
            for n, c in active:
                for k in ("2", "4"):
                    if c >= int(k):
                        ch.append(chip(f"{n} {k}pc", ACCENT))
            card.add(flow_of(ch or [chip("no set bonus", MUTED)]))
            for n, c in active:
                for k in ("2", "4"):
                    txt = sets_info.get(n, {}).get(k)
                    if c >= int(k) and txt:
                        card.add(label(f"{n} ({k}): {shorten(txt, 170)}", "muted", wrap=True, size=11))
            for p, r in zip(b["pieces"], b["ratings"]):
                card.add(artifact_card(self.win, p, r, prof, set_img))
            card.add(label("Total stats from these 5 artifacts", "muted"))
            card.add(flow_of([chip(f"{A.disp(s)}  {A.fmt(s, val)}") for s, val in
                              sorted(b["totals"].items(), key=lambda kv: (-prof.weights.get(kv[0], 0), kv[0]))
                              if prof.weights.get(s, 0) > 0 or s == b["pieces"][0]["main_stat"]], 6))
            worst = min(zip(b["ratings"], b["pieces"]), key=lambda t: t[0]["pct"])
            card.add(label(f"Weakest piece: {A.SLOT_SHORT[worst[1]['slot']]} (#{worst[1]['id']}, "
                           f"{worst[0]['pct']:.0f}% of the best possible). Farm or reroll this slot first.", wrap=True,
                           color="#e0b45b"))
            avg = sum(r["pct"] for r in b["ratings"]) / len(b["ratings"])
            card.add(label(f"Average artifact rating {avg:.0f}% · build score {b['total']}", "muted", size=11))
            v.addWidget(card)
        v.addStretch(1)
        self.res_scroll.setWidget(page)
