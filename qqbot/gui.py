import json
import uuid
import time
from dataclasses import fields, replace
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLineEdit, QTextEdit, QPlainTextEdit, QPushButton, QLabel, QCheckBox,
    QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTabWidget, QScrollArea,
    QSplitter, QMessageBox, QFileDialog, QTableWidget, QTableWidgetItem,
    QSystemTrayIcon, QMenu, QSizePolicy, QInputDialog, QWizard, QWizardPage)
from .config import Provider, Role, Group, Connection, KINDS
from .runtime import Runtime
from .controls import GroupChoice, GroupRow, Choice, DecimalField, IntegerField, Metric, DeliveryHistory
from .theme import Overview, card, label, logo
from .personal import UNASSIGNED
from .api_debug_gui import ApiDebugPage


LABELS = {
    "id": "标识", "name": "名称", "base_url": "API 基础地址", "model": "模型 ID",
    "timeout": "超时（秒）", "temperature": "温度", "max_tokens": "最大输出 token",
    'reasoning_api':'思考参数协议','reasoning_effort':'API 思考强度',
    'memory_reasoning_effort':'记忆提炼思考强度','memory_tokens':'记忆输出预算（含思考 token）',
    'structured_output':'记忆 JSON 输出','token_parameter':'输出预算参数名',
    "prompt": "角色提示词", "nickname": "机器人称呼", "tone": "语气", "examples": "回复示例",
    "enabled": "启用该群", "provider_id": "API 服务", "role_id": "角色", "automatic": "根据上下文自动接话",
    "mention": "被 @ 时回复", "quote": "引用机器人时回复", "keyword_enabled": "启用关键词触发",
    "keywords": "关键词（每行一个）", "member_enabled": "启用指定成员触发", "members": "成员 QQ 号（每行一个）",
    "activity": "自动接话活跃度", "aggregate_seconds": "聚合等待（秒）", "cooldown": "自动接话冷却（秒）",
    "auto_per_minute": "每分钟最多自动回复轮数", "queue_limit": "等待队列上限", "recent_limit": "近期消息保留条数",
    "context_chars": "近期上下文字数上限", "memory_enabled": "启用长期记忆", "memory_mode": "记忆判断方式",
    "memory_scope": "记忆素材范围",
    "memory_every": "触发条数（仅按条数模式）",
    'share_real_facts':'共享已明确确认的成员现实信息（默认关闭）',
    "max_parts": "每轮建议回复条数", "sentence_split": "每轮按句子分条发送（推荐）", "part_chars": "每条长度上限（超长会继续拆分）",
    "delay_min": "发送最短间隔（秒）", "delay_max": "发送最长间隔（秒）", "url": "OneBot 正向 WS 地址"}


class Form(QWidget):
    def __init__(self, obj, store):
        super().__init__()
        self.obj, self.store = obj, store
        self.controls = {}
        self.setObjectName("form")
        form = QFormLayout(self)
        form.setContentsMargins(4, 0, 14, 10)
        form.setSpacing(12)
        sections = {
            "id": "基本信息", "timeout": "生成参数", "structured_output": "记忆与输出",
            "automatic": "回复触发条件", "activity": "回复频率", "recent_limit": "上下文与记忆",
            "max_parts": "分条发送", "prompt": "角色与表达",
        }
        choices={'reasoning_api':('自动','OpenAI 兼容','DeepSeek','不发送'),
            'reasoning_effort':('默认','关闭','极低','低','中','高','超高','最大'),
            'memory_reasoning_effort':('自动','跟随API','关闭','低','中','高','最大'),
            'structured_output':('自动','JSON 对象','仅提示词'),
            'token_parameter':('自动','max_tokens','max_completion_tokens'),
            'memory_scope':('全部聊天','仅机器人已回复')}
        for f in fields(obj):
            value = getattr(obj, f.name)
            if f.name in choices:
                w=Choice()
                for x in choices[f.name]:w.addItem(x,x)
                w.setCurrentIndex(max(0,w.findData(value)))
            elif f.name in ("provider_id", "role_id", "activity", "memory_mode"):
                w = Choice()
                if f.name in ('activity', 'memory_mode'):
                    for x in (("低", "中", "高") if f.name == 'activity' else ('智能判断', '按条数')):
                        w.addItem(x, x)
                else:
                    w.addItem("请选择", "")
                    for o in store.all("provider" if f.name == "provider_id" else "role"):
                        w.addItem(o.name, o.id)
                w.setCurrentIndex(max(0, w.findData(value)))
            elif isinstance(value, bool):
                w = QCheckBox()
                w.setChecked(value)
            elif isinstance(value, int):
                w = IntegerField()
                w.setRange(0, 100000)
                w.setValue(value)
            elif isinstance(value, float):
                w = DecimalField()
                w.setRange(0, 3600)
                w.setDecimals(2)
                w.setValue(value)
            elif isinstance(value, list) or f.name in ("prompt", "examples"):
                w = QPlainTextEdit("\n".join(value) if isinstance(value, list) else value)
                w.setMinimumHeight(75 if f.name != "prompt" else 140)
                w.setMaximumHeight(220)
            else:
                w = QLineEdit(str(value))
                if f.name == "id":
                    w.setReadOnly(bool(value))
            self.controls[f.name] = w
            if f.name in sections:
                form.addRow(label(sections[f.name], "section"))
            title = LABELS[f.name]
            if isinstance(obj, Group):
                if f.name == "id":
                    title = "群号"
                elif f.name == "model":
                    w.setPlaceholderText("留空使用所选服务的默认模型")
            form.addRow(title, w)
        if isinstance(obj,Provider):
            hint=QLabel('聊天默认使用服务的思考设置。记忆选择「自动」时，DeepSeek 官方接口使用低强度，其他接口沿用服务设置。输出预算包含思考和正文，仅对支持的模型生效。')
            hint.setWordWrap(True)
            form.addRow(hint)
        if isinstance(obj,Group):
            hint=QLabel('选择「仅机器人已回复」时，只整理已确认发送的回复和对应的成员消息。切换范围会保留已有记忆，日常回复仍会参考近期聊天。')
            hint.setWordWrap(True)
            form.addRow(hint)

    def value(self):
        data = {}
        for key, w in self.controls.items():
            old = getattr(self.obj, key)
            if isinstance(w, QComboBox):
                value = w.currentData()
            elif isinstance(w, QCheckBox):
                value = w.isChecked()
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                value = w.value()
            elif isinstance(w, QPlainTextEdit):
                value = w.toPlainText().strip()
                if isinstance(old, list):
                    value = [x.strip() for x in value.splitlines() if x.strip()]
            else:
                value = w.text().strip()
            data[key] = value
        return type(self.obj)(**data)


def button(text, fn, layout, style=""):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(fn)
    layout.addWidget(w)
    return w


class Editor(QWidget):
    def __init__(self, window, kind):
        super().__init__()
        self.window, self.store, self.kind = window, window.store, kind
        self.form = None
        root = QHBoxLayout(self)
        left = card(root, {"provider": "模型服务", "role": "角色列表", "group": "群聊列表"}[kind], 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索群名或群号" if kind == "group" else "搜索名称或标识")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_list)
        left.addWidget(self.search)
        self.mode = Choice() if kind == "group" else None
        if kind == "group":
            self.mode.addItems(["全部群聊", "已启用", "未启用", "暂停发送"])
            self.mode.currentIndexChanged.connect(self.filter_list)
            left.addWidget(self.mode)
        self.list = QListWidget()
        self.list.setMinimumWidth(180)
        if kind == "group":
            self.list.setItemDelegate(GroupRow(self.list))
            self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.list.setMouseTracking(True)
        left.addWidget(self.list)
        self.result_count = label("")
        left.addWidget(self.result_count)
        self.search.returnPressed.connect(self.select_first)
        actions = QHBoxLayout()
        button("新增", self.new, actions, "primary")
        self.delete_button = button("删除", self.delete, actions, "danger")
        left.addLayout(actions)
        if kind == "role":
            button("复制当前角色", self.duplicate, left)
        if kind == "group":
            button("从 QQ 获取群列表", self.fetch_groups, left)
            self.resume_button = button("恢复所选群发送", self.resume, left)
        right = card(root, {"provider": "服务设置", "role": "角色设定", "group": "群聊设置"}[kind], 3)
        self.editor_title = right.itemAt(0).widget()
        self.default_title = self.editor_title.text()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        right.addWidget(self.scroll)
        self.extra = QVBoxLayout()
        right.addLayout(self.extra)
        if kind == "provider":
            self.key = QLineEdit()
            self.key.setEchoMode(QLineEdit.EchoMode.Password)
            self.key.setPlaceholderText("输入新密钥，留空沿用已保存的密钥")
            self.extra.addWidget(QLabel("API 密钥（Windows 当前用户加密）"))
            self.extra.addWidget(self.key)
            row = QHBoxLayout()
            button("测试连接", self.test_provider, row)
            button("获取模型列表", self.fetch_models, row)
            self.extra.addLayout(row)
            self.models = Choice()
            self.models.addItem("获取后可在此选择模型")
            self.models.activated.connect(self.select_model)
            self.extra.addWidget(self.models)
        if kind == "group":
            self.clear_long = QCheckBox("切换角色时同时清空长期记忆（默认只清近期）")
            self.extra.addWidget(self.clear_long)
        if kind == "role":
            self.trial_provider = Choice()
            self.trial_text = QLineEdit()
            self.trial_text.setPlaceholderText("输入试聊内容，按 Enter 发送给模型（不会发到 QQ）")
            self.trial_text.returnPressed.connect(self.trial)
            self.trial_result = QPlainTextEdit()
            self.trial_result.setReadOnly(True)
            self.trial_result.setMaximumHeight(120)
            self.extra.addWidget(QLabel("角色试聊 · 选择模型服务"))
            self.extra.addWidget(self.trial_provider)
            self.extra.addWidget(self.trial_text)
            button("试聊当前角色", self.trial, self.extra)
            self.extra.addWidget(self.trial_result)
        self.save_button = button("保存配置", self.save, right, "primary")
        self.save_button.setShortcut("Ctrl+S")
        self.save_button.setToolTip("保存当前配置  Ctrl+S")

        if kind == "provider":
            self.key.textChanged.connect(self.mark_dirty)
        if kind == "group":
            self.clear_long.toggled.connect(self.mark_dirty)
        self.list.currentRowChanged.connect(self.select)
        self.reload()

    def filter_list(self):
        query = self.search.text().casefold().strip()
        mode = self.mode.currentIndex() if self.mode else 0
        shown = 0
        for i, obj in enumerate(self.objects):
            matches = query in obj.name.casefold() or query in obj.id.casefold()
            if self.kind == "group":
                matches = matches and (True, obj.enabled, not obj.enabled, obj.id in self.blocked)[mode]
            self.list.item(i).setHidden(not matches)
            shown += int(matches)
        self.result_count.setText(f"显示 {shown} / {len(self.objects)} 项" if shown or not self.objects else "没有匹配项")
        self.result_count.setToolTip("按 Enter 选中第一项")
        self.update_actions()

    def update_actions(self):
        item = self.list.currentItem()
        selected = bool(item and not item.isHidden() and self.form and
                        self.objects[self.list.currentRow()].id == self.selected_id)
        self.delete_button.setEnabled(selected)
        if self.kind == "group":
            self.resume_button.setEnabled(selected and self.selected_id in self.blocked)
        if self.form:
            name = self.form.obj.name or self.form.obj.id or "新增"
            if len(name) > 22:
                name = name[:21] + "…"
            self.editor_title.setTextFormat(Qt.TextFormat.PlainText)
            self.editor_title.setText(f"{self.default_title}  ·  {name}")
            self.editor_title.setToolTip(self.form.obj.name)
        else:
            self.editor_title.setText(self.default_title)
        self.save_button.setEnabled(self.form is not None)
        if self.kind == "provider":
            self.key.setEnabled(self.form is not None)
            self.models.setEnabled(self.form is not None and self.models.count() > 0)

    def update_blocked(self):
        blocked = {row["gid"] for row in self.store.rows("SELECT gid FROM blocked")}
        if blocked != self.blocked:
            self.blocked = blocked
            for i, obj in enumerate(self.objects):
                text = self.item_text(obj)
                self.list.item(i).setData(Qt.ItemDataRole.UserRole, (obj, self.group_state(obj)))
                self.list.item(i).setText(text)
                self.list.item(i).setToolTip(text)
            self.filter_list()

    def group_state(self, obj):
        return "暂停发送" if obj.id in self.blocked else "已启用" if obj.enabled else "未启用"

    def item_text(self, obj):
        if self.kind != "group":
            return obj.name
        state = self.group_state(obj)
        return f"{obj.name}\n{obj.id}  ·  {state}"

    def select_first(self):
        for index in range(self.list.count()):
            if not self.list.item(index).isHidden():
                self.list.setCurrentRow(index)
                break

    def dirty(self):
        if not self.form:
            return False
        return (self.form.value() != self.baseline or
                (self.kind == "provider" and bool(self.key.text())) or
                (self.kind == "group" and self.clear_long.isChecked()))

    def allow_change(self):
        if not self.dirty():
            return True
        buttons = QMessageBox.StandardButton
        dialog = QMessageBox(self)
        dialog.setWindowTitle("尚未保存")
        dialog.setText("切换前保存当前更改吗？")
        dialog.setStandardButtons(buttons.Save | buttons.Discard | buttons.Cancel)
        dialog.button(buttons.Save).setText("保存并切换")
        dialog.button(buttons.Discard).setText("放弃修改")
        dialog.button(buttons.Cancel).setText("继续编辑")
        dialog.setDefaultButton(buttons.Cancel)
        answer = dialog.exec()
        if answer == buttons.Save:
            return bool(self.save())
        return answer == buttons.Discard

    def reload(self, ident=None, preserve=False):
        keep = preserve and self.form is not None and (self.dirty() or self.selected_id is None)
        if preserve and self.form:
            ident = self.selected_id
        self.objects = self.store.all(self.kind)
        self.blocked = {r["gid"] for r in self.store.rows("SELECT gid FROM blocked")} if self.kind == "group" else set()
        with QSignalBlocker(self.list):
            self.list.clear()
            for obj in self.objects:
                text = self.item_text(obj)
                self.list.addItem(text)
                if self.kind == "group":
                    self.list.item(self.list.count()-1).setData(Qt.ItemDataRole.UserRole, (obj, self.group_state(obj)))
                self.list.item(self.list.count()-1).setToolTip(text + ("  ·  " + obj.id if self.kind != "group" else ""))
            self.filter_list()
            index = next((i for i, obj in enumerate(self.objects) if obj.id == ident),
                         -1 if keep or not self.objects else 0)
            self.list.setCurrentRow(index)
        if keep:
            self.update_actions()
            return
        if index >= 0:
            self.show_form(self.objects[index])
        else:
            self.selected_id = None
            msg = {"provider": "点击「新增」添加模型服务", "role": "点击「新增」创建角色",
                   "group": "连接 QQ 后获取群列表，或点击「新增」手动填写群号"}[self.kind]
            empty = label(msg)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.scroll.setWidget(empty)

    def select(self, index):
        if index < 0 or index >= len(self.objects):
            return
        target = self.objects[index].id
        allowed = self.allow_change()
        ident = target if allowed else self.selected_id
        row = next((i for i, item in enumerate(self.objects) if item.id == ident), -1)
        with QSignalBlocker(self.list):
            self.list.setCurrentRow(row)
        if allowed and row >= 0:
            self.show_form(self.objects[row])
        else:
            self.update_actions()

    def refresh_trial_services(self):
        current = self.trial_provider.currentData()
        self.trial_provider.clear()
        for service in self.store.all("provider"):
            self.trial_provider.addItem(service.name, service.id)
        self.trial_provider.setCurrentIndex(max(0, self.trial_provider.findData(current)))

    def show_form(self, obj):
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        self.form = Form(obj, self.store)
        self.scroll.setWidget(self.form)
        self.selected_id = obj.id if any(o.id == obj.id for o in self.objects) else None
        self.baseline = self.form.value()
        self.update_actions()
        self.save_button.setText("保存配置")
        if self.kind == "provider":
            self.key.clear()
            self.models.clear()
            self.models.setEnabled(False)
            self.models.setPlaceholderText("获取模型列表后选择模型")
        if self.kind == "group":
            self.clear_long.setChecked(False)
        if self.kind == "role":
            self.refresh_trial_services()
            self.trial_result.clear()
        for widget in self.form.controls.values():
            if isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self.mark_dirty)
            elif isinstance(widget, QCheckBox):
                widget.toggled.connect(self.mark_dirty)
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                widget.valueChanged.connect(self.mark_dirty)
            else:
                widget.textChanged.connect(self.mark_dirty)

    def mark_dirty(self):
        self.save_button.setText("保存修改  ·  Ctrl+S" if self.dirty() else "保存配置")

    def new(self):
        if not self.allow_change():
            return
        obj = KINDS[self.kind]()
        if self.kind != "group":
            obj.id = uuid.uuid4().hex[:12]
        self.list.setCurrentRow(-1)
        self.show_form(obj)

    def save(self):
        try:
            if not self.form:
                return
            obj = self.form.value()
            if not obj.name.strip():
                raise ValueError("请填写名称")
            if self.kind == "group" and obj.enabled:
                if not self.store.get("provider", obj.provider_id) or not self.store.get("role", obj.role_id):
                    raise ValueError("启用群前请先选择 API 服务与角色")
            if hasattr(obj, "validate"):
                obj.validate()
            if self.kind == "provider" and self.key.text():
                self.store.set_secret("provider:" + obj.id, self.key.text().strip())
            self.store.save(self.kind, obj, self.clear_long.isChecked() if self.kind == "group" else False)
            if self.kind == 'group':
                self.window.run(self.window.runtime.memory_config_changed(obj.id))
            self.reload(obj.id)
            if self.list.currentItem() and self.list.currentItem().isHidden():
                self.search.clear()
                if self.kind == "group":
                    self.mode.setCurrentIndex(0)
            self.window.statusBar().showMessage("已保存，下次回复时生效", 6000)
            return True
        except Exception as e:
            self.window.error(str(e) if isinstance(e, ValueError) else "保存失败，请检查数据目录及密钥保护")

    def delete(self):
        if not self.form:
            return
        obj = self.form.obj
        if not self.window.confirm("删除该配置？群聊天记录和记忆可在记忆页单独清理。"):
            return
        try:
            self.store.delete_config(self.kind, obj.id)
            old = self.scroll.takeWidget()
            if old:
                old.deleteLater()
            self.form = None
            self.reload()
        except ValueError as e:
            self.window.error(str(e))

    def duplicate(self):
        if self.form:
            self.list.setCurrentRow(-1)
            self.show_form(replace(self.form.value(), id=uuid.uuid4().hex[:12], name=self.form.value().name + " 副本"))

    def credentials(self):
        p = self.form.value()
        p.validate()
        return p, self.key.text().strip() or self.store.secret("provider:" + p.id)

    def test_provider(self):
        try:
            p, key = self.credentials()
            self.window.run(self.window.runtime.model.test(p, key), lambda r: self.window.info(r))
        except Exception:
            self.window.error("请填写有效的地址、模型和密钥")

    def fetch_models(self):
        try:
            if not self.form:
                raise ValueError()
            p = self.form.value()
            key = self.key.text().strip() or self.store.secret("provider:" + p.id)
            source = self.form
            def received(models):
                if self.form is source and self.form.controls["base_url"].text().strip() == p.base_url:
                    self.show_models(models)
            self.window.run(self.window.runtime.model.models(p, key), received)
        except Exception:
            self.window.error("请先填写地址与密钥")

    def show_models(self, models):
        self.models.clear()
        self.models.addItems(models)
        self.models.setEnabled(bool(models))
        self.models.setCurrentIndex(self.models.findText(self.form.controls["model"].text()))
        self.models.setPlaceholderText("选择模型，支持搜索" if len(models) >= 7 else "请选择模型" if models else "未返回可用模型")
        self.window.statusBar().showMessage("请选择模型后保存" if models else "服务未返回可用模型", 6000)

    def select_model(self, index):
        if self.form:
            self.form.controls["model"].setText(self.models.itemText(index))

    def fetch_groups(self):
        self.window.run(self.window.runtime.bot.groups(), self.save_groups)

    def save_groups(self, groups):
        for row in groups:
            gid = str(row["group_id"])
            g = self.store.get("group", gid) or Group(id=gid)
            g.name = str(row.get("group_name", gid))
            self.store.save("group", g)
        self.reload(preserve=True)
        self.window.statusBar().showMessage("群列表已更新；新增群默认关闭", 6000)

    def resume(self):
        if self.form:
            self.window.run(self.window.runtime.control("resume_group", self.form.obj.id), lambda _: self.update_blocked())

    def trial(self):
        if not self.form:
            return
        p = self.store.get("provider", self.trial_provider.currentData())
        if not p or not self.trial_text.text().strip():
            self.window.error("请选择已保存服务并输入试聊内容")
            return
        source = self.form
        self.window.run(self.window.runtime.trial(p, source.value(), self.trial_text.text()),
                        lambda text: self.trial_result.setPlainText(text) if self.form is source else None)


class MemoryPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window, self.store = window, window.store
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.group_choice = GroupChoice(self.store)
        self.gid = self.group_choice.lineEdit()
        self.group_choice.activated.connect(self.refresh)
        self.uid = QLineEdit()
        self.uid.setPlaceholderText("成员或机器人 QQ 号（可选）")
        for field in (self.gid, self.uid):
            field.setClearButtonEnabled(True)
            field.returnPressed.connect(self.refresh)
        row.addWidget(self.group_choice, 1)
        row.addWidget(self.uid, 1)
        button("查询", self.refresh, row, "primary")
        button('立即判断记忆', self.judge, row)
        button('重新整理成员档案', self.rebuild, row)
        layout.addLayout(row)
        self.progress = QLabel('选择群聊后自动查询记忆，也可以手动输入群号并按 Enter。')
        self.progress.setTextFormat(Qt.TextFormat.PlainText)
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        self.tabs = QTabWidget()
        self.profile_items, self.episode_items, self.unassigned_items = [], [], []
        self.profile_table = QTableWidget(0,6)
        self.profile_table.setHorizontalHeaderLabels(['成员 / QQ','记忆分类','专属记忆','角色范围','状态','更新时间'])
        self.episode_table = QTableWidget(0,5)
        self.episode_table.setHorizontalHeaderLabels(['成员 / QQ','成员原话','机器人回复','记录原因','更新时间'])
        for view in (self.profile_table,self.episode_table):
            view.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            view.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            view.setColumnWidth(0,180)
            view.setColumnWidth(2,330)
            view.horizontalHeader().setStretchLastSection(True)
            view.itemSelectionChanged.connect(self.show_detail)
        self.tabs.addTab(self.profile_table,'成员档案')
        self.tabs.addTab(self.episode_table,'关键互动')
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["归属QQ（含机器人）", "主题", "内容", "来源消息ID", "状态", "更新时间"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(2, 330)
        self.recent = QPlainTextEdit()
        self.recent.setReadOnly(True)
        self.tabs.addTab(self.table, "历史 / 共享记忆")
        self.unassigned_table=QTableWidget(0,5)
        self.unassigned_table.setHorizontalHeaderLabels(['成员 / QQ','记忆分类','旧内容（暂不用于回复）','状态','更新时间'])
        self.unassigned_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.unassigned_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.unassigned_table.setColumnWidth(2,450)
        self.unassigned_table.horizontalHeader().setStretchLastSection(True)
        self.unassigned_table.itemSelectionChanged.connect(self.show_detail)
        self.tabs.addTab(self.unassigned_table,'待归属旧档案')
        self.tabs.addTab(self.recent, "近期聊天")
        layout.addWidget(self.tabs)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText('选择记录查看档案或对话详情。')
        self.detail.setMaximumHeight(150)
        layout.addWidget(self.detail)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.tabs.currentChanged.connect(self.show_detail)
        actions = QHBoxLayout()
        button("编辑记忆", self.edit, actions)
        button("删除记忆", self.delete, actions, "danger")
        button('恢复 AI 更新',self.unlock,actions)
        button('归入当前角色',self.assign_role,actions)
        button("清空本群近期记录", lambda: self.clear(False), actions)
        button("清空本群长期记忆", lambda: self.clear(True), actions)
        layout.addLayout(actions)
        label=QLabel('记忆默认按角色保存。旧档案需确认归属后才会用于回复。手动编辑后，AI 将暂停更新该条档案。')
        label.setWordWrap(True)
        layout.addWidget(label)

    def refresh(self):
        gid, uid = self.gid.text().strip(), self.uid.text().strip()
        if not gid.isdigit():
            self.window.error("请输入群号")
            return
        status = self.refresh_status()
        self.displayed_memory = (gid, status['updated'],status['quotes_updated'])
        g = self.store.get('group',gid)
        role_id = g.role_id if g else 'default'
        role = self.store.get('role',role_id)
        role_name = role.name if role else role_id
        self.profile_items = self.store.profiles(gid,role_id,uid,include_shared=bool(g and g.share_real_facts))
        self.profile_table.setRowCount(len(self.profile_items))
        for i,m in enumerate(self.profile_items):
            values = [f"{m['name']} ({m['uid']})",m['dimension'],m['text'],
                      role_name if m['role_id'] else '明确共享的现实事实',m['status'],time.strftime('%m-%d %H:%M',time.localtime(m['updated']))]
            for col,value in enumerate(values):
                self.profile_table.setItem(i,col,QTableWidgetItem(str(value)))
        self.unassigned_items=self.store.unassigned_profiles(gid,uid)
        self.unassigned_table.setRowCount(len(self.unassigned_items))
        for i,m in enumerate(self.unassigned_items):
            values=[f"{m['name']} ({m['uid']})",m['dimension'],m['text'],m['status'],time.strftime('%m-%d %H:%M',time.localtime(m['updated']))]
            for col,value in enumerate(values):self.unassigned_table.setItem(i,col,QTableWidgetItem(str(value)))
        self.episode_items = self.store.episodes(gid,role_id,uid)
        self.episode_table.setRowCount(len(self.episode_items))
        for i,m in enumerate(self.episode_items):
            replies = '\n'.join(r['text'] for r in json.loads(m['bot_messages'])) or '暂无可核对的机器人回复'
            values = [f"{m['name']} ({m['uid']})",m['member_text'],replies,m['note'],time.strftime('%m-%d %H:%M',time.localtime(m['updated']))]
            for col,value in enumerate(values):
                self.episode_table.setItem(i,col,QTableWidgetItem(str(value)))
        self.items = [r for r in self.store.memories(gid) if not uid or r["uid"] == uid]
        self.table.setRowCount(len(self.items))
        for i, m in enumerate(self.items):
            status_text=m['status']+(' · 待确认角色' if m.get('role_scope')==UNASSIGNED else '')
            for col, value in enumerate([m["uid"], m["topic"], m["text"], m["sources"], status_text, time.strftime("%m-%d %H:%M", time.localtime(m["updated"]))]):
                self.table.setItem(i, col, QTableWidgetItem(str(value)))
        self.recent.setPlainText("\n\n".join(f"{time.strftime('%m-%d %H:%M:%S', time.localtime(r['ts']))}  {r['name']} ({r['uid']})\n{r['text']}" for r in self.store.recent(gid, 500) if not uid or r["uid"] == uid))
        self.show_detail()

    def refresh_status(self):
        gid = self.gid.text().strip()
        if not gid.isdigit():
            return
        g = self.store.get('group', gid)
        status = self.store.memory_status(gid)
        mode = g.memory_mode if g else '未配置群'
        if g and not g.memory_enabled:
            mode = '长期记忆未启用'
        elif g and g.memory_mode == '按条数':
            mode += f'，满 {g.memory_every} 条触发'
        title = g.name if g else gid
        self.progress.setText(f"{title}  ·  {mode} · 待判断 {status['pending']} 条聊天消息（含 {status['pending_bot']} 条机器人回复） · {status['state']}\n{status['message']}")
        return status

    def judge(self):
        gid = self.gid.text().strip()
        if not gid.isdigit():
            self.window.error('请输入群号')
            return
        self.window.run(self.window.runtime.judge_memory(gid), lambda _: self.refresh())

    def rebuild(self):
        gid = self.gid.text().strip()
        if not gid.isdigit():
            self.window.error('请输入群号')
            return
        self.window.run(self.window.runtime.rebuild_personal(gid),lambda _:self.refresh())

    def selected(self):
        index = self.tabs.currentIndex()
        view,items,kind = ((self.profile_table,self.profile_items,'profile') if index == 0 else
                          (self.episode_table,self.episode_items,'episode') if index == 1 else
                          (self.table,getattr(self,'items',[]),'legacy'))
        if index > 3:
            return None
        if index==3:view,items,kind=self.unassigned_table,self.unassigned_items,'profile'
        i = view.currentRow()
        return dict(items[i],_kind=kind) if 0 <= i < len(items) else None

    def show_detail(self,*_):
        if not hasattr(self,'detail'):
            return
        row = self.selected()
        if not row:
            self.detail.clear()
            return
        if row['_kind'] == 'episode':
            replies = '\n'.join(f"我（{r.get('role','')}）：{r['text']}" for r in json.loads(row['bot_messages'])) or '机器人回复：暂无可核对的机器人回复'
            text = f"{row['name']}（{row['uid']}）对我说：{row['member_text']}\n{replies}\n记录原因：{row['note']}"
        else:
            text = row['text']
        self.detail.setPlainText(text+'\n来源：'+row['sources'])

    def unlock(self):
        row = self.selected()
        if row and row['_kind'] == 'profile' and row.get('role_id')!=UNASSIGNED:
            self.store.unlock_profile(row['id'])
            self.refresh()

    def assign_role(self):
        row=self.selected()
        g=self.store.get('group',self.gid.text().strip())
        if not row or not g:return
        try:
            if row['_kind']=='profile' and row.get('role_id')==UNASSIGNED:
                self.store.assign_profile_role(row['id'],g.role_id)
            elif row['_kind']=='legacy' and row.get('role_scope')==UNASSIGNED:
                self.store.assign_memory_role(row['id'],g.role_id)
            else:
                self.window.statusBar().showMessage('请先选择一个待归属的旧条目',5000)
                return
            self.refresh()
        except ValueError as exc:self.window.error(str(exc))

    def edit(self):
        m = self.selected()
        if m:
            text, ok = QInputDialog.getMultiLineText(self, "更正记忆", "内容（关键互动只更正记录原因，原话保留）", m.get('text',m.get('note','')))
            if ok and text.strip():
                async def do_edit():
                    await self.window.runtime.engine.cancel_group(m["gid"])
                    if m['_kind'] == 'legacy':
                        self.store.edit_memory(m["id"], text)
                    else:
                        self.store.edit_personal(m['_kind'],m['id'],text)
                self.window.run(do_edit(), lambda _: self.refresh())

    def delete(self):
        m = self.selected()
        if m and self.window.confirm("删除该条记忆，并排除同批来源的再次提炼？"):
            async def do_delete():
                await self.window.runtime.engine.cancel_group(m["gid"])
                if m['_kind'] == 'legacy':
                    self.store.delete_memory(m["id"])
                else:
                    self.store.delete_personal(m['_kind'],m['id'])
            self.window.run(do_delete(), lambda _: self.refresh())

    def clear(self, long):
        gid = self.gid.text().strip()
        if gid.isdigit() and self.window.confirm("清空该群" + ("长期记忆" if long else "近期记录") + "？建议先暂停机器人。"):
            # Stop in-flight work before deleting, preventing stale snapshots from being used.
            async def do_clear():
                await self.window.runtime.engine.cancel_group(gid)
                if long:
                    self.store.clear_memory(gid)
                else:
                    self.store.clear_recent(gid)
            self.window.run(do_clear(), lambda _: self.refresh())


class Setup(QWizard):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("首次配置向导")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setMinimumWidth(620)
        self.setButtonText(QWizard.WizardButton.NextButton, "下一步")
        self.setButtonText(QWizard.WizardButton.BackButton, "上一步")
        self.setButtonText(QWizard.WizardButton.FinishButton, "保存配置")
        self.setButtonText(QWizard.WizardButton.CancelButton, "稍后配置")
        page = QWizardPage()
        page.setTitle("1 · 连接 NapCat")
        form = QFormLayout(page)
        form.addRow(QLabel("在 NapCat 添加“WebSocket 服务器”（正向 WS），\n地址绑定 127.0.0.1，端口 3001，设置 Token 并启用。"))
        self.url, self.token = QLineEdit("ws://127.0.0.1:3001"), QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("WS 地址", self.url)
        form.addRow("OneBot Token", self.token)
        self.addPage(page)
        page = QWizardPage()
        page.setTitle("2 · 模型服务")
        form = QFormLayout(page)
        self.api, self.model, self.key = QLineEdit("https://api.deepseek.com"), QLineEdit(), QLineEdit()
        self.model.setPlaceholderText("填写服务商提供的模型 ID")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("API 基础地址", self.api)
        form.addRow("模型名称", self.model)
        form.addRow("API 密钥", self.key)
        form.addRow(QLabel("已有配置不会被此向导删除。连接测试会产生少量 API 用量。"))
        self.addPage(page)
        page = QWizardPage()
        page.setTitle("3 · 启用群聊回复")
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("保存后，请按以下步骤启用回复。\n1. 在首页点击“连接 QQ”。\n2. 在「群聊管理」点击「从 QQ 获取群列表」。\n3. 选择目标群的 API、角色及回复模式，勾选启用并保存。\n4. 在首页点击“启动回复”。\n\n首次配置不会自动启用任何群。"))
        self.addPage(page)

    def accept(self):
        try:
            c = Connection(self.url.text().strip())
            c.validate()
            p = Provider(id=uuid.uuid4().hex[:12], name="向导添加的服务", base_url=self.api.text().strip(), model=self.model.text().strip())
            p.validate()
            if not self.token.text().strip() or not self.key.text().strip():
                raise ValueError("请填写 OneBot Token 和 API 密钥，或选择稍后配置")
            self.window.store.set_secret("onebot", self.token.text().strip())
            self.window.store.set_secret("provider:" + p.id, self.key.text().strip())
            self.window.store.save("connection", c)
            self.window.store.save("provider", p)
            super().accept()
        except Exception as e:
            self.window.error(str(e) if isinstance(e, ValueError) else "配置保存失败")


class Window(QMainWindow):
    def __init__(self, store, data_dir, cloud_root=None, quiet=False):
        super().__init__()
        self.store, self.data_dir = store, data_dir
        self.exiting = False
        self.cloud_root = cloud_root
        self.cloud = None
        self.setWindowTitle("群伴 · QQ 群聊 AI 助手")
        available = self.screen().availableGeometry()
        self.resize(min(1150, available.width() - 32), min(820, available.height() - 48))
        self.setWindowIcon(logo())
        self.runtime = Runtime(store, data_dir)
        self.runtime.completed.connect(self.completed)
        self.runtime.state.connect(self.state_changed)
        self.runtime.notice.connect(self.notice)
        self.runtime.initialized.connect(self.engine_ready)
        self.runtime.startup_failed.connect(self.engine_failed)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("top")
        self.tabs.tabBar().setObjectName("nav")
        brand = QWidget()
        brand_row = QHBoxLayout(brand)
        brand_row.setContentsMargins(24, 0, 32, 0)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(32, 32))
        brand_row.addWidget(mark)
        brand_row.addWidget(label("群伴", "brand"))
        self.tabs.setCornerWidget(brand, Qt.Corner.TopLeftCorner)
        self.setCentralWidget(self.tabs)
        self.home = QWidget()
        self.home.setObjectName("home")
        home_scroll = QScrollArea()
        home_scroll.setWidgetResizable(True)
        home_scroll.setWidget(self.home)
        self.tabs.addTab(home_scroll, "运行首页")
        self.build_home()
        self.editors = {}
        for kind, title in (("provider", "API 与模型"), ("group", "群聊管理"), ("role", "角色管理")):
            self.editors[kind] = Editor(self, kind)
            self.tabs.addTab(self.editors[kind], title)
        self.tabs.addTab(MemoryPage(self), "记忆管理")
        self.build_logs()
        self.api_debug_page=ApiDebugPage(self)
        self.tabs.addTab(self.api_debug_page,'API 调试')
        self.runtime.api_trace.connect(self.api_debug_page.receive)
        for index in range(self.tabs.count()):
            layout = self.home.layout() if index == 0 else self.tabs.widget(index).layout()
            layout.setContentsMargins(24, 14 if index == 0 else 20, 24, 12)
            layout.setSpacing(10 if index == 0 else 14)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("群伴 · 双击打开")
        menu = QMenu()
        show = menu.addAction("打开主窗口")
        show.triggered.connect(self.showNormal)
        stop = menu.addAction("紧急停止发送")
        stop.triggered.connect(lambda: self.control("emergency"))
        quit_action = menu.addAction("退出程序")
        quit_action.triggered.connect(self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.showNormal() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        self.tray.show()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_logs)
        self.timer.start(1500)
        self.refresh_logs()
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.timeout.connect(self.engine_slow)
        self.startup_timer.start(30000)
        if cloud_root:
            from .cloud import create_controller
            self.cloud = create_controller(self, cloud_root, quiet)
        self.runtime.start()
        if not cloud_root and not store.all("provider"):
            QTimer.singleShot(300, self.setup)

    def build_home(self):
        layout = QVBoxLayout(self.home)
        header = QHBoxLayout()
        header.addWidget(label("运行仪表盘", "title"))
        header.addStretch()
        button("首次配置向导", self.setup, header)
        button("导出配置（不含密钥）", self.export, header)
        layout.addLayout(header)

        overview = Overview()
        self.qq_state = overview.add_metric("QQ 连接", "未连接")
        self.engine_state = overview.add_metric("消息引擎", "正在启动…")
        self.api_state = overview.add_metric("模型服务", "尚未测试")
        overview.row.addStretch(1)
        layout.addWidget(overview)
        metrics = QHBoxLayout()
        self.group_count = Metric("已启用群聊", "#4059df", lambda: self.open_groups(1))
        self.service_count = Metric("模型服务", "#008679", lambda: self.tabs.setCurrentIndex(1))
        self.role_count = Metric("可用角色", "#8053d6", lambda: self.tabs.setCurrentIndex(3))
        self.block_count = Metric("暂停发送的群聊", "#c75a24", lambda: self.open_groups(3))
        for item in (self.group_count, self.service_count, self.role_count, self.block_count):
            metrics.addWidget(item, 1)
        layout.addLayout(metrics)

        if self.cloud_root:
            cloud = QHBoxLayout()
            self.cloud_status = QLabel("正在配置 QQ 连接…")
            self.cloud_status.setWordWrap(True)
            cloud.addWidget(self.cloud_status, 1)
            tip = label("在「API 与模型」填写密钥。登录 QQ 后将自动同步群列表。")
            tip.setWordWrap(True)
            cloud.addWidget(tip, 1)
            button("QQ 后端设置 / 登录", lambda: self.cloud.show_qr() if self.cloud else None, cloud)
            layout.addLayout(cloud)

        panels = QHBoxLayout()
        panels.setSpacing(14)
        layout.addLayout(panels)
        connection = card(panels, "连接设置", 1)
        form = QFormLayout()
        form.setSpacing(12)
        c = self.store.get("connection", "main") or Connection()
        self.ws_url = QLineEdit(c.url)
        self.ws_token = QLineEdit()
        self.ws_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ws_token.setPlaceholderText("输入新令牌，留空沿用已保存的令牌")
        form.addRow("OneBot 正向 WS", self.ws_url)
        form.addRow("访问令牌", self.ws_token)
        connection.addLayout(form)
        row = QHBoxLayout()
        button("保存连接设置", self.save_connection, row)
        button("连接 QQ", lambda: self.run(self.runtime.connect_bot()), row, "primary")
        connection.addLayout(row)

        replies = card(panels, "回复控制", 1)
        self.reply_tip = label("")
        self.reply_tip.setWordWrap(True)
        replies.addWidget(self.reply_tip)
        replies.addStretch()
        replies.addWidget(label("暂停会清空待处理消息。恢复单个群前，请先核对群消息。"))
        row = QHBoxLayout()
        button("启动回复", lambda: self.control("start"), row, "primary")
        button("暂停回复", lambda: self.control("pause"), row)
        button("紧急停止发送", lambda: self.control("emergency"), row, "danger")
        replies.addLayout(row)

        bottom = QHBoxLayout()
        layout.addLayout(bottom, 1)
        delivery = card(bottom, "发送概况", 1)
        self.delivery_info = label("")
        delivery.addWidget(self.delivery_info)
        self.history = DeliveryHistory()
        delivery.addWidget(self.history)
        counts = QHBoxLayout()
        self.delivery_counts = []
        for color in self.history.colors:
            value = label("")
            value.setStyleSheet(f"border-left:4px solid {color};padding-left:6px")
            counts.addWidget(value)
            self.delivery_counts.append(value)
        delivery.addLayout(counts)
        delivery.addStretch()
        button("查看发送记录  →", self.open_logs, delivery, "link")
        activity = card(bottom, "运行动态", 1)
        for panel in (connection, replies, delivery, activity):
            panel.setContentsMargins(18, 12, 18, 12)
            panel.setSpacing(9)
        self.feed = QPlainTextEdit()
        self.feed.setObjectName("feed")
        self.feed.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.feed.setMinimumHeight(55)
        self.feed.setPlaceholderText("暂无动态。连接状态变化和消息处理记录将在这里显示。")
        self.feed.setReadOnly(True)
        self.feed.setMaximumBlockCount(500)
        activity.addWidget(self.feed, 1)
        footer = QHBoxLayout()
        path = label("数据目录  " + str(self.data_dir))
        path.setWordWrap(True)
        footer.addWidget(path, 1)
        footer.addWidget(label("关闭窗口后，群伴将在系统托盘继续运行。"))
        button("退出程序", self.quit_app, footer)
        layout.addLayout(footer)

    def open_groups(self, mode):
        editor = self.editors["group"]
        editor.search.clear()
        editor.mode.setCurrentIndex(mode)
        editor.filter_list()
        self.tabs.setCurrentWidget(editor)
        if not editor.dirty() and editor.selected_id is not None:
            editor.select_first()

    def open_logs(self):
        self.log_filter.clear()
        self.tabs.setCurrentIndex(5)
        self.refresh_logs()

    def refresh_dashboard(self, sends=None):
        groups = self.editors["group"].objects
        enabled = sum(g.enabled for g in groups)
        providers = len(self.editors["provider"].objects)
        roles = len(self.editors["role"].objects)
        blocked = len(self.store.rows("SELECT gid FROM blocked"))
        self.group_count.display(enabled, f"共 {len(groups)} 个群")
        self.service_count.display(providers, "项配置" if providers else "添加服务")
        self.role_count.display(roles, "个角色")
        self.block_count.display(blocked, "个待核对" if blocked else "无待核对项")
        if blocked:
            tip = f"{blocked} 个群已暂停发送。点击上方卡片查看群聊，核对发送结果后再恢复。"
        elif not providers:
            tip = "请先在「API 与模型」添加服务，然后为群聊选择模型和角色。"
        elif not enabled:
            tip = "尚未启用群聊。在「群聊管理」选择群聊，勾选「启用该群」并保存。"
        else:
            tip = f"已为 {enabled} 个群开启回复。连接 QQ 并启动回复后，将按各群的触发条件处理消息。"
        self.reply_tip.setText(tip)
        if sends is None:
            sends = self.store.rows("SELECT status FROM sends ORDER BY id DESC LIMIT 50")
        counts = self.history.set_records(sends[:50])
        n = sum(counts)
        completed = n - counts[2]
        summary = f"已结束记录成功率 {counts[0]/completed:.0%}" if completed else "等待发送结果"
        self.delivery_info.setText(f"最近 {n} 条发送记录  ·  {summary}" if n else "暂无发送记录，最多展示最近 50 条")
        for field, title, count in zip(self.delivery_counts, ("成功", "失败或不明", "发送中"), counts):
            field.setText(f"{title}  {count}")

    def build_logs(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.log_filter = QLineEdit()
        self.log_filter.setClearButtonEnabled(True)
        self.log_filter.returnPressed.connect(self.refresh_logs)
        self.log_filter.setPlaceholderText("按群号过滤，留空显示全部")
        layout.addWidget(self.log_filter)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.send_view = QPlainTextEdit()
        self.send_view.setReadOnly(True)
        split = QSplitter(Qt.Orientation.Vertical)
        for title, view in (("运行日志", self.log_view), ("分条发送记录", self.send_view)):
            panel = QWidget()
            box = QVBoxLayout(panel)
            box.setContentsMargins(0, 4, 0, 4)
            box.addWidget(label(title, "title"))
            view.setPlaceholderText("暂无符合条件的记录")
            box.addWidget(view)
            split.addWidget(panel)
        layout.addWidget(split)
        layout.addWidget(QLabel("发送结果不明时，请先核对 QQ 群消息，再到「群聊管理」恢复发送。"))
        self.tabs.addTab(page, "消息与日志")

    def tab_changed(self, index):
        if index == 0:
            self.refresh_dashboard()
        page = self.tabs.widget(index)
        if isinstance(page, MemoryPage):
            page.group_choice.refresh_groups()
        if isinstance(page, Editor) and page.kind == "group":
            page.update_blocked()
        if isinstance(page, Editor) and page.form:
            # Refresh choices without discarding unsaved form values.
            for key, kind in (("provider_id", "provider"), ("role_id", "role")):
                if key in page.form.controls:
                    combo = page.form.controls[key]
                    value = combo.currentData()
                    combo.clear()
                    combo.addItem("请选择", "")
                    for o in self.store.all(kind):
                        combo.addItem(o.name, o.id)
                    combo.setCurrentIndex(max(0, combo.findData(value)))
            if page.kind == "role":
                page.refresh_trial_services()

    def run(self, coro, callback=None):
        self.statusBar().showMessage("正在处理…")
        self.runtime.submit(coro, callback)

    def engine_ready(self):
        if not self.exiting:
            self.startup_timer.stop()
            self.engine_state.setText("已就绪 · 回复暂停")
            if self.cloud:
                self.cloud.start()

    def engine_failed(self, message):
        if not self.exiting:
            self.startup_timer.stop()
            self.engine_state.setText("消息引擎启动失败：" + message)
            self.feed.appendPlainText("启动诊断已保存到：" + str(self.data_dir / "engine-startup.txt"))

    def engine_slow(self):
        if not self.exiting and not self.runtime.booted.is_set():
            stage = self.runtime.diagnostics()
            self.engine_state.setText("消息引擎启动较慢：" + stage + "；仍在等待，可继续编辑配置")
            self.feed.appendPlainText("启动诊断已保存到：" + str(self.data_dir / "engine-startup.txt"))

    def completed(self, callback, result, error):
        if self.exiting:
            return
        if error:
            self.statusBar().showMessage("操作失败", 5000)
            self.feed.appendPlainText(time.strftime("%H:%M:%S ") + "操作失败：" + error)
            self.error(error)
        elif callback:
            try:
                callback(result)
                self.statusBar().showMessage("操作完成", 5000)
            except Exception:
                self.error("处理结果失败，请检查返回内容")
        else:
            self.statusBar().showMessage(str(result or "操作完成"), 5000)

    def control(self, action):
        self.run(self.runtime.control(action), lambda _: self.engine_state.setText("回复运行中" if action == "start" else "回复已暂停，待处理消息已清空"))

    def state_changed(self, connected, message):
        self.qq_state.setText(message)
        self.qq_state.setStyleSheet("color:" + ("#71f2cb" if connected else "#ffd197"))

    def notice(self, message):
        self.feed.appendPlainText(time.strftime("%H:%M:%S ") + message)
        if "回答完成" in message:
            self.api_state.setText("最近一次回复成功")

    def save_connection(self):
        try:
            c = Connection(self.ws_url.text().strip())
            c.validate()
            if self.ws_token.text().strip():
                self.store.set_secret("onebot", self.ws_token.text().strip())
            self.store.save("connection", c)
            self.ws_token.clear()
            self.statusBar().showMessage("已保存；点击连接 QQ 应用连接设置", 5000)
        except Exception as e:
            self.error(str(e) if isinstance(e, ValueError) else "保存连接失败")

    def setup(self):
        if Setup(self).exec():
            self.ws_url.setText(self.store.get("connection", "main").url)
            self.editors["provider"].reload(preserve=True)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出配置（不含密钥与聊天记录）", "群伴配置.json", "JSON (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps(self.store.export(), ensure_ascii=False, indent=2), encoding="utf-8")
                self.statusBar().showMessage("配置已导出；不含任何密钥", 5000)
            except OSError:
                self.error("无法写入文件")

    def refresh_logs(self):
        page = self.tabs.currentWidget()
        if isinstance(page, Editor) and page.kind == "group":
            page.update_blocked()
        if isinstance(page, MemoryPage):
            status = page.refresh_status()
            stamp = (page.gid.text().strip(), status['updated'],status['quotes_updated']) if status else None
            previous=getattr(page,'displayed_memory',None)
            quotes_changed=bool(stamp and (not previous or previous[0]!=stamp[0] or previous[2]!=stamp[2]))
            if status and previous != stamp and (status['state']=='判断完成' or quotes_changed):
                page.refresh()
        gid = self.log_filter.text().strip()
        clause, params = (" WHERE gid=?", (gid,)) if gid else ("", ())
        logs = self.store.rows("SELECT * FROM logs" + clause + " ORDER BY id DESC LIMIT 200", params)
        self.update_log_view(self.log_view, "\n".join(f"{time.strftime('%m-%d %H:%M:%S', time.localtime(r['ts']))} [{r['level']}] 群{r['gid']} {r['message']}" for r in logs), gid)
        sends = self.store.rows("SELECT * FROM sends" + clause + " ORDER BY id DESC LIMIT 100", params)
        if self.tabs.currentIndex() == 0:
            self.refresh_dashboard(None if gid else sends)
        self.update_log_view(self.send_view, "\n\n".join(f"群{r['gid']} 第{r['part']}条 · {r['status']} · 消息ID {r['mid']}\n{r['text']}" for r in sends), gid)

    @staticmethod
    def update_log_view(view, text, group_filter):
        changed_filter = getattr(view, "_group_filter", group_filter) != group_filter
        view._group_filter = group_filter
        # A timer tick must not reset the document, selection or scroll position.
        if text == view.toPlainText():
            if changed_filter:
                view.verticalScrollBar().setValue(0)
                view.horizontalScrollBar().setValue(0)
            return
        vertical, horizontal = view.verticalScrollBar(), view.horizontalScrollBar()
        position, left = vertical.value(), horizontal.value()
        at_bottom = vertical.maximum() > 0 and position == vertical.maximum()
        view.setUpdatesEnabled(False)
        try:
            view.setPlainText(text)
            vertical.setValue(0 if changed_filter else vertical.maximum() if at_bottom else position)
            horizontal.setValue(0 if changed_filter else left)
        finally:
            view.setUpdatesEnabled(True)

    def error(self, text):
        QMessageBox.warning(self, "操作未完成", text)

    def info(self, text):
        self.api_state.setText(text)
        QMessageBox.information(self, "操作结果", text)

    def confirm(self, text):
        return QMessageBox.question(self, "确认操作", text) == QMessageBox.StandardButton.Yes

    def closeEvent(self, event):
        if self.exiting or not QSystemTrayIcon.isSystemTrayAvailable():
            event.accept()
            if not self.exiting:
                self.quit_app()
        else:
            self.hide()
            self.tray.showMessage("群伴仍在运行", "双击托盘图标打开；右键可紧急停止或退出。")
            event.ignore()

    def quit_app(self):
        if self.exiting:
            return
        self.exiting = True
        self.timer.stop()
        self.startup_timer.stop()
        self.tray.hide()
        finished = self.runtime.finish()
        if self.cloud:
            self.cloud.stop()
        if finished:
            self.store.close()
        QApplication.instance().quit()



