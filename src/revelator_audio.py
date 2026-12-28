"""Control the optional per-user WirePlumber io44 script."""
import json
import re
import subprocess
import time

from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGroupBox,
                             QLabel, QMessageBox, QVBoxLayout)

from revelator_volume import host_environment


def command(*args):
    result = subprocess.run(args, text=True, capture_output=True, timeout=3,
                            env=host_environment())
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} failed")
    return result.stdout


def selection():
    result = command("pw-metadata", "-n", "revelator", "0", "ports")
    match = re.search(r"value:'([01]{8})'", result)
    if not match:
        raise RuntimeError("The Revelator WirePlumber script is unavailable.")
    return match[1]


ERRORS = (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired)
PRO = "pro-audio"


def io44_card():
    cards = [card for card in json.loads(command("pactl", "-f", "json", "list", "cards"))
             if card["name"].startswith("alsa_card.usb-PreSonus_Revelator_IO_44_")]
    if len(cards) != 1:
        raise RuntimeError("Connect exactly one Revelator io44 to change audio profiles.")
    return cards[0]


def wait_for_nodes():
    deadline = time.monotonic() + 3
    while True:
        directions = {item.get("info", {}).get("props", {}).get("revelator.direction")
                      for item in json.loads(command("pw-dump"))
                      if item["type"] == "PipeWire:Interface:Node"}
        if {"capture", "playback"} <= directions:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("WirePlumber did not expose both io44 channel groups.")
        time.sleep(0.1)


def apply_devices(card, target, value):
    name, previous = card["name"], card["active_profile"]
    if target != previous:
        command("pactl", "set-card-profile", name, target)
    if target != PRO:
        return
    try:
        wait_for_nodes()
        command("pw-metadata", "-n", "revelator", "0", "ports", value, "Spa:String")
        if selection() != value:
            raise RuntimeError("WirePlumber did not retain the selection.")
    except ERRORS:
        if previous != PRO:
            command("pactl", "set-card-profile", name, previous)
        raise


def show_audio_devices(parent):
    title = "Linux Audio Devices"
    try:
        card = io44_card()
        active = card["active_profile"]
        profiles = card["profiles"]
        key = "audio_profile/" + card["name"]
        restore = active if active != PRO else parent.preferences.value(key, "HiFi")
        if restore not in profiles or restore in (PRO, "off"):
            restore = "HiFi"
        if restore not in profiles or PRO not in profiles:
            raise RuntimeError("The io44 needs both a UCM profile and Pro Audio.")
    except ERRORS as error:
        QMessageBox.warning(parent, title, str(error))
        return

    try:
        bits = selection()
    except ERRORS as error:
        # Keep the way back to UCM available even if the script stopped.
        if active != PRO:
            QMessageBox.warning(parent, title, f"{error}\n\nSee Linux Audio Devices in the README for setup.")
            return
        bits = None

    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Choose which io44 devices appear in applications.\n"
                            "Removing a device can interrupt or redirect active audio."))
    dynamic = QCheckBox("Use dynamic audio devices")
    dynamic.setChecked(active == PRO)
    layout.addWidget(dynamic)
    layout.addWidget(QLabel(f"When disabled, use {profiles[restore]['description']}."))
    if bits is None:
        layout.addWidget(QLabel("WirePlumber integration unavailable. Uncheck to restore the profile."))
    boxes = []
    for heading, labels in (
        ("Playback", ("Headphones / Main", "Virtual Output A", "Virtual Output B")),
        ("Recording", ("Mic 1", "Headset Mic", "Line In", "Stream Mix A", "Stream Mix B")),
    ):
        group = QGroupBox(heading)
        group.setEnabled(dynamic.isChecked() and bits is not None)
        if bits is not None:
            dynamic.toggled.connect(group.setEnabled)
        section = QVBoxLayout(group)
        for label in labels:
            box = QCheckBox(label)
            box.setChecked(bits is not None and bits[len(boxes)] == "1")
            section.addWidget(box)
            boxes.append(box)
        layout.addWidget(group)

    def apply():
        value = "".join("1" if box.isChecked() else "0" for box in boxes)
        try:
            if dynamic.isChecked() and bits is None:
                raise RuntimeError("Uncheck dynamic audio devices to restore the UCM profile.")
            if dynamic.isChecked() and active != PRO:
                parent.preferences.setValue(key, restore)
            apply_devices(card, PRO if dynamic.isChecked() else restore, value)
        except ERRORS as error:
            QMessageBox.warning(dialog, title, str(error))
            return
        dialog.accept()

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply |
                               QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(apply)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()
