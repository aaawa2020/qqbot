import json
import time
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QCheckBox,QLineEdit,QComboBox,
    QPushButton,QLabel,QTableWidget,QTableWidgetItem,QSplitter,QTabWidget,QPlainTextEdit,
    QApplication,QFileDialog,QMessageBox)
from .controls import Choice
from .api_debug import TraceHistory,expanded_prompts,expanded_response


class ApiDebugPage(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.history=TraceHistory();self.ids=[];self.selected_id=None
        layout=QVBoxLayout(self)
        row=QHBoxLayout()
        self.capture=QCheckBox('记录 API 调用');self.capture.setChecked(True);row.addWidget(self.capture)
        self.follow=QCheckBox('跟随最新请求');self.follow.setChecked(True);row.addWidget(self.follow)
        self.group=QLineEdit();self.group.setPlaceholderText('按群号筛选，留空显示全部');row.addWidget(self.group)
        self.group.setClearButtonEnabled(True)
        self.kind=Choice()
        self.kind.addItems(['全部用途','群聊回复','自动接话判断','长期记忆整理','连接测试','获取模型列表','角色试聊','其他调用'])
        row.addWidget(self.kind)
        clear=QPushButton('清空记录');clear.clicked.connect(self.clear);row.addWidget(clear)
        layout.addLayout(row)
        hint=QLabel('请求发出后即显示，响应完整返回后更新。密钥已隐藏，正文可能含聊天和记忆，分享前请检查。清空或关闭记录不影响机器人运行。')
        hint.setObjectName("hint")
        clear.setObjectName("danger")
        hint.setWordWrap(True);layout.addWidget(hint)
        self.count=QLabel('暂无 API 调用。可点击“API 与模型 → 测试连接”，或在测试群 @机器人。');layout.addWidget(self.count)
        self.table=QTableWidget(0,6)
        self.table.setHorizontalHeaderLabels(['时间','用途','群号','模型','状态','耗时'])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(1,145);self.table.setColumnWidth(3,200)
        self.details=QWidget();detail_layout=QVBoxLayout(self.details)
        self.address=QLabel('选择一条调用记录，查看请求与响应。');self.address.setWordWrap(True)
        self.address.setTextFormat(Qt.TextFormat.PlainText);self.address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self.address)
        self.tabs=QTabWidget();self.views=[]
        for title in ('展开提示词','请求 JSON','响应正文','响应原文'):
            view=QPlainTextEdit();view.setReadOnly(True);self.tabs.addTab(view,title);self.views.append(view)
        detail_layout.addWidget(self.tabs)
        buttons=QHBoxLayout()
        for title,action in [('复制请求 JSON',lambda:self.copy('request_text')),('复制响应原文',lambda:self.copy('response_text')),('导出所选记录',self.export)]:
            button=QPushButton(title);button.clicked.connect(action);buttons.addWidget(button)
        detail_layout.addLayout(buttons)
        split=QSplitter(Qt.Orientation.Vertical);split.addWidget(self.table);split.addWidget(self.details)
        split.setStretchFactor(0,1);split.setStretchFactor(1,3);layout.addWidget(split)
        self.table.itemSelectionChanged.connect(self.select)
        self.group.textChanged.connect(lambda _:self.refresh())
        self.kind.currentTextChanged.connect(lambda _:self.refresh())

    def receive(self,event):
        if not self.capture.isChecked() and event['id'] not in self.history.entries:return
        if self.history.update(event):self.refresh(new=event['phase']=='start')

    def refresh(self,new=False):
        previous=self.selected_id
        scroll=self.table.verticalScrollBar().value()
        gid=self.group.text().strip();kind=self.kind.currentText()
        records=[r for r in reversed(list(self.history.entries.values()))
                 if (not gid or r.get('gid')==gid) and (kind=='全部用途' or r.get('kind')==kind)]
        self.ids=[r['id'] for r in records]
        self.table.blockSignals(True);self.table.setRowCount(len(records))
        for i,record in enumerate(records):
            elapsed=record.get('elapsed_ms')
            values=[time.strftime('%H:%M:%S',time.localtime(record['ts'])),record.get('kind','其他调用'),
                    record.get('gid','') or '—',record.get('model',''),record.get('status',''),
                    f'{elapsed/1000:.2f} 秒' if elapsed is not None else '等待中']
            for col,value in enumerate(values):self.table.setItem(i,col,QTableWidgetItem(value))
        target=self.ids[0] if self.ids and (new and self.follow.isChecked() or previous not in self.ids) else previous
        if target in self.ids:self.table.selectRow(self.ids.index(target))
        self.table.blockSignals(False)
        if not (new and self.follow.isChecked()):self.table.verticalScrollBar().setValue(scroll)
        self.count.setText(f'显示 {len(records)} 条 / 本次运行保留 {len(self.history.entries)} 条（最多 100 条，内容总量另有上限）')
        self.select()

    def select(self):
        index=self.table.currentRow()
        self.selected_id=self.ids[index] if 0<=index<len(self.ids) else None
        record=self.history.entries.get(self.selected_id)
        if not record:
            self.address.setText('选择一条调用记录，查看请求与响应。')
            for view in self.views:view.clear()
            return
        self.address.setText(f"{record.get('method','')} {record.get('url','')}\n服务：{record.get('service','')}  ·  {record.get('status','')}  ·  请求编号：{record['id']}")
        values=[expanded_prompts(record),record.get('request_text','') or 'GET 请求，无 JSON 正文。',
                expanded_response(record),record.get('response_text','') or ('等待 API 返回内容…' if record.get('phase')=='start' else '本次没有收到响应正文。')]
        for view,value in zip(self.views,values):
            if view.toPlainText()!=value:
                scroll=view.verticalScrollBar().value()
                view.setPlainText(value);view.verticalScrollBar().setValue(scroll)

    def clear(self):
        self.history.clear();self.selected_id=None;self.refresh()

    def copy(self,field):
        record=self.history.entries.get(self.selected_id)
        if record:QApplication.clipboard().setText(record.get(field,''))

    def export(self):
        record=self.history.entries.get(self.selected_id)
        if not record:return
        path,_=QFileDialog.getSaveFileName(self,'导出 API 调试记录','api-debug.json','JSON (*.json)')
        if path:
            try:Path(path).write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
            except OSError:QMessageBox.warning(self,'导出失败','无法写入所选位置。')
