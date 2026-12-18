"""Offline interaction checks for the dashboard and editor controls."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from qqbot.config import Group, Provider
from qqbot.gui import Window
from qqbot.store import Store


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.db = Store(root / "ui.db")
        for i in (1, 2):
            self.db.save("provider", Provider(id=str(i), name=f"API {i}", model="demo"))
            self.db.save("group", Group(id=str(i), name=f"示例 {i}", enabled=i == 2, provider_id="1"))
        self.w = Window(self.db, root)
        self.w.show()
        self.assertTrue(self.w.runtime.booted.wait(5))
        self.app.processEvents()
        self.groups = self.w.editors["group"]

    def tearDown(self):
        self.w.quit_app()
        self.w.deleteLater()
        self.app.processEvents()

    def test_status_counts_ignore_log_filter(self):
        self.w.log_filter.setText("2")
        for i in range(51):
            sid = self.db.send_start("1", str(i), 1, "test")
            if i != 50:
                self.db.send_end(sid, "成功" if i < 49 else "失败")
        self.w.refresh_logs()
        self.assertEqual(self.w.history.states, [0]*48 + [1, 2])
        self.assertIn("98%", self.w.delivery_info.text())
        self.assertGreaterEqual(self.w.group_count.height(), 70)
        self.w.group_count.click()
        self.assertEqual(self.groups.selected_id, "2")
        self.assertTrue(self.groups.list.item(0).isHidden())

    def test_blocked_link_and_search(self):
        self.db.block_group("2")
        self.w.refresh_dashboard()
        self.assertEqual(self.w.block_count.number.text(), "1")
        self.w.block_count.click()
        self.assertEqual(self.groups.selected_id, "2")
        self.assertTrue(self.groups.resume_button.isEnabled())
        self.groups.search.setText("无匹配结果")
        self.assertFalse(self.groups.resume_button.isEnabled())
        self.assertFalse(self.groups.delete_button.isEnabled())

    def test_draft_survives_sync_and_cancel_or_save(self):
        editor = self.groups
        editor.form.controls["name"].setText("新群名")
        editor.save_groups([{"group_id": "3", "group_name": "新增群"}])
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel):
            editor.list.setCurrentRow(1)
        self.assertEqual(editor.list.currentRow(), 0)
        self.assertEqual(editor.form.value().name, "新群名")
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Save):
            editor.list.setCurrentRow(1)
        self.assertEqual(self.db.get("group", "1").name, "新群名")
        self.assertEqual(editor.selected_id, "2")

    def test_trial_selection_survives_tab_switch(self):
        role = self.w.editors["role"]
        self.w.tabs.setCurrentWidget(role)
        role.trial_provider.setCurrentIndex(1)
        self.w.tabs.setCurrentIndex(0)
        self.w.tabs.setCurrentWidget(role)
        self.assertEqual(role.trial_provider.currentData(), "2")

    def test_searchable_choice_uses_source_index(self):
        editor = self.w.editors["provider"]
        self.w.tabs.setCurrentWidget(editor)
        editor.show_models([f"Model-{i}" for i in range(20)])
        combo = editor.models
        combo.showPopup()
        combo.popup.search.setText("model-17")
        QTest.keyClick(combo.popup.search, Qt.Key.Key_Return)
        self.assertEqual(editor.form.value().model, "Model-17")
        combo.showPopup()
        combo.popup.search.setText("missing")
        QTest.keyClick(combo.popup.search, Qt.Key.Key_Escape)
        self.assertFalse(combo.popup.isVisible())
        self.assertEqual(editor.form.value().model, "Model-17")

    def test_memory_choice_queries_by_id_and_allows_manual_input(self):
        page = self.w.tabs.widget(4)
        self.w.tabs.setCurrentWidget(page)
        combo = page.group_choice
        self.db.save("group", Group(id="388", name="示例 2"))
        from PySide6.QtCore import QPoint
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=QPoint(combo.width()-16, combo.height()//2))
        self.assertTrue(combo.popup.isVisible())
        combo.popup.search.setText("示例 2")
        self.assertEqual(combo.popup.proxy.rowCount(), 2)
        combo.popup.search.setText("388")
        QTest.keyClick(combo.popup.search, Qt.Key.Key_Return)
        self.assertEqual(page.gid.text(), "388")
        self.assertEqual(page.displayed_memory[0], "388")
        page.gid.setText("1234")
        QTest.keyClick(page.gid, Qt.Key.Key_Return)
        self.assertEqual(page.displayed_memory[0], "1234")
        self.w.tabs.setCurrentIndex(0)
        self.w.tabs.setCurrentWidget(page)
        self.assertEqual(page.gid.text(), "1234")

    def test_short_menu_escape_and_mouse_choice(self):
        self.w.tabs.setCurrentWidget(self.groups)
        combo = self.groups.mode
        combo.showPopup()
        menu = combo.popup
        self.assertFalse(menu.search.isVisible())
        QTest.keyClick(menu.items, Qt.Key.Key_Escape)
        self.assertFalse(menu.isVisible())
        combo.showPopup()
        self.app.processEvents()
        target = menu.items.visualRect(menu.proxy.index(2, 0)).center()
        QTest.mouseClick(menu.items.viewport(), Qt.MouseButton.LeftButton, pos=target)
        self.assertEqual(combo.currentIndex(), 2)
        self.assertTrue(self.groups.list.item(1).isHidden())

    def test_stepper_geometry_and_limits(self):
        self.w.tabs.setCurrentWidget(self.groups)
        for key in ("queue_limit", "aggregate_seconds"):
            field = self.groups.form.controls[key]
            self.groups.scroll.ensureWidgetVisible(field)
            self.app.processEvents()
            self.assertGreater(field.lineEdit().width(), 100)
            field.setValue(3)
            field.steps[1].click()
            self.assertEqual(field.value(), 4)
            field.steps[0].click()
            self.assertEqual(field.value(), 3)
            field.setValue(field.minimum())
            self.assertFalse(field.steps[0].isEnabled())
            field.setValue(field.maximum())
            self.assertFalse(field.steps[1].isEnabled())

    def test_group_badges_follow_saved_and_blocked_states(self):
        def state(row):
            return self.groups.list.item(row).data(Qt.ItemDataRole.UserRole)[1]
        self.assertEqual(state(0), "未启用")
        self.assertEqual(state(1), "已启用")
        self.db.block_group("2")
        self.groups.update_blocked()
        self.assertEqual(state(1), "暂停发送")
        self.db.unblock_group("2")
        self.groups.update_blocked()
        self.assertEqual(state(1), "已启用")
