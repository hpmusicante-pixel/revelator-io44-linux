import json
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QWidget, QApplication, QCheckBox, QDialogButtonBox
from revelator_audio import apply_devices, selection, show_audio_devices


class LinuxAudioTest(unittest.TestCase):
    @patch("revelator_audio.command", return_value="Found no metadata")
    def test_missing_metadata(self, command):
        with self.assertRaises(RuntimeError):
            selection()

    @patch("revelator_audio.command")
    def test_round_trip(self, command):
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        name = "alsa_card.usb-PreSonus_Revelator_IO_44_test"
        card = {"name": name, "active_profile": "All",
                "profiles": {key: {"description": key} for key in ("All", "HiFi", "pro-audio")}}
        graph = [{"type": "PipeWire:Interface:Node",
                  "info": {"props": {"revelator.direction": direction}}}
                 for direction in ("playback", "capture")]
        saved = {}
        parent.preferences = Mock(setValue=Mock(side_effect=saved.__setitem__),
                                  value=Mock(side_effect=saved.get))

        def edit(dialog):
            toggle, *boxes = dialog.findChildren(QCheckBox)
            self.assertEqual(toggle.isChecked(), card["active_profile"] == "pro-audio")
            self.assertEqual(boxes[0].isEnabled(), toggle.isChecked() and bool(saved))
            toggle.click()
            self.assertEqual(boxes[0].isEnabled(), toggle.isChecked())
            for box in boxes:
                box.setChecked(box.text() == "Headset Mic")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()

        with patch("revelator_audio.QDialog.exec", edit):
            command.side_effect = [json.dumps([card]), "value:'10010000'", "", json.dumps(graph),
                                   "", "value:'00001000'"]
            show_audio_devices(parent)
            self.assertEqual(command.call_args_list[2].args,
                             ("pactl", "set-card-profile", name, "pro-audio"))
            self.assertEqual(command.call_args_list[4].args,
                             ("pw-metadata", "-n", "revelator", "0", "ports", "00001000", "Spa:String"))
            card["active_profile"] = "pro-audio"
            command.side_effect = [json.dumps([card]), "value:'00001000'", ""]
            show_audio_devices(parent)
            command.assert_called_with("pactl", "set-card-profile", name, "All")
            saved.clear()
            command.side_effect = [json.dumps([card]), "missing metadata", ""]
            show_audio_devices(parent)
            command.assert_called_with("pactl", "set-card-profile", name, "HiFi")

    @patch("revelator_audio.wait_for_nodes", side_effect=RuntimeError("missing nodes"))
    @patch("revelator_audio.command")
    def test_failed_switch_restores_profile(self, command, wait):
        with self.assertRaisesRegex(RuntimeError, "missing nodes"):
            apply_devices({"name": "io44", "active_profile": "Mic"}, "pro-audio", "10010000")
        command.assert_called_with("pactl", "set-card-profile", "io44", "Mic")
