import os
import struct
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from revelator_autogain import AutoGain
from revelator_gui import QApplication, AutoGainDialog, RevelatorMainWindow


ACK = bytes.fromhex("0800018101000000")


def status(flags=0, mic=22, headset=12):
    packet = bytearray(240)
    packet[20:24] = b"tSaJ"
    struct.pack_into("<I", packet, 204, flags)
    struct.pack_into("<2f", packet, 220, mic, headset)
    return packet


class AutoGainTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=home))
        self.enterContext(patch.object(RevelatorMainWindow, "_connect_device"))
        self.window = RevelatorMainWindow()
        self.addCleanup(self.window.deleteLater)
        self.window.meter_timer.stop()
        self.hw = self.window.hw
        self.hw.connected = True
        self.send = self.enterContext(patch.object(self.hw, "send_raw_payload"))
        self.clock = self.enterContext(patch("time.monotonic", return_value=10))
        self.enterContext(patch("revelator_autogain.time.sleep"))

    def writes(self):
        return [c.args[0] for c in self.send.call_args_list if c.args[0].startswith(b"PteS")]

    def test_headset_rms_and_keep(self):
        self.assertEqual(set(self.window.auto_gain_buttons), {0, 1})
        self.send.side_effect = [status(), ACK, ACK, status(0x4000), status(headset=29),
                                 status(headset=29), status(headset=29)]

        def run(dialog):
            dialog.mode.setCurrentIndex(1)
            dialog.action.click()
            for stamp in (10.1, 15.1, 15.3):
                self.clock.return_value = stamp
                self.hw.poll_once()
                dialog._update()
            self.assertEqual(dialog.gain, 29)
            dialog.action.click()
            return dialog.result()

        with patch.object(AutoGainDialog, "exec", run):
            self.window._auto_gain(1)
        self.assertEqual(self.window.gain_knobs[1].value(), 290)
        self.assertTrue(self.window._save_timer.isActive())
        self.assertEqual(self.writes(), [b"PteSlppA" + bytes(4) + b"iraP" +
                                        struct.pack("<IIII", 20, 1, param, 1) for param in (19, 15)])

    def test_cancel_or_missing_start_ack_restores_fresh_gain(self):
        for start_ack in (ACK, b""):
            self.send.reset_mock()
            self.send.side_effect = [status(), ACK, start_ack, ACK, status(mic=55), ACK, status()]
            dialog = AutoGainDialog(self.window, 0)
            dialog.action.click()
            if start_ack:
                dialog.cancel.click()
            self.assertTrue(dialog.session.restored)
            self.assertEqual(bool(dialog.error), not start_ack)
            self.assertEqual([struct.unpack_from("<III", w, 20) for w in self.writes()[:-1]],
                             [(0, 19, 0), (0, 15, 1), (0, 15, 0)])
            self.assertEqual(struct.unpack_from("<IIf", self.writes()[-1], 20), (0, 3, 22))

    def test_invalid_or_busy_status_prevents_start(self):
        for packet in (b"", status(0x4000), status(mic=float("nan"))):
            self.send.return_value = packet
            with self.assertRaises(RuntimeError):
                AutoGain(self.hw, 0).start(0)
        self.assertFalse(self.writes())
        with self.assertRaises(ValueError):
            AutoGain(self.hw, 2)

    def test_no_completion_without_live_flags(self):
        session = AutoGain(self.hw, 0)
        self.send.side_effect = [status(), ACK, ACK, status(), status(0x2000)]
        session.start(0)
        self.clock.return_value = 11.5
        self.hw.poll_once()
        with self.assertRaisesRegex(RuntimeError, "did not start"):
            session.result()
        self.hw.poll_once()
        self.assertIsNone(session.result())
        self.clock.return_value = 19
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            session.result()
        self.hw.connected = False
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            session.result()
