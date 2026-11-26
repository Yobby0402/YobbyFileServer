"""Local-only controls. The web service has no route that can approve a client."""
import sqlite3
from pathlib import Path

from PyQt5.QtCore import QObject, Qt, QTimer
from PyQt5.QtWidgets import (QApplication, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)


class ApprovalWatcher(QObject):
    def __init__(self, store, parent):
        super().__init__(parent)
        self.store, self.box, self.key = store, None, None
        self.store.dismiss_pending()  # Nothing unapproved survives an operator-process restart.
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(500)
        QApplication.instance().aboutToQuit.connect(self.stop)

    def stop(self):
        self.timer.stop()
        self.store.dismiss_pending()
        if self.box:
            self.box.reject()

    def poll(self):
        try:
            pending = self.store.pending()
        except (OSError, sqlite3.Error):
            return  # Keep the application usable; the HTTP deadline remains authoritative.
        if self.box:
            if self.key not in {item['id'] for item in pending}:
                self.box.reject()
            return
        if not pending:
            return
        item = pending[0]
        box = QMessageBox(QMessageBox.Question, '外部 AI 请求接入', '', QMessageBox.Yes | QMessageBox.No,
                          self.parent())
        box.setTextFormat(Qt.PlainText)
        box.setText(f"客户端自报名称：{item['name']}\n来源地址：{item['remote']}\n授权目录：{item['folder']}\n"
                    '权限：列出、读取、创建、修改并保存 Draw.io 和原生 CAD 文件。\n批准后记住此客户端，60 秒未确认则拒绝。')
        box.button(QMessageBox.Yes).setText('允许接入')
        box.button(QMessageBox.No).setText('拒绝')
        box.setDefaultButton(QMessageBox.No)
        box.setEscapeButton(QMessageBox.No)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.box, self.key = box, item['id']
        def finished(result):
            try:
                self.store.decide(item['id'], result == QMessageBox.Yes)
            finally:
                self.box, self.key = None, None
                box.deleteLater()
        box.finished.connect(finished)
        box.open()


class AccessPanel(QGroupBox):
    def __init__(self, store, root, urls):
        super().__init__('外部 AI 接入（立即生效，无需停止服务器）')
        self.store, self.root = store, Path(root)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('允许外部 AI 操作绘图和 CAD 文件')
        layout.addWidget(self.enabled)
        self.folder = QLineEdit(); self.folder.setReadOnly(True)
        row = QHBoxLayout(); row.addWidget(self.folder)
        choose = QPushButton('选择授权目录'); row.addWidget(choose); layout.addLayout(row)
        config = store.configuration()
        same = config['library'] and Path(config['library']) == self.root.resolve()
        self.folder.setText(config['folder'] if same else '')
        self.enabled.setChecked(bool(same and config['enabled']))
        for url in urls:
            field = QLineEdit(url); field.setReadOnly(True); field.setAccessibleName('MCP 连接地址'); layout.addWidget(field)
        hint = QLabel('将上述地址添加到 Codex。首次连接时请在本机批准。HTTP 不加密，仅在可信局域网使用。')
        hint.setWordWrap(True); layout.addWidget(hint)
        layout.addWidget(QLabel('已批准的客户端'))
        self.clients = QListWidget(); self.clients.setMaximumHeight(85); layout.addWidget(self.clients)
        row = QHBoxLayout(); refresh = QPushButton('刷新'); revoke = QPushButton('撤销选中客户端')
        row.addWidget(refresh); row.addWidget(revoke); layout.addLayout(row)
        choose.clicked.connect(self.choose); self.enabled.toggled.connect(self.apply)
        refresh.clicked.connect(self.refresh); revoke.clicked.connect(self.revoke); self.refresh()

    def choose(self):
        picked = QFileDialog.getExistingDirectory(self, '选择文件库内的授权目录', self.folder.text() or str(self.root))
        if not picked:
            return
        if self.apply(self.enabled.isChecked(), picked):
            self.folder.setText(str(Path(picked).resolve()))

    def apply(self, enabled, picked=None):
        try:
            self.store.configure(self.root, picked or self.folder.text(), enabled)
            self.refresh()
            return True
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.enabled.blockSignals(True)
            self.enabled.setChecked(bool(self.store.configuration()['enabled']))
            self.enabled.blockSignals(False)
            QMessageBox.warning(self, '未更改外部接入设置', str(exc))
            return False

    def refresh(self):
        self.clients.clear()
        for c in self.store.clients():
            item = QListWidgetItem(f"{c['name']} · {c['id'][:8]}")
            item.setData(Qt.UserRole, c['id']); self.clients.addItem(item)

    def revoke(self):
        item = self.clients.currentItem()
        if item:
            self.store.revoke(item.data(Qt.UserRole)); self.refresh()
