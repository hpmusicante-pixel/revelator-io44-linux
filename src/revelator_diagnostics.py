"""Read-only view of the existing USB status stream."""
from collections import deque
from datetime import datetime
from pathlib import Path
import struct
import time

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout,
                             QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout)


def db(value):
    if value is None:
        return "—"
    return "≥96 dB" if value >= 96 else f"{abs(value):.1f} dB"


def describe(status):
    frame = status.frame
    a, b, mic, headset, flags = struct.unpack_from("<5I", frame, 188)
    phones, monitor, blend = struct.unpack_from("<3f", frame, 208)
    phantom = {True: "on", False: "off", None: "unknown"}[status.phantom]
    lines = [f"Mic 1 phantom power   {phantom}", "", "Input            Gain/trim    Comp+Lim     Total GR     State"]
    for i, (name, mute, auto, bypass) in enumerate((
            ("Mic 1", 8, 8192, 32), ("Headset", 16, 16384, 64), ("Line 3/4", 32768, 0, 0))):
        state = " ".join(label for mask, label in ((mute, "muted"), (auto, "Auto Gain"),
                                                   (bypass, "bypassed")) if flags & mask)
        gain = status.gains[i]
        level = "—" if gain is None else f"{gain:+.1f} dB"
        lines.append(f"{name:16} {level:12} {db(status.compression[i]):12} {db(status.reduction[i]):12} {state}")
    lines.extend(["", f"Monitor          {monitor:.1%}   {'muted' if flags & 2 else ''}",
                  f"Headphones       {phones:.1%}   {'muted' if flags & 4 else ''}",
                  f"Blend            {blend:+.2f}", "",
                  f"Processing IDs   {a}, {b}    (Mic 1, Headset)",
                  f"Preset slot IDs  {mic}, {headset}",
                  f"Status flags     0x{flags:08X}"])
    return "\n".join(lines)


class Diagnostics(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.hw = parent.hw
        self.setWindowTitle("io44 Diagnostics")
        self.resize(690, 500)
        self.log = deque(maxlen=600)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        self.summary, self.raw = QPlainTextEdit(), QPlainTextEdit()
        for view, title in ((self.summary, "Hardware && USB"), (self.raw, "Raw JaSt")):
            view.setReadOnly(True)
            view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
            tabs.addTab(view, title)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for label, action in (("Copy Report", self.copy_report), ("Save Log…", self.save_log),
                              ("Close", self.close)):
            button = QPushButton(label)
            button.clicked.connect(action)
            buttons.addWidget(button)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.start = time.monotonic()
        self.count = self.hw.valid_polls
        self.rate = "—"
        self.refresh()
        self.timer.start(500)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):
        hw = self.hw
        now = time.monotonic()
        elapsed = now - self.start
        if elapsed >= 1:
            self.rate = f"{(hw.valid_polls - self.count) / elapsed:.1f}/s"
            self.start, self.count = now, hw.valid_polls
        age = "never" if hw.last_valid is None else f"{now - hw.last_valid:.2f} s ago"
        stamp = datetime.now().isoformat(timespec="milliseconds")
        report = (f"io44   {'Connected' if hw.connected else 'Disconnected'}   {stamp}\n"
                  f"Valid JaSt   {hw.valid_polls}   Rate   {self.rate}   Last valid   {age}\n"
                  f"Empty/timeout   {hw.empty_polls}   Invalid   {hw.invalid_polls}   Errors   {hw.poll_errors}\n\n")
        status = hw.live_status
        raw = "No fresh status"
        if hw.connected and status and now - status.timestamp <= 1:
            report += describe(status)
            frame = status.frame
            raw = "\n".join(f"{i:04X}  {frame[i:i+16].hex(' ')}" for i in range(0, len(frame), 16))
        else:
            report += raw
        self.summary.setPlainText(report)
        self.raw.setPlainText(raw)
        self.log.append(report + "\n\n" + raw)

    def copy_report(self):
        QApplication.clipboard().setText(self.log[-1])

    def save_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save diagnostics", "io44-diagnostics.txt")
        if path:
            try:
                Path(path).write_text("\n\n".join(self.log), encoding="utf-8")
            except OSError as error:
                QMessageBox.warning(self, "Cannot save diagnostics", str(error))
