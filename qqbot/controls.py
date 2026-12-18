"""Shared controls for navigation, form selection and delivery history."""
from PySide6.QtCore import Qt, QEvent, QPoint, QSize, QRect, QSignalBlocker, QRectF, QSortFilterProxyModel
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListView, QPushButton, QSpinBox, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)
from .theme import label


class NoWheel:
    def wheelEvent(self, event):
        # Pass the wheel through to the surrounding settings page.
        event.ignore()


class Stepper(NoWheel):
    def __init__(self):
        super().__init__()

        self.lineEdit().setTextMargins(4, 0, 70, 0)
        self.steps = []
        for text, title, action in (("−", "减少", self.stepDown), ("+", "增加", self.stepUp)):
            button = QPushButton(text, self)
            button.setObjectName("step")
            button.setAccessibleName(title)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoRepeat(True)
            button.clicked.connect(action)
            self.steps.append(button)
        self.valueChanged.connect(self.update_steps)

    def update_steps(self):
        self.steps[0].setEnabled(self.value() > self.minimum())
        self.steps[1].setEnabled(self.value() < self.maximum())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for i, button in enumerate(self.steps):
            button.setGeometry(self.width()-68+i*33, (self.height()-28)//2, 30, 28)
        self.update_steps()


class IntegerField(Stepper, QSpinBox):
    pass


class DecimalField(Stepper, QDoubleSpinBox):
    pass


class GroupRow(QStyledItemDelegate):
    colors = {"已启用": ("#dcf7eb", "#087654"), "未启用": ("#edf0f5", "#53627a"),
              "暂停发送": ("#fff0da", "#a74b07")}

    def sizeHint(self, option, index):
        return QSize(160, 62)

    def paint(self, p, option, index):
        obj, state = index.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(1, 2, -1, -2)
        selected = option.state & QStyle.StateFlag.State_Selected
        p.setPen(Qt.PenStyle.NoPen)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.setBrush(QColor("#e8eeff" if selected else "#f5f7fc"))
            p.drawRoundedRect(r, 7, 7)
        bg, fg = self.colors[state]
        font = option.font
        font.setPixelSize(12)
        p.setFont(font)
        width = p.fontMetrics().horizontalAdvance(state)+24
        badge = QRect(r.right()-width-7, r.center().y()-11, width, 23)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(badge, 11, 11)
        p.setBrush(QColor(fg))
        p.drawEllipse(QPoint(badge.left()+9, badge.center().y()), 3, 3)
        p.setPen(QColor(fg))
        p.drawText(badge.adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, state)
        area = r.adjusted(9, 5, -width-12, -5)
        p.setPen(QColor("#526584"))
        p.drawText(area, Qt.AlignmentFlag.AlignBottom, obj.id)
        font.setPixelSize(14)
        font.setBold(bool(selected))
        p.setFont(font)
        p.setPen(QColor("#284bc6" if selected else "#182a47"))
        name = " ".join(obj.name.splitlines())
        p.drawText(area, Qt.AlignmentFlag.AlignTop,
                   p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, area.width()))
        p.restore()


class Choice(NoWheel, QComboBox):
    """Use the same popup for short lists and searchable collections."""
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setView(QListView())
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(9)
        self.popup = None

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#566889"), 1.7))
        x, y = self.width()-18, self.height()//2
        p.drawLine(x-4, y-2, x, y+2)
        p.drawLine(x, y+2, x+4, y-2)
        p.end()

    def showPopup(self):
        if not self.count():
            return
        if self.popup is None:
            self.popup = ChoiceMenu(self)
        self.popup.open_menu()


class GroupChoice(Choice):
    """Use the group ID for queries even when several groups share a name."""
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.setEditable(True)
        self.setInsertPolicy(self.InsertPolicy.NoInsert)
        self.setCompleter(None)
        self.lineEdit().setPlaceholderText("选择群聊或输入群号")
        self.lineEdit().textEdited.connect(lambda _: self.setToolTip(""))
        self.currentIndexChanged.connect(self.use_id)
        self.refresh_groups()

    def use_id(self, row):
        if row >= 0:
            self.setEditText(self.itemData(row))
            self.setToolTip(self.itemText(row))

    def refresh_groups(self):
        gid = self.currentText().strip()
        with QSignalBlocker(self), QSignalBlocker(self.lineEdit()):
            self.clear()
            for group in self.store.all("group"):
                self.addItem(f"{group.name}  ·  {group.id}", group.id)
            self.setCurrentIndex(self.findData(gid))
            self.setEditText(gid)

    def showPopup(self):
        self.refresh_groups()
        super().showPopup()


class MenuRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(120, 36)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(1, 1, -1, -1)
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#e8eeff" if selected else "#f2f5fb"))
            p.drawRoundedRect(r, 6, 6)
        p.setPen(QColor("#304ec5" if selected else "#253653"))
        text = option.fontMetrics.elidedText(index.data() or "", Qt.TextElideMode.ElideMiddle, r.width()-40)
        p.drawText(r.adjusted(12, 0, -26, 0), Qt.AlignmentFlag.AlignVCenter, text)
        if index.model().mapToSource(index).row() == self.parent().combo.currentIndex():
            x, y = r.right()-17, r.center().y()
            p.setPen(QPen(QColor("#3959d7"), 2))
            p.drawLine(x-5, y, x-1, y+4)
            p.drawLine(x-1, y+4, x+6, y-4)
        p.restore()


class ChoiceMenu(QFrame):
    def __init__(self, combo):
        super().__init__(combo, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.combo = combo
        self.setObjectName("picker")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.search = QLineEdit()
        self.search.setObjectName("menuSearch")
        self.search.setPlaceholderText("搜索选项，按 Enter 确认")
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        self.items = QListView()
        self.items.setItemDelegate(MenuRow(self))
        self.items.setUniformItemSizes(True)
        self.items.installEventFilter(self)
        if isinstance(combo, GroupChoice):
            self.search.setPlaceholderText("搜索群名或群号")
        self.items.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.items.setMouseTracking(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(combo.model())
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.items.setModel(self.proxy)
        self.empty = label("没有匹配项，请换个关键词")
        layout.addWidget(self.search)
        layout.addWidget(self.empty)
        layout.addWidget(self.items, 1)
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(lambda: self.choose(self.items.currentIndex()))
        self.items.clicked.connect(self.choose)
        self.items.activated.connect(self.choose)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#cdd8ee"), 1))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        p.end()

    def open_menu(self):
        searchable = self.combo.count() >= 7 or isinstance(self.combo, GroupChoice)
        self.search.setVisible(searchable)
        self.search.clear()
        self.filter("")
        rect = self.combo.screen().availableGeometry()
        anchor = self.combo.mapToGlobal(QPoint(0, 0))
        below = anchor.y()+self.combo.height()+3
        width = min(rect.width(), max(280 if searchable else 160, min(self.combo.width(), 560 if searchable else 360)))
        height = min(330, 16 + self.combo.count()*36 + (46 if searchable else 0), max(rect.bottom()-below, anchor.y()-rect.top()-3))
        y = below if below+height <= rect.bottom() else anchor.y()-height-3
        self.setGeometry(min(anchor.x(), rect.right()-width), y, width, height)
        self.show()
        (self.search if searchable else self.items).setFocus()
        self.items.scrollTo(self.items.currentIndex())

    def filter(self, text):
        self.proxy.setFilterFixedString(text.strip())
        self.empty.setVisible(not self.proxy.rowCount())
        row = 0 if text.strip() else max(0, self.combo.currentIndex())
        self.items.setCurrentIndex(self.proxy.index(row, 0))

    def choose(self, index):
        if not self.isVisible() or not index.isValid():
            return
        row = self.proxy.mapToSource(index).row()
        self.hide()
        self.combo.setCurrentIndex(row)
        self.combo.activated.emit(row)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            self.choose(self.items.currentIndex())
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            row = max(0, min(self.proxy.rowCount()-1, self.items.currentIndex().row()+step))
            self.items.setCurrentIndex(self.proxy.index(row, 0))
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.combo.hidePopup()


class Metric(QPushButton):
    def __init__(self, title, color, action):
        super().__init__()
        self.setObjectName("tile")
        self.setFixedHeight(80)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(action)
        self.title = title
        self.color = color
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(2)
        layout.addWidget(label(title))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.number = label("0", "number")
        self.detail = label("")
        row.addWidget(self.number)
        row.addWidget(self.detail)
        row.addStretch()
        layout.addLayout(row)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def display(self, count, detail):
        self.number.setText(str(count))
        self.detail.setText(detail)
        self.setAccessibleName(f"{self.title} {count} {detail}")

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.color)
        p.setPen(Qt.PenStyle.NoPen)
        color.setAlpha(24)
        p.setBrush(color)
        x = self.width()-30
        p.drawEllipse(QPoint(x, 24), 13, 13)
        color.setAlpha(255)
        p.setPen(QPen(color, 1.6))
        p.drawLine(x-4, 28, x+4, 20)
        p.drawLine(x-3, 20, x+4, 20)
        p.drawLine(x+4, 20, x+4, 27)
        p.end()


class DeliveryHistory(QWidget):
    """One segment per send, ordered oldest to newest, without message bodies."""
    colors = ("#14aa94", "#e37c49", "#8293be")

    def __init__(self):
        super().__init__()
        self.setFixedHeight(32)
        self.states = []
        self.setToolTip("从左到右按发送时间排列，每格代表一条分条发送记录。橙色包括失败和结果不明的记录。")

    def set_records(self, rows):
        states = [0 if r["status"] == "成功" else 2 if r["status"] == "发送中" else 1
                  for r in reversed(rows)]
        if states != self.states:
            self.states = states
            self.update()
        return tuple(states.count(i) for i in range(3))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        step = self.width()/50
        for i in range(50):
            p.setBrush(QColor(self.colors[self.states[i]] if i < len(self.states) else "#e9eef7"))
            p.drawRoundedRect(QRectF(i*step, 0, max(1, step-2), self.height()), 2, 2)
        p.end()


