import os
import struct
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from revelator_gui import QApplication, RevelatorMainWindow, RoutingDialog


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=home))
        with patch.object(RevelatorMainWindow, "_connect_device"):
            self.w = RevelatorMainWindow()
        self.addCleanup(self.w.deleteLater)
        self.w.meter_timer.stop()
        self.w.hw.connected = True
        self.w._blend_percent = 0
        self.send = self.enterContext(patch.object(self.w.hw, "set_mixer_send", return_value=True))

    def test_matrix_cancel_and_apply(self):
        def edit(dialog):
            self.assertEqual(len(dialog.cells), 21)
            self.assertTrue(all(b.isChecked() for b in dialog.cells.values()))
            dialog.cells[1, 1].click()
            self.send.assert_not_called()
            return result

        with patch.object(RoutingDialog, "exec", edit):
            result = RoutingDialog.DialogCode.Rejected
            self.w.routing_button.click()
            self.assertFalse(self.w.excluded_routes)
            result = RoutingDialog.DialogCode.Accepted
            self.w.routing_button.click()
        self.send.assert_called_once_with(1, 1, -96)
        self.assertIn("×", self.w.strips[1, 1].title_label.text())
        self.assertTrue(self.w._save_timer.isActive())

    def test_exclusion_survives_sync_blend_and_faders(self):
        w = self.w
        w._apply_routing({(3, 0)})
        w.mute_sync.setChecked(True)
        w.strips[3, 1].mute_btn.click()
        w.strips[3, 1].mute_btn.click()
        w.strips[3, 0].slider.setValue(-60)
        w.masters[0].slider.setValue(-30)
        w._sync_blend(50)
        levels = [args[2] for args, _ in self.send.call_args_list if args[:2] == (0, 3)]
        self.assertGreaterEqual(len(levels), 6)
        self.assertEqual(set(levels), {-96})
        self.send.reset_mock()
        w._apply_routing(set())
        self.assertAlmostEqual(self.send.call_args.args[2], -15.0206, places=3)
        self.assertEqual(w.strips[3, 0].slider.value(), -60)

    def test_recall_and_device_startup(self):
        w = self.w
        w._apply_routing({(6, 2)})
        state = w._collect_state()
        w._show_routing(set())
        self.send.reset_mock()
        w._restore_routing(state)
        self.send.assert_not_called()
        w._device_session = True
        w._apply_routing(w.excluded_routes.copy())
        self.send.assert_called_once_with(2, 6, -96)
        w._device_session = False
        with patch.object(w.hw, "send_raw_payload"):
            w._apply_state_dict({"excluded_routes": state["excluded_routes"]})
            self.assertIn(call(2, 6, -96), self.send.call_args_list)
            w._apply_state_dict({})
        self.assertFalse(w.excluded_routes)

    def test_failed_exclusion_blocks_new_routes(self):
        self.w._show_routing({(0, 1)})
        self.send.side_effect = [True, False]
        with self.assertRaises(RuntimeError):
            self.w._apply_routing({(1, 1), (2, 1)})
        self.assertEqual(self.send.call_args_list, [call(1, 1, -96), call(1, 2, -96)])
        self.assertEqual(self.w.excluded_routes, {(0, 1), (1, 1)})

    def test_line_checks_both_usb_replies(self):
        from revelator_usb import RevelatorIO44
        with patch.object(self.w.hw, "send_raw_payload", side_effect=[b"", bytes.fromhex("0800018101000000")]) as raw:
            self.assertFalse(RevelatorIO44.set_mixer_send(self.w.hw, 1, 6, -96))
            self.assertEqual([struct.unpack_from("<If", c.args[0], 24) for c in raw.call_args_list],
                             [(6, -96), (7, -96)])
