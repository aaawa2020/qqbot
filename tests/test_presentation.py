"""Check presentation with the shipping style and an isolated database."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLineEdit
from qqbot.config import Group, Provider, Role
from qqbot.gui import Window
from qqbot.store import Store
from qqbot.theme import STYLE


class PresentationTests(unittest.TestCase):
    def test_cloud_home_and_form_round_trips(self):
        app = QApplication.instance() or QApplication([])
        previous = app.styleSheet()
        self.addCleanup(app.setStyleSheet, previous)
        app.setStyleSheet(STYLE)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store(root / "test.db")
            store.save("provider", Provider(id="sample", model="test"))
            with patch("qqbot.cloud.create_controller", return_value=None):
                window = Window(store, root, cloud_root=root)
            try:
                window.show()
                self.assertTrue(window.runtime.booted.wait(5))
                for width, height in ((960, 600), (1150, 820)):
                    window.resize(width, height)
                    for i in range(window.tabs.count()):
                        window.tabs.setCurrentIndex(i)
                        app.processEvents()
                        self.assertFalse(window.grab().isNull())
                    self.assertLessEqual(window.minimumSizeHint().width(), width)
                self.assertEqual(window.ws_token.echoMode(), QLineEdit.EchoMode.Password)
                for kind, obj in (("provider", Provider(id="p", model="test")),
                                  ("group", Group(id="100", provider_id="sample")),
                                  ("role", Role())):
                    editor = window.editors[kind]
                    editor.show_form(obj)
                    self.assertEqual(editor.form.value(), obj)
            finally:
                window.quit_app()
                window.deleteLater()
                app.processEvents()
