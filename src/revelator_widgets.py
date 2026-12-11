from PyQt6.QtWidgets import QWidget, QSlider, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
from PyQt6.QtGui import QPainter, QColor, QLinearGradient
from PyQt6.QtCore import Qt

class ResetSlider(QSlider):
    def __init__(self, orientation, default_val: int = 0):
        super().__init__(orientation)
        self.default_val = default_val

    def mouseDoubleClickEvent(self, event):
        self.setValue(self.default_val)
        event.accept()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            step = 1 if delta > 0 else -1
            self.setValue(self.value() + step)
            event.accept()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            step = 1 if delta > 0 else -1
            self.setValue(self.value() + step)
            event.accept()

class SmoothBallisticMeter(QWidget):
    def __init__(self, stereo: bool = True):
        super().__init__()
        self.stereo = stereo
        self.setFixedWidth(18 if stereo else 11)
        self.setMinimumHeight(165)
        self.cur_l = 0.0
        self.cur_r = 0.0
        self.peak_l = 0.0
        self.peak_r = 0.0
        self.hold_l = 0
        self.hold_r = 0

    def push_levels(self, target_l: float, target_r: float):
        tl = max(0.0, min(1.0, target_l ** 0.55))
        tr = max(0.0, min(1.0, target_r ** 0.55))
        # Attacco immediato, decadimento balistico fluido a 60 FPS
        self.cur_l = tl if tl >= self.cur_l else max(0.0, self.cur_l - 0.032)
        self.cur_r = tr if tr >= self.cur_r else max(0.0, self.cur_r - 0.032)

        if self.cur_l >= self.peak_l:
            self.peak_l = self.cur_l
            self.hold_l = 28
        elif self.hold_l > 0:
            self.hold_l -= 1
        else:
            self.peak_l = max(0.0, self.peak_l - 0.015)

        if self.cur_r >= self.peak_r:
            self.peak_r = self.cur_r
            self.hold_r = 28
        elif self.hold_r > 0:
            self.hold_r -= 1
        else:
            self.peak_r = max(0.0, self.peak_r - 0.015)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#0d0f13"))

        grad = QLinearGradient(0, h, 0, 0)
        grad.setColorAt(0.0, QColor("#2ecc71"))
        grad.setColorAt(0.72, QColor("#f1c40f"))
        grad.setColorAt(0.95, QColor("#e74c3c"))

        def draw_bar(x: int, bw: int, val: float, pk: float):
            bh = int(val * (h - 2))
            if bh > 0:
                p.fillRect(x, h - 1 - bh, bw, bh, grad)
            if pk > 0.02:
                py = max(1, min(h - 3, h - 1 - int(pk * (h - 2))))
                p.fillRect(x, py, bw, 2, QColor("#ffffff"))

        if self.stereo:
            bw = (w - 4) // 2
            draw_bar(1, bw, self.cur_l, self.peak_l)
            draw_bar(w - 1 - bw, bw, self.cur_r, self.peak_r)
        else:
            draw_bar(1, w - 2, self.cur_l, self.peak_l)

class ChannelStrip(QFrame):
    def __init__(self, title: str, key_id: int, mix_id: int, on_change_cb, stereo: bool = True, is_master: bool = False):
        super().__init__()
        self.key_id, self.mix_id, self.on_change_cb = key_id, mix_id, on_change_cb
        self.is_master = is_master
        bg = "#2b261d" if is_master else "#1b2028"
        brd = "#d4a017" if is_master else "#28384a"
        tcol = "#ffd166" if is_master else "#f0f3f8"
        self.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid {brd}; border-radius: 5px; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 8, 6, 8)
        lbl = QLabel(title)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(f"font-weight: bold; color: {tcol}; border: none;")
        layout.addWidget(lbl)

        self.val_lbl = QLabel("0.0 dB")
        self.val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.val_lbl.setStyleSheet(f"color: {'#ffd166' if is_master else '#74c0fc'}; font-family: monospace; border: none;")
        layout.addWidget(self.val_lbl)

        mid = QHBoxLayout()
        self.slider = ResetSlider(Qt.Orientation.Vertical, default_val=0)
        self.slider.setRange(-960, 60 if is_master else 100)
        self.slider.setValue(0)
        self.slider.setMinimumHeight(165)
        self.slider.valueChanged.connect(self._on_slide)
        mid.addWidget(self.slider)

        self.meter = SmoothBallisticMeter(stereo=stereo)
        mid.addWidget(self.meter)
        layout.addLayout(mid)

        self.mute_btn = QPushButton("MUTE")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self._on_mute)
        layout.addWidget(self.mute_btn)

    def _on_slide(self, raw_val: int):
        db = raw_val / 10.0
        self.val_lbl.setText("-∞ dB" if db <= -95.5 else f"{db:+.1f} dB")
        if not self.mute_btn.isChecked():
            self.on_change_cb(self.mix_id, self.key_id, db)

    def _on_mute(self, muted: bool):
        db = (-145.0 if self.is_master else -96.0) if muted else (self.slider.value() / 10.0)
        self.on_change_cb(self.mix_id, self.key_id, db)

import math
from PyQt6.QtGui import QPen

class StudioKnob(QWidget):
    def __init__(self, title: str, vmin: int, vmax: int, vdef: int, fmt_fn, on_change_cb):
        super().__init__()
        self.title = title
        self.vmin = vmin
        self.vmax = vmax
        self.vdef = vdef
        self.val = vdef
        self.fmt_fn = fmt_fn
        self.on_change = on_change_cb
        self._drag_y = None
        self._drag_start_val = vdef
        self.setFixedSize(96, 86)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setValue(self, v: int, emit: bool = False):
        v = max(self.vmin, min(self.vmax, int(v)))
        if v != self.val:
            self.val = v
            self.update()
            if emit and self.on_change:
                self.on_change(self.val)

    def value(self) -> int:
        return self.val

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_y = event.position().y()
            self._drag_start_val = self.val
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_y is not None:
            dy = self._drag_y - event.position().y()
            span = self.vmax - self.vmin
            delta = int(round((dy / 130.0) * span))
            self.setValue(self._drag_start_val + delta, emit=True)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_y = None

    def mouseDoubleClickEvent(self, event):
        self.setValue(self.vdef, emit=True)
        event.accept()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            step = 1 if delta > 0 else -1
            self.setValue(self.val + step, emit=True)
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        p.setPen(QColor("#9fb3c8"))
        f = p.font(); f.setPointSize(8); f.setBold(True); p.setFont(f)
        p.drawText(0, 0, w, 14, Qt.AlignmentFlag.AlignCenter, self.title)

        cx, cy, r = w / 2.0, 41.0, 20.0
        # Arco di fondo (270 gradi, da -225° a +45°)
        pen_bg = QPen(QColor("#0c0e12"), 4.0)
        pen_bg.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen_bg)
        p.drawArc(int(cx - r), int(cy - r), int(2 * r), int(2 * r), 225 * 16, -270 * 16)

        ratio = (self.val - self.vmin) / max(1, (self.vmax - self.vmin))
        pen_fg = QPen(QColor("#339af0"), 4.0)
        pen_fg.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen_fg)
        p.drawArc(int(cx - r), int(cy - r), int(2 * r), int(2 * r), 225 * 16, int(-270 * 16 * ratio))

        # Corpo manopola
        p.setPen(QPen(QColor("#2c3c4f"), 1.5))
        p.setBrush(QColor("#1e242d"))
        p.drawEllipse(int(cx - 14), int(cy - 14), 28, 28)

        # Tacca indicatrice
        ang = math.radians(225.0 - 270.0 * ratio)
        p.setPen(QPen(QColor("#ffffff"), 2.0))
        p.drawLine(int(cx + 5 * math.cos(ang)), int(cy - 5 * math.sin(ang)), int(cx + 12 * math.cos(ang)), int(cy - 12 * math.sin(ang)))

        p.setPen(QColor("#74c0fc"))
        f.setBold(False); p.setFont(f)
        p.drawText(0, 68, w, 16, Qt.AlignmentFlag.AlignCenter, self.fmt_fn(self.val))

from PyQt6.QtGui import QRadialGradient
from PyQt6.QtCore import pyqtSignal

class PhantomLedButton(QWidget):
    toggled = pyqtSignal(bool)

    def __init__(self, text: str = "+48V"):
        super().__init__()
        self.text = text
        self._checked = False
        self.setFixedSize(62, 48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, val: bool):
        val = bool(val)
        if self._checked != val:
            self._checked = val
            self.update()
            self.toggled.emit(self._checked)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked)
            event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        cx, cy, r = w / 2.0, 17.0, 10.0

        if self._checked:
            # Bagliore esterno traslucido stile Gig Performer
            glow = QRadialGradient(cx, cy, r * 1.7)
            glow.setColorAt(0.0, QColor(255, 55, 60, 140))
            glow.setColorAt(0.6, QColor(235, 35, 40, 65))
            glow.setColorAt(1.0, QColor(235, 35, 40, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(int(cx - r * 1.7), int(cy - r * 1.7), int(r * 3.4), int(r * 3.4))

            # Gemma vetro rosso acceso con gradiente radiale
            lens = QRadialGradient(cx - 3, cy - 3, r * 1.2)
            lens.setColorAt(0.0, QColor(255, 165, 165, 240))
            lens.setColorAt(0.35, QColor(240, 45, 50, 225))
            lens.setColorAt(1.0, QColor(140, 15, 20, 235))
            p.setPen(QPen(QColor(255, 130, 135, 220), 1.3))
            p.setBrush(lens)
            p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))

            # Riflesso lucido in alto (glass highlight)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 115))
            p.drawEllipse(int(cx - 5), int(cy - 7), 7, 4)
            p.setPen(QColor("#ff8787"))
        else:
            # Gemma spenta vetro fumé
            lens = QRadialGradient(cx - 2, cy - 2, r * 1.2)
            lens.setColorAt(0.0, QColor(75, 32, 35, 210))
            lens.setColorAt(1.0, QColor(26, 13, 15, 230))
            p.setPen(QPen(QColor("#4a2528"), 1.3))
            p.setBrush(lens)
            p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
            p.setPen(QColor("#8fa3b8"))

        f = p.font(); f.setPointSize(8); f.setBold(True); p.setFont(f)
        p.drawText(0, 32, w, 15, Qt.AlignmentFlag.AlignCenter, self.text)

class CenterPanSlider(QWidget):
    valueChanged = pyqtSignal(int)

    def __init__(self, default_val: int = 50):
        super().__init__()
        self.default_val = default_val
        self._val = default_val
        self._dragging = False
        self.setFixedHeight(20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def value(self) -> int:
        return self._val

    def setValue(self, v: int):
        v = max(0, min(100, int(v)))
        if self._val != v:
            self._val = v
            self.update()
            if not self.signalsBlocked():
                self.valueChanged.emit(self._val)

    def _pos_to_val(self, x: float) -> int:
        margin = 8.0
        usable = max(1.0, self.width() - 2 * margin)
        ratio = max(0.0, min(1.0, (x - margin) / usable))
        val = int(round(ratio * 100))
        # Leggero snap magnetico al centro (49..51 -> 50)
        return 50 if abs(val - 50) <= 1 else val

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.setValue(self._pos_to_val(event.position().x()))
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.setValue(self._pos_to_val(event.position().x()))
            event.accept()

    def mouseReleaseEvent(self, event):
        self._dragging = False

    def mouseDoubleClickEvent(self, event):
        self.setValue(self.default_val)
        event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        margin = 8
        gw = w - 2 * margin
        gy = (h - 5) // 2
        cx = margin + gw // 2

        # Scanalatura di fondo
        p.setPen(QPen(QColor("#202936"), 1))
        p.setBrush(QColor("#0c0e12"))
        p.drawRoundedRect(margin, gy, gw, 5, 2, 2)

        # Tacca centrale di riferimento
        p.setPen(QPen(QColor("#4a607a"), 1))
        p.drawLine(cx, gy - 3, cx, gy + 8)

        hx = margin + int(round((self._val / 100.0) * gw))
        # Barra blu bipolare SOLO dal centro al cursore quando spostato
        if self._val != 50:
            x0, x1 = min(cx, hx), max(cx, hx)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#1864ab"))
            p.drawRect(x0, gy + 1, max(1, x1 - x0), 3)

        # Cursore rotondo
        p.setPen(QPen(QColor("#10141a"), 1.2))
        p.setBrush(QColor("#339af0"))
        p.drawEllipse(hx - 6, (h // 2) - 6, 12, 12)
