"""Ripple gantry desktop UI. Run with --demo for synthetic hardware only."""
import argparse
import json
from collections import deque
import math
from pathlib import Path
import sys
import time

from gantry_qt import prepare_qt_plugins

# Run before Qt scans for its Cocoa/offscreen platform plugin.
prepare_qt_plugins()

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QProgressBar, QScrollArea, QSizePolicy, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from gantry_camera import HandCalibration, HandMapping, HandTracker
from gantry_control import Controller, DriveMapping, find_arduino_port, validate_bounds
from gantry_diagnostics import MotionDiagnostics
from gantry_grid import FlowerGrid
from gantry_simulator import DemoTransport


STYLE = '''
QWidget { background: #101720; color: #e7eef5; font-size: 13px; }
QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget { background: #101720; }
QLabel#eyebrow { color: #7ee0ba; font-size: 11px; font-weight: 700; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#muted { color: #9aaebf; }
QLabel#metric { font-size: 23px; font-weight: 600; }
QLabel#status { background: #1b2b35; border-radius: 8px; padding: 12px; color: #bcebd8; }
QGroupBox { background: #17212c; border: 1px solid #293747; border-radius: 10px; margin-top: 14px; padding: 16px 10px 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 5px; }
QGroupBox QLabel, QGroupBox QCheckBox { background: transparent; }
QPushButton { background: #253547; border: 1px solid #3b4c60; border-radius: 6px; padding: 9px 12px; font-weight: 600; }
QPushButton:hover { background: #32485e; }
QPushButton:pressed { background: #40637a; }
QPushButton:disabled { color: #66788b; border-color: #2b3745; background: #1b2734; }
QPushButton#primary { background: #77dfb5; color: #10251f; border-color: #77dfb5; }
QPushButton#primary:hover { background: #a4f1d1; }
QPushButton#primary:disabled { background: #284f44; color: #829f95; border-color: #284f44; }
QPushButton#stop { background: #6a2b38; border-color: #bd5364; color: #ffe2e7; font-size: 16px; padding: 13px; }
QPushButton#stop:hover { background: #8e3549; }
QComboBox, QDoubleSpinBox, QSpinBox { background: #101923; border: 1px solid #3a4a5c; border-radius: 5px; padding: 7px; min-height: 20px; }
QComboBox:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled { color: #758496; }
QCheckBox { spacing: 8px; font-weight: 400; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #698195; border-radius: 3px; background: #101923; }
QCheckBox::indicator:checked { background: #77dfb5; border: 2px solid #c0ffe4; }
QScrollBar:vertical { width: 9px; background: #101720; margin: 0; }
QScrollBar::handle:vertical { background: #3b5264; min-height: 30px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTabWidget::pane { border: 1px solid #293747; border-radius: 8px; }
QTabBar::tab { background: #17212c; color: #a3b4c5; padding: 12px 22px; }
QTabBar::tab:selected { color: #83e4bd; background: #213342; }
QFrame#card { background: #17212c; border: 1px solid #293747; border-radius: 9px; }
QFrame#card QLabel { background: transparent; border: none; }
QScrollArea { border: none; }
QToolTip { color: #e7eef5; background: #253547; border: 1px solid #53677a; }
'''


def text_label(text, muted=False):
    widget = QLabel(text)
    widget.setWordWrap(True)
    if muted:
        widget.setObjectName('muted')
    return widget


def button(text, action, name=''):
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.clicked.connect(action)
    return widget


class Workspace(QWidget):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.trail = deque(maxlen=1000)
        self.follow_payload = True
        self.span_mm = 100.0
        self.setMinimumSize(420, 360)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def view_bounds(self):
        s = self.controller.state
        if self.follow_payload and s.initialized:
            return s.x - self.span_mm / 2, s.x + self.span_mm / 2, s.y - self.span_mm / 2, s.y + self.span_mm / 2
        x0, x1 = min(s.min_x, s.x if s.initialized else s.min_x), max(s.max_x, s.x if s.initialized else s.max_x)
        y0, y1 = min(s.min_y, s.y if s.initialized else s.min_y), max(s.max_y, s.y if s.initialized else s.max_y)
        if self.controller.motion_space == 'Flower grid':
            gx0, gx1, gy0, gy1 = self.controller.grid.extents
            x0, x1, y0, y1 = min(x0, gx0), max(x1, gx1), min(y0, gy0), max(y1, gy1)
        pad = max(x1 - x0, y1 - y0) * 0.07
        return x0 - pad, x1 + pad, y0 - pad, y1 + pad

    def position_text(self):
        s = self.controller.state
        return f'X {s.x:.2f} mm    Y {s.y:.2f} mm' if s.initialized else 'Position unknown — confirm startup reference'

    def paintEvent(self, event):
        s = self.controller.state
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor('#121d28'))
        p.setPen(QColor('#b5ffdf'))
        font = p.font(); font.setPointSize(18); font.setBold(True); p.setFont(font)
        p.drawText(QRectF(20, 10, self.width() - 40, 36), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.position_text())
        font.setPointSize(10); font.setBold(False); p.setFont(font)
        p.setPen(QColor('#9db0c0'))
        p.drawText(QPointF(20, 65), 'Estimated from emitted motor pulses · +X right · +Y up')
        x0, x1, y0, y1 = self.view_bounds()
        available = QRectF(67, 91, self.width() - 100, self.height() - 140)
        scale = min(available.width() / (x1 - x0), available.height() / (y1 - y0))
        width, height = (x1 - x0) * scale, (y1 - y0) * scale
        area = QRectF(available.center().x() - width / 2, available.center().y() - height / 2, width, height)

        def point(x, y):
            return QPointF(area.left() + (x - x0) * scale, area.bottom() - (y - y0) * scale)

        p.fillRect(area, QColor('#0c131d'))
        workspace = QRectF(point(s.min_x, s.max_y), point(s.max_x, s.min_y))
        p.fillRect(workspace.intersected(area), QColor('#1b3040'))
        raw_step = max(x1 - x0, y1 - y0) / 6
        magnitude = 10 ** math.floor(math.log10(raw_step))
        step = next(v * magnitude for v in (1, 2, 5, 10) if v * magnitude >= raw_step)
        p.setPen(QPen(QColor('#314455'), 1))
        for i in range(math.ceil(x0 / step), math.floor(x1 / step) + 1):
            x = i * step; at = point(x, y0)
            p.setPen(QPen(QColor('#314455'), 1))
            p.drawLine(QPointF(at.x(), area.top()), at)
            p.setPen(QColor('#9db0c0'))
            p.drawText(QRectF(at.x() - 35, area.bottom() + 7, 70, 20), Qt.AlignmentFlag.AlignCenter, f'{x:g}')
        for i in range(math.ceil(y0 / step), math.floor(y1 / step) + 1):
            y = i * step; at = point(x0, y)
            p.setPen(QPen(QColor('#314455'), 1))
            p.drawLine(at, QPointF(area.right(), at.y()))
            p.setPen(QColor('#9db0c0'))
            p.drawText(QRectF(2, at.y() - 10, area.left() - 8, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{y:g}')
        p.save(); p.setClipRect(area)
        p.setPen(QPen(QColor('#e8b66c' if not s.limits_enabled else '#628699'), 2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush); p.drawRect(workspace)
        if x0 <= 0 <= x1:
            p.setPen(QPen(QColor('#7599b0'), 1)); p.drawLine(point(0, y0), point(0, y1))
        if y0 <= 0 <= y1:
            p.setPen(QPen(QColor('#7599b0'), 1)); p.drawLine(point(x0, 0), point(x1, 0))
        if self.controller.motion_space == 'Flower grid':
            selected = self.controller.grid_selection
            for flower in self.controller.grid.visible_flowers((x0, x1, y0, y1), max_points=2000):
                allowed = (not s.limits_enabled or
                           s.min_x <= flower.x <= s.max_x and s.min_y <= flower.y <= s.max_y)
                p.setPen(QPen(QColor('#9fc7ed' if allowed else '#6c5960'), 1))
                p.setBrush(QColor('#4c83ac' if allowed else '#453842'))
                p.drawEllipse(point(flower.x, flower.y), 3.5, 3.5)
            # Draw selection separately so large-grid display sampling never hides it.
            if selected is not None:
                target = point(selected.x, selected.y)
                p.setPen(QPen(QColor('#ffcf79'), 2)); p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(target, 11, 11)
                p.drawText(target + QPointF(14, 22), f'FLOWER R{selected.row} C{selected.column}')
            if self.controller.grid_cursor is not None:
                raw = point(*self.controller.grid_cursor)
                p.setPen(QPen(QColor('#b5a2ff'), 2))
                p.drawLine(raw + QPointF(-6, -6), raw + QPointF(6, 6))
                p.drawLine(raw + QPointF(-6, 6), raw + QPointF(6, -6))
        if s.initialized:
            xy = (s.x, s.y)
            if not self.trail or math.dist(self.trail[-1], xy) >= 0.02:
                self.trail.append(xy)
            p.setPen(QPen(QColor('#5bb99d'), 2))
            for first, second in zip(self.trail, list(self.trail)[1:]):
                p.drawLine(point(*first), point(*second))
            if self.controller.hand_target is not None and self.controller.motion_space == 'Free':
                target = point(*self.controller.hand_target)
                p.setPen(QPen(QColor('#f3bb72'), 2))
                p.drawLine(target + QPointF(-7, 0), target + QPointF(7, 0))
                p.drawLine(target + QPointF(0, -7), target + QPointF(0, 7))
            current = point(*xy)
            p.setPen(QPen(QColor('#52b49b'), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(current.x(), area.top()), QPointF(current.x(), area.bottom()))
            p.drawLine(QPointF(area.left(), current.y()), QPointF(area.right(), current.y()))
            p.setPen(QPen(QColor('#b0ffe0'), 2)); p.setBrush(QColor('#23594d')); p.drawEllipse(current, 16, 16)
            p.setBrush(QColor('#b0ffe0')); p.drawEllipse(current, 6, 6)
            p.setPen(QColor('#d2ffed')); p.drawText(current + QPointF(22, -14), 'PAYLOAD')
        else:
            p.setPen(QColor('#d2dfeb')); p.drawText(area, Qt.AlignmentFlag.AlignCenter, 'Confirm the payload’s measured coordinates to begin')
        p.restore()
        p.setPen(QColor('#b7c9d7'))
        p.drawText(QRectF(area.left(), self.height() - 26, area.width(), 22), Qt.AlignmentFlag.AlignCenter, '+X (mm)  ·  ' + ('Following payload' if self.follow_payload and s.initialized else 'Whole workspace'))


class GantryWindow(QMainWindow):
    def __init__(self, demo=False, settings_path=None):
        super().__init__()
        self.demo = demo
        self.settings_path = Path(settings_path) if settings_path else (None if demo else Path(__file__).with_name("gantry_settings.json"))
        self.transport = None
        self._rx = ''
        self.camera = self.capture = self.video_sink = None
        self.tracker = None
        self.observation = None
        self.mapping = HandMapping()
        self.calibration = HandCalibration()
        self._frame_epoch = time.monotonic()
        self._last_camera_frame = 0.0
        self._frame_dimensions = None
        self.camera_devices = []
        self.model_path = Path(__file__).with_name('gesture_recognizer.task')
        self.controller = Controller(time.monotonic, self._write)
        self.motion_diagnostics = MotionDiagnostics(time.monotonic)
        self._servo_inputs = set()
        self._servo_key_mode = 'Toggle'
        self.setWindowTitle('Ripple · Gantry control' + (' · DEMO' if demo else ''))
        self.resize(1180, 890)
        self._build()
        self._load_machine_settings()
        QApplication.instance().installEventFilter(self)
        QApplication.instance().applicationStateChanged.connect(self._application_state)
        if demo:
            self.port_combo.addItem('Simulated controller · no hardware', 'demo')
            self.camera_combo.addItem('Camera disabled in demo mode')
            self.camera_start.setEnabled(False)
            self.camera_refresh.setEnabled(False)
        else:
            self.refresh_ports()
            self.refresh_cameras()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start(20)
        self._render()

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(24, 20, 24, 20); outer.setSpacing(16)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        eyebrow = QLabel('RIPPLE  /  MOTION WORKSPACE'); eyebrow.setObjectName('eyebrow')
        title = QLabel('Gantry control'); title.setObjectName('title')
        titles.addWidget(eyebrow); titles.addWidget(title)
        header.addLayout(titles); header.addStretch()
        self.badge = QLabel('DEMO · synthetic devices' if self.demo else 'CONTROLLER OFFLINE')
        self.badge.setObjectName('status'); header.addWidget(self.badge)
        self.stop_button = button('STOP · Space / Esc', lambda: self.halt(close=True), 'stop')
        header.addWidget(self.stop_button)
        outer.addLayout(header)
        body = QHBoxLayout(); body.setSpacing(20); outer.addLayout(body, 1)
        sidebar = QWidget(); side = QVBoxLayout(sidebar); side.setContentsMargins(0, 0, 10, 0); side.setSpacing(12)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFixedWidth(350); scroll.setWidget(sidebar)
        body.addWidget(scroll)

        group = QGroupBox('01  Controller'); layout = QVBoxLayout(group)
        row = QHBoxLayout(); self.port_combo = QComboBox(); self.port_combo.setMinimumWidth(160)
        row.addWidget(self.port_combo, 1)
        self.port_refresh = button('↻', self.refresh_ports); self.port_refresh.setToolTip('Refresh serial ports')
        row.addWidget(self.port_refresh); layout.addLayout(row)
        self.connect_button = button('Connect controller', self.toggle_connection)
        layout.addWidget(self.connect_button)
        layout.addWidget(text_label('Existing connection settings · 9600 baud', True)); side.addWidget(group)

        group = QGroupBox('02  Startup position'); layout = QVBoxLayout(group)
        layout.addWidget(text_label('Enter where the payload physically is. Use (0, 0) only at your marked home. Edit travel bounds in Machine settings.', True))
        row = QHBoxLayout()
        self.reference_x = QDoubleSpinBox(); self.reference_y = QDoubleSpinBox()
        for label, spin in (('X', self.reference_x), ('Y', self.reference_y)):
            spin.setRange(-1_000_000, 1_000_000); spin.setDecimals(2); spin.setSuffix(' mm')
            spin.setFixedWidth(120)
            spin.setToolTip('Use 0 at home, or enter a measured physical position.')
            row.addWidget(QLabel(label)); row.addWidget(spin)
        layout.addLayout(row)
        self.confirm_reference = QCheckBox('Payload is at these physical coordinates')
        self.confirm_reference.setToolTip('Confirm this each time you initialize the reference.')
        layout.addWidget(self.confirm_reference)
        self.reference_button = button('Confirm home / reference', self.set_reference)
        layout.addWidget(self.reference_button)
        layout.addWidget(text_label('Required every launch or reconnect. This sets the reference; it does not move the payload.', True))
        side.addWidget(group)

        group = QGroupBox('03  Motion'); layout = QVBoxLayout(group)
        self.motion_space_combo = QComboBox(); self.motion_space_combo.addItems(['Free', 'Flower grid'])
        self.motion_space_combo.setToolTip('Free: held-key velocity or hand following. Flower grid: select the closest flower and finish there when keys are released. STOP always stops immediately.')
        self.motion_space_combo.currentTextChanged.connect(self.change_motion_space)
        layout.addWidget(self.motion_space_combo)
        self.grid_keyboard_combo = QComboBox(); self.grid_keyboard_combo.addItems(['Continuous cursor', 'One flower per press'])
        self.grid_keyboard_combo.setToolTip('Continuous cursor: held WASD moves the input cursor and release finishes at its nearest flower. One flower per press: each physical press selects one adjacent flower; holding does not repeat. The first press from an off-grid startup position selects its nearest flower.')
        self.grid_keyboard_combo.currentTextChanged.connect(self.change_grid_keyboard_mode)
        layout.addWidget(self.grid_keyboard_combo)
        self.grid_settings_button = button('Grid settings…', self.show_grid_settings)
        layout.addWidget(self.grid_settings_button)
        self.mode_combo = QComboBox(); self.mode_combo.addItems(['Keyboard', 'Hand tracking'])
        self.mode_combo.currentTextChanged.connect(self.change_mode); layout.addWidget(self.mode_combo)
        row = QHBoxLayout(); row.addWidget(QLabel('Travel speed'))
        self.speed = QDoubleSpinBox(); self.speed.setRange(0.1, 1_000_000); self.speed.setSingleStep(0.5); self.speed.setDecimals(1); self.speed.setValue(3); self.speed.setSuffix(' mm/s')
        self.speed.valueChanged.connect(lambda value: setattr(self.controller, 'speed', value))
        row.addWidget(self.speed); layout.addLayout(row)
        self.enable_button = button('Enable motion', self.enable_motion, 'primary'); layout.addWidget(self.enable_button)
        self.close_servo = button('Disable motion / close servo', lambda: self.halt(close=True)); layout.addWidget(self.close_servo)
        servo_row = QHBoxLayout(); servo_row.addWidget(QLabel('Servo E'))
        self.servo_mode_combo = QComboBox(); self.servo_mode_combo.addItems(['Toggle', 'Hold'])
        self.servo_mode_combo.setToolTip('Toggle: each E press switches open/closed. Hold: E down opens, release or leave the window to close. Enable motion does not move the servo.')
        self.servo_mode_combo.currentTextChanged.connect(self.change_servo_key_mode)
        servo_row.addWidget(self.servo_mode_combo)
        self.servo_button = QPushButton('E · Open'); self.servo_button.setAutoRepeat(False)
        self.servo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.servo_button.pressed.connect(lambda: self._servo_input('button', True))
        self.servo_button.released.connect(lambda: self._servo_input('button', False))
        servo_row.addWidget(self.servo_button); layout.addLayout(servo_row)
        self.servo_status = text_label('Servo: disconnected', True); layout.addWidget(self.servo_status)
        pad = QGridLayout(); pad.setSpacing(6)
        self.jog_buttons = {}
        for key, name, row, col in [('w', 'W  +Y', 0, 1), ('a', 'A  −X', 1, 0), ('s', 'S  −Y', 1, 1), ('d', 'D  +X', 1, 2)]:
            jog = QPushButton(name); jog.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            jog.setToolTip('Hold to move; release to stop')
            jog.pressed.connect(lambda k=key: self._jog(k, True))
            jog.released.connect(lambda k=key: self._jog(k, False))
            pad.addWidget(jog, row, col); self.jog_buttons[key] = jog
        layout.addLayout(pad)
        layout.addWidget(text_label('Enable arms the axes. E controls the servo separately. Hold WASD to move. Switching windows stops the axes.', True)); side.addWidget(group)

        camera_controls = QGroupBox('Camera input · optional'); layout = QVBoxLayout(camera_controls)
        row = QHBoxLayout(); self.camera_combo = QComboBox(); self.camera_combo.setMinimumWidth(180); row.addWidget(self.camera_combo, 1)
        self.camera_refresh = button('↻', self.refresh_cameras); self.camera_refresh.setToolTip('Refresh connected cameras'); row.addWidget(self.camera_refresh)
        self.camera_start = button('Start selected camera', self.toggle_camera); row.addWidget(self.camera_start)
        layout.addLayout(row)
        self.camera_combo.currentIndexChanged.connect(self._camera_selection_changed)
        row = QHBoxLayout()
        self.mirror = QCheckBox('Mirror camera image'); self.mirror.setChecked(True)
        self.mirror.toggled.connect(self._mapping_changed); row.addWidget(self.mirror)
        self.calibrate_button = button('Calibrate hand', self.calibrate_hand); row.addWidget(self.calibrate_button)
        self.model_button = button('Choose hand model…', self.choose_model); row.addWidget(self.model_button)
        layout.addLayout(row)
        self.camera_status = text_label('Camera off. Keyboard mode needs no camera.', True); layout.addWidget(self.camera_status)
        hand_row = QHBoxLayout(); self.hand_status = text_label('Hand model not started.', True); hand_row.addWidget(self.hand_status, 1)
        self.retry_hand = button('Retry hand model', self.retry_hand_model); hand_row.addWidget(self.retry_hand); layout.addLayout(hand_row)
        self.calibration_label = text_label(self.calibration.message, True); layout.addWidget(self.calibration_label)
        self.calibration_progress = QProgressBar(); self.calibration_progress.setRange(0, HandCalibration.SAMPLE_COUNT)
        self.calibration_progress.setValue(0); self.calibration_progress.setTextVisible(False); self.calibration_progress.setMaximumHeight(8)
        layout.addWidget(self.calibration_progress)
        layout.addWidget(text_label('USB cameras and HDMI capture devices appear by their system camera names.', True))
        side.addStretch()

        main = QVBoxLayout(); main.setSpacing(10); body.addLayout(main, 1)
        cards = QHBoxLayout(); self.metrics = {}
        for name, initial in [('PAYLOAD X', '—'), ('PAYLOAD Y', '—'), ('REFERENCE', 'Required')]:
            card = QFrame(); card.setObjectName('card'); card_layout = QVBoxLayout(card); card_layout.setContentsMargins(18, 14, 18, 14)
            label = QLabel(name); label.setObjectName('muted'); value = QLabel(initial); value.setObjectName('metric')
            card_layout.addWidget(label); card_layout.addWidget(value); self.metrics[name] = value; cards.addWidget(card)
        main.addLayout(cards)
        feedback_row = QHBoxLayout()
        self.speed_feedback = text_label('Waiting for controller feedback.', True)
        self.speed_feedback.setToolTip('Estimated from controller position reports, not physical payload measurements.')
        feedback_row.addWidget(self.speed_feedback, 1)
        self.copy_diagnostics_button = button('Copy motion diagnostics', self.copy_motion_diagnostics)
        self.copy_diagnostics_button.setToolTip('Copy after a normal jog. The report remembers the last moving sample; no camera images are included.')
        feedback_row.addWidget(self.copy_diagnostics_button)
        main.addLayout(feedback_row)
        self.tabs = QTabWidget()
        self.workspace = Workspace(self.controller)
        workspace_panel = QWidget(); workspace_layout = QVBoxLayout(workspace_panel)
        view_row = QHBoxLayout()
        self.follow = QCheckBox('Follow payload'); self.follow.setChecked(True)
        self.follow.toggled.connect(lambda checked: setattr(self.workspace, 'follow_payload', checked)); view_row.addWidget(self.follow)
        self.view_span = QDoubleSpinBox(); self.view_span.setRange(1, 1_000_000); self.view_span.setValue(100); self.view_span.setSuffix(' mm view')
        self.view_span.valueChanged.connect(lambda value: setattr(self.workspace, 'span_mm', value)); view_row.addWidget(self.view_span)
        view_row.addWidget(button('Whole workspace', lambda: self.follow.setChecked(False)))
        view_row.addWidget(button('Clear trail', lambda: self.workspace.trail.clear()))
        workspace_layout.addLayout(view_row); workspace_layout.addWidget(self.workspace, 1)
        self.tabs.addTab(workspace_panel, 'Payload position')
        self.preview = QLabel('Camera is off\n\nSelect an input, then Start selected camera.'); self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); self.preview.setMinimumSize(420, 180)
        camera_panel = QWidget(); camera_layout = QVBoxLayout(camera_panel)
        camera_layout.addWidget(camera_controls); camera_layout.addWidget(self.preview, 1)
        self.tabs.addTab(camera_panel, 'Camera + hand tracking'); main.addWidget(self.tabs, 1)
        self.map_legend = text_label('● Payload position    + Hand target    ·    Position is estimated from emitted motor steps.', True)
        main.addWidget(self.map_legend)
        self.grid_feedback = text_label('', True); main.addWidget(self.grid_feedback)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setObjectName('status'); main.addWidget(self.status)
        limit_row = QHBoxLayout(); self.limits_status = text_label('', True); limit_row.addWidget(self.limits_status, 1)
        limit_row.addWidget(button('Limits / override…', self.show_limits)); main.addLayout(limit_row)
        self.direction_status = text_label('', True); main.addWidget(self.direction_status)
        self._build_machine_settings()

    def _build_machine_settings(self):
        panel = QWidget(); layout = QVBoxLayout(panel)
        group = QGroupBox('Travel bounds in payload coordinates'); group_layout = QGridLayout(group)
        group_layout.addWidget(text_label('Machine bounds apply to both Free and Flower grid. Negative minimums are supported: include a negative startup parking position here. The grid origin stays at flower row 1, column 1 = (0, 0). These are software coordinates, not detected end stops.', True), 0, 0, 1, 4)
        self.bound_spins = []
        for i, (name, value) in enumerate(zip(('X minimum', 'X maximum', 'Y minimum', 'Y maximum'), self.controller.bounds)):
            spin = QDoubleSpinBox(); spin.setRange(-1_000_000, 1_000_000); spin.setDecimals(3); spin.setValue(value); spin.setSuffix(' mm')
            group_layout.addWidget(QLabel(name), 1 + i // 2, (i % 2) * 2)
            group_layout.addWidget(spin, 1 + i // 2, (i % 2) * 2 + 1)
            self.bound_spins.append(spin)
        layout.addWidget(group)
        group = QGroupBox('Flower grid'); self.grid_group = group; group_layout = QVBoxLayout(group)
        group_layout.addWidget(text_label('Flower (row, column) = ((column − 1) × d, (row − 1) × d) mm. Rows increase +Y; columns increase +X. The same spacing d applies to both axes.', True))
        form = QGridLayout()
        self.grid_rows = QSpinBox(); self.grid_rows.setRange(1, 10000); self.grid_rows.setValue(self.controller.grid.rows)
        self.grid_columns = QSpinBox(); self.grid_columns.setRange(1, 10000); self.grid_columns.setValue(self.controller.grid.columns)
        self.grid_spacing = QDoubleSpinBox(); self.grid_spacing.setRange(0.001, 1_000_000); self.grid_spacing.setDecimals(3); self.grid_spacing.setValue(self.controller.grid.spacing); self.grid_spacing.setSuffix(' mm')
        for row, (label, widget) in enumerate((('Rows (a)', self.grid_rows), ('Columns (b)', self.grid_columns), ('Spacing (d)', self.grid_spacing))):
            form.addWidget(QLabel(label), row, 0); form.addWidget(widget, row, 1)
        group_layout.addLayout(form)
        self.grid_extent_label = text_label('', True); group_layout.addWidget(self.grid_extent_label)
        for widget in (self.grid_rows, self.grid_columns, self.grid_spacing):
            widget.valueChanged.connect(self._grid_edit_changed)
        self.grid_apply_button = button('Apply flower grid', self.apply_flower_grid)
        group_layout.addWidget(self.grid_apply_button)
        self.grid_status_label = text_label('', True); group_layout.addWidget(self.grid_status_label)
        group_layout.addWidget(text_label('Apply stops/disarms motion; it does not move or reference the payload. Select Flower grid under Motion. Continuous cursor: held WASD selects the nearest allowed flower, then key release finishes there. One flower per press: a press selects one neighbor, holding does not repeat; the first press from off-grid selects the nearest flower. STOP/Esc, input loss and focus loss stop immediately, even between flowers.', True))
        group_layout.addWidget(text_label('A measured startup position may be outside the flower grid, including negative X/Y. Set machine minimums to include that parking area; initialization does not snap or move it. Save grid options with Apply and save defaults below.', True))
        layout.addWidget(group)
        self._grid_edit_changed()
        group = QGroupBox('Motor layout and axis directions'); group_layout = QVBoxLayout(group)
        self.drive_combo = QComboBox(); self.drive_combo.addItem('CoreXY (existing belt mapping)', 0); self.drive_combo.addItem('Independent X/Y motors', 1)
        group_layout.addWidget(self.drive_combo)
        self.swap_axes = QCheckBox('Swap X and Y axes')
        self.invert_x = QCheckBox('Reverse X direction')
        self.invert_y = QCheckBox('Reverse Y direction')
        row = QHBoxLayout()
        for checkbox in (self.swap_axes, self.invert_x, self.invert_y): row.addWidget(checkbox)
        group_layout.addLayout(row)
        group_layout.addWidget(text_label('W/S always mean logical +Y/−Y; A/D mean −X/+X. Use these options to align those coordinates with the physical gantry. Applying a changed mapping clears the position reference, so confirm the measured position again.', True))
        layout.addWidget(group)
        row = QHBoxLayout(); row.addWidget(button('Apply machine settings', self.apply_machine_settings, 'primary'))
        row.addWidget(button('Apply and save defaults', lambda: self.apply_machine_settings(save=True))); layout.addLayout(row)
        group = QGroupBox('Temporary travel-limit override'); self.override_group = group; group_layout = QVBoxLayout(group)
        group_layout.addWidget(text_label('Disables the coordinate bounds for the selected duration and permits negative/outside coordinates. You control physical clearance during the override. Expiry stops movement and restores the bounds.', True))
        row = QHBoxLayout(); self.override_duration = QComboBox()
        for label, seconds in (('30 seconds', 30), ('1 minute', 60), ('2 minutes', 120), ('5 minutes', 300)):
            self.override_duration.addItem(label, seconds)
        row.addWidget(self.override_duration)
        row.addWidget(button('Temporarily disable travel limits', lambda: self._safe(lambda: self.controller.override_limits(self.override_duration.currentData()))))
        group_layout.addLayout(row)
        group_layout.addWidget(button('Restore travel limits now', lambda: self._safe(self.controller.restore_limits)))
        layout.addWidget(group)
        self.machine_status = text_label('', True); layout.addWidget(self.machine_status)
        layout.addWidget(text_label('The old 5 mm/s software cap has been removed. Enter the requested speed in Motion. The controller still needs time to emit each pulse; its timing ceiling is not a tested motor speed rating. Start with a speed suitable for your mechanics.', True))
        layout.addStretch()
        scroll = QScrollArea(); self.machine_scroll = scroll; scroll.setWidgetResizable(True); scroll.setWidget(panel)
        self.tabs.addTab(scroll, 'Machine settings')

    def show_limits(self):
        self.tabs.setCurrentIndex(2)
        self.machine_scroll.ensureWidgetVisible(self.override_group)

    def show_grid_settings(self):
        self.tabs.setCurrentIndex(2)
        self.machine_scroll.ensureWidgetVisible(self.grid_group)

    def _grid_values(self):
        return FlowerGrid(rows=self.grid_rows.value(), columns=self.grid_columns.value(), spacing=self.grid_spacing.value())

    def _grid_edit_changed(self, *_):
        try:
            grid = self._grid_values()
            self.grid_extent_label.setText(f'{grid.rows} rows × {grid.columns} columns · X 0 to {grid.extents[1]:g} mm · Y 0 to {grid.extents[3]:g} mm')
            self.grid_apply_button.setEnabled(True)
        except ValueError as exc:
            self.grid_extent_label.setText(str(exc)); self.grid_apply_button.setEnabled(False)

    def apply_flower_grid(self):
        def apply():
            grid = self._grid_values()
            self.controller.stop('Applying flower grid. Enable motion again when ready.')
            self.controller.configure_grid(grid, self.motion_space_combo.currentText())
        self._safe(apply)

    def change_motion_space(self, space):
        self._safe(lambda: self.controller.set_motion_space(space))

    def change_grid_keyboard_mode(self, mode):
        self._safe(lambda: self.controller.set_grid_keyboard_mode(mode))

    def _machine_values(self):
        bounds = validate_bounds(tuple(spin.value() for spin in self.bound_spins))
        drive = DriveMapping(self.drive_combo.currentData(), self.swap_axes.isChecked(), self.invert_x.isChecked(), self.invert_y.isChecked())
        return bounds, drive

    def apply_machine_settings(self, checked=False, save=False):
        try:
            bounds, drive = self._machine_values()
            grid = self._grid_values()
            changed_mapping = drive != self.controller.drive
            self.controller.configure(bounds, drive)
            self.controller.configure_grid(grid, self.motion_space_combo.currentText())
            self._clear_calibration('Machine settings changed. Calibrate the hand again.')
            if changed_mapping:
                self.confirm_reference.setChecked(False); self.workspace.trail.clear()
            if save:
                if self.settings_path is None:
                    self.controller.state.message += ' Demo mode does not save defaults.'
                else:
                    payload = {'bounds': bounds, 'drive': {'mode': drive.mode, 'swap': drive.swap, 'invert_x': drive.invert_x, 'invert_y': drive.invert_y}, 'speed': self.speed.value(), 'servo_key_mode': self.servo_mode_combo.currentText(), 'motion_space': self.controller.motion_space, 'grid_keyboard_mode': self.controller.grid_keyboard_mode, 'flower_grid': {'rows': grid.rows, 'columns': grid.columns, 'spacing': grid.spacing}}
                    self.settings_path.write_text(json.dumps(payload, indent=2) + '\n')
                    self.controller.state.message += ' Defaults saved for next launch.'
        except (ValueError, OSError) as exc:
            self.controller.state.message = str(exc)
        except Exception as exc:
            self._connection_failed(exc)
        self._render()

    def _load_machine_settings(self):
        if self.settings_path is None or not self.settings_path.is_file():
            return
        try:
            payload = json.loads(self.settings_path.read_text())
            bounds = validate_bounds(tuple(payload['bounds']))
            values = payload['drive']
            if type(values['mode']) is not int or values['mode'] not in (0, 1) or any(type(values[k]) is not bool for k in ('swap', 'invert_x', 'invert_y')):
                raise ValueError('Invalid saved axis mapping.')
            drive = DriveMapping(**values)
            servo_mode = payload.get('servo_key_mode', 'Toggle')
            if servo_mode not in ('Toggle', 'Hold'):
                raise ValueError('Invalid saved servo key behavior.')
            speed = float(payload.get('speed', 3))
            if not math.isfinite(speed) or not 0 < speed <= 1_000_000:
                raise ValueError('Invalid saved speed.')
            space = payload.get('motion_space', 'Free')
            if space not in ('Free', 'Flower grid'):
                raise ValueError('Invalid saved motion space.')
            grid_values = payload.get('flower_grid', {})
            if not isinstance(grid_values, dict):
                raise ValueError('Invalid saved flower grid.')
            grid = FlowerGrid(**grid_values)
            grid_keyboard_mode = payload.get('grid_keyboard_mode', 'Continuous cursor')
            if grid_keyboard_mode not in ('Continuous cursor', 'One flower per press'):
                raise ValueError('Invalid saved grid keyboard style.')
            self.controller.configure(bounds, drive)
            self.controller.configure_grid(grid, space)
            self.controller.set_grid_keyboard_mode(grid_keyboard_mode)
            for spin, value in zip(self.bound_spins, bounds): spin.setValue(value)
            self.drive_combo.setCurrentIndex(drive.mode); self.swap_axes.setChecked(drive.swap)
            self.invert_x.setChecked(drive.invert_x); self.invert_y.setChecked(drive.invert_y)
            self.speed.setValue(speed)
            self.servo_mode_combo.setCurrentText(servo_mode)
            for widget, value in ((self.grid_rows, grid.rows), (self.grid_columns, grid.columns), (self.grid_spacing, grid.spacing)):
                widget.setValue(value)
            self.motion_space_combo.blockSignals(True)
            self.motion_space_combo.setCurrentText(space)
            self.motion_space_combo.blockSignals(False)
            self.grid_keyboard_combo.blockSignals(True)
            self.grid_keyboard_combo.setCurrentText(grid_keyboard_mode)
            self.grid_keyboard_combo.blockSignals(False)
            self.controller.state.message = 'Saved machine setup loaded. Connect and confirm the measured startup position.'
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.controller.state.message = f'Could not load saved machine setup: {exc}'

    def _safe(self, action):
        try:
            action()
        except ValueError as exc:
            self.controller.state.message = str(exc)
        except Exception as exc:
            self._connection_failed(exc)
        self._render()

    def _write(self, command):
        if self.transport is None:
            raise RuntimeError('Controller is not connected.')
        data = (command + '\n').encode('ascii')
        if self.transport.write(data) != len(data):
            raise RuntimeError('Controller write was incomplete.')
        self.motion_diagnostics.sent(command)
        if command == 'RESET':
            self._servo_inputs.clear()

    def copy_motion_diagnostics(self):
        report = self.motion_diagnostics.report(self.controller)
        report['servo_key_mode'] = self._servo_key_mode
        report['servo_input_sources'] = sorted(self._servo_inputs)
        QApplication.clipboard().setText(json.dumps(report, indent=2, allow_nan=False))
        self.copy_diagnostics_button.setText('Copied — paste in chat')

    def refresh_ports(self):
        if self.demo or self.transport is not None:
            return
        try:
            from serial.tools import list_ports
            ports = list(list_ports.comports())
            chosen = self.port_combo.currentData()
            self.port_combo.clear()
            self.port_combo.addItem('Select controller…', None)
            for port in ports:
                self.port_combo.addItem(f'{port.device} · {port.description}', port.device)
            detected = find_arduino_port(ports)
            index = self.port_combo.findData(chosen or (detected.device if detected else None))
            self.port_combo.setCurrentIndex(max(0, index))
        except ImportError:
            self.port_combo.clear(); self.port_combo.addItem('Install pyserial to connect', None)

    def toggle_connection(self):
        if self.transport is not None:
            self.halt(close=True)
            if self.transport is not None:
                self.transport.close()
            self.transport = None
            self.controller.disconnect()
        else:
            self.motion_diagnostics.reset()
            self.copy_diagnostics_button.setText('Copy motion diagnostics')
            try:
                port = self.port_combo.currentData()
                if not port:
                    raise ValueError('Choose the controller serial port.')
                if self.demo:
                    self.transport = DemoTransport(time.monotonic)
                else:
                    import serial
                    self.transport = serial.Serial(port, 9600, timeout=0, write_timeout=0)
                self._rx = ''
                self.controller.connect()
                self.workspace.trail.clear()
            except ValueError as exc:
                self.controller.state.message = str(exc)
            except Exception as exc:
                self._connection_failed(exc)
        self.confirm_reference.setChecked(False)
        self.mapping = HandMapping()
        self._render()

    def _connection_failed(self, exc):
        transport, self.transport = self.transport, None
        if transport is not None:
            try:
                transport.write(b'S\nL\n')
            except Exception:
                pass
            try:
                transport.close()
            except Exception:
                pass
        self.controller.disconnect()
        self.confirm_reference.setChecked(False)
        self.mapping = HandMapping()
        self.controller.state.message = f'Connection lost: {exc}. Reconnect and confirm home again.'

    def set_reference(self):
        if not self.confirm_reference.isChecked():
            self.controller.state.message = 'Place the payload at the entered coordinates, then check the confirmation box.'
            return
        self._safe(lambda: self.controller.initialize(self.reference_x.value(), self.reference_y.value()))
        self.confirm_reference.setChecked(False)
        self._clear_calibration('Payload reference changed. Calibrate the hand at the confirmed position.')
        self.workspace.trail.clear()

    def change_mode(self, mode):
        # Keep a calibration made before selecting Hand tracking if the payload stayed put.
        origin = self.mapping.origin
        position = (self.controller.state.x, self.controller.state.y)
        preserve = (origin is not None and math.dist(origin, position) <= 0.5
                    and not self.controller.state.armed and not self.controller.state.moving)
        self._safe(lambda: self.controller.set_mode(mode))
        if preserve:
            self.calibration.message = 'Calibration retained. Show an open palm, then enable motion.'
        else:
            self._clear_calibration('Payload position or mode changed. Calibrate your hand at the current payload position.')

    def _clear_calibration(self, reason):
        self.mapping = HandMapping()
        self.calibration.cancel(reason)


    def halt(self, close=False):
        if close:
            self._servo_inputs.clear()
        self._safe(lambda: self.controller.stop(close=close))

    def enable_motion(self):
        self._safe(self.controller.arm)
        if self.controller.state.armed and self.controller.mode == 'Keyboard':
            self.workspace.setFocus(Qt.FocusReason.OtherFocusReason)

    def _servo_input(self, source, down):
        if down:
            if source in self._servo_inputs:
                return
            first = not self._servo_inputs
            self._servo_inputs.add(source)
            self.motion_diagnostics.event(f'Servo E pressed ({source}, {self._servo_key_mode})')
            if self._servo_key_mode == 'Toggle':
                self._safe(self.controller.toggle_servo)
            elif first:
                self._safe(lambda: self.controller.set_servo(True))
        elif source in self._servo_inputs:
            self._servo_inputs.discard(source)
            self.motion_diagnostics.event(f'Servo E released ({source}, {self._servo_key_mode})')
            if self._servo_key_mode == 'Hold' and not self._servo_inputs:
                self._safe(lambda: self.controller.set_servo(False))

    def change_servo_key_mode(self, mode):
        was_held = bool(self._servo_inputs) and (self._servo_key_mode == 'Hold' or mode == 'Hold')
        self._servo_inputs.clear()
        self._servo_key_mode = mode
        self.motion_diagnostics.event(f'Servo key mode selected: {mode}')
        if was_held and self.controller.state.connected and self.controller.state.compatible:
            self._safe(lambda: self.controller.set_servo(False))
        self._render()

    def _pause_for_focus(self):
        held = self._servo_key_mode == 'Hold' and bool(self._servo_inputs)
        self._servo_inputs.clear()
        if self.controller.state.armed:
            self.motion_diagnostics.event('Focus lost: stop axes; hold servo position.')
            self._safe(lambda: self.controller.stop('Window inactive. Axes stopped; servo held. Enable motion to resume.'))
        if held and self.controller.state.connected and self.controller.state.compatible:
            self.motion_diagnostics.event('Focus lost: release held servo key.')
            self._safe(lambda: self.controller.set_servo(False))

    def _jog(self, key, down):
        if self.controller.mode != 'Keyboard' or not self.controller.state.armed:
            return
        if down:
            self.workspace.setFocus(Qt.FocusReason.OtherFocusReason)
            self.controller.set_jog_key(key, True)
            self.motion_diagnostics.event(f'On-screen {key.upper()} pressed')
        else:
            self.controller.set_jog_key(key, False)
            self.motion_diagnostics.event(f'On-screen {key.upper()} released')

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self and kind == QEvent.Type.WindowDeactivate:
            self._pause_for_focus()
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            return super().eventFilter(watched, event)
        key = event.key()
        keymap = {Qt.Key.Key_W: 'w', Qt.Key.Key_A: 'a', Qt.Key.Key_S: 's', Qt.Key.Key_D: 'd'}
        if key == Qt.Key.Key_E and kind == QEvent.Type.KeyRelease and not event.isAutoRepeat():
            if 'keyboard' in self._servo_inputs:
                self._servo_input('keyboard', False)
                return True
        # A captured key must be released even after focus moves into an editor
        # or another window. Auto-repeat releases do not mean a physical release.
        if kind == QEvent.Type.KeyRelease and key in keymap and not event.isAutoRepeat():
            letter = keymap[key]
            if letter in self.controller.keys:
                self.controller.set_jog_key(letter, False)
                self.motion_diagnostics.event(f'Key {letter.upper()} released')
                return True
        if not self.isActiveWindow():
            return False
        system_modifiers = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
        stop_key = key == Qt.Key.Key_Escape or (key == Qt.Key.Key_Space and not system_modifiers)
        if stop_key and (self.controller.state.armed or self.controller.servo_requested_open or self._servo_inputs):
            if kind == QEvent.Type.KeyPress:
                self.halt(close=True)
            return True
        if key == Qt.Key.Key_E:
            if event.isAutoRepeat():
                return 'keyboard' in self._servo_inputs
            if kind != QEvent.Type.KeyPress:
                return False
            if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
                return False
            focus = QApplication.focusWidget()
            numeric = isinstance(focus, (QDoubleSpinBox, QSpinBox)) or (isinstance(focus, QLineEdit) and isinstance(focus.parentWidget(), (QDoubleSpinBox, QSpinBox)))
            editing = isinstance(focus, (QLineEdit, QDoubleSpinBox, QSpinBox)) or (isinstance(focus, QComboBox) and focus.isEditable())
            if editing and not (numeric and self.controller.state.armed):
                return False
            if QApplication.activePopupWidget() or QApplication.activeModalWidget():
                return False
            if self.controller.state.connected and self.controller.state.compatible and not self.controller._config_pending:
                self._servo_input('keyboard', True)
                return True
            return False
        if key not in keymap or self.controller.mode != 'Keyboard' or not self.controller.state.armed:
            return False
        letter = keymap[key]
        if event.isAutoRepeat():
            return letter in self.controller.keys
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            return False
        if kind != QEvent.Type.KeyPress:
            return False
        focus = QApplication.focusWidget()
        numeric = isinstance(focus, (QDoubleSpinBox, QSpinBox)) or (isinstance(focus, QLineEdit) and isinstance(focus.parentWidget(), (QDoubleSpinBox, QSpinBox)))
        text_editor = (isinstance(focus, QLineEdit) and not numeric) or (isinstance(focus, QComboBox) and focus.isEditable())
        if text_editor or QApplication.activePopupWidget() or QApplication.activeModalWidget():
            self.motion_diagnostics.event(f'Key {letter.upper()} ignored: text editor or popup has focus')
            return False
        self.controller.set_jog_key(letter, True)
        self.workspace.setFocus(Qt.FocusReason.OtherFocusReason)
        self.motion_diagnostics.event(f'Key {letter.upper()} pressed')
        return True

    def _application_state(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self._pause_for_focus()

    def refresh_cameras(self):
        if self.demo or self.camera is not None:
            return
        from PySide6.QtMultimedia import QMediaDevices
        previous = self.camera_combo.currentData()
        self.camera_devices = list(QMediaDevices.videoInputs())
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        self.camera_combo.addItem('Select camera input…', None)
        for i, device in enumerate(self.camera_devices):
            self.camera_combo.addItem(f'{device.description()} [{i + 1}]', bytes(device.id()))
        self.camera_combo.setCurrentIndex(max(0, self.camera_combo.findData(previous)))
        self.camera_combo.blockSignals(False)

    def _camera_selection_changed(self):
        if self.camera is not None:
            self.stop_camera()
        self._mapping_changed()

    def _mapping_changed(self):
        self._clear_calibration('Camera image changed. Calibrate your hand again.')
        self._frame_epoch = time.monotonic()
        self.observation = None
        if self.controller.mode == 'Hand tracking':
            self.halt(close=True)

    def choose_model(self):
        self.halt(close=True)
        filename, _ = QFileDialog.getOpenFileName(self, 'Select gesture recognizer model', str(self.model_path.parent), 'MediaPipe model (*.task)')
        if filename:
            self.model_path = Path(filename)
            self.model_button.setToolTip(str(self.model_path))
            if self.camera is not None:
                self._start_tracker()
            self.mapping = HandMapping()

    def _start_tracker(self):
        if self.tracker is not None:
            self.tracker.stop()
        self.tracker = HandTracker(self.model_path)
        self._frame_epoch = time.monotonic()
        self.observation = None
        self._clear_calibration('Loading hand model. Calibration will be available when it is ready.')
        self.tracker.start()

    def retry_hand_model(self):
        if self.camera is None:
            self.hand_status.setText('Start the selected camera first.')
            return
        if self.controller.mode == 'Hand tracking' and self.controller.state.armed:
            self.halt(close=True)
        self._start_tracker()


    def toggle_camera(self):
        if self.demo:
            return
        if self.camera is not None:
            self.stop_camera()
            return
        if self.camera_combo.currentData() is None:
            self.camera_status.setText('Select a camera input first.')
            return
        from PySide6.QtCore import QCameraPermission
        app = QApplication.instance()
        permission = QCameraPermission()
        status = app.checkPermission(permission)
        if status == Qt.PermissionStatus.Undetermined:
            app.requestPermission(permission, self, self._camera_permission_result)
        elif status == Qt.PermissionStatus.Denied:
            self.camera_status.setText('Camera access is denied. Allow this app in your system camera settings, then retry.')
        else:
            self._start_camera()

    def _camera_permission_result(self, permission):
        if permission.status() == Qt.PermissionStatus.Granted:
            self._start_camera()
        else:
            self.camera_status.setText('Camera permission was not granted.')

    def _start_camera(self):
        from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QVideoSink
        selected = self.camera_combo.currentData()
        device = next((d for d in self.camera_devices if bytes(d.id()) == selected), None)
        if device is None:
            self.camera_status.setText('Selected camera is unavailable. Refresh the device list.')
            return
        if self.controller.mode == 'Hand tracking':
            self.halt(close=True)
        self._frame_dimensions = None
        self.camera = QCamera(device, self)
        self.capture = QMediaCaptureSession(self)
        self.video_sink = QVideoSink(self)
        self.capture.setCamera(self.camera)
        self.capture.setVideoSink(self.video_sink)
        self.video_sink.videoFrameChanged.connect(self._video_frame)
        self.camera.errorOccurred.connect(self._camera_error)
        self._start_tracker()
        self.camera_status.setText('Starting selected input…')
        self.camera_start.setText('Stop camera')
        self.camera_refresh.setEnabled(False)
        self.camera.start()
        self.tabs.setCurrentIndex(1)

    def _camera_error(self, error, description):
        self.stop_camera()
        self.camera_status.setText(f'Camera error: {description}')

    def stop_camera(self):
        if self.controller.mode == 'Hand tracking':
            self.halt(close=True)
        if self.camera is not None:
            self.camera.stop()
            self.capture.setCamera(None)
            self.capture.setVideoSink(None)
            self.camera.deleteLater(); self.capture.deleteLater(); self.video_sink.deleteLater()
        self.camera = self.capture = self.video_sink = None
        if self.tracker is not None:
            self.tracker.stop()
            self.tracker = None
        self._clear_calibration('Camera off. Start the selected camera to calibrate.')
        self.observation = None
        self.preview.clear(); self.preview.setText('Camera is off')
        self.camera_start.setText('Start selected camera'); self.camera_refresh.setEnabled(not self.demo)
        self.camera_status.setText('Camera off. Keyboard mode needs no camera.')

    def _video_frame(self, frame):
        if self.camera is None or not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        image = image.scaled(640, 480, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        image = image.convertToFormat(QImage.Format.Format_RGB888)
        if self.mirror.isChecked():
            image = image.flipped(Qt.Orientation.Horizontal)
        dimensions=(image.width(),image.height())
        if self._frame_dimensions is not None and dimensions!=self._frame_dimensions:
            self._mapping_changed()
        self._frame_dimensions=dimensions
        now = time.monotonic()
        self._last_camera_frame = now
        self.camera_status.setText(f'Camera live · {image.width()} × {image.height()}')
        if self.tracker is not None and self.tracker.is_alive():
            # Send the clean image; preview overlays never enter inference.
            self.tracker.submit(bytes(image.constBits()), image.width(), image.height(), image.bytesPerLine(), now)
        observation = self.observation
        if observation is not None and observation.landmarks and now - observation.captured_at <= 1:
            painter = QPainter(image); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor('#8fffd2'), 2))
            points = observation.landmarks
            if self.mapping.anchor is not None:
                state=self.controller.state;ox,oy=self.mapping.origin;ax,ay=self.mapping.anchor;ruler=self.mapping.ruler
                unitx=state.bed_x/8;unity=state.bed_y/6
                left=ax-(ox-state.min_x)/unitx*ruler;right=ax+(state.max_x-ox)/unitx*ruler
                top=ay-(state.max_y-oy)/unity*ruler;bottom=ay+(oy-state.min_y)/unity*ruler
                painter.setPen(QPen(QColor('#f1c37b'),1,Qt.PenStyle.DashLine));painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(QPointF(left,top),QPointF(right,bottom)))
                painter.setPen(QPen(QColor('#8fffd2'),2))
            for a, b in ((0,1),(1,2),(2,3),(3,4),(0,5),(5,6),(6,7),(7,8),(5,9),(9,10),(10,11),(11,12),(9,13),(13,14),(14,15),(15,16),(13,17),(17,18),(18,19),(19,20),(0,17)):
                painter.drawLine(QPointF(*points[a]), QPointF(*points[b]))
            painter.setBrush(QColor('#e0fff3'))
            for point in points: painter.drawEllipse(QPointF(*point), 3, 3)
            if self.mapping.anchor is not None:
                anchor = QPointF(*self.mapping.anchor); painter.setPen(QPen(QColor('#ffc47a'), 3))
                painter.drawLine(anchor + QPointF(-12,0), anchor + QPointF(12,0))
                painter.drawLine(anchor + QPointF(0,-12), anchor + QPointF(0,12))
            painter.end()
        self.preview.setPixmap(QPixmap.fromImage(image).scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation))

    def calibrate_hand(self):
        if self.calibration.pending:
            self.calibration.cancel()
            return
        s = self.controller.state
        if s.armed or s.moving:
            self.calibration.message = 'Stop motion before calibrating the hand.'
        elif not s.initialized:
            self.calibration.message = 'Confirm the payload startup coordinates first.'
        elif self.camera is None:
            self.calibration.message = 'Start the selected camera first.'
        elif self.tracker is None or self.tracker.state != 'ready':
            self.calibration.message = 'Wait for Hand model ready, or click Retry hand model if loading failed.'
        else:
            self.mapping = HandMapping()
            self.controller.clear_input()
            self.calibration.start(time.monotonic())
        self._render_hand()

    def _poll_hand(self):
        now = time.monotonic()
        self.calibration.tick(now)
        if self.calibration.pending and (not self.controller.state.initialized or self.controller.state.armed):
            self.calibration.cancel('Payload reference/motion changed. Stop and calibrate again.')
        if self.tracker is None:
            return
        try:
            observation = self.tracker.take_result()
            if observation is None:
                return
            if observation.error:
                self.calibration.cancel(observation.error)
                if self.controller.mode == 'Hand tracking' and self.controller.state.armed:
                    self.controller.stop(observation.error, close=True)
                return
            if observation.captured_at < self._frame_epoch:
                return
            self.observation = observation
            if self.calibration.pending:
                calibrated = self.calibration.add(observation, now)
                if calibrated is not None:
                    state=self.controller.state
                    self.mapping.calibrate(calibrated, (state.x, state.y), bounds=(state.min_x,state.max_x,state.min_y,state.max_y))
                    self.controller.state.message = self.calibration.message
            if now - observation.captured_at <= Controller.INPUT_TIMEOUT and self.controller.mode == 'Hand tracking':
                state = self.controller.state
                target = self.mapping.update(observation, (state.bed_x, state.bed_y), bounds=(state.min_x, state.max_x, state.min_y, state.max_y), clamp=state.limits_enabled)
                if observation.palm is not None and target is not None:
                    self.controller.update_hand(target, observation.open_palm, observation.captured_at)
        except Exception as exc:
            self.calibration.cancel(f'Hand tracking failed: {exc}. Click Retry hand model.')
            if self.controller.mode == 'Hand tracking' and self.controller.state.armed:
                self.controller.stop(self.calibration.message, close=True)

    def _render_hand(self):
        now = time.monotonic()
        tracker = self.tracker
        ready = tracker is not None and tracker.state == 'ready'
        if tracker is None:
            self.hand_status.setText('Hand model off.')
        elif tracker.state == 'starting':
            self.hand_status.setText(f'{tracker.message} {int(now - tracker.started_at)} s')
        elif tracker.state == 'error':
            self.hand_status.setText(tracker.message)
        elif self.observation is None:
            self.hand_status.setText('Hand model ready. Show your hand in the preview.')
        elif now - self.observation.captured_at > 1:
            self.hand_status.setText('No recent hand results. Check camera frames or retry the hand model.')
        elif self.observation.palm is None:
            self.hand_status.setText('Model running · no hand detected. Put your hand fully in view.')
        else:
            age = max(0, int((now - self.observation.captured_at) * 1000))
            gesture = 'Stop gesture' if self.observation.stop_gesture else ('Open palm' if self.observation.open_palm else 'Hand visible · neutral gesture')
            suffix = ' · results too old for motion' if age > Controller.INPUT_TIMEOUT * 1000 else ''
            self.hand_status.setText(f'{gesture} · {age} ms{suffix}')
        self.retry_hand.setEnabled(self.camera is not None)
        s = self.controller.state
        if ready and self.calibration.message.startswith('Loading hand model.'):
            self.calibration.message = ('Hand model ready. Click Calibrate hand and hold still briefly.' if s.initialized else 'Hand model ready. Confirm the payload startup coordinates before calibrating.')
        self.calibrate_button.setText('Cancel calibration' if self.calibration.pending else ('Recalibrate hand' if self.mapping.anchor is not None else 'Calibrate hand'))
        self.calibrate_button.setEnabled(self.calibration.pending or (ready and self.camera is not None and s.initialized and not s.armed and not s.moving and not self.controller._config_pending))
        self.calibration_label.setText(self.calibration.message)
        self.calibration_progress.setValue(len(self.calibration.samples) if self.calibration.pending else (HandCalibration.SAMPLE_COUNT if self.mapping.anchor is not None else 0))


    def _tick(self):
        try:
            if self.transport is not None:
                if self.demo:
                    self.transport.advance()
                waiting = self.transport.in_waiting
                if waiting:
                    self._rx += self.transport.read(min(waiting, 2048)).decode('ascii', errors='replace')
                    if len(self._rx) > 8192:
                        raise RuntimeError('Controller response overflow.')
                    while '\n' in self._rx:
                        line, self._rx = self._rx.split('\n', 1)
                        self.motion_diagnostics.received(line.strip())
                        self.controller.handle_line(line.strip())
            self._poll_hand()
            self.controller.tick()
        except Exception as exc:
            self._connection_failed(exc)
        self._render()

    def _render(self):
        s = self.controller.state
        in_grid = self.controller.motion_space == 'Flower grid'
        self.grid_keyboard_combo.setVisible(in_grid and self.controller.mode == 'Keyboard')
        self.grid_settings_button.setVisible(in_grid)
        bounds = (s.min_x, s.max_x, s.min_y, s.max_y) if s.limits_enabled else None
        eligible = self.controller.grid.nearest((s.x, s.y), bounds) if in_grid else None
        grid_ready = not in_grid or (self.controller.supports_grid_targets and eligible is not None)
        self.grid_feedback.setVisible(in_grid)
        if in_grid:
            selection = self.controller.grid_selection
            cursor = self.controller.grid_cursor
            chosen = (f'Flower row {selection.row}, col {selection.column} · X {selection.x:.3f}, Y {selection.y:.3f} mm'
                      if selection is not None else 'No flower selected · choose a target to begin')
            raw = f' · Input X {cursor[0]:.3f}, Y {cursor[1]:.3f} mm' if cursor is not None else ''
            self.grid_feedback.setText(chosen + raw)
            self.map_legend.setText('● Payload estimate    ● Flowers (gray = outside limits)    ◯ Selected flower    × Input cursor')
        else:
            self.grid_feedback.setText('')
            self.map_legend.setText('● Payload position    + Hand target    ·    Position is estimated from emitted motor steps.')
        grid_problem = None
        if in_grid and s.connected and s.compatible and not self.controller.supports_grid_targets:
            grid_problem = 'Flower grid needs the updated Ripple_Velocity firmware with grid targeting. Free motion remains available.'
            self.grid_status_label.setText(grid_problem)
        elif in_grid and eligible is None:
            grid_problem = 'No flower lies inside the active machine bounds. Edit grid or bounds; no off-grid boundary target will be substituted.'
            self.grid_status_label.setText(grid_problem)
        else:
            self.grid_status_label.setText(self.controller.grid_status or 'Grid ready. Machine bounds remain an independent restriction.')
        self.status.setText(s.message + ('\n' + grid_problem if grid_problem else ''))
        self.speed_feedback.setText(self.motion_diagnostics.display_text())
        self.servo_button.setEnabled(s.connected and s.compatible and not self.controller._config_pending)
        target = self.controller.servo_requested_open
        self.servo_button.setText('Hold to open' if self._servo_key_mode == 'Hold' else ('E · Close' if target else 'E · Open'))
        servo_text = 'disconnected'
        if s.connected and s.compatible:
            if target:
                servo_text = 'open' if s.servo_open and self.controller.clock() >= self.controller._servo_settle_until else 'opening'
            else:
                servo_text = 'closing' if s.servo_open else 'closed'
        self.servo_status.setText(f'Servo: {servo_text}')
        self.connect_button.setText('Disconnect controller' if s.connected else 'Connect controller')
        self.port_combo.setEnabled(not s.connected); self.port_refresh.setEnabled(not s.connected and not self.demo)
        self.enable_button.setEnabled(s.initialized and not s.armed and not self.controller._config_pending and grid_ready and not (self.controller.mode == 'Hand tracking' and (self.calibration.pending or self.mapping.anchor is None)))
        self.reference_button.setEnabled(s.compatible and not s.armed and not s.moving and not self.controller._config_pending)
        for widget in (self.reference_x, self.reference_y, self.confirm_reference):
            widget.setEnabled(not s.armed)
        for jog in self.jog_buttons.values():
            jog.setEnabled(s.armed and self.controller.mode == 'Keyboard')
        self.metrics['PAYLOAD X'].setText(f'{s.x:.2f} mm' if s.initialized else '—')
        self.metrics['PAYLOAD Y'].setText(f'{s.y:.2f} mm' if s.initialized else '—')
        self.metrics['REFERENCE'].setText('Set ✓' if s.initialized else 'Required')
        state = 'MOTION ENABLED' if s.armed else ('READY' if s.initialized else ('SET HOME' if s.compatible else ('CONNECTING' if s.connected else 'OFFLINE')))
        self.badge.setText(('DEMO · ' if self.demo else '') + state)
        self.limits_status.setText(self.controller.limit_description())
        self.limits_status.setStyleSheet('color: #ffbf73;' if not s.limits_enabled else '')
        drive = self.controller.drive
        self.direction_status.setText(f'Command X {s.command_x:+.2f}, Y {s.command_y:+.2f} mm/s · ' + ('CoreXY' if drive.mode == 0 else 'Independent X/Y') + (' · axes swapped' if drive.swap else '') + (' · X reversed' if drive.invert_x else '') + (' · Y reversed' if drive.invert_y else ''))
        self.machine_status.setText(self.controller.limit_description() + f'\nController pulse timing capacity: {s.motor_rate:g} steps/s per motor; physical motor maximum is unmeasured.')
        self._render_hand()
        self.workspace.update()

    def closeEvent(self, event):
        self.timer.stop()
        self.halt(close=True)
        self.stop_camera()
        if self.transport is not None:
            self.transport.close(); self.transport = None
        QApplication.instance().removeEventFilter(self)
        event.accept()


def create_application(argv=None):
    # Plugin flags can be reapplied after module import. Repair at the actual
    # platform-loader boundary, including in embedded/offscreen UI checks.
    prepare_qt_plugins()
    return QApplication(sys.argv[:1] if argv is None else argv)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Synthetic controller; no serial or camera access')
    args = parser.parse_args()
    app = create_application()
    app.setApplicationName('Ripple Gantry')
    app.setFont(QFont('Arial', 12))
    app.setStyleSheet(STYLE)
    window = GantryWindow(demo=args.demo)
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
