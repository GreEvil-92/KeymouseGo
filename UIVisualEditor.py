# -*- encoding:utf-8 -*-
"""可视化脚本生成器（KeymouseGo 内置版）

把原来"手写 JSON 脚本"的过程搬到 GUI 里：

* 一行一个动作，鼠标 / 键盘 / 文字三类事件自由混排
* 屏幕取点：全屏十字准星，点哪儿取哪儿，自动换算成相对坐标
* 实时预览脚本内容，保存后直接出现在主界面的脚本下拉框里
* 支持导入旧版 ``{scripts:[...]}`` 的 json5 脚本，改完再存成 v5 格式

脚本内容的生成与解析都在 ScriptFormat 里完成，和运行端共用同一套规则。
"""
import datetime
import os
import re

from PySide6.QtCore import Qt, Signal, QRect, QPoint, QTimer
from PySide6.QtGui import QGuiApplication, QCursor, QPainter, QColor, QFont, QPen
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSpinBox, QCheckBox, QLineEdit, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QHeaderView, QGroupBox,
    QFileDialog, QInputDialog, QMessageBox,
)

from ScriptFormat import (
    KEY_DEFS, KEY_BY_CODE, MOUSE_ACTIONS, MOUSE_LABEL, KEY_ACTIONS, KEY_LABEL,
    TYPE_LABEL, format_script, total_ms, new_step, load_script, new_group_id,
    new_comment_step,
)


class ScreenPicker(QWidget):
    """全屏取点遮罩：十字准星 + 实时坐标，点一下即可取值

    * parent 必须传当前模态对话框：模态窗口会拦截其它窗口的输入，
      只有「模态窗口自身的子窗口」不拦 —— 否则遮罩看得见却点不了
    * 绘制用 Qt 逻辑坐标（QCursor.pos），取值用 Win32 物理像素
      （与回放端一致），两套坐标分开存，避免系统缩放导致十字线错位
    * 光标追踪用 QTimer 轮询，不依赖鼠标事件，稳定跟随
    """

    picked = Signal(int, int)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        rect = QRect()
        for screen in QGuiApplication.screens():
            rect = rect.united(screen.geometry())
        self._rect = rect
        self.setGeometry(rect)

        self._logical = QCursor.pos()      # Qt 逻辑坐标，用于画十字线
        self._physical = self._get_physical()   # 物理像素，用于写入脚本
        self._done = False

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._track)

    @staticmethod
    def _get_physical():
        """Win32 物理像素坐标（多显示器以主屏为原点），和回放端保持一致"""
        try:
            import win32api
            return QPoint(*win32api.GetCursorPos())
        except Exception:
            gp = QCursor.pos()
            for s in QGuiApplication.screens():
                if s.geometry().contains(gp):
                    dpr = s.devicePixelRatio() or 1.0
                    return QPoint(int(gp.x() * dpr), int(gp.y() * dpr))
            return gp

    def showEvent(self, event):
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)
        self.grabMouse()
        self.grabKeyboard()
        self._timer.start()

    def hideEvent(self, event):
        if self.mouseGrabber() is self:
            self.releaseMouse()
        if self.keyboardGrabber() is self:
            self.releaseKeyboard()
        self._timer.stop()
        super().hideEvent(event)

    def _track(self):
        self._logical = QCursor.pos()
        self._physical = self._get_physical()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(37, 99, 235, 38))

        lx = self._logical.x() - self._rect.x()
        ly = self._logical.y() - self._rect.y()

        p.setPen(QPen(QColor(37, 99, 235, 170), 1, Qt.DashLine))
        p.drawLine(lx, 0, lx, self.height())
        p.drawLine(0, ly, self.width(), ly)

        # 光标旁的坐标气泡（显示物理像素，即脚本里的数值）
        text = '%d, %d' % (self._physical.x(), self._physical.y())
        p.setFont(QFont('Microsoft YaHei', 10, QFont.Bold))
        fm = p.fontMetrics()
        tw, th = fm.horizontalAdvance(text) + 16, fm.height() + 8
        bx = lx + 18 if lx + 18 + tw < self.width() else lx - 18 - tw
        by = ly + 18 if ly + 18 + th < self.height() else ly - 18 - th
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(17, 24, 39, 225))
        p.drawRoundedRect(QRect(bx, by, tw, th), 5, 5)
        p.setPen(QColor(255, 255, 255))
        p.drawText(QRect(bx, by, tw, th), Qt.AlignCenter, text)

        # 顶部提示
        tip = '点击拾取坐标　·　Esc 或右键取消'
        p.setFont(QFont('Microsoft YaHei', 11))
        fm = p.fontMetrics()
        tw, th = fm.horizontalAdvance(tip) + 36, fm.height() + 18
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(17, 24, 39, 235))
        p.drawRoundedRect(QRect((self.width() - tw) // 2, 24, tw, th), th // 2, th // 2)
        p.setPen(QColor(255, 255, 255))
        p.drawText(QRect((self.width() - tw) // 2, 24, tw, th), Qt.AlignCenter, tip)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = self._get_physical()
            self._finish()
            self.picked.emit(pos.x(), pos.y())
        else:
            self._finish()
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._finish()
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)

    def _finish(self):
        if self._done:
            return
        self._done = True
        self.hide()
        self.close()


class VisualEditor(QDialog):
    """脚本可视化编辑 / 生成窗口"""

    scriptSaved = Signal(str)   # 保存成功后抛出脚本文件名

    def __init__(self, parent=None, scripts_dir='.', current_script=''):
        super().__init__(parent)
        self.setWindowTitle('可视化脚本编辑器 - KeymouseGo')
        self.resize(1010, 736)

        self.scripts_dir = scripts_dir
        self.steps = []
        self.last_pos = None          # 最近一次取到的坐标，快捷组合会用它
        self.current_path = ''        # 读取/保存后记住的文件路径，「保存」直接写回它
        self._building = False
        self._picker = None

        self._build_ui()
        self._sync_resolution_from_system()
        self.rebuild()
        if current_script:
            self._msg('当前脚本：%s　（点「读取脚本」可以把它读进来改）' % current_script, ok=True)

    # ---------------------------------------------------------- 界面搭建 --
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # 分辨率
        box_res = QGroupBox('屏幕分辨率（须与运行脚本的电脑一致）')
        res = QHBoxLayout(box_res)
        res.setContentsMargins(10, 6, 10, 8)
        self.sw = QSpinBox()
        self.sw.setRange(320, 20000)
        self.sw.setValue(1920)
        self.sh = QSpinBox()
        self.sh.setRange(200, 20000)
        self.sh.setValue(1080)
        for sp in (self.sw, self.sh):
            sp.setFixedWidth(96)
            sp.valueChanged.connect(self.update_preview)
        bt_detect = QPushButton('获取本机分辨率')
        bt_detect.clicked.connect(self.on_detect_resolution)
        res.addWidget(QLabel('宽'))
        res.addWidget(self.sw)
        res.addWidget(QLabel('× 高'))
        res.addWidget(self.sh)
        res.addWidget(bt_detect)
        tip = QLabel('填坐标、选动作即可，脚本里会自动换算成相对坐标百分比')
        tip.setStyleSheet('color:#6b7280;')
        res.addWidget(tip, 1)
        root.addWidget(box_res)

        # 工具栏
        box_tools = QGroupBox('添加步骤')
        tools = QVBoxLayout(box_tools)
        tools.setContentsMargins(10, 6, 10, 8)
        tools.setSpacing(6)

        row1 = QHBoxLayout()
        for text, et in (('＋ 鼠标事件', 'EM'), ('＋ 键盘事件', 'EK'),
                         ('＋ 输入文字', 'EX'), ('＋ 注释', 'CM')):
            b = QPushButton(text)
            if et == 'CM':
                b.setToolTip('插入一行注释（# 备注用），保存为 // 注释，不影响脚本回放')
            b.clicked.connect(lambda _=False, t=et: self.add_step(t))
            row1.addWidget(b)
        row1.addSpacing(14)
        bt_pick = QPushButton('📍 屏幕取点')
        bt_pick.setToolTip('全屏拾取一次坐标；选中鼠标步骤时直接写进该行')
        bt_pick.clicked.connect(self.on_pick_clicked)
        row1.addWidget(bt_pick)
        row1.addStretch(1)
        self.lb_stat = QLabel('')
        self.lb_stat.setStyleSheet('color:#2563eb;')
        row1.addWidget(self.lb_stat)
        tools.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel('快捷组合：'))
        for text, tpl in (('⚡ 右键单击', 'rclick'), ('⚡ 左键单击', 'lclick'),
                          ('⚡ 左键拖动', 'drag'), ('⚡ 按键一次', 'press')):
            b = QPushButton(text)
            b.setStyleSheet('padding:2px 8px;')
            b.clicked.connect(lambda _=False, t=tpl: self.apply_template(t))
            row2.addWidget(b)
        row2.addStretch(1)
        for text, act in (('↑ 上移', 'up'), ('↓ 下移', 'down'),
                          ('⧉ 复制行', 'copy'), ('✕ 删除行', 'del'),
                          ('🎯 定位坐标', 'locate')):
            b = QPushButton(text)
            if act == 'locate':
                b.setToolTip('把系统鼠标指针移动到当前选中鼠标步骤的坐标位置')
            b.setStyleSheet('padding:2px 8px;')
            b.clicked.connect(lambda _=False, a=act: self.row_op(a))
            row2.addWidget(b)
        tools.addLayout(row2)
        root.addWidget(box_tools)

        # 步骤表
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(['#', '类型', '动作', 'X / 按键 / 文字', 'Y', '当前位置', '延迟(ms)'])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        for col in (0, 1, 2, 4, 5, 6):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 42)
        self.table.setColumnWidth(1, 76)
        self.table.setColumnWidth(2, 138)
        self.table.setColumnWidth(4, 96)
        self.table.setColumnWidth(5, 84)
        self.table.setColumnWidth(6, 100)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.currentCellChanged.connect(lambda *_: self._update_row_buttons())
        root.addWidget(self.table, 1)

        # 预览
        box_pv = QGroupBox('脚本预览（保存/复制就是这段内容）')
        pv = QVBoxLayout(box_pv)
        pv.setContentsMargins(10, 6, 10, 8)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFixedHeight(130)
        self.preview.setStyleSheet(
            'font-family:Consolas,"Courier New",monospace; font-size:12px;'
            'background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:6px;')
        pv.addWidget(self.preview)
        root.addWidget(box_pv)

        # 底部按钮
        bottom = QHBoxLayout()
        self.lb_msg = QLabel('')
        self.lb_msg.setStyleSheet('color:#059669;')
        bottom.addWidget(self.lb_msg, 1)
        bt_load = QPushButton('📂 读取脚本')
        bt_load.setToolTip('把已有脚本读进来继续编辑（兼容旧版 json5）')
        bt_load.clicked.connect(self.on_load_script)
        bt_copy = QPushButton('📋 复制脚本')
        bt_copy.clicked.connect(self.on_copy)
        self.bt_save = QPushButton('💾 保存')
        self.bt_save.setDefault(True)
        self.bt_save.setStyleSheet('padding:5px 16px;')
        self.bt_save.clicked.connect(self.on_save)
        bt_save_as = QPushButton('💾 另存为')
        bt_save_as.setStyleSheet('padding:5px 12px;')
        bt_save_as.clicked.connect(self.on_save_as)
        bt_close = QPushButton('关闭')
        bt_close.clicked.connect(self.reject)
        for b in (bt_load, bt_copy, self.bt_save, bt_save_as, bt_close):
            bottom.addWidget(b)
        self._refresh_save_buttons()
        root.addLayout(bottom)

    def _refresh_save_buttons(self):
        """有原文件路径时「保存」=写回原文件，并给出明确提示"""
        if self.current_path:
            self.bt_save.setText('💾 保存到原文件')
            self.bt_save.setToolTip('直接覆盖原文件：%s' % self.current_path)
        else:
            self.bt_save.setText('💾 保存')
            self.bt_save.setToolTip('保存为新脚本（等同于另存为）')

    def _sync_resolution_from_system(self):
        try:
            import Event
            self.sw.setValue(int(Event.ScreenWidth))
            self.sh.setValue(int(Event.ScreenHeight))
            return
        except Exception:
            pass
        screen = QGuiApplication.primaryScreen()
        if screen:
            ratio = screen.devicePixelRatio() or 1.0
            geo = screen.geometry()
            self.sw.setValue(int(geo.width() * ratio))
            self.sh.setValue(int(geo.height() * ratio))

    def _msg(self, text, ok=True):
        self.lb_msg.setStyleSheet('color:%s;' % ('#059669' if ok else '#dc2626'))
        self.lb_msg.setText(text)

    def on_detect_resolution(self):
        self._sync_resolution_from_system()
        self.update_preview()
        self._msg('已读取本机分辨率：%d × %d' % (self.sw.value(), self.sh.value()))

    # ------------------------------------------------------------ 数据层 --
    def _insert_index(self):
        """新步骤的插入位置

        选中了某行就插在它后面；若这一行属于某个组合（例如「右键单击」的
        按下那一步），则跳到**整个组合结束之后**，避免把组合从中间劈开。
        没有选中任何行时追加到末尾。
        """
        row = self.table.currentRow()
        if not (0 <= row < len(self.steps)):
            return len(self.steps)
        idx = row + 1
        gid = self.steps[row].get('group')
        if gid:
            while idx < len(self.steps) and self.steps[idx].get('group') == gid:
                idx += 1
        return idx

    def _focus_row(self, row):
        """选中并滚动到指定行（新插入的步骤要看得见）"""
        if not (0 <= row < self.table.rowCount()):
            return
        self.table.selectRow(row)
        item = self.table.item(row, 0)
        if item is not None:
            self.table.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    def _comment_insert_index(self):
        """注释的插入位置：插到「选中的操作上方」当标题。

        若选中的行属于某个组合，则插到**整个组合的最前面**；
        没有选中任何行时追加到末尾。
        """
        row = self.table.currentRow()
        if not (0 <= row < len(self.steps)):
            return len(self.steps)
        idx = row
        gid = self.steps[row].get('group')
        if gid:
            while idx > 0 and self.steps[idx - 1].get('group') == gid:
                idx -= 1
        return idx

    def add_step(self, event_type, step=None):
        if step is None:
            if event_type == 'CM':
                step = new_comment_step()
            else:
                x = self.last_pos[0] if self.last_pos else None
                y = self.last_pos[1] if self.last_pos else None
                step = new_step(event_type, self.sw.value(), self.sh.value(), x, y)
        idx = self._comment_insert_index() if event_type == 'CM' else self._insert_index()
        self.steps.insert(idx, step)
        self.rebuild()
        self._focus_row(idx)
        if event_type == 'CM':
            self._msg('已在第 %d 行插入注释（共 %d 行）' % (idx + 1, len(self.steps)))
        else:
            self._msg('已在第 %d 步插入（共 %d 步）' % (idx + 1, len(self.steps)))

    def apply_template(self, tpl):
        center = self.last_pos or (self.sw.value() // 2, self.sh.value() // 2)
        sw, sh = self.sw.value(), self.sh.value()

        def mk(et, action, x=None, y=None, delay=100, current=False):
            s = new_step(et, sw, sh, x, y)
            s['action'] = action
            s['delay'] = delay
            s['current'] = current
            return s

        new_steps = []
        if tpl == 'rclick':
            new_steps.append(mk('EM', 'mouse right down', center[0], center[1], 1000))
            new_steps.append(mk('EM', 'mouse right up', delay=50, current=True))
        elif tpl == 'lclick':
            new_steps.append(mk('EM', 'mouse left down', center[0], center[1], 1000))
            new_steps.append(mk('EM', 'mouse left up', delay=50, current=True))
        elif tpl == 'drag':
            new_steps.append(mk('EM', 'mouse left down', center[0], center[1], 1000))
            new_steps.append(mk('EM', 'mouse move', center[0], center[1] + 120, 200))
            new_steps.append(mk('EM', 'mouse left up', center[0] + 120, center[1] + 120, 100))
        else:
            new_steps.append(mk('EK', 'key down', delay=1000))
            new_steps.append(mk('EK', 'key up', delay=50))

        idx = self._insert_index()
        gid = new_group_id()          # 整组打同一个标记，插入时不会被拆开
        for s in new_steps:
            s['group'] = gid
        self.steps[idx:idx] = new_steps
        self.rebuild()
        self._focus_row(idx)
        self._msg('已在第 %d 步插入 %d 个步骤（共 %d 步）'
                  % (idx + 1, len(new_steps), len(self.steps)))

    def row_op(self, act):
        row = self.table.currentRow()
        if row < 0 or row >= len(self.steps):
            return
        if act == 'del':
            self.steps.pop(row)
            self.rebuild()
            self.table.selectRow(min(row, len(self.steps) - 1))
        elif act == 'copy':
            dup = dict(self.steps[row])
            dup['group'] = None       # 复制出来的是单个步骤，不再属于原组合
            self.steps.insert(row + 1, dup)
            self.rebuild()
            self.table.selectRow(row + 1)
        elif act == 'up' and row > 0:
            self.steps[row - 1], self.steps[row] = self.steps[row], self.steps[row - 1]
            self.rebuild()
            self.table.selectRow(row - 1)
        elif act == 'down' and row < len(self.steps) - 1:
            self.steps[row + 1], self.steps[row] = self.steps[row], self.steps[row + 1]
            self.rebuild()
            self.table.selectRow(row + 1)
        elif act == 'locate':
            self.locate_current_row()

    def locate_current_row(self):
        """把系统鼠标指针移动到当前选中行的坐标（与「屏幕取点」相反）

        * 只有鼠标步骤、且未勾选「当前位置」的行才有固定坐标可定位
        * 坐标用物理像素（脚本里存的也是物理像素），与取点端保持一致
        * 多显示器下 SetCursorPos 用虚拟桌面坐标，天然支持负坐标
        """
        row = self.table.currentRow()
        if not (0 <= row < len(self.steps)):
            self._msg('请先选中一行鼠标步骤再定位', ok=False)
            return
        s = self.steps[row]
        if s['event_type'] != 'EM':
            self._msg('第 %d 行不是鼠标步骤，没有坐标可以定位' % (row + 1), ok=False)
            return
        if s.get('current'):
            self._msg('第 %d 行是「当前位置」，没有固定坐标可以定位' % (row + 1), ok=False)
            return
        x, y = int(s['x']), int(s['y'])
        try:
            import win32api
            win32api.SetCursorPos((x, y))
        except Exception:
            self._msg('定位失败：无法调用系统鼠标接口', ok=False)
            return
        self._msg('鼠标已移动到第 %d 行坐标 (%d, %d)' % (row + 1, x, y))

    def _update_row_buttons(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.steps):
            self.lb_stat.setText('第 %d/%d 步：%s' % (row + 1, len(self.steps), self._describe(self.steps[row])))

    @staticmethod
    def _describe(s):
        if s['event_type'] == 'CM':
            return '注释：%s' % (s.get('text', '')[:24] or '(空)')
        if s['event_type'] == 'EM':
            where = '当前位置' if s.get('current') else '(%d, %d)' % (s['x'], s['y'])
            return '%s @ %s' % (MOUSE_LABEL.get(s['action'], s['action']), where)
        if s['event_type'] == 'EK':
            return '%s %s' % (KEY_LABEL.get(s['action'], s['action']), s['key'])
        return '输入文字：%s' % (s['text'][:24] or '(空)')

    # ------------------------------------------------------------ 渲染表 --
    def rebuild(self):
        self._building = True
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.steps))
        for row, s in enumerate(self.steps):
            self._build_row(row, s)
        self._building = False
        self.update_preview()
        self._update_row_buttons()

    def _build_row(self, row, s):
        item = QTableWidgetItem(str(row + 1))
        item.setTextAlignment(Qt.AlignCenter)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row, 0, item)

        cb_type = QComboBox()
        for et in ('EM', 'EK', 'EX', 'CM'):
            cb_type.addItem(TYPE_LABEL[et], et)
        cb_type.setCurrentIndex(('EM', 'EK', 'EX', 'CM').index(s['event_type']))
        cb_type.currentIndexChanged.connect(lambda _i, r=row: self._on_type_changed(r))
        self.table.setCellWidget(row, 1, cb_type)

        cb_act = QComboBox()
        if s['event_type'] == 'EM':
            for i, (val, label) in enumerate(MOUSE_ACTIONS):
                cb_act.addItem(label, val)
                if val == s['action']:
                    cb_act.setCurrentIndex(i)
            cb_act.currentIndexChanged.connect(
                lambda _i, r=row, w=cb_act: self._set(r, 'action', w.currentData()))
        elif s['event_type'] == 'EK':
            for i, (val, label) in enumerate(KEY_ACTIONS):
                cb_act.addItem(label, val)
                if val == s['action']:
                    cb_act.setCurrentIndex(i)
            cb_act.currentIndexChanged.connect(
                lambda _i, r=row, w=cb_act: self._set(r, 'action', w.currentData()))
        else:
            if s['event_type'] == 'CM':
                cb_act.addItem('注释', 'comment')
            else:
                cb_act.addItem('输入文字', 'input')
            cb_act.setEnabled(False)
        self.table.setCellWidget(row, 2, cb_act)

        if s['event_type'] == 'EM':
            spx = QSpinBox()
            spx.setRange(0, 30000)
            spx.setValue(int(s['x']))
            spx.setEnabled(not s['current'])
            spx.valueChanged.connect(lambda v, r=row: self._set(r, 'x', v))
            self.table.setCellWidget(row, 3, spx)

            spy = QSpinBox()
            spy.setRange(0, 30000)
            spy.setValue(int(s['y']))
            spy.setEnabled(not s['current'])
            spy.valueChanged.connect(lambda v, r=row: self._set(r, 'y', v))
            self.table.setCellWidget(row, 4, spy)

            chk = QCheckBox('当前位置')
            chk.setChecked(bool(s['current']))
            chk.setToolTip('勾选后脚本写成 [-1, -1]，鼠标停在哪就在哪操作')
            chk.stateChanged.connect(lambda st, r=row: self._set(r, 'current', int(st) == 2))
            self.table.setCellWidget(row, 5, chk)

        elif s['event_type'] == 'EK':
            ck = QComboBox()
            for i, (label, name, vk, ext) in enumerate(KEY_DEFS):
                ck.addItem('%s (%d)' % (label, vk), vk)
                if vk == s.get('vk', 70):
                    ck.setCurrentIndex(i)
            ck.currentIndexChanged.connect(lambda _i, r=row, w=ck: self._set_key(r, w.currentData()))
            self.table.setCellWidget(row, 3, ck)
            dash = QLabel('—')
            dash.setAlignment(Qt.AlignCenter)
            self.table.setCellWidget(row, 4, dash)

        else:
            le = QLineEdit(str(s.get('text', '')))
            if s['event_type'] == 'CM':
                le.setPlaceholderText('写点什么备注一下（保存为 // 注释，不影响回放）')
                le.setStyleSheet('color:#6b7280; font-style:italic;')
            else:
                le.setPlaceholderText('要输入的文字，支持中文')
            le.textChanged.connect(lambda t, r=row: self._set(r, 'text', t))
            self.table.setCellWidget(row, 3, le)
            self.table.setSpan(row, 3, 1, 2)

        spd = QSpinBox()
        spd.setRange(0, 600000)
        spd.setSingleStep(50)
        spd.setValue(int(s['delay'] or 0))
        spd.setSuffix(' ms')
        spd.setEnabled(s['event_type'] != 'CM')     # 注释没有延迟
        spd.valueChanged.connect(lambda v, r=row: self._set(r, 'delay', v))
        self.table.setCellWidget(row, 6, spd)

    # 小工具：改数据 -> 刷新预览
    def _set(self, row, field, value):
        if self._building or not (0 <= row < len(self.steps)):
            return
        if field == 'current':
            self.steps[row]['current'] = value
            for col in (3, 4):
                w = self.table.cellWidget(row, col)
                if w is not None:
                    w.setEnabled(not value)
        else:
            self.steps[row][field] = value
        self.update_preview()
        self._update_row_buttons()

    def _set_key(self, row, vk):
        if self._building or not (0 <= row < len(self.steps)):
            return
        info = KEY_BY_CODE.get(int(vk))
        if info:
            self.steps[row]['vk'] = info[2]
            self.steps[row]['key'] = info[1]
            self.steps[row]['extended'] = info[3]
        self.update_preview()
        self._update_row_buttons()

    def _on_type_changed(self, row):
        if self._building or not (0 <= row < len(self.steps)):
            return
        idx = self.table.cellWidget(row, 1).currentIndex()
        et = ('EM', 'EK', 'EX', 'CM')[idx]
        if et == self.steps[row]['event_type']:
            return
        old_delay = self.steps[row]['delay']
        if et == 'CM':
            base = new_comment_step()
        else:
            base = new_step(et, self.sw.value(), self.sh.value())
            base['delay'] = old_delay
        self.steps[row] = base
        self.rebuild()
        self.table.selectRow(row)

    def update_preview(self):
        if self._building:
            return
        self.preview.setPlainText(format_script(self.steps, self.sw.value(), self.sh.value()))
        if self.steps:
            self.lb_stat.setText('共 %d 步 · 合计延时 %.2f 秒' % (len(self.steps), total_ms(self.steps) / 1000.0))
        else:
            self.lb_stat.setText('还没有步骤，点上面的按钮添加')

    # ------------------------------------------------------------- 取点 --
    def on_pick_clicked(self):
        # parent 传 self（模态对话框）：模态只拦截"非其子窗口"的输入，
        # 作为子窗口的遮罩才能正常接收鼠标点击
        self._picker = ScreenPicker(self)
        self._picker.picked.connect(self._on_picked)
        self._picker.cancelled.connect(lambda: self._msg('已取消取点', ok=False))
        self._picker.show()

    def _on_picked(self, x, y):
        self.last_pos = (x, y)
        row = self.table.currentRow()
        if 0 <= row < len(self.steps) and self.steps[row]['event_type'] == 'EM':
            self.steps[row]['x'] = x
            self.steps[row]['y'] = y
            self.steps[row]['current'] = False
            self.rebuild()
            self.table.selectRow(row)
            self._msg('已把 (%d, %d) 写入第 %d 步' % (x, y, row + 1))
        else:
            self._msg('已取到坐标 (%d, %d)，新建鼠标步骤会默认用它' % (x, y))
        self.activateWindow()

    # ------------------------------------------------------------- 存取 --
    def on_copy(self):
        QGuiApplication.clipboard().setText(
            format_script(self.steps, self.sw.value(), self.sh.value()))
        self._msg('脚本已复制到剪贴板')

    def on_save(self):
        """读取过脚本就写回原文件；否则退化为另存为"""
        if not self.steps:
            QMessageBox.warning(self, '没有内容', '先添加几个步骤再保存吧。')
            return
        if self.current_path and os.path.isfile(self.current_path):
            self._write_to(self.current_path, emit_name=os.path.basename(self.current_path),
                           verb='已保存到原文件')
        else:
            # 没读取过脚本 / 原文件已不存在 —— 当作另存为处理
            self.on_save_as()

    def on_save_as(self):
        """另存为新文件，并把「保存」的目标切换到新文件"""
        if not self.steps:
            QMessageBox.warning(self, '没有内容', '先添加几个步骤再保存吧。')
            return
        default = os.path.splitext(os.path.basename(self.current_path))[0] \
            if self.current_path else datetime.datetime.now().strftime('%m%d_%H%M')
        name, ok = QInputDialog.getText(self, '另存为', '脚本文件名（会自动补 .txt）：', text=default)
        if not ok:
            return
        name = re.sub(r'[\\/:*?"<>|]', '_', (name or '').strip())
        if not name:
            return
        if not name.lower().endswith('.txt'):
            name += '.txt'
        path = os.path.join(self.scripts_dir, name)
        self._write_to(path, emit_name=name, verb='已另存为')

    def _write_to(self, path, emit_name, verb):
        try:
            os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(format_script(self.steps, self.sw.value(), self.sh.value()))
        except Exception as e:
            QMessageBox.critical(self, '保存失败', str(e))
            return
        self.current_path = path
        self._refresh_save_buttons()
        self._msg('%s：%s（共 %d 步）' % (verb, emit_name, len(self.steps)))
        self.scriptSaved.emit(emit_name)

    def on_load_script(self):
        path, _ = QFileDialog.getOpenFileName(
            self, '读取脚本', self.scripts_dir, '脚本文件 (*.txt *.json5 *.json);;所有文件 (*)')
        if not path:
            return
        try:
            steps = load_script(path, self.sw.value(), self.sh.value())
        except Exception as e:
            QMessageBox.critical(self, '读取失败', '%s\n\n%s' % (path, e))
            return
        if not steps:
            QMessageBox.warning(self, '空脚本', '这个文件里没有可识别的步骤。')
            return
        self.steps = steps
        self.current_path = path
        self._refresh_save_buttons()
        self.rebuild()
        self._msg('已读取 %d 步：%s' % (len(steps), os.path.basename(path)))
