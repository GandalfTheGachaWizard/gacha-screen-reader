"""PyQt6 desktop app: portrait list, hero header, best teammates/teams, builds."""

import re
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from PyQt6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QStackedWidget, QCheckBox, QComboBox, QDialog, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                             QScrollArea, QSpinBox, QSplitter, QStyle, QStyledItemDelegate,
                             QVBoxLayout, QWidget)

from . import screen
from .database import Database
from .games import GAMES
from .images import ImageStore
from .scraper import pretty_slug

BG, PANEL, CARD, EDGE = "#0f1117", "#151821", "#1b1f2b", "#262c3b"
TEXT, MUTED, ACCENT = "#e6e9f2", "#8d96ab", "#6c9cff"

ELEMENT_COLORS = {
    # ZZZ
    "physical": "#d9b36c", "fire": "#ef6a4a", "ice": "#6ed0e8", "electric": "#5b8cff",
    "ether": "#d86be0",
    # WW
    "aero": "#4fd6a0", "glacio": "#7ad0ff", "fusion": "#ff7a45", "electro": "#b27bff",
    "havoc": "#e0407f", "spectro": "#f2d46b",
    # Genshin
    "pyro": "#ff6b4a", "hydro": "#4a9bff", "anemo": "#5fe0c0", "dendro": "#8fd14f",
    "cryo": "#8fe0ff", "geo": "#e8b94a",
}
GAME_SHORT = {"zzz": "Zenless Zone Zero", "ww": "Wuthering Waves", "gi": "Genshin Impact"}

STYLE = f"""
* {{ font-family: 'Inter','Noto Sans','Segoe UI',sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#root, QWidget#page {{ background: {BG}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2c3345; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QFrame#card {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 14px; }}
QWidget#side {{ background: {PANEL}; border-right: 1px solid {EDGE}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 9px; padding: 7px 10px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {EDGE}; selection-background-color: #2c4a86; }}
QPushButton {{ background: {CARD}; border: 1px solid {EDGE}; border-radius: 9px; padding: 7px 14px; }}
QPushButton:hover {{ background: #232a3b; border-color: #35405a; }}
QPushButton:disabled {{ color: #5d667a; }}
QPushButton#primary {{ background: #3a67d6; border-color: #3a67d6; font-weight: 600; }}
QPushButton#primary:hover {{ background: #4a78ea; }}
QPushButton#primary:disabled {{ background: #2a3350; border-color: #2a3350; }}
QPushButton#seg {{ background: transparent; border: none; border-radius: 9px; padding: 8px 14px; color: {MUTED}; font-weight: 600; }}
QPushButton#seg:checked {{ background: #263150; color: {TEXT}; }}
QPushButton#seg:hover:!checked {{ background: #1b2030; }}
QPushButton#link {{ background: transparent; border: none; color: {ACCENT}; padding: 2px 4px; }}
QLabel#chip {{ background: #232838; border-radius: 10px; padding: 4px 10px; }}
QLabel#h {{ font-size: 15px; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#badge {{ background: #1c3a2c; color: #7be0a8; border-radius: 9px; padding: 4px 10px; font-weight: 600; }}
QProgressBar {{ background: {CARD}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QCheckBox::indicator {{ width: 36px; height: 20px; border-radius: 10px; background: #2a3042; }}
QCheckBox::indicator:checked {{ background: #3a67d6; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
"""


# ----------------------------------------------------------------- helpers
def accent_for(element: str) -> str:
    return ELEMENT_COLORS.get((element or "").lower(), ACCENT)


def rarity_color(r: str) -> str:
    return "#f2c14e" if str(r) in ("5", "S") else "#b07cf0" if str(r) in ("4", "A") else MUTED


def stars(r: str) -> str:
    return f"{r}★" if str(r).isdigit() else (f"{r}-rank" if r else "")


def tier_color(t: str) -> str:
    t = t.upper()
    if t.startswith("T0"):
        return "#f2c14e"
    if t.startswith("T1"):
        return "#7be0a8"
    if t.startswith("T2"):
        return "#6ec6ff"
    return "#9aa3b8"


def cover(pm: Optional[QPixmap], w: int, h: int, radius: int = 10, top: bool = True,
          ring: Optional[str] = None) -> QPixmap:
    """Scale to cover w x h (anchored at the top, where faces are), round the corners."""
    dpr = 2
    out = QPixmap(w * dpr, h * dpr)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(0, 0, w, h, radius, radius)
    p.setClipPath(path)
    if pm is not None and not pm.isNull():
        s = pm.scaled(w * dpr, h * dpr, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                      Qt.TransformationMode.SmoothTransformation)
        x = (s.width() - w * dpr) // 2
        y = 0 if top else (s.height() - h * dpr) // 2
        p.drawPixmap(QRect(0, 0, w, h), s, QRect(x, y, w * dpr, h * dpr))   # target = logical px
    else:
        p.fillRect(0, 0, w, h, QColor("#202636"))
    if ring:
        p.setClipping(False)
        p.setPen(QPen(QColor(ring), 2.5))
        p.drawRoundedRect(1, 1, w - 2, h - 2, radius, radius)
    p.end()
    return out


class ImageHub(QObject):
    """Loads portraits/icons in the background and hands out QPixmaps."""
    loaded = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.store = ImageStore()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.pix: Dict[str, QPixmap] = {}
        self.pending = set()
        self.lock = threading.Lock()

    def pixmap(self, url: str) -> Optional[QPixmap]:
        if not url:
            return None
        pm = self.pix.get(url)
        if pm is not None:
            return pm
        path = self.store.cached(url)
        if path is not None:
            pm = QPixmap(str(path))
            self.pix[url] = pm
            return pm
        self.request(url)
        return None

    def request(self, url: str):
        with self.lock:
            if url in self.pending:
                return
            self.pending.add(url)

        def work():
            self.store.get(url)
            with self.lock:
                self.pending.discard(url)
            self.loaded.emit(url)
        self.pool.submit(work)

    def prefetch(self, urls: List[str]):
        for u in urls:
            if u and not self.store.cached(u):
                self.request(u)


class Portrait(QLabel):
    clicked = pyqtSignal(str)

    def __init__(self, hub: ImageHub, url: str, w: int, h: int, radius: int = 10,
                 slug: str = "", ring: Optional[str] = None, top: bool = True, tip: str = ""):
        super().__init__()
        self.hub, self.url, self.w, self.h = hub, url, w, h
        self.radius, self.slug, self.ring, self.top = radius, slug, ring, top
        self.setFixedSize(w, h)
        if tip:
            self.setToolTip(tip)
        if slug:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        hub.loaded.connect(self._maybe)
        self._paint()

    def _maybe(self, url):
        if url == self.url:
            self._paint()

    def _paint(self):
        self.setPixmap(cover(self.hub.pixmap(self.url), self.w, self.h, self.radius, self.top, self.ring))

    def mouseReleaseEvent(self, e):
        if self.slug and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.slug)


class Bar(QWidget):
    def __init__(self, value: float, color: str, h: int = 6):
        super().__init__()
        self.value, self.color = max(0.0, min(100.0, value)), color
        self.setFixedHeight(h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#262c3b"))
        p.drawRoundedRect(0, 0, self.width(), self.height(), 3, 3)
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(0, 0, int(self.width() * self.value / 100), self.height(), 3, 3)


class FlowLayout(QLayout):
    def __init__(self, spacing: int = 10):
        super().__init__()
        self._items, self._sp = [], spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._do(r, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do(self, rect, test):
        x, y, lh = rect.x(), rect.y(), 0
        for it in self._items:
            sz = it.sizeHint()
            if x + sz.width() > rect.right() + 1 and lh > 0:
                x, y, lh = rect.x(), y + lh + self._sp, 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), sz))
            x += sz.width() + self._sp
            lh = max(lh, sz.height())
        return y + lh - rect.y()


def clear_layout(layout) -> None:
    """Remove every item now. Widgets are detached at once so a stale row can never linger on screen."""
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


def label(text: str, name: str = "", wrap: bool = False, bold: bool = False, size: int = 0,
          color: str = "") -> QLabel:
    lb = QLabel(text)
    lb.setTextFormat(Qt.TextFormat.PlainText)       # scraped text is never interpreted as HTML
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    st = []
    if bold:
        st.append("font-weight:700")
    if size:
        st.append(f"font-size:{size}px")
    if color:
        st.append(f"color:{color}")
    if st:
        lb.setStyleSheet(";".join(st))
    return lb


def shorten(text: str, n: int = 340) -> str:
    """Trim at a word boundary with an ellipsis (never mid-word)."""
    text = (text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def chip(text: str, color: str = "") -> QLabel:
    lb = label(text, "chip")
    if color:
        lb.setStyleSheet(f"color:{color};")
    return lb


def flow_of(chips: List[QWidget], spacing: int = 8) -> QWidget:
    w = QWidget()
    f = FlowLayout(spacing)
    w.setLayout(f)
    for c in chips:
        f.addWidget(c)
    return w


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = ""):
        super().__init__()
        self.setObjectName("card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(18, 16, 18, 16)
        self.v.setSpacing(10)
        if title:
            row = QHBoxLayout()
            row.addWidget(label(title, "h"))
            if subtitle:
                row.addWidget(label(subtitle, "muted"))
            row.addStretch(1)
            self.v.addLayout(row)

    def add(self, w):
        if isinstance(w, QWidget):
            self.v.addWidget(w)
        else:
            self.v.addLayout(w)


# ---------------------------------------------------------- character list
class CharDelegate(QStyledItemDelegate):
    def __init__(self, hub: ImageHub):
        super().__init__()
        self.hub = hub

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 68)

    def paint(self, p: QPainter, option, index):
        c = index.data(Qt.ItemDataRole.UserRole)
        r = option.rect.adjusted(6, 3, -6, -3)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hov = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if sel or hov:
            path = QPainterPath()
            path.addRoundedRect(r.x(), r.y(), r.width(), r.height(), 11, 11)
            p.fillPath(path, QColor("#26325a" if sel else "#1b2030"))
        acc = accent_for(c.get("element", ""))
        p.fillRect(QRect(r.x() + 2, r.y() + 12, 3, r.height() - 24), QColor(acc))
        p.drawPixmap(r.x() + 12, r.y() + 4, cover(self.hub.pixmap(c.get("image", "")), 54, 54, 10))
        f = QFont(option.font)
        f.setBold(True)
        f.setPointSizeF(10.5)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRect(r.x() + 76, r.y() + 8, r.width() - 80, 22), Qt.AlignmentFlag.AlignVCenter, c["name"])
        f.setBold(False)
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(QColor(rarity_color(c.get("rarity", ""))))
        p.drawText(QRect(r.x() + 76, r.y() + 32, 44, 20), Qt.AlignmentFlag.AlignVCenter,
                   stars(c.get("rarity", "")))
        p.setPen(QColor(acc))
        sub = " · ".join(x for x in (c.get("element"), c.get("role")) if x)
        p.drawText(QRect(r.x() + 120, r.y() + 32, r.width() - 124, 20), Qt.AlignmentFlag.AlignVCenter, sub)
        p.restore()


class Bus(QObject):
    progress = pyqtSignal(int, int, str)
    update_done = pyqtSignal(object)
    update_failed = pyqtSignal(str)
    scanned = pyqtSignal(object)
    scan_failed = pyqtSignal(str)


class SafetyDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("What this app does to your game")
        v = QVBoxLayout(self)
        v.setSpacing(10)
        v.addWidget(label("Read-only by design", "h"))
        cmds = "\n".join(f"  •  {k} {' / '.join(sorted(s)) if s else ''}".rstrip()
                         for k, s in screen.ALLOWED_COMMANDS.items())
        txt = (
            "The only things this app ever does with your game:\n\n"
            "  1. Takes a screenshot of the screen through the compositor (grim), the same way OBS "
            "or a screenshot key does.\n"
            "  2. Reads window positions from the compositor (hyprctl clients/monitors).\n"
            "  3. Runs OCR on that image in memory (tesseract) and looks the names up in a local database.\n\n"
            "It never opens, attaches to, hooks or reads the game process or its memory, never injects code "
            "or DLLs, and never sends keyboard/mouse input. It shows its own separate window; nothing is "
            "drawn into the game.\n\n"
            "Network use: only prydwen.gg, cdn.prydwen.gg and game8.co (public web pages) to build the local database.\n\n"
            f"Code-enforced allow-list of external programs:\n{cmds}\n\n"
            "Anything else is rejected before it runs. No third-party tool can promise you zero risk "
            "with a publisher's rules, but this does not touch the game."
        )
        lb = label(txt, wrap=True)
        lb.setMinimumWidth(520)
        v.addWidget(lb)
        b = QPushButton("Close")
        b.clicked.connect(self.accept)
        v.addWidget(b, alignment=Qt.AlignmentFlag.AlignRight)


# ------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Gacha Screen Reader")
        self.resize(1360, 860)
        self.db = Database()
        self.hub = ImageHub()
        self.bus = Bus()
        self.cancel = threading.Event()
        self.updating = self.scanning = False
        self.last_detected = None
        self.names: Dict[str, str] = {}
        self.imgs: Dict[str, str] = {}
        self.cat_imgs: Dict[str, Dict[str, str]] = {"weapon": {}, "artifact_set": {}}
        self.game_key = "zzz"
        self.current_slug = ""
        self._build_ui()
        for sig, slot in ((self.bus.progress, self._on_progress), (self.bus.update_done, self._on_update_done),
                          (self.bus.update_failed, self._on_update_failed), (self.bus.scanned, self._on_scanned),
                          (self.bus.scan_failed, self._on_scan_failed)):
            sig.connect(slot)
        self.hub.loaded.connect(lambda _u: self.listw.viewport().update())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.scan_now)
        self.set_game("zzz")
        QTimer.singleShot(400, self._first_run_check)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar = QWidget()
        bar.setStyleSheet(f"QWidget#bar{{background:{PANEL}; border-bottom:1px solid {EDGE};}}")
        bar.setObjectName("bar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(16, 10, 16, 10)
        hb.setSpacing(8)
        hb.addWidget(label("Gacha Screen Reader", bold=True, size=16))
        hb.addSpacing(14)
        self.nav = QButtonGroup(self)
        for i, name in enumerate(("Characters", "Inventory", "Build calculator")):
            nb = QPushButton(name)
            nb.setObjectName("seg")
            nb.setCheckable(True)
            nb.clicked.connect(lambda _=False, idx=i: self.set_view(idx))
            self.nav.addButton(nb, i)
            hb.addWidget(nb)
        self.nav.button(0).setChecked(True)
        hb.addSpacing(10)
        sep = QFrame()
        sep.setFixedSize(1, 22)
        sep.setStyleSheet(f"background:{EDGE};")
        hb.addWidget(sep)
        hb.addSpacing(6)
        self.seg = QButtonGroup(self)
        self.game_btns = []
        for k, g in GAMES.items():
            b = QPushButton(g.name)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setProperty("key", k)
            b.clicked.connect(lambda _=False, key=k: self.set_game(key))
            self.seg.addButton(b)
            self.game_btns.append(b)
            hb.addWidget(b)
        self.game_sep = sep
        hb.addStretch(1)
        hb.addWidget(label("● READ-ONLY · screenshots + OCR only", "badge"))
        safety = QPushButton("Safety")
        safety.setObjectName("link")
        safety.clicked.connect(lambda: SafetyDialog(self).exec())
        hb.addWidget(safety)
        self.update_btn = QPushButton("Update database")
        self.update_btn.setObjectName("primary")
        self.update_btn.setToolTip("Scrape prydwen.gg (and game8.co for Genshin teams) now")
        self.update_btn.clicked.connect(lambda: self.start_update(False))
        self.update_all_btn = QPushButton("All games")
        self.update_all_btn.clicked.connect(lambda: self.start_update(True))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel.set)
        for w in (self.update_btn, self.update_all_btn, self.cancel_btn):
            hb.addWidget(w)
        outer.addWidget(bar)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        outer.addWidget(self.progress)

        body = QSplitter()
        body.setHandleWidth(1)
        self.stack = QStackedWidget()
        self.stack.addWidget(body)
        outer.addWidget(self.stack, 1)

        side = QWidget()
        side.setObjectName("side")
        side.setMinimumWidth(300)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 12, 6, 8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search characters…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_list)
        sv.addWidget(self.search)
        self.listw = QListWidget()
        self.listw.setMouseTracking(True)
        self.listw.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.listw.setItemDelegate(CharDelegate(self.hub))
        self.listw.currentItemChanged.connect(self._on_select)
        sv.addWidget(self.listw, 1)
        self.count_lbl = label("", "muted")
        sv.addWidget(self.count_lbl)
        body.addWidget(side)

        right = QWidget()
        right.setObjectName("page")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(16, 12, 16, 10)
        rv.setSpacing(10)

        scanbar = QFrame()
        scanbar.setObjectName("card")
        sb = QHBoxLayout(scanbar)
        sb.setContentsMargins(14, 8, 14, 8)
        self.live = QCheckBox("Live scan")
        self.live.toggled.connect(self._toggle_live)
        self.source = QComboBox()
        self.source.addItem("Game window", "window")
        self.source.addItem("Whole screen", "screen")
        self.interval = QSpinBox()
        self.interval.setRange(2, 120)
        self.interval.setValue(5)
        self.interval.setSuffix(" s")
        self.interval.valueChanged.connect(
            lambda: self.live.isChecked() and self.timer.start(self.interval.value() * 1000))
        self.auto_show = QCheckBox("Auto-open")
        self.auto_show.setChecked(True)
        self.auto_show.setToolTip("Jump to the first character detected on screen")
        scan_btn = QPushButton("Scan now")
        scan_btn.clicked.connect(self.scan_now)
        for w in (self.live, self.source, label("every", "muted"), self.interval, self.auto_show, scan_btn):
            sb.addWidget(w)
        self.scan_status = label("Scanner idle", "muted")
        sb.addWidget(self.scan_status, 1)
        rv.addWidget(scanbar)

        self.detect_strip = QWidget()
        self.detect_row = QHBoxLayout(self.detect_strip)
        self.detect_row.setContentsMargins(0, 0, 0, 0)
        self.detect_row.setSpacing(8)
        self.detect_strip.setVisible(False)
        rv.addWidget(self.detect_strip)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rv.addWidget(self.scroll, 1)
        body.addWidget(right)
        body.setSizes([330, 1030])
        from .gui_inventory import CalculatorPage, InventoryPage     # imported late: it imports this module
        self.inv_page = InventoryPage(self)
        self.calc_page = CalculatorPage(self)
        self.stack.addWidget(self.inv_page)
        self.stack.addWidget(self.calc_page)
        self.statusBar().setStyleSheet(f"background:{PANEL}; color:{MUTED};")
        self.statusBar().showMessage("Ready")

    def set_view(self, idx: int):
        self.stack.setCurrentIndex(idx)
        self.nav.button(idx).setChecked(True)
        for b in self.game_btns + [self.game_sep]:
            b.setVisible(idx == 0)                  # game picker only applies to the Characters view
        if idx == 1:
            self.inv_page.refresh()
        elif idx == 2:
            self.calc_page.refresh()

    # --------------------------------------------------------- game / list
    def set_game(self, key: str):
        self.game_key = key
        for b in self.seg.buttons():
            b.setChecked(b.property("key") == key)
        self.search.clear()
        self.reload_list()

    def reload_list(self, *_):
        rows = self.db.characters(self.game_key)
        self.names = {c["slug"]: c["name"] for c in rows}
        self.imgs = {c["slug"]: c.get("image") or "" for c in rows}
        self.listw.blockSignals(True)
        self.listw.clear()
        for c in rows:
            it = QListWidgetItem(c["name"])
            it.setData(Qt.ItemDataRole.UserRole, c)
            self.listw.addItem(it)
        self.listw.blockSignals(False)
        self.hub.prefetch([c.get("image") for c in rows])
        self.cat_imgs = {k: self.db.catalog_images("gi", k) for k in ("weapon", "artifact_set")}
        self.filter_list()
        n = self.db.counts(self.game_key)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(n["last_update"])) if n["last_update"] else "never"
        self.count_lbl.setText(f"{n['total']} characters · updated {when}")
        self.statusBar().showMessage(f"{GAME_SHORT[self.game_key]}: {n['with_builds']} builds loaded")
        if not rows:
            self._show_empty()
        elif self.listw.count():
            self.listw.setCurrentRow(0)

    def filter_list(self, *_):
        q = self.search.text().strip().lower()
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            c = it.data(Qt.ItemDataRole.UserRole)
            it.setHidden(bool(q) and q not in f"{c['name']} {c.get('element', '')} {c.get('role', '')}".lower())

    def show_character(self, slug: str, game: Optional[str] = None):
        if game and game != self.game_key:
            self.set_game(game)
        for i in range(self.listw.count()):
            if self.listw.item(i).data(Qt.ItemDataRole.UserRole)["slug"] == slug:
                self.search.clear()
                self.filter_list()
                self.listw.setCurrentRow(i)
                self.listw.scrollToItem(self.listw.item(i), QListWidget.ScrollHint.PositionAtCenter)
                return

    def _on_select(self, cur, _prev):
        if cur:
            self.current_slug = cur.data(Qt.ItemDataRole.UserRole)["slug"]
            self.render_detail(self.current_slug)

    # ------------------------------------------------------------- detail
    def _show_empty(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch(1)
        v.addWidget(label("No data for this game yet", "h", size=20), alignment=Qt.AlignmentFlag.AlignCenter)
        v.addWidget(label("Press “Update database” to scrape it live.", "muted"),
                    alignment=Qt.AlignmentFlag.AlignCenter)
        v.addStretch(2)
        self.scroll.setWidget(w)

    def portrait(self, slug: str, w: int, h: int, ring: Optional[str] = None, radius: int = 10,
                 tip: bool = True) -> Portrait:
        p = Portrait(self.hub, self.imgs.get(slug, ""), w, h, radius, slug, ring, True,
                     self.names.get(slug, pretty_slug(slug)) if tip else "")
        p.clicked.connect(self.show_character)
        return p

    def render_detail(self, slug: str):
        row = self.db.get(self.game_key, slug)
        if not row:
            return
        d = row.get("data") or {}
        acc = accent_for(row.get("element") or (d.get("info") or {}).get("element", ""))
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 12)
        v.setSpacing(12)
        v.addWidget(self._hero(row, d, acc))
        if not d:
            v.addWidget(label("No build data yet. Press “Update database”.", "muted"))
        else:
            for card in (self._teammates(slug, acc), self._teams(slug, d, acc), self._weapons(d, acc),
                         self._sets(d, acc), self._echoes(d), self._guide(d, acc), self._usage(d, acc),
                         self._notable(d)):
                if card is not None:
                    v.addWidget(card)
            v.addWidget(self._footer(row, d))
        v.addStretch(1)
        self.scroll.setWidget(page)
        self.scroll.verticalScrollBar().setValue(0)

    def _hero(self, row, d, acc) -> QFrame:
        f = QFrame()
        f.setObjectName("card")
        f.setStyleSheet(f"QFrame#card{{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,"
                        f"stop:0 {acc}55, stop:0.55 {CARD}, stop:1 {CARD}); border:1px solid {acc}88;}}")
        h = QHBoxLayout(f)
        h.setContentsMargins(18, 18, 22, 18)
        h.setSpacing(20)
        info = d.get("info") or {}
        h.addWidget(Portrait(self.hub, row.get("image") or "", 170, 230, 16, ring=acc, tip=row["name"]))
        c = QVBoxLayout()
        c.setSpacing(8)
        c.addWidget(label(row["name"], size=30, bold=True))
        tags = QHBoxLayout()
        tags.setSpacing(6)
        r = row.get("rarity") or info.get("rarity") or ""
        if r:
            tags.addWidget(chip(stars(r), rarity_color(r)))
        el = row.get("element") or info.get("element")
        if el:
            tags.addWidget(chip(el, acc))
        for t in (row.get("role"), d.get("role"), info.get("weapon_type")):
            if t:
                tags.addWidget(chip(t))
        for t in (d.get("tiers") or [])[:4]:
            tags.addWidget(chip(f"Tier {t}", tier_color(t)))
        tags.addStretch(1)
        c.addLayout(tags)
        extra = " · ".join(x for x in (info.get("title"), info.get("organization"),
                                       f"Constellation {info['constellation']}"
                                       if info.get("constellation") else "") if x)
        if extra:
            c.addWidget(label(extra, "muted"))
        if d.get("stats"):
            grid = QGridLayout()
            grid.setHorizontalSpacing(22)
            grid.setVerticalSpacing(4)
            for i, (k, val) in enumerate(d["stats"].items()):
                grid.addWidget(label(k, "muted", size=11), (i // 5) * 2, i % 5)
                grid.addWidget(label(val, bold=True, size=15), (i // 5) * 2 + 1, i % 5)
            c.addSpacing(6)
            c.addLayout(grid)
        c.addStretch(1)
        h.addLayout(c, 1)
        return f

    def _teammates(self, slug: str, acc: str) -> Optional[Card]:
        mates = self.db.best_teammates(self.game_key, slug, 8)
        if not mates:
            return None
        card = Card("Best teammates", "ranked from team guides")
        tiles = []
        for m in mates:
            t = QWidget()
            t.setFixedWidth(128)
            tv = QVBoxLayout(t)
            tv.setContentsMargins(0, 0, 0, 0)
            tv.setSpacing(4)
            tv.addWidget(self.portrait(m["slug"], 128, 150, radius=12), alignment=Qt.AlignmentFlag.AlignHCenter)
            tv.addWidget(label(m["name"], bold=True), alignment=Qt.AlignmentFlag.AlignHCenter)
            tv.addWidget(Bar(m["score"], acc, 5))
            why = []
            if m["own_total"]:
                why.append(f"{m['own']}/{m['own_total']} of its teams")
            if m["others"]:
                why.append(f"+{m['others']} other guides")
            tv.addWidget(label(" · ".join(why) or f"{m['score']}%", "muted", size=11, wrap=True))
            tiles.append(t)
        card.add(flow_of(tiles, 12))
        return card

    def _team_row(self, team: Dict, focus: str, acc: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        for s in team.get("slots", []):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(self.portrait(s["main"], 76, 100, acc if s["main"] == focus else None, 11),
                          alignment=Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(label(self.names.get(s["main"], pretty_slug(s["main"])), size=11),
                          alignment=Qt.AlignmentFlag.AlignHCenter)
            alts = QHBoxLayout()
            alts.setSpacing(3)
            for a in s.get("alts", [])[:3]:
                alts.addWidget(self.portrait(a, 30, 30, radius=15))
            alts.addStretch(1)
            col.addLayout(alts)
            col.addStretch(1)
            h.addLayout(col)
        text = QVBoxLayout()
        text.setSpacing(4)
        if team.get("title"):
            text.addWidget(label(team["title"], bold=True, wrap=True))
        if team.get("stats"):
            text.addWidget(label(team["stats"], "muted", size=11, wrap=True))
        if team.get("note"):
            text.addWidget(label(shorten(team["note"], 420), wrap=True, color="#c3c9d8"))
        if any(s.get("alts") for s in team.get("slots", [])):
            text.addWidget(label("Small circles = alternative picks for that slot", "muted", size=10))
        text.addStretch(1)
        h.addSpacing(8)
        h.addLayout(text, 1)
        return w

    def _teams(self, slug: str, d: Dict, acc: str) -> Optional[Card]:
        own = d.get("teams") or []
        other = self.db.teams_featuring(self.game_key, slug, 3 if own else 5)
        if not own and not other:
            return None
        src = "from Game8" if own and own[0].get("source") == "Game8" else "from Prydwen"
        card = Card("Best teams", src if own else "")
        for t in own[:6]:
            card.add(self._team_row(t, slug, acc))
            card.add(self._sep())
        if other:
            card.add(label("Also recommended in other characters’ guides" if own else
                           "Featured in other characters’ team guides", "muted"))
            for t in other:
                src_name = self.names.get(t["from"], t["from"])
                card.add(self._team_row({**t, "title": f"From {src_name}’s guide"}, slug, acc))
                card.add(self._sep())
        return card

    @staticmethod
    def _sep() -> QFrame:
        s = QFrame()
        s.setFixedHeight(1)
        s.setStyleSheet(f"background:{EDGE};")
        return s

    def icons_for(self, e: Dict, kind: Optional[str]) -> List[str]:
        """Image URLs for a weapon/set entry. Genshin entries have no icon on the page, so use the
        catalog (a set combo like 'A [2PC] + B [2PC]' yields two icons)."""
        if e.get("icon"):
            return [e["icon"]]
        if self.game_key != "gi" or not kind:
            return []
        out = []
        for part in re.split(r"\s*\+\s*", e["name"]):
            nm = re.sub(r"\s*\[\d?PC\]", "", part).strip()
            url = self.cat_imgs.get(kind, {}).get(self.db._key(nm))
            if url:
                out.append(url)
        return out

    def icon_widget(self, urls: List[str]) -> QWidget:
        if len(urls) >= 2:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            for u in urls[:2]:
                h.addWidget(Portrait(self.hub, u, 23, 48, 8, top=False))
            w.setFixedSize(48, 48)
            return w
        return Portrait(self.hub, urls[0] if urls else "", 48, 48, 10, top=False)

    def _gear_rows(self, items: List[Dict], acc: str, limit: int = 6, kind: Optional[str] = None) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        hidden = []
        for i, e in enumerate(items):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(12)
            h.addWidget(self.icon_widget(self.icons_for(e, kind)), alignment=Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(3)
            top = QHBoxLayout()
            top.addWidget(label(e["name"], bold=True))
            top.addStretch(1)
            sc = e.get("score", "")
            if sc:
                top.addWidget(label(sc, bold=True, color=acc))
            col.addLayout(top)
            try:
                col.addWidget(Bar(min(float(sc.strip("%")), 100), acc, 5))
            except ValueError:
                pass
            if e.get("note"):
                col.addWidget(label(shorten(e["note"]), "muted", wrap=True, size=12))
            h.addLayout(col, 1)
            v.addWidget(row)
            if i >= limit:
                row.setVisible(False)
                hidden.append(row)
        if hidden:
            b = QPushButton(f"Show {len(hidden)} more")
            b.setObjectName("link")

            def expand():
                for r in hidden:
                    r.setVisible(True)
                b.setVisible(False)
            b.clicked.connect(expand)
            v.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
        return box

    def _weapons(self, d, acc):
        if not d.get("weapons"):
            return None
        title = {"zzz": "Best W-Engines", "ww": "Best weapons", "gi": "Most used weapons"}[self.game_key]
        c = Card(title, "priority order" if self.game_key == "zzz" else "")
        c.add(self._gear_rows(d["weapons"], acc, kind="weapon"))
        return c

    def _sets(self, d, acc):
        if not d.get("sets"):
            return None
        title = {"zzz": "Best Drive Disc sets", "ww": "Best Echo sets", "gi": "Most used artifact sets"}[self.game_key]
        c = Card(title)
        c.add(self._gear_rows(d["sets"], acc, kind="artifact_set"))
        return c

    def _echoes(self, d):
        if not d.get("echoes"):
            return None
        c = Card("Main echoes")
        row = QHBoxLayout()
        row.setSpacing(14)
        for e in d["echoes"]:
            col = QVBoxLayout()
            col.addWidget(Portrait(self.hub, e.get("icon", ""), 64, 64, 14, top=False, tip=e["name"]),
                          alignment=Qt.AlignmentFlag.AlignHCenter)
            nm = label(e["name"], size=11, wrap=True)
            nm.setFixedWidth(90)
            nm.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(nm, alignment=Qt.AlignmentFlag.AlignHCenter)
            row.addLayout(col)
        row.addStretch(1)
        c.add(row)
        return c

    def _guide(self, d, acc):
        g = d.get("guide") or {}
        if not (g.get("main_stats") or g.get("endgame") or g.get("skills") or g.get("substats")):
            return None
        c = Card("Stats & skills")
        if g.get("main_stats"):
            c.add(label("Main stats", "muted"))
            c.add(flow_of([chip(f"{a}  ›  {b}", acc) for a, b in g["main_stats"]]))
        if g.get("substats"):
            c.add(label("Substat priority", "muted"))
            c.add(label(g["substats"], bold=True, wrap=True))
        if g.get("endgame"):
            c.add(label("Endgame stat targets", "muted"))
            c.add(flow_of([chip(f"{a}  {b}") for a, b in g["endgame"]]))
        if g.get("skills"):
            c.add(label("Skill level priority", "muted"))
            c.add(flow_of([chip(f"{i}  {s}", acc if i == 1 else "") for i, s in enumerate(g["skills"], 1)], 6))
        for n in g.get("notes", [])[:2]:
            c.add(label(n, "muted", wrap=True))
        return c

    def _usage(self, d, acc):
        u = d.get("usage")
        if not u or not (u.get("main_stats") or u.get("constellations")):
            return None
        c = Card("Player usage", f"Enka sample {u.get('sample', '?')} · {u.get('updated', '')}")
        for slot, entries in (u.get("main_stats") or {}).items():
            c.add(label(f"{slot} main stat", "muted"))
            for e in entries[:3]:
                row = QHBoxLayout()
                row.addWidget(label(e["name"]), 1)
                row.addWidget(label(e["score"], bold=True, color=acc))
                c.add(row)
                try:
                    c.add(Bar(float(e["score"].strip("%")), acc, 4))
                except ValueError:
                    pass
        if u.get("constellations"):
            c.add(label("Constellation ownership", "muted"))
            c.add(flow_of([chip(f"{e['name']}  {e['score']}") for e in u["constellations"]]))
        return c

    def _notable(self, d):
        n = d.get("notable") or []
        if not n:
            return None
        c = Card("Notable teammates", "Game8")
        for e in n[:6]:
            row = QHBoxLayout()
            row.setSpacing(12)
            row.addWidget(self.portrait(e["slug"], 44, 44, radius=22), alignment=Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.addWidget(label(self.names.get(e["slug"], pretty_slug(e["slug"])), bold=True))
            col.addWidget(label(e.get("note", ""), "muted", wrap=True, size=12))
            row.addLayout(col, 1)
            c.add(row)
        return c

    def _footer(self, row, d) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 0, 0, 0)
        when = (time.strftime("%Y-%m-%d %H:%M", time.localtime(row["build_updated"]))
                if row.get("build_updated") else "?")
        h.addWidget(label(f"Scraped {when}" + (f" · {d['page_updated']}" if d.get("page_updated") else ""),
                          "muted", size=11))
        for text, url in (("Prydwen", d.get("url")), ("Game8", d.get("game8_url"))):
            if url:
                b = QPushButton(f"Open on {text}")
                b.setObjectName("link")
                b.clicked.connect(lambda _=False, u=url: webbrowser.open(u))
                h.addWidget(b)
        h.addStretch(1)
        return w

    # --------------------------------------------------------------- update
    def _first_run_check(self):
        if self.db.counts(self.game_key)["total"] == 0:
            if QMessageBox.question(self, "Download data",
                                    f"No data for {GAME_SHORT[self.game_key]} yet.\n"
                                    "Scrape the web now? (about a minute)") == QMessageBox.StandardButton.Yes:
                self.start_update(False)

    def start_update(self, everything: bool):
        if self.updating:
            return
        self.updating = True
        self.cancel.clear()
        for b in (self.update_btn, self.update_all_btn):
            b.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        game = self.game_key

        def run():
            try:
                res = (self.db.update_all(self.bus.progress.emit, self.cancel) if everything
                       else [self.db.update_game(game, self.bus.progress.emit, self.cancel)])
                self.bus.update_done.emit(res)
            except Exception as e:
                self.bus.update_failed.emit(str(e))
        threading.Thread(target=run, daemon=True).start()

    def _on_progress(self, done, total, msg):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.statusBar().showMessage(msg)

    def _finish_update(self):
        self.updating = False
        for b in (self.update_btn, self.update_all_btn):
            b.setEnabled(True)
        self.cancel_btn.setVisible(False)
        self.progress.setVisible(False)
        keep = self.current_slug
        self.reload_list()
        if keep:
            self.show_character(keep)

    def _on_update_done(self, results):
        self._finish_update()
        failed = sum(len(r["failed"]) for r in results)
        ok = sum(r["ok"] for r in results)
        self.statusBar().showMessage(f"Updated {ok} characters" + (f", {failed} failed" if failed else "")
                                     + (" (cancelled)" if any(r["cancelled"] for r in results) else ""))
        if failed:
            QMessageBox.warning(self, "Some pages failed",
                                "\n".join(f"{s}: {e}" for r in results for s, e in r["failed"][:8]))

    def _on_update_failed(self, err):
        self._finish_update()
        QMessageBox.critical(self, "Update failed", err)

    # ----------------------------------------------------------------- scan
    def _toggle_live(self, on):
        if on:
            self.timer.start(self.interval.value() * 1000)
            self.scan_now()
        else:
            self.timer.stop()
            self.scan_status.setText("Scanner idle")

    def scan_now(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_status.setText("Scanning…")
        chars = {k: self.db.characters(k) for k in GAMES}
        source = self.source.currentData()
        game = self.game_key if source == "screen" else None   # window mode auto-detects the game

        def run():
            try:
                self.bus.scanned.emit(screen.scan(chars, game, source))
            except Exception as e:
                self.bus.scan_failed.emit(str(e))
        threading.Thread(target=run, daemon=True).start()

    def _clear_strip(self):
        clear_layout(self.detect_row)

    def _on_scanned(self, res):
        self.scanning = False
        m = res["matches"]
        if not m:
            self.scan_status.setText(f"No known character on screen ({res['chars']} chars read)")
            self.detect_strip.setVisible(False)
            return
        gk = res["game"] or self.game_key
        self.scan_status.setText(f"Detected in {GAME_SHORT.get(gk, gk)}")
        self._clear_strip()
        self.detect_row.addWidget(label("On screen:", "muted"))
        for c in m[:6]:
            b = QPushButton()
            lay = QHBoxLayout(b)
            lay.setContentsMargins(6, 3, 12, 3)
            lay.setSpacing(8)
            lay.addWidget(Portrait(self.hub, c.get("image") or "", 30, 30, 15))
            lay.addWidget(label(c["name"], bold=True))
            b.setMinimumHeight(40)
            b.clicked.connect(lambda _=False, s=c["slug"], g=gk: self.show_character(s, g))
            self.detect_row.addWidget(b)
        self.detect_row.addStretch(1)
        self.detect_strip.setVisible(True)
        key = (gk, m[0]["slug"])
        if self.auto_show.isChecked() and key != self.last_detected:
            self.last_detected = key
            self.show_character(m[0]["slug"], gk)

    def _on_scan_failed(self, err):
        self.scanning = False
        self.scan_status.setText(f"Scan failed: {err}")


def run_gui() -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Gacha Screen Reader")
    app.setDesktopFileName("gacha-screen-reader")
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.show()
    return app.exec()
