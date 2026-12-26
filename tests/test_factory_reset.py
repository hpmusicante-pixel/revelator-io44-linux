import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from revelator_gui import QApplication, QMessageBox, RevelatorMainWindow
from test_device_writes import SimulatedDevice, encode_preset


class FactoryResetTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=home))
        self.enterContext(patch.object(QApplication, "quit"))
        with patch.object(RevelatorMainWindow, "_connect_device"):
            self.w = RevelatorMainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.meter_timer.stop()
        self.hw = self.w.hw
        self.hw.connected = True
        self.hw.gain_status = (0, (False, False), (20, 10))
        self.w._update_meters()
        self.device = SimulatedDevice()
        self.send = self.enterContext(patch.object(self.hw, "send_raw_payload",
                                                   side_effect=self.device.send_raw_payload))
        self.confirm = self.enterContext(patch.object(QMessageBox, "warning",
                                                      return_value=QMessageBox.StandardButton.Yes))
        self.info = self.enterContext(patch.object(QMessageBox, "information"))

    def test_cancel_and_unavailable(self):
        self.confirm.return_value = QMessageBox.StandardButton.Cancel
        self.w.reset_action.trigger()
        self.assertEqual(self.confirm.call_args.args[-1], QMessageBox.StandardButton.Cancel)
        self.assertFalse(self.w.preferences.contains("restore_session"))
        self.hw.connected = False
        self.w._update_meters()
        self.assertFalse(self.w.reset_action.isEnabled())
        self.send.assert_not_called()

    def test_backup_before_one_native_reset(self):
        for tag, slot in ((b"MsrP", 27), (b"tatS", 0)):
            self.device.memory[tag, slot] = encode_preset({"preset_name": "Keep me"})
        self.w._schedule_save()
        self.w.reset_action.trigger()
        self.assertEqual(self.device.dsp, [b"PteSlppA" + bytes(4) + b"tsRF" + bytes([8, 0, 0, 0])])
        self.assertEqual(self.send.call_count, 17)
        self.assertEqual(self.send.call_args.args[0], self.device.dsp[0])
        self.assertFalse(self.device.writes)
        backups = Path(self.hw.config_dir) / "backups"
        self.assertEqual(sorted(p.name for p in backups.glob("reset-*/*.json")), ["button-0.json", "user-27.json"])
        self.assertFalse(self.w.preferences.value("restore_session", True, type=bool))
        self.assertFalse(self.hw.connected)
        self.assertTrue(Path(self.w.last_state_path).exists())
        self.assertIn("acknowledged", self.info.call_args.args[2])

    def test_missing_ack_does_not_retry(self):
        self.send.side_effect = lambda body: (self.device.send_raw_payload(body)
                                              if body.startswith(b"PteG") else b"")
        self.w.reset_action.trigger()
        self.assertEqual(self.send.call_count, 17)
        self.assertFalse(self.hw.connected)
        self.assertIn("unknown", self.info.call_args.args[2])

    def test_abort_incomplete_backup(self):
        self.send.side_effect = TimeoutError("No reply")
        self.confirm.side_effect = [QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel]
        self.w.reset_action.trigger()
        self.assertEqual(self.send.call_count, 1)
        self.assertTrue(self.hw.connected)
        self.assertTrue(self.send.call_args.args[0].startswith(b"PteG"))
