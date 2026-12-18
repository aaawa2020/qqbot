"""Shared Qt presentation for the desktop console."""
from math import exp, sin
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

STYLE = """
QWidget { font-family:"Microsoft YaHei UI"; font-size:14px; color:#20304b;
    selection-background-color:#435ce5; selection-color:white; }
QMainWindow { background:white; }
QWidget#home, QDialog, QWizardPage, QStatusBar { background:#f2f5fa; }
QTabWidget::pane { border:0; background:#f2f5fa; }
QTabBar::tab { padding:10px 14px; background:#e9edf5; color:#50617c; border-bottom:3px solid transparent; }
QTabBar::tab:hover { background:#e1e7fd; }
QTabBar::tab:selected { background:white; color:#344eda; border-bottom-color:#4861f4; font-weight:600; }
QTabBar#nav::tab { background:transparent; padding:19px 15px 16px; }
QTabBar#nav::tab:hover { background:#f4f6ff; }
#top, QFrame#card, QWidget#form { background:white; }
#brand { color:#152749; font-size:21px; font-weight:700; }
QFrame#card { border:1px solid #dfe6f0; border-radius:13px; }
QLabel#title { font-size:18px; font-weight:600; color:#152749; }
QLabel#section { color:#3652cb; font-weight:600; padding:8px 0 4px; }
QLabel#hint { font-size:13px; color:#596a84; }
QLabel#metric { font-size:13px; color:#bfcdf7; }
QLabel#value { font-size:17px; font-weight:600; color:white; }
QPushButton { padding:8px 14px; background:white; border:1px solid #d3dceb; border-radius:7px; }
QPushButton:hover { border-color:#8595ee; color:#314dc9; background:#f4f6ff; }
QPushButton#primary { background:#4059df; color:white; border-color:#4059df; font-weight:600; }
QPushButton#primary:hover { background:#3046bf; }
QPushButton#danger { background:#fff4f4; color:#bc2e46; border-color:#f6c8d0; }
QPushButton#danger:hover { background:#ffe3e7; }
QPushButton:pressed { padding-top:9px; padding-bottom:7px; }
QPushButton:focus { border-color:#8198ff; }
QPushButton:disabled { color:#8895a8; background:#edf1f7; }
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox,QPlainTextEdit,QListWidget,QTableWidget {
    background:white; border:1px solid #d8e0ec; border-radius:7px; padding:4px 8px; }
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox { min-height:26px; }

QLineEdit:read-only { background:#f3f6fa; color:#596a84; }
QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus,QPlainTextEdit:focus { border-color:#657bf1; }
QScrollArea { border:0; background:white; }
QListWidget::item { padding:10px 6px; border-radius:6px; }
QListWidget::item:hover { background:#f3f6fd; }
QListWidget::item:selected,QTableWidget::item:selected { background:#e7edff; color:#2946c6; }
QTableWidget { gridline-color:#edf1f7; padding:0; }
QHeaderView::section { padding:8px; background:#f7f9fc; color:#51627c; border:0; }
QPlainTextEdit#feed { background:#f6f8fd; border:0; padding:10px; color:#425679; }
QScrollBar:vertical { background:transparent; width:11px; }
QScrollBar::handle:vertical { background:#c2ccde; border-radius:4px; min-height:30px; margin:1px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background:transparent; }
"""

def label(text, style="hint"):
    item = QLabel(text)
    item.setObjectName(style)
    return item


def card(parent, title, stretch=0):
    frame = QFrame()
    frame.setObjectName("card")
    parent.addWidget(frame, stretch)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(12)
    layout.addWidget(label(title, "title"))
    return layout


def logo():
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#4059df"))
    p.drawRoundedRect(0, 0, 96, 96, 27, 27)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(16, 20, 64, 49, 18, 18)
    p.drawPolygon(QPolygonF([QPointF(28, 60), QPointF(28, 80), QPointF(51, 63)]))
    for x, h in ((31, 14), (45, 30), (59, 20)):
        p.setBrush(QColor("#4059df" if x != 59 else "#13bfa8"))
        p.drawRoundedRect(x, 44-h//2, 7, h, 3, 3)
    p.end()
    return QIcon(pixmap)


class Overview(QWidget):
    def __init__(self):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(26, 14, 26, 14)
        self.setMinimumHeight(86)

    def add_metric(self, title, value):
        col = QVBoxLayout()
        col.addWidget(label(title, "metric"))
        field = label(value, "value")
        field.setTextFormat(Qt.TextFormat.PlainText)
        field.setWordWrap(True)
        col.addWidget(field)
        self.row.addLayout(col, 1)
        return field

    def paintEvent(self, event):
        from PySide6.QtGui import QLinearGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, self.width(), 0)
        gradient.setColorAt(0, QColor("#11203f"))
        gradient.setColorAt(1, QColor("#293d86"))
        p.setBrush(gradient)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(self.rect(), 15, 15)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(17):
            p.setPen(QPen(QColor(105, 213, 255, 95-i*4), 1))
            wave = QPolygonF()
            for x in range(0, 324, 3):
                y = (32*sin(x/37+i/9)+i*3-22)*exp(-((x-102)/128)**2)
                wave.append(QPointF(self.width()-x, self.height()/2+y))
            p.drawPolyline(wave)
        p.end()



STYLE += """
QComboBox::drop-down { border:0; width:32px; }
QComboBox::down-arrow { image:none; width:0; height:0; }
QComboBox:hover, QLineEdit:hover { border-color:#95a8e9; }
QComboBox QAbstractItemView, QFrame#picker { background:white; border:1px solid #c8d3ed; border-radius:8px; padding:4px; }
QFrame#picker QListView { background:white; border:0; }
QComboBox QListView::item, QFrame#picker QListView::item { padding:8px 12px; border-radius:5px; }
QComboBox QListView::item:hover, QFrame#picker QListView::item:hover { background:#f0f4ff; }
QComboBox QListView::item:selected, QFrame#picker QListView::item:selected { background:#e2ebff; color:#2347c9; }
QPushButton#tile { background:white; border:1px solid #dfe6f0; border-radius:12px; padding:0; }
QPushButton#tile:hover, QPushButton#tile:focus { background:#fafbff; border-color:#93a8fb; }
QLabel#number { font-size:26px; font-weight:700; color:#16274a; }
QPushButton#link { border:0; background:transparent; color:#3854c9; padding:3px 4px; }
QPushButton#link:hover { background:#ecf0ff; }
"""
STYLE += """
QSpinBox, QDoubleSpinBox { padding:4px 6px; }
QPushButton#step { background:#eff3fc; color:#3651ab; font-size:18px; border:0; border-radius:5px; padding:0; }
QPushButton#step:hover { background:#dde6ff; color:#213dbe; }
QPushButton#step:pressed { background:#cbd8ff; }
QPushButton#step:disabled { color:#a0abc0; background:#f5f7fb; }
QFrame#picker { padding:0; background:white; border:1px solid #cdd8ee; border-radius:9px; }
QFrame#picker QListView { outline:0; padding:0; border:0; background:white; }
QComboBox:editable QLineEdit { border:0; padding:0; background:transparent; min-height:0; }
"""
STYLE += """
QSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::up-button,QDoubleSpinBox::down-button {
    width:0; height:0; border:0; background:transparent;
}
QLineEdit#menuSearch { border:1px solid #b7c5f4; padding:4px 8px; background:#f6f8ff; min-height:26px; }
"""
