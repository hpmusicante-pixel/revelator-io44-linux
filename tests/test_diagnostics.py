import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from revelator_gui import QApplication, QFileDialog, RevelatorMainWindow
from revelator_usb import RevelatorIO44


def packet(flags=0):
    frame = bytearray(240)
    frame[20:24] = b"tSaJ"
    struct.pack_into("<9f", frame, 132, .5, 1, .5, 0, 1, 1, 1, 1, 1)
    struct.pack_into("<5I6f", frame, 188, 3, 4, 0, 2, flags, .2, 0, 1, 55, 10, -5.5)
    frame[236] = 1
    return frame


class DiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.home = TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, HOME=self.home.name)
        env.start()
        self.addCleanup(env.stop)

    def test_status(self):
        hw = RevelatorIO44()
        bad = packet(32)
        bad[236] = 2
        struct.pack_into("<f", bad, 228, 13)
        struct.pack_into("<f", bad, 156, float("nan"))
        with patch.object(hw, "send_raw_payload", side_effect=[
                packet(), bad, b"", bytes(240), b"short", OSError()]):
            hw.poll_once()
            live = hw.live_status
            self.assertAlmostEqual(live.reduction[0], 12.0412, places=4)
            self.assertEqual(live.reduction[1:], (96, 0))
            hw.poll_once()
            self.assertEqual(hw.live_status.reduction, (0, 96, None))
            self.assertIsNone(hw.live_status.phantom)
            self.assertIsNone(hw.live_status.gains[2])
            for _ in range(3):
                hw.poll_once()
                self.assertIsNone(hw.live_status)
            with self.assertRaises(OSError):
                hw.poll_once()
            self.assertEqual((hw.valid_polls, hw.empty_polls, hw.invalid_polls, hw.poll_errors),
                             (2, 1, 2, 1))

    def test_gate_opening_does_not_drive_strip_meter(self):
        hw = RevelatorIO44()
        frame = packet()
        with patch.object(hw, "send_raw_payload", return_value=frame):
            for gate, comp, limiter, expected in ((0, 1, 1, 0), (1, 1, 1, 0),
                                                   (1, .5, 1, 6.0206), (1, .5, .5, 12.0412)):
                struct.pack_into("<9f", frame, 132, *([gate, comp, limiter] * 3))
                hw.poll_once()
                for reading in hw.live_status.compression:
                    self.assertAlmostEqual(reading, expected, places=4)
            struct.pack_into("<I", frame, 204, 0x60)
            hw.poll_once()
            self.assertEqual(hw.live_status.compression[:2], (0, 0))

    def test_trim_bounds(self):
        hw = RevelatorIO44()
        with patch.object(hw, "send_raw_payload") as send:
            for requested, expected in ((-15, -12), (-3, -3), (24, 12)):
                hw.set_mic_gain(2, requested)
                self.assertEqual(struct.unpack("<f", send.call_args.args[0][-4:])[0], expected)

    def test_readback_and_export(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(RevelatorMainWindow, "_connect_device"):
            window = RevelatorMainWindow()
        window._device_session = True
        hw = window.hw
        hw.connected = True
        with patch.object(hw, "send_raw_payload", return_value=packet(8192)) as send:
            hw.poll_once()
            send.reset_mock()
            window.gain_knobs[1].dial.setSliderDown(True)
            window._update_meters()
            self.assertEqual([k.value() for k in window.gain_knobs.values()], [240, 140, -55])
            self.assertTrue(window.b48_1.isChecked())
            send.assert_not_called()
            window.gain_knobs[1].dial.setSliderDown(False)
            send.return_value = packet()
            hw.poll_once()
            send.reset_mock()
            window._update_meters()
            self.assertEqual([k.value() for k in window.gain_knobs.values()], [550, 100, -55])
            for _, bus in window.BUSES:
                self.assertAlmostEqual(window.strips[3, bus].reduction_meter.reduction, 6.0206, places=4)
                self.assertEqual(window.strips[4, bus].reduction_meter.reduction, 0)
                self.assertIsNone(window.strips[0, bus].reduction_meter)
                self.assertIsNone(window.masters[bus].reduction_meter)
            window._show_diagnostics()
            dialog = window.diagnostics
            dialog.copy_report()
            report = app.clipboard().text()
            self.assertIn("-5.5 dB", report)
            self.assertIn("00E0", report)
            path = Path(self.home.name) / "log.txt"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                dialog.save_log()
            self.assertEqual(path.read_text(), report)
            dialog.close()
            self.assertFalse(dialog.timer.isActive())
            send.assert_not_called()
            window.gain_knobs[2].setValue(10, emit=True)
            window._update_meters()
            self.assertEqual(window.gain_knobs[2].value(), 10)
            send.assert_called_once()
        hw.connected = False
        window.close()
