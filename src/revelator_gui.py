import math
import time
from datetime import datetime
from pathlib import Path
from revelator_library import ChannelLibrary, CHANNELS, validate, write_json
import sys, os, json, struct
from PyQt6.QtWidgets import (
    QGridLayout, QProgressBar, QDialogButtonBox, QFormLayout, QLineEdit, QMenu,
    QDialog, QFileDialog, QListWidget, QMessageBox, QSplitter, QScrollArea,
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTabWidget, QGroupBox, QComboBox, QInputDialog, QFrame, QRadioButton, QButtonGroup, QSystemTrayIcon
)
from PyQt6.QtCore import Qt, QTimer, QSignalBlocker, QSettings, qVersion
from PyQt6.QtGui import QActionGroup, QIcon
from revelator_presets import (SLOTS, read_button, read_slot, slot_label, slot_location, user_slots,
                               assign_button, store_preset, prepare_preset)
from revelator_autogain import AutoGain
from revelator_usb import RevelatorIO44
from revelator_diagnostics import Diagnostics
from revelator_volume import VolumeService
from revelator_audio import show_audio_devices
from revelator_theme import DARK_STYLE, FAT_CHANNEL_STYLE
from revelator_widgets import ResetSlider, ChannelStrip, StudioKnob, PhantomLedButton
from revelator_fatchannel import FatChannelPanel, channel_packets
from revelator_dsp import build_reverb_payload

APP_NAME = "Revelator Control"

class AutoGainDialog(QDialog):
    def __init__(self, parent, channel):
        super().__init__(parent)
        self.session = AutoGain(parent.hw, channel)
        self.gain = None
        self.error = None
        self.setWindowTitle(f"Auto Gain · {('Mic 1', 'Headset')[channel]}")
        layout = QVBoxLayout(self)
        self.mode = QComboBox()
        self.mode.addItems(["Peak  (−3 dBFS)", "RMS  (−18 dBFS)"])
        layout.addWidget(self.mode)
        self.info = QLabel("Turn monitoring down before starting. Gain changes live.\n"
                           "Speak or play at your usual loudest level for 5 seconds.\n"
                           "A quiet signal can cause a large gain increase.")
        layout.addWidget(self.info)
        self.progress = QProgressBar()
        self.progress.setRange(0, 5000)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        buttons = QDialogButtonBox()
        self.cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.cancel.clicked.connect(self.reject)
        self.action = buttons.addButton("Start", QDialogButtonBox.ButtonRole.ActionRole)
        self.action.clicked.connect(self._start_or_keep)
        layout.addWidget(buttons)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update)

    def _start_or_keep(self):
        if self.gain is not None:
            try:
                self.session.verify(self.gain)
            except (OSError, RuntimeError) as exc:
                self.info.setText(str(exc))
                return
            self.accept()
            return
        try:
            self.session.start(self.mode.currentIndex())
        except (OSError, RuntimeError) as exc:
            self.error = str(exc)
            self.reject()
            return
        self.mode.setEnabled(False)
        self.action.setEnabled(False)
        self.cancel.setText("Restore original gain")
        self.timer.start(80)
        self._update()

    def _update(self):
        try:
            self.gain = self.session.result()
        except (OSError, RuntimeError) as exc:
            self.error = str(exc)
            self.reject()
            return
        if self.gain is None:
            elapsed = time.monotonic() - self.session.started
            self.progress.setValue(min(5000, int(elapsed * 1000)))
            self.info.setText(f"Speak or play now · {max(0, 5 - elapsed):.1f} s remaining\n"
                              f"Original gain {self.session.original:.1f} dB")
            return
        self.timer.stop()
        self.progress.setValue(5000)
        text = f"Live gain {self.gain:.1f} dB · Original gain {self.session.original:.1f} dB"
        if self.gain == 0:
            text += "\nGain stayed at zero. Check the input signal before keeping it."
        self.info.setText(text)
        self.action.setText("Keep gain")
        self.action.setEnabled(True)

    def reject(self):
        if self.session.started is not None:
            self.timer.stop()
            try:
                self.session.restore()
            except (OSError, RuntimeError) as exc:
                self.error = f"Check input gain. Could not confirm restoration to {self.session.original:.1f} dB. {exc}"
            self.session.started = None
        super().reject()


class RoutingDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Routing matrix")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose which sources feed each mix. Faders and mutes stay in place."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        layout.addLayout(grid)
        self.cells = {}
        for column, (mix, bus) in enumerate(parent.BUSES, 1):
            grid.addWidget(QLabel(mix.split(" (")[0]), 0, column, Qt.AlignmentFlag.AlignCenter)
            for row, (source, cid, _) in enumerate(parent.CHANNELS, 1):
                if column == 1:
                    grid.addWidget(QLabel(source), row, 0)
                cell = QPushButton("Excluded")
                cell.setCheckable(True)
                cell.setAccessibleName(f"{source} to {mix}")
                cell.toggled.connect(lambda on, b=cell: b.setText("Routed" if on else "Excluded"))
                cell.setChecked((cid, bus) not in parent.excluded_routes)
                cell.setStyleSheet("QPushButton:checked { background: #1864ab; border-color: #428fd5; color: white; }")
                grid.addWidget(cell, row, column)
                self.cells[cid, bus] = cell
        note = QLabel("Exclusions affect direct sends only. Reverb follows the Reverb Return row.")
        note.setWordWrap(True)
        layout.addWidget(note)
        if parent._device_session:
            warning = QLabel("Device routing cannot be read. Applying also sends all saved exclusions.")
            warning.setWordWrap(True)
            layout.addWidget(warning)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = buttons.addButton("Apply routing", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setEnabled(parent.hw.connected)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class RevelatorMainWindow(QMainWindow):
    # (display name, input_id, stereo)
    CHANNELS = [
        ("Mic 1", 3, False), ("Mic 2", 4, False), ("Line 3/4", 6, True),
        ("Playback", 0, True), ("Virtual A", 1, True), ("Virtual B", 2, True), ("Reverb Return", 5, True)
    ]
    BUSES = [("Main Out (Line 1/2)", 0), ("Stream Mix A", 1), ("Stream Mix B", 2)]

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        # The AppImage bundles the icon beside this module. Source runs use assets/.
        module_dir = Path(__file__).resolve().parent
        icon = module_dir / "revelator_icon.png"
        if not icon.is_file():
            icon = module_dir.parent / "assets" / icon.name
        self.setWindowIcon(QIcon(str(icon)))
        available = self.screen().availableGeometry()
        self.resize(min(1420, available.width()), min(920, available.height() - 48))
        self.hw = RevelatorIO44()
        self.last_state_path = os.path.join(self.hw.config_dir, "last_state.json")
        self.strips: dict[tuple[int, int], ChannelStrip] = {}
        self.library = ChannelLibrary(self.hw.config_dir)
        for error in self.library.migrate():
            print(f"Preset migration failed: {error}", file=sys.stderr)
        self.bank = {}
        self.overrides = {}
        self.scanned_channels = set()
        self.scanning_channel = None
        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self._scan_slot)
        self.masters: dict[int, ChannelStrip] = {}
        self.rev_sliders: dict[int, ResetSlider] = {}

        self._device_session = False
        self._restoring_mixer = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_last_state)

        self.preferences = QSettings(os.path.join(self.hw.config_dir, "ui.ini"), QSettings.Format.IniFormat)
        self._build_ui()
        self._refresh_presets()
        self._connect_device(initial=True)

        # Update meter decay every 16 ms, independently of USB polling.
        self.meter_timer = QTimer(self)
        self.meter_timer.timeout.connect(self._update_meters)
        self.meter_timer.start(16)

    def _schedule_save(self):
        self._save_timer.start(400)

    def _build_ui(self):
        root = QWidget(); self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)

        self.status_style = ""
        self.status_lbl = QLabel("Status: Disconnected")
        self.status_lbl.setWordWrap(True)
        self.reconnect_btn = QPushButton("Reconnect USB")
        self.reconnect_btn.clicked.connect(lambda: self._connect_device())

        self.sidebar_split = QSplitter(Qt.Orientation.Horizontal)
        left = QVBoxLayout()

        self.gain_knobs = {}
        self.rev_knobs = {}
        self.pan_knobs = {}
        self.fat_btns = {}
        self.mic_presets = {}
        self.selectors = {}
        self.button_presets = {}
        self.displayed_slots = {}

        self.auto_gain_buttons = {}
        self.calibration = None
        self.hardware_mute_buttons = {}
        self._last_monitor_mute = None
        self.diagnostics = None
        self.read_after = {}
        self.input_controls = {}
        ch_configs = [
            ("Mic 1 (XMAX-L)", 0, 3, 600, 240, True),
            ("Mic 2 (Headset)", 1, 4, 300, 140, False),
            ("Line In 3/4 (Stereo)", 2, 6, 120, 0, False),
        ]
        for title, hw_ch, in_id, gmax, gdef, has_48v in ch_configs:
            gb = QGroupBox(title)
            gl = QVBoxLayout(gb)
            gl.setSpacing(4)

            controls = QWidget()
            controls.setObjectName("inputControls")
            self.input_controls[in_id] = controls
            controls.setToolTip("Shared across all mixes")
            panel = QVBoxLayout(controls)
            panel.setContentsMargins(0, 0, 0, 0)
            panel.setSpacing(2)
            gk = StudioKnob(
                "Trim" if hw_ch == 2 else "Gain", -120 if hw_ch == 2 else 0, gmax, gdef,
                lambda v: f"{v/10:+.1f} dB",
                lambda v, c=hw_ch: (self._write_input(c, v/10), self._schedule_save())
            )
            rk = StudioKnob(
                "Reverb", -960, 60, -960,
                lambda v: "-∞ dB" if v <= -955 else f"{v/10:+.1f} dB",
                lambda v, i=in_id: (self._safe(lambda: self.hw.set_reverb_send(i, v/10)), self._schedule_save())
            )
            self.gain_knobs[hw_ch] = gk
            self.rev_knobs[in_id] = rk
            rk.setToolTip("Reverb send for all mixes")
            self.pan_knobs[hw_ch] = StudioKnob(
                "Pan", 0, 100, 50, self._fmt_pan,
                lambda v, c=hw_ch: self._on_pan(c, v)
            )
            for knob in (gk, rk, self.pan_knobs[hw_ch]):
                panel.addWidget(knob, alignment=Qt.AlignmentFlag.AlignHCenter)
            if has_48v:
                self.b48_1 = PhantomLedButton("+48V")
                self.b48_1.toggled.connect(lambda v: (self._write_input("48V", v), self._schedule_save()))
                panel.addWidget(self.b48_1, alignment=Qt.AlignmentFlag.AlignHCenter)
            panel.addStretch()

            fb = QPushButton("FX On")
            fb.setObjectName("fatBtn")
            fb.setToolTip("Click to bypass or enable Fat Channel processing")
            fb.setCheckable(True)
            fb.setChecked(True)
            fb.toggled.connect(lambda v, btn=fb: btn.setText("FX On" if v else "FX Off"))
            fb.toggled.connect(lambda v, c=hw_ch: (self.fc_panel.channel_tabs.setCurrentIndex(c), self._safe(lambda: self.hw.set_fat_channel_enabled(c, v)), self._schedule_save()))
            self.fat_btns[hw_ch] = fb
            row = QHBoxLayout()
            combo = QComboBox()
            combo.setMinimumWidth(128)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setPlaceholderText("Channel Preset")
            combo.setToolTip("Choose a preset for this input only")
            self.selectors[hw_ch] = combo
            if hw_ch < 2:
                for pos in range(2):
                    combo.addItem(f"Button {pos + 1}", hw_ch * 2 + pos)
                self.mic_presets[hw_ch] = combo
            combo.activated.connect(lambda index, c=hw_ch: self._choose_preset(c, index))
            preset_row = QHBoxLayout()
            preset_row.addWidget(combo, 1)
            if hw_ch < 2:
                auto = QPushButton("Auto Gain…")
                auto.setEnabled(False)
                auto.clicked.connect(lambda _, c=hw_ch: self._auto_gain(c))
                self.auto_gain_buttons[hw_ch] = auto
                preset_row.addWidget(auto)
            gl.addLayout(preset_row)
            save = QPushButton("Save As")
            save_menu = QMenu(save)
            save_menu.addAction("Save Local Preset", lambda checked=False, c=hw_ch: self._save_preset(c))
            save_menu.addAction("Load Local Preset", lambda checked=False, c=hw_ch: self._open_channel(c))
            save_menu.addAction("Delete Local Preset…", lambda checked=False, c=hw_ch: self._delete_local_preset(c))
            save_menu.addSeparator()
            save_menu.addAction("Export Device Preset", self._device_presets)
            save.setMenu(save_menu)
            row.addWidget(save)
            if hw_ch < 2:
                store = QPushButton("Store")
                store.setToolTip("Store this preset in a device user slot")
                store.clicked.connect(lambda _, c=hw_ch: self._write_channel(c, False))
                row.addWidget(store)
                assign = QPushButton("Assign")
                assign.setToolTip("Assign this preset to a front-panel button")
                assign.clicked.connect(lambda _, c=hw_ch: self._write_channel(c, True))
                row.addWidget(assign)
            row.addWidget(fb)
            target = ("mic", "headset", "line")[hw_ch]
            row.addWidget(self._mute_button(target, "HW Mute", f"Mute {title} on the device across all mixes"))
            gl.addLayout(row)
            left.addWidget(gb)

        gs = QGroupBox("Total Scenes (Full Mixer + DSP)")
        slay = QVBoxLayout(gs)
        self.scene_combo = QComboBox()
        self.scene_combo.setPlaceholderText("Select Total Scene…")
        self.scene_combo.setToolTip("Recall complete mixer, routing, reverb and all channel DSP settings")
        slay.addWidget(self.scene_combo)
        srow2 = QHBoxLayout()
        for lbl_b, fn_b in (("Load", self._load_total_scene), ("Save As…", self._save_total_scene), ("Delete", self._delete_total_scene)):
            b = QPushButton(lbl_b); b.clicked.connect(fn_b); srow2.addWidget(b)
        slay.addLayout(srow2)
        left.addWidget(gs)
        self._refresh_total_scenes()

        gp = QGroupBox("Output Monitoring")
        outputs = QVBoxLayout(gp)
        knobs = QHBoxLayout()
        outputs.addLayout(knobs)
        self._blend_percent = None
        self.output_controls = []
        for name, minimum, setter in [
            ("Monitor", 0, self.hw.set_monitor_volume),
            ("Headphones", 0, self.hw.set_phones_volume),
            ("Mic ↔ Playback", -100, self._set_monitor_blend),
        ]:
            knob = StudioKnob(
                name, minimum, 100, 0, lambda v: f"{v}%",
                lambda v, fn=setter: self._safe(lambda: fn(v / 100))
            )
            knob.setAccessibleName(name)
            knob.setEnabled(False)
            knobs.addWidget(knob, 1, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.output_controls.append(knob)
        self.blend_knob = self.output_controls[2]
        mute_row = QHBoxLayout()
        self.monitor_status = QLabel("Monitor: —")
        self.monitor_status.setToolTip("Use the io44 front-panel Mute button to mute or unmute Main Out")
        mute_row.addWidget(self.monitor_status)
        mute_row.addWidget(self._mute_button("phones", "Mute Headphones", "Mute only the headphone output"))
        outputs.addLayout(mute_row)
        outputs.addWidget(QLabel("Headset Monitor Source:"))
        self.ph_src_group = QButtonGroup(self)
        self.ph_radios = {}
        for r_lbl, r_id in [("Main Out (Line 1/2)", 0), ("Stream Mix A", 1), ("Stream Mix B", 2)]:
            rb = QRadioButton(r_lbl)
            if r_id == 0:
                rb.setChecked(True)
            self.ph_src_group.addButton(rb, r_id)
            self.ph_radios[r_id] = rb
            outputs.addWidget(rb)
        self.ph_src_group.idClicked.connect(lambda rid: (self._safe(lambda: self.hw.set_phones_source(rid)), self._schedule_save()))


        left.addWidget(gp)
        left.addWidget(self.status_lbl)
        self.preset_warning = QLabel()
        self.preset_warning.setWordWrap(True)
        self.preset_warning.hide()
        left.addWidget(self.preset_warning)
        left.addWidget(self.reconnect_btn)
        left.addStretch()
        inputs = QWidget()
        left.setContentsMargins(0, 0, 0, 0)
        inputs.setLayout(left)
        sidebar = QScrollArea()
        sidebar.setFrameShape(QFrame.Shape.NoFrame)
        sidebar.setWidgetResizable(True)
        sidebar.setWidget(inputs)
        self.sidebar_scroll = sidebar
        sidebar_panel = QWidget()
        column = QVBoxLayout(sidebar_panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(sidebar, 1)
        self.menu_button = QPushButton("Menu")
        menu = QMenu(self.menu_button)
        styling = menu.addAction("Custom Dark Theme")
        styling.setCheckable(True)
        styling.setChecked(self.preferences.value("custom_theme", False, type=bool))
        styling.toggled.connect(self._toggle_theme)
        startup = menu.addMenu("Startup")
        group = QActionGroup(startup)
        restore = self.preferences.value("restore_session", True, type=bool)
        for label, use_app in (("Load from Device", False), ("Apply Last App Settings", True)):
            action = startup.addAction(label)
            group.addAction(action)
            action.setCheckable(True)
            action.setChecked(restore == use_app)
            action.triggered.connect(lambda checked, value=use_app: self._set_startup(value))
        modes = menu.addMenu("Preset Button Mode")
        self.mode_group = QActionGroup(modes)
        self.button_mode = 2
        for count, label in ((1, "One Preset"), (2, "Two Presets")):
            action = modes.addAction(label)
            action.setCheckable(True)
            action.setData(count)
            self.mode_group.addAction(action)
            action.triggered.connect(lambda checked, n=count: self._set_button_mode(n))
        self.mode_note = modes.addAction("")
        self.mode_note.setEnabled(False)
        self.mode_note.setVisible(False)
        self.mute_sync = menu.addAction("Channel Mute Sync")
        self.mute_sync.setCheckable(True)
        self.mute_sync.setChecked(self.preferences.value("mute_sync", False, type=bool))
        self.mute_sync.toggled.connect(lambda enabled: self.preferences.setValue("mute_sync", enabled))
        self.output_toggle = menu.addAction("Switch Monitors and Headphones with HW Mute")
        self.output_toggle.setCheckable(True)
        self.output_toggle.setChecked(self.preferences.value("output_toggle", False, type=bool))
        self.output_toggle.toggled.connect(lambda enabled: self.preferences.setValue("output_toggle", enabled))
        menu.addSeparator()
        menu.addAction("Linux Audio Devices…", lambda: show_audio_devices(self))
        menu.addAction("Diagnostics…", self._show_diagnostics)
        menu.addAction("Reconnect USB", lambda: self._connect_device())
        menu.addSeparator()
        self.autostart_action = menu.addAction("Start Minimized in Tray at Login")
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(self._is_autostart_enabled())
        self.autostart_action.toggled.connect(self._toggle_autostart)
        menu.addSeparator()
        self.reset_action = menu.addAction("Factory Reset…", self._factory_reset)
        self.reset_action.setEnabled(False)
        menu.addAction("Quit", self._quit_app)
        self.menu_button.setMenu(menu)
        column.addWidget(self.menu_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.sidebar_split.addWidget(sidebar_panel)

        self.excluded_routes = set()
        self.tabs = QTabWidget()
        self.routing_button = QPushButton("Routing…")
        self.routing_button.clicked.connect(self._edit_routing)
        self.tabs.setCornerWidget(self.routing_button)
        for bname, bid in self.BUSES:
            tab = QWidget(); tl = QHBoxLayout(tab)
            for cname, cid, is_st in self.CHANNELS:
                st = ChannelStrip(cname, cid, bid, self._on_strip_change, stereo=is_st, is_master=False)
                self.strips[(cid, bid)] = st
                st.mute_btn.clicked.connect(lambda muted, c=cid: self._sync_channel_mute(c, muted))
                tl.addWidget(st)
            sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine)
            sep.setObjectName("masterSeparator")
            tl.addWidget(sep)
            mst = ChannelStrip("Master Out", bid, bid, self._on_master_change, stereo=True, is_master=True)
            self.masters[bid] = mst
            tl.addWidget(mst)
            self.tabs.addTab(tab, bname)

        self.tabs.currentChanged.connect(self._show_input_controls)
        self._show_input_controls(self.tabs.currentIndex())

        self.fc_panel = FatChannelPanel(
            lambda payload: self._safe(lambda: self.hw.send_raw_payload(payload)),
            self._channel_edited
        )
        self.fc_panel.warning_changed.connect(self._show_preset_warning)
        self.fc_panel.push_dsp_btn.clicked.connect(self._push_current_fat_channel)
        g_rev_m = QGroupBox("Reverb")
        lrm = QVBoxLayout(g_rev_m)
        lrm.setAlignment(Qt.AlignmentFlag.AlignTop)
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Reverb Style:"))
        self.rev_type_combo = QComboBox()
        self.rev_type_combo.addItems(["Room (Tight)", "Hall (Large)", "Plate (Bright)", "Custom"])
        self.rev_type_combo.setCurrentIndex(1)
        self.rev_type_combo.currentIndexChanged.connect(self._on_reverb_style_selected)
        type_row.addWidget(self.rev_type_combo, 1)
        lrm.addLayout(type_row)
        self.rev_ctrl = {}
        for rkey, rmin, rmax, rdef, rfmt in [
            ("decay", 10, 98, 65, lambda v: f"Room Size / Decay: {v}%"),
            ("predelay", 0, 200, 50, lambda v: f"Pre-Delay: {v} ms"),
            ("hpf", 20, 500, 175, lambda v: f"High-Pass Filter: {v} Hz"),
        ]:
            row = QHBoxLayout()
            lbl = QLabel(rfmt(rdef)); lbl.setMinimumWidth(165)
            sl = ResetSlider(Qt.Orientation.Horizontal, default_val=rdef)
            sl.setRange(rmin, rmax); sl.setValue(rdef)
            sl.valueChanged.connect(lambda v, l=lbl, fn=rfmt: (l.setText(fn(v)), self._push_reverb_params()))
            self.rev_ctrl[rkey] = (sl, lbl, rfmt)
            row.addWidget(lbl); row.addWidget(sl)
            lrm.addLayout(row)
        self.fc_panel.output_page.addWidget(g_rev_m, 1)
        self.mixer_split = QSplitter(Qt.Orientation.Vertical)
        for splitter in (self.sidebar_split, self.mixer_split):
            splitter.setChildrenCollapsible(False)
        self.fc_panel.setMinimumHeight(190)
        mixer_scroll = QScrollArea()
        mixer_scroll.setWidgetResizable(True)
        mixer_scroll.setWidget(self.tabs)
        self.mixer_split.addWidget(mixer_scroll)
        self.mixer_split.addWidget(self.fc_panel)
        self.mixer_split.setSizes([435, 420])
        self.sidebar_split.addWidget(self.mixer_split)
        main_layout.addWidget(self.sidebar_split, 1)
        self._apply_theme(styling.isChecked())
        self.sidebar_split.setSizes([350, 1050])

    def _set_status(self, message, color="#ff6b6b", bold=False):
        self.status_style = ("font-weight: bold; " if bold else "") + f"color: {color};"
        self.status_lbl.setStyleSheet(self.status_style if self.styleSheet() else "")
        self.status_lbl.setText(message)

    def _sync_channel_mute(self, channel, muted):
        # Only user clicks propagate. Restoring a session keeps each saved mix intact.
        if self.mute_sync.isChecked():
            for _, bus in self.BUSES:
                self.strips[channel, bus].mute_btn.setChecked(muted)

    def _show_button_mode(self, count, note=""):
        self.mode_note.setText(note)
        self.mode_note.setVisible(bool(note))
        self.button_mode = count
        for action in self.mode_group.actions():
            action.setChecked(action.data() == count)
        for combo in self.mic_presets.values():
            combo.model().item(1).setEnabled(count != 1)

    def _set_button_mode(self, count):
        try:
            if not self.hw.connected:
                raise RuntimeError("Connect the io44 to change preset button mode")
            self.hw.set_preset_button_mode(count)
        except (OSError, RuntimeError, ValueError) as error:
            self._show_button_mode(self.button_mode, self.mode_note.text())
            self._set_status(f"Status: {error}", bold=True)
            return
        self._show_button_mode(count)
        self.preferences.setValue("preset_button_mode", count)

    def _factory_reset(self):
        if not self.reset_action.isEnabled() or not self.hw.connected:
            return
        answer = QMessageBox.warning(
            self, "Factory Reset",
            "Send the native factory reset command to the connected io44?\n\n"
            "This changes live settings and may erase device presets. Turn monitoring down first. "
            "The panel will back up user and button presets locally before sending the command.\n\n"
            "The panel will close and switch Startup to Load from Device so your saved mixer "
            "settings are not automatically reapplied. Local files will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes or not self.reset_action.isEnabled() or not self.hw.connected:
            return

        self._set_status("Backing up device presets…", "#ffc361")
        self.status_lbl.repaint()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = Path(self.hw.config_dir) / "backups" / f"reset-{stamp}"
        try:
            for kind, slots, read in (("user", range(16, 28), read_slot),
                                      ("button", range(4), read_button)):
                for slot in slots:
                    doc = read(self.hw, slot)
                    if doc and doc["preset_name"] != "/empty/":
                        write_json(backup / f"{kind}-{slot}.json", doc)
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_status("Preset backup incomplete. Reset has not been sent.", bold=True)
            if not self.hw.connected or QMessageBox.warning(
                    self, "Incomplete preset backup",
                    f"{exc}\nSome presets could be lost. Reset anyway?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return

        if not self.hw.connected or not self.reset_action.isEnabled():
            return
        if self._save_timer.isActive():
            try:
                self._save_last_state()
            except (OSError, ValueError) as exc:
                self._set_status(f"Session save failed. Reset was not sent. {exc}", bold=True)
                return
            self._save_timer.stop()

        self._set_startup(False)
        if self.preferences.status() != QSettings.Status.NoError:
            self._set_status("Could not save Load from Device. Reset was not sent.", bold=True)
            return
        self._device_session = True
        self.meter_timer.stop()
        try:
            self.hw.factory_reset()
        except (OSError, RuntimeError) as exc:
            message = f"Reset outcome unknown. {exc}\nCheck the io44 before trying again."
        else:
            message = "The io44 acknowledged the reset request. Check the settings after reopening."
        finally:
            self.hw.disconnect()
        if backup.exists():
            message += f"\n\nPreset backups: {backup}"
        QMessageBox.information(self, "Factory Reset", message)
        self.close()

    def _set_startup(self, restore):
        self.preferences.setValue("restore_session", restore)
        self.preferences.sync()

    def _toggle_theme(self, enabled):
        self._apply_theme(enabled)
        self.preferences.setValue("custom_theme", enabled)
        self.preferences.sync()

    def _apply_theme(self, enabled):
        self.setStyleSheet(DARK_STYLE if enabled else "")
        self.fc_panel.setStyleSheet(FAT_CHANNEL_STYLE if enabled else "")
        for graph in (self.fc_panel.graph, self.fc_panel.gate_graph, self.fc_panel.combined_graph):
            graph.set_dark_theme(enabled)
        self.status_lbl.setStyleSheet(self.status_style if enabled else "")
        self.preset_warning.setStyleSheet("color: #ffc361" if enabled else "")
        for separator in self.findChildren(QFrame, "masterSeparator"):
            separator.setStyleSheet("color: #3a404c;" if enabled else "")
        for strip in (*self.strips.values(), *self.masters.values()):
            strip.set_dark_theme(enabled)
        for knob in self.findChildren(StudioKnob):
            knob.set_dark_theme(enabled, knob in self.output_controls)
        self.b48_1.set_dark_theme(enabled)
        scroll = self.sidebar_scroll
        scroll.setMinimumWidth(scroll.widget().minimumSizeHint().width() +
                               scroll.verticalScrollBar().sizeHint().width())

    def _show_input_controls(self, index):
        # Each physical input has one set of controls shared by every bus.
        bus = self.BUSES[index][1]
        for cid, controls in self.input_controls.items():
            strip = self.strips[cid, bus]
            controls.setParent(strip)
            strip.fader_row.insertWidget(0, controls)
            controls.show()

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            self._set_status(f"Status: {e}", bold=True)

    @staticmethod
    def _fmt_pan(v: int) -> str:
        if v == 50: return "C"
        return f"L {50-v}%" if v < 50 else f"R {v-50}%"

    def _on_pan(self, ch: int, v: int):
        self._safe(lambda: self.hw.set_channel_pan(ch, v / 100.0))
        self._schedule_save()

    def _on_reverb_style_selected(self, idx: int):
        presets = {
            0: (35, 12, 140),   # Room: coda corta, pre-delay stretto, corpo caldo
            1: (84, 55, 165),   # Hall: coda lunga e profonda, pre-delay ampio
            2: (68, 22, 260),   # Plate: brillante e denso sulle voci, basse pulite
        }
        if idx in presets:
            dec_v, pre_v, hpf_v = presets[idx]
            for rk, val in (("decay", dec_v), ("predelay", pre_v), ("hpf", hpf_v)):
                if rk in self.rev_ctrl:
                    sl, lbl, fn = self.rev_ctrl[rk]
                    sl.blockSignals(True); sl.setValue(val); lbl.setText(fn(val)); sl.blockSignals(False)
        self._push_reverb_params(from_preset=(idx in presets))

    def _push_reverb_params(self, from_preset: bool = False):
        if not from_preset and hasattr(self, "rev_type_combo") and self.rev_type_combo.currentIndex() != 3:
            self.rev_type_combo.blockSignals(True)
            self.rev_type_combo.setCurrentIndex(3)
            self.rev_type_combo.blockSignals(False)
        idx = self.rev_type_combo.currentIndex() if hasattr(self, "rev_type_combo") else 1
        rtype = idx if idx in (0, 1, 2) else 1
        dec = self.rev_ctrl["decay"][0].value() / 100.0
        pre = self.rev_ctrl["predelay"][0].value()
        hpf = float(self.rev_ctrl["hpf"][0].value()) if "hpf" in self.rev_ctrl else 175.0
        self._safe(lambda: self.hw.send_raw_payload(build_reverb_payload(True, rtype, dec, pre, hpf)))
        self._schedule_save()

    def _edit_routing(self):
        dialog = RoutingDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            excluded = {key for key, cell in dialog.cells.items() if not cell.isChecked()}
            try:
                self._apply_routing(excluded)
            except (OSError, RuntimeError) as exc:
                QMessageBox.warning(self, "Routing incomplete", f"{exc}\nCheck the mix before continuing. "
                                    "Only acknowledged changes are shown.")
        dialog.deleteLater()

    def _apply_routing(self, excluded):
        # Silence removed paths before opening new ones. Load from Device
        # skips startup writes, so explicitly reapply saved exclusions too.
        previous = self.excluded_routes
        silence = excluded if self._device_session else excluded - previous
        applied = previous.copy()
        try:
            for cid, bid in sorted(silence) + sorted(previous - excluded):
                off = (cid, bid) in excluded
                level = -96.0 if off else self._strip_level(bid, cid)
                if level is None:
                    raise RuntimeError("Waiting for the monitor blend. Try again shortly.")
                if not self.hw.set_mixer_send(bid, cid, level):
                    raise RuntimeError("No mixer acknowledgement from the io44.")
                if off:
                    applied.add((cid, bid))
                else:
                    applied.discard((cid, bid))
        finally:
            if applied != previous:
                self._show_routing(applied)
                self._schedule_save()

    def _show_routing(self, excluded):
        self.excluded_routes = excluded
        names = {cid: name for name, cid, _ in self.CHANNELS}
        for (cid, bid), strip in self.strips.items():
            off = (cid, bid) in excluded
            strip.title_label.setText(("× " if off else "") + names[cid])
            strip.title_label.setToolTip("Excluded from this mix. Open Routing to include it." if off else "")
        self.routing_button.setText(f"Routing ({len(excluded)} off)…" if excluded else "Routing…")

    def _restore_routing(self, state):
        saved = state.get("excluded_routes", [])
        self._show_routing({(c, b) for c, b in self.strips if f"{c}:{b}" in saved})

    def _send_strip(self, mix_id, input_id):
        db = -96.0 if (input_id, mix_id) in self.excluded_routes else self._strip_level(mix_id, input_id)
        if db is not None:
            self._safe(lambda: self.hw.set_mixer_send(mix_id, input_id, db))

    def _strip_level(self, mix_id, input_id):
        # Wait for the device blend before restoring these two sends.
        if mix_id == 0 and input_id in (0, 3) and self._blend_percent is None:
            return
        strip = self.strips[input_id, mix_id]
        master = self.masters[mix_id]
        # Both faders use tenths of a dB. Fold the master into each send before applying the blend.
        db = (strip.slider.value() + master.slider.value()) / 10
        if (strip.mute_btn.isChecked() or master.mute_btn.isChecked()
                or min(strip.slider.value(), master.slider.value()) <= -955):
            db = -96.0
        elif mix_id == 0 and input_id in (0, 3):
            # Keep both faders at their chosen levels in the center.
            attenuation = self._blend_percent if input_id == 3 else -self._blend_percent
            if attenuation >= 100:
                db = -96.0
            elif attenuation > 0:
                db += 20 * math.log10(1 - attenuation / 100)
        return max(-96, min(10, db))

    def _sync_blend(self, percent):
        if not self.hw.connected or percent == self._blend_percent:
            return
        self._blend_percent = percent
        # Attenuate the outgoing side before bringing up the other.
        for channel in ((3, 0) if percent > 0 else (0, 3)):
            self._send_strip(0, channel)

    def _on_strip_change(self, mix_id: int, input_id: int, db: float):
        if self._restoring_mixer:
            return
        self._send_strip(mix_id, input_id)
        self._schedule_save()

    def _on_master_change(self, mix_id: int, _key: int, db: float):
        if self._restoring_mixer:
            return
        for cid, bid in self.strips:
            if bid == mix_id:
                self._send_strip(bid, cid)
        self._schedule_save()

    def _connect_device(self, initial: bool = False):
        self._last_monitor_mute = None
        if not initial and self._save_timer.isActive():
            self._save_timer.stop()
            self._save_last_state()
        self.scan_timer.stop()
        self.scanned_channels.clear()
        self.scanning_channel = None
        self.bank.clear()
        self.overrides.clear()
        self._blend_percent = None
        restore = self.preferences.value("restore_session", True, type=bool)
        ok, msg = self.hw.connect(auto_init=restore)
        self._set_status(f"Status: {msg}", "#3ddc84" if ok else "#ff6b6b", bold=True)
        self.reconnect_btn.setVisible(not ok)
        if initial or ok:
            self._device_session = not restore or not ok
        saved_mode = self.preferences.value("preset_button_mode")
        saved_mode = int(saved_mode) if str(saved_mode) in ("1", "2") else None
        current = self.hw.preset_button_mode if ok else None
        if current is not None:
            self._show_button_mode(current)
        else:
            self._show_button_mode(saved_mode or 2, "Last saved setting" if saved_mode else "Factory default")
        if ok:
            if restore and saved_mode and saved_mode != current:
                self._set_button_mode(saved_mode)
            self._read_button_presets()
            state = None
            if os.path.exists(self.last_state_path):
                with open(self.last_state_path) as saved:
                    state = json.load(saved)
            if restore and state is not None:
                self._apply_state_dict(state)
            else:
                self._restore_routing(state or {})
                self.gain_knobs[0].setValue(int(round(self.hw.live_gain1 * 10)))
                self.gain_knobs[1].setValue(int(round(self.hw.live_gain2 * 10)))

        self._refresh_presets()
        self._update_meters()

    def _set_monitor_blend(self, value):
        self.hw.set_monitor_blend(value)
        self._sync_blend(round(value * 100))

    def _read_button_presets(self):
        self.displayed_slots.clear()
        self.button_presets.clear()
        for combo in self.mic_presets.values():
            for index in range(2):
                slot = combo.itemData(index)
                try:
                    preset = read_button(self.hw, slot)
                    self.button_presets[slot] = preset
                    name = preset["preset_name"] if preset else ""
                except (OSError, RuntimeError, ValueError):
                    name = ""
                label = f"Button {index + 1} · {name}" if name else f"Button {index + 1}"
                combo.setItemText(index, label)

    def _select_mic_preset(self, channel, index):
        slot = self.mic_presets[channel].itemData(index)
        try:
            self.hw.select_mic_preset(channel, slot)
        except (OSError, RuntimeError, ValueError) as error:
            self._set_status(f"Status: {error}", bold=True)
            self._sync_mic_presets()
            return
        self._sync_mic_presets(selected=channel)

    def _sync_mic_presets(self, selected=None):
        status = self.hw.preset_status if self.hw.connected else None
        for channel, combo in self.mic_presets.items():
            combo.setEnabled(status is not None)
            if status is None:
                combo.setCurrentIndex(-1)
                continue
            slot, enabled = status[channel]
            previous = self.displayed_slots.get(channel)
            if previous != slot or selected == channel:
                btn_doc = self.button_presets.get(slot)
                if btn_doc is not None or (channel not in self.overrides and channel not in self.fc_panel.dirty):
                    self.overrides.pop(channel, None)
                    if previous is not None:
                        self._schedule_save()
                    self.fc_panel.show_button(channel, btn_doc,
                                              focus=selected == channel or previous is not None)
                self.displayed_slots[channel] = slot
            if not combo.view().isVisible() and combo.currentData() != self.overrides.get(channel, slot):
                self._restore_selection(channel)
            self._set_fx_state(channel, enabled)

    def _set_fx_state(self, channel, enabled):
        button = self.fat_btns[channel]
        with QSignalBlocker(button):
            button.setChecked(enabled)
        button.setText("FX On" if enabled else "FX Off")

    def _auto_gain(self, channel):
        dialog = self.calibration = AutoGainDialog(self, channel)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.gain_knobs[channel].setValue(round(dialog.gain * 10), emit=False)
            self._schedule_save()
        elif dialog.session.restored:
            self.gain_knobs[channel].setValue(round(dialog.session.original * 10), emit=False)
        if dialog.error:
            self._set_status(f"Auto Gain: {dialog.error}", bold=True)
        self.calibration = None
        dialog.deleteLater()

    def _mute_button(self, target, label, description):
        button = QPushButton(label)
        button.setCheckable(True)
        button.setEnabled(False)
        button.setToolTip(description)
        button.setAccessibleName(description)
        button.clicked.connect(lambda muted: self._safe(lambda: self.hw.set_hardware_mute(target, muted)))
        self.hardware_mute_buttons[target] = button
        return button

    def _show_diagnostics(self):
        if self.diagnostics is None:
            self.diagnostics = Diagnostics(self)
        self.diagnostics.showNormal()
        self.diagnostics.raise_()
        self.diagnostics.activateWindow()

    def _write_input(self, key, value):
        if key == "48V":
            self._safe(lambda: self.hw.set_phantom_48v(0, value))
        else:
            self._safe(lambda: self.hw.set_mic_gain(key, value))
        # Ignore packets sampled before the write or while the control settles.
        self.read_after[key] = time.monotonic() + (0.5 if key == "48V" else 0.15)

    def _sync_inputs(self):
        live = self.hw.live_status if self.hw.connected else None
        if live and time.monotonic() - live.timestamp > 1:
            live = None
        for i, cid in enumerate((3, 4, 6)):
            value = live.compression[i] if live else None
            if live and not self.fat_btns[i].isChecked():
                value = 0.0
            for _, bus in self.BUSES:
                self.strips[cid, bus].reduction_meter.set_reduction(value)
        if live:
            flags = struct.unpack_from("<I", live.frame, 204)[0]
            for i, gain in enumerate(live.gains):
                knob = self.gain_knobs[i]
                if gain is None or knob.isDragging() or live.timestamp <= self.read_after.get(i, 0):
                    continue
                if flags & (0x2000, 0x4000, 0)[i] or (self.calibration and self.calibration.session.channel == i):
                    continue
                if knob.value() != round(gain * 10):
                    knob.setValue(round(gain * 10), emit=False)
            if live.phantom is not None and live.timestamp > self.read_after.get("48V", 0):
                with QSignalBlocker(self.b48_1):
                    self.b48_1.setChecked(live.phantom)

    def _update_meters(self):
        status = self.hw.gain_status if self.hw.connected else None
        idle = status is not None and not any(status[1]) and not self.scan_timer.isActive()
        self.reset_action.setEnabled(idle and self.calibration is None)
        for button in self.auto_gain_buttons.values():
            button.setEnabled(idle)
        mutes = self.hw.hardware_mutes if self.hw.connected else None
        previous = self._last_monitor_mute
        self._last_monitor_mute = mutes["monitor"] if mutes is not None else None
        # React once per front-panel change, leaving manual headphone overrides alone.
        if (self.output_toggle.isChecked() and previous is not None and mutes is not None
                and previous != mutes["monitor"] and mutes["phones"] == mutes["monitor"]):
            desired = not mutes["monitor"]
            self._safe(lambda: self.hw.set_phones_mute(desired))
            mutes = self.hw.hardware_mutes
        for target, button in self.hardware_mute_buttons.items():
            button.setEnabled(mutes is not None)
            button.setChecked(mutes is not None and mutes[target])
        monitor = "—" if mutes is None else ("Muted" if mutes["monitor"] else "Unmuted")
        self.monitor_status.setText(f"Monitor: {monitor}")
        if not self.hw.connected and self.reconnect_btn.isHidden():
            self.scan_timer.stop()
            self._set_status("Status: USB disconnected", bold=True)
            self.reconnect_btn.show()
            self._refresh_presets()
        self._sync_mic_presets()
        channel = self.fc_panel.cur_ch
        self._sync_inputs()
        self.fc_panel.set_fx_enabled(self.fat_btns[channel].isChecked())
        levels = self.hw.output_levels if self.hw.connected else None
        for index, knob in enumerate(self.output_controls):
            knob.setEnabled(levels is not None)
            if levels is not None and not knob.isDragging():
                knob.setValue(round(levels[index] * 100))
        if not self.hw.connected:
            return
        if levels is not None:
            if self._device_session and self._blend_percent is None:
                self._blend_percent = self.blend_knob.value()
            else:
                self._sync_blend(self.blend_knob.value())
        m = self.hw.meters
        for (cid, bid), st in self.strips.items():
            l, r = m.get(f"in_{cid}", (0.0, 0.0))
            st.meter.push_levels(l, r)
        for bid, mst in self.masters.items():
            l, r = m.get(f"out_{bid}", (0.0, 0.0))
            mst.meter.push_levels(l, r)

    def _collect_state(self) -> dict:
        return {
            "gains": {str(c): k.value() / 10.0 for c, k in self.gain_knobs.items()},
            "pans": {str(c): s.value() for c, s in self.pan_knobs.items()},
            "fat_on": {str(c): b.isChecked() for c, b in self.fat_btns.items()},
            "p48_1": self.b48_1.isChecked(),
            "ph_src": self.ph_src_group.checkedId(),
            "reverb_dsp": {
                "type": self.rev_type_combo.currentIndex() if hasattr(self, "rev_type_combo") else 1,
                "decay": self.rev_ctrl["decay"][0].value(),
                "predelay": self.rev_ctrl["predelay"][0].value(),
                "hpf": self.rev_ctrl["hpf"][0].value() if "hpf" in self.rev_ctrl else 175,
            },
            "rev_sends": {str(i): k.value() / 10.0 for i, k in self.rev_knobs.items()},
            "excluded_routes": sorted(f"{c}:{b}" for c, b in self.excluded_routes),
            "mixer": {f"{c}:{b}": st.slider.value() / 10.0 for (c, b), st in self.strips.items()},
            "mutes": {f"{c}:{b}": st.mute_btn.isChecked() for (c, b), st in self.strips.items()},
            "masters": {str(b): mst.slider.value() / 10.0 for b, mst in self.masters.items()},
            "master_mutes": {str(b): mst.mute_btn.isChecked() for b, mst in self.masters.items()},
            "fat_channels": self.fc_panel.export_state(),
            "channel_sources": {
                str(ch): {"slot": self.displayed_slots.get(ch), "source": self.overrides.get(ch),
                          "edited": ch in self.fc_panel.dirty}
                for ch in self.selectors if ch in self.overrides or ch in self.fc_panel.dirty
            },
        }

    def _apply_state_dict(self, st: dict):
        self._restore_routing(st)
        gains = st.get("gains", {"0": st.get("m1", 24.0), "1": st.get("m2", 18.0), "2": st.get("line_trim", 0.0)})
        for c_s, db in gains.items():
            c = int(c_s)
            if c in self.gain_knobs:
                self.gain_knobs[c].setValue(int(round(float(db) * 10)), emit=False)
                self._write_input(c, self.gain_knobs[c].value() / 10)

        pans = st.get("pans", {"0": st.get("pan1", 50), "1": st.get("pan2", 50), "2": 50})
        for c_s, pv in pans.items():
            c = int(c_s)
            if c in self.pan_knobs:
                self.pan_knobs[c].setValue(int(pv))
                self._safe(lambda ch=c, p=int(pv)/100.0: self.hw.set_channel_pan(ch, p))

        fats = st.get("fat_on", {"0": st.get("fat_1", True), "1": True, "2": True})
        if isinstance(fats, dict):
            for c_s, on in fats.items():
                c = int(c_s)
                if c in self.fat_btns:
                    self._set_fx_state(c, bool(on))
                    self._safe(lambda ch=c, v=bool(on): self.hw.set_fat_channel_enabled(ch, v))

        if "p48_1" in st:
            with QSignalBlocker(self.b48_1):
                self.b48_1.setChecked(bool(st["p48_1"]))
            self._write_input("48V", self.b48_1.isChecked())
        ph_src = int(st.get("ph_src", 0))
        rb = self.ph_radios.get(ph_src)
        if rb:
            rb.blockSignals(True); rb.setChecked(True); rb.blockSignals(False)
        self._safe(lambda: self.hw.set_phones_source(ph_src))

        for rid_s, db in st.get("rev_sends", {}).items():
            rid = int(rid_s)
            if rid in self.rev_knobs:
                self.rev_knobs[rid].setValue(int(round(float(db) * 10)), emit=False)
                self._safe(lambda i=rid, d=float(db): self.hw.set_reverb_send(i, d))

        rd = st.get("reverb_dsp")
        if isinstance(rd, dict):
            if "type" in rd and hasattr(self, "rev_type_combo"):
                self.rev_type_combo.blockSignals(True)
                self.rev_type_combo.setCurrentIndex(max(0, min(3, int(rd["type"]))))
                self.rev_type_combo.blockSignals(False)
            for rk in ("decay", "predelay", "hpf"):
                if rk in rd and rk in self.rev_ctrl:
                    sl, lbl, fn = self.rev_ctrl[rk]
                    sl.blockSignals(True); sl.setValue(int(rd[rk])); lbl.setText(fn(int(rd[rk]))); sl.blockSignals(False)
            self._push_reverb_params()
        if "fat_channels" in st:
            self.fc_panel.import_state(st["fat_channels"])
            self._restore_channels(st)
        # Apply all Master Out faders and Master Mutes FIRST so muted buses never leak audio on startup.
        self._restoring_mixer = True
        try:
            mmutes = st.get("master_mutes", {})
            masters_saved = st.get("masters", {})
            for b, mst in self.masters.items():
                b_s = str(b)
                mst.mute_btn.setChecked(bool(mmutes.get(b_s, False)))
                mst.slider.setValue(int(round(float(masters_saved.get(b_s, 0.0)) * 10)))

            mutes = st.get("mutes", {})
            mixer_saved = st.get("mixer", {})
            for (c, b), strip in self.strips.items():
                k = f"{c}:{b}"
                strip.mute_btn.setChecked(bool(mutes.get(k, False)))
                if k in mixer_saved:
                    strip.slider.setValue(int(round(float(mixer_saved[k]) * 10)))
        finally:
            self._restoring_mixer = False
        for cid, bid in self.strips:
            self._send_strip(bid, cid)

    def _restore_channels(self, state):
        # Recall only explicitly applied or edited documents, never a legacy snapshot.
        self.overrides.clear()
        self.displayed_slots.clear()
        status = self.hw.preset_status
        for ch in self.selectors:
            saved = state.get("channel_sources", {}).get(str(ch))
            if not saved:
                continue
            if ch in self.mic_presets and not saved.get("edited") and not saved.get("source") and (not status or saved["slot"] != status[ch][0]):
                continue
            try:
                self.fc_panel.apply_channel(ch, state["fat_channels"][str(ch)],
                                            self._send_channel_packet, focus=False)
            except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError) as error:
                self._set_status(f"Could not restore {CHANNELS[ch]}: {error}")
                continue
            if ch in self.mic_presets:
                self.displayed_slots[ch] = saved["slot"]
            if saved.get("source"):
                self.overrides[ch] = saved["source"]
            if saved.get("edited"):
                self.fc_panel.dirty.add(ch)
            self._restore_selection(ch)

    def _save_last_state(self):
        write_json(self.last_state_path, self._collect_state())

    def _device_presets(self):
        if not self.hw.connected:
            QMessageBox.warning(self, "Device Presets", "Connect the io44 first.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Device Presets")
        dialog.resize(430, 480)
        layout = QVBoxLayout(dialog)
        status = QLabel("Reading channel presets")
        listing = QListWidget()
        export = QPushButton("Export")
        export.setEnabled(False)
        layout.addWidget(status)
        layout.addWidget(listing)
        layout.addWidget(export)
        presets = {}
        # Read one slot per event loop turn, with user slots first.
        slots = iter([*SLOTS[16:], *SLOTS[:16]])
        timer = QTimer(dialog)

        def read_next():
            slot = next(slots, None)
            if slot is None:
                timer.stop()
                status.setText(f"{len(presets)} populated slots. Select a channel to export.")
                return
            try:
                preset = read_slot(self.hw, slot)
            except (OSError, RuntimeError, ValueError) as error:
                timer.stop()
                status.setText(f"Read failed at ID {slot}: {error}")
                return
            name = preset["preset_name"]
            row = listing.count()
            listing.addItem(f"{slot_label(slot)}  —  {name}")
            if name == "/empty/":
                listing.item(row).setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                presets[row] = (slot, preset)
            status.setText(f"Read {row + 1} of {len(SLOTS)} slots")

        def save():
            slot, preset = presets[listing.currentRow()]
            bank, kind, index = slot_location(slot)
            name = preset["preset_name"].strip().replace("/", "_").replace("\\", "_").replace("\0", "_")
            name = name or f"{kind} {index + 1}"
            path, _ = QFileDialog.getSaveFileName(
                dialog, "Export Device Preset", f"{CHANNELS[bank]} - {name}.json", "JSON (*.json)")
            if path:
                try:
                    content = json.dumps(preset, indent=2, allow_nan=False)
                    with open(path, "w", encoding="utf-8") as output:
                        output.write(content + "\n")
                except (OSError, ValueError) as error:
                    QMessageBox.warning(dialog, "Export Failed", str(error))

        listing.currentRowChanged.connect(lambda row: export.setEnabled(row in presets))
        export.clicked.connect(save)
        timer.timeout.connect(read_next)
        timer.start(10)
        dialog.exec()
        timer.stop()
        dialog.deleteLater()

    def _scan_slot(self):
        slot = next(self.pending_slots, None)
        if slot is None or not self.hw.connected:
            self.scan_timer.stop()
            if slot is None and self.hw.connected:
                self.scanned_channels.add(self.scanning_channel)
            self.scanning_channel = None
            self._refresh_presets()
            return
        try:
            preset = read_slot(self.hw, slot)
            if preset["preset_name"] != "/empty/":
                self.bank[slot] = preset
            else:
                self.bank.pop(slot, None)
        except (OSError, RuntimeError, ValueError) as error:
            self.scan_timer.stop()
            self.scanning_channel = None
            self._refresh_presets()
            self._set_status(f"Preset scan stopped at {slot}: {error}")

    def _refresh_presets(self):
        for ch, combo in self.selectors.items():
            first = 2 if ch in self.mic_presets else 0
            while combo.count() > first:
                combo.removeItem(first)
            if first:
                for base, count, label in [(16, 6, "User"), (0, 8, "Factory")]:
                    start = base + ch * count
                    for slot in range(start, start + count):
                        if slot in self.bank:
                            name = self.bank[slot]["preset_name"]
                            combo.addItem(f"{label} {slot-start+1} · {name}", f"device:{slot}")
                if self.hw.connected and ch not in self.scanned_channels:
                    if self.scanning_channel is None:
                        combo.addItem("Load Device Presets", "scan")
                    else:
                        combo.addItem(f"Reading {CHANNELS[self.scanning_channel]} presets", "busy")
                        combo.model().item(combo.count() - 1).setEnabled(False)
            for path in self.library.files(ch):
                combo.addItem(f"Local · {path.stem}", str(path))
            key = self.overrides.get(ch)
            if key and combo.findData(key) < 0:
                if key.startswith("device:"):
                    combo.addItem(f"Session · {self.fc_panel.presets[ch]['preset_name']}", key)
                else:
                    combo.addItem(f"File · {Path(key).stem}", key)
            self._restore_selection(ch)

    def _restore_selection(self, ch):
        combo = self.selectors[ch]
        key = self.overrides.get(ch, self.displayed_slots.get(ch))
        combo.setCurrentIndex(combo.findData(key) if key is not None else -1)
        for i in range(combo.count()):
            text = combo.itemText(i)
            dirty = i == combo.currentIndex() and ch in self.fc_panel.dirty
            if text.endswith(" *") != dirty:
                combo.setItemText(i, text.removesuffix(" *") + (" *" if dirty else ""))
        combo.setToolTip(combo.currentText() or "Choose a preset for this input only")

    def _push_current_fat_channel(self):
        ch = self.fc_panel.cur_ch
        if not self.hw.connected:
            QMessageBox.warning(self, "Device Unavailable", "Connect the io44 first.")
            return
        try:
            doc = self.fc_panel.presets[ch]
            if ch in (0, 1):
                slot = self.displayed_slots.get(ch, ch * 2)
                try:
                    self.hw.select_mic_preset(ch, slot)
                except Exception:
                    pass
                self.hw.set_fat_channel_enabled(ch, True)
                self._set_fx_state(ch, True)
            missing = self.fc_panel.apply_channel(ch, doc, self._send_channel_packet, focus=True)
            self.fc_panel.dirty.add(ch)
            self._restore_selection(ch)
            self._schedule_save()
            detail = "Unchanged: " + ", ".join(missing) if missing else "Applied all Fat Channel controls to DSP"
            self._set_status(f"{CHANNELS[ch]} · {detail}", "#ffc361" if missing else "#3ddc84")
        except Exception as error:
            self._set_status(f"{CHANNELS[ch]} · Push failed: {error}", bold=True)

    def _show_preset_warning(self, ch, message):
        self.preset_warning.setText(f"{CHANNELS[ch]} · {message}" if message else "")
        self.preset_warning.setVisible(bool(message))

    def _channel_edited(self):
        self._restore_selection(self.fc_panel.cur_ch)
        self._schedule_save()

    def _choose_preset(self, ch, index):
        key = self.selectors[ch].itemData(index)
        if isinstance(key, int):
            self._select_mic_preset(ch, index)
            self._restore_selection(ch)
            return
        if key == "scan":
            self.scanning_channel = ch
            self.pending_slots = iter([*user_slots(ch), *range(8 * ch, 8 * ch + 8)])
            self.scan_timer.start(40)
            self._refresh_presets()
            return
        if key:
            self._load_channel(ch, key)
        self._restore_selection(ch)

    def _open_channel(self, ch):
        key, _ = QFileDialog.getOpenFileName(self, "Load Local Preset", "", "JSON (*.json)")
        if key:
            self._load_channel(ch, key)

    def _load_channel(self, ch, key):
        try:
            if key.startswith("device:"):
                slot = int(key.split(":")[1])
                doc = self.bank.get(slot)
                if doc is None:
                    # A restored session can be selected before the first scan.
                    doc = read_slot(self.hw, slot)
                    if doc["preset_name"] == "/empty/":
                        raise ValueError("This device preset is empty.")
                    self.bank[slot] = doc
            else:
                doc = json.loads(Path(key).read_text())
            if ch in (0, 1) and self.hw.connected:
                slot = self.displayed_slots.get(ch, ch * 2)
                try:
                    self.hw.select_mic_preset(ch, slot)
                except Exception:
                    pass
                self.hw.set_fat_channel_enabled(ch, True)
                self._set_fx_state(ch, True)
            missing = self.fc_panel.apply_channel(ch, doc, self._send_channel_packet)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError) as error:
            QMessageBox.warning(self, "Cannot Load Preset", str(error))
            return
        combo = self.selectors[ch]
        if combo.findData(key) < 0:
            combo.addItem(f"File · {Path(key).stem}", key)
        self.overrides[ch] = key
        self._restore_selection(ch)
        self._schedule_save()
        detail = "Unchanged: " + ", ".join(missing) if missing else "Applied supported controls"
        self._set_status(f"{CHANNELS[ch]} · {detail}", "#ffc361" if missing else "#3ddc84")

    def _send_channel_packet(self, packet):
        reply = self.hw.send_raw_payload(packet)
        if len(reply) != 8 or reply[:4] != b"\x08\x00\x01\x81":
            raise RuntimeError("No io44 acknowledgement. Some settings may have changed.")

    def _write_channel(self, ch, button):
        if not self.hw.connected:
            QMessageBox.warning(self, "Device Unavailable", "Connect the io44 first.")
            return
        title = "Assign to Button" if button else "Store to Device"
        doc = self.fc_panel.export_state()[str(ch)]
        dialog = None
        scanning = self.scan_timer.isActive()
        self.scan_timer.stop()
        try:
            slots = range(2*ch, 2*ch + self.button_mode) if button else user_slots(ch)
            read = read_button if button else read_slot
            contents = {slot: read(self.hw, slot) for slot in slots}
            options = []
            for number, old in enumerate(contents.values(), 1):
                name = old["preset_name"] if old else "Unnamed"
                if name == "/empty/":
                    name = "Empty"
                options.append(f"{'Button' if button else 'User'} {number} · {name}")
            dialog = QDialog(self)
            dialog.setWindowTitle(f"{title} · {CHANNELS[ch]}")
            form = QFormLayout(dialog)
            name = QLineEdit(doc["preset_name"])
            destination = QComboBox()
            destination.addItems(options)
            for index, old in enumerate(contents.values()):
                if old and old["preset_name"] == "/empty/":
                    destination.setCurrentIndex(index)
                    break
            form.addRow("Preset Name", name)
            form.addRow("Destination", destination)
            note = QLabel("This selects the button and changes live processing." if button else
                          "Saves the current channel settings without changing live audio.")
            note.setWordWrap(True)
            note.setMinimumWidth(330)
            form.addRow(note)
            actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            actions.addButton(title, QDialogButtonBox.ButtonRole.AcceptRole)
            actions.rejected.connect(dialog.reject)
            actions.accepted.connect(dialog.accept)
            form.addRow(actions)
            if not dialog.exec():
                return
            if doc != self.fc_panel.presets[ch]:
                raise RuntimeError("The selected preset changed. Open the dialog again.")
            doc["preset_name"] = name.text().strip()
            prepare_preset(doc)
            slot = slots[destination.currentIndex()]
            previous = contents[slot]
            if button:
                packets, missing = channel_packets(ch, doc)
                if missing:
                    raise ValueError("Cannot assign unsupported processing: " + ", ".join(missing))
            if button or previous["preset_name"] != "/empty/":
                answer = QMessageBox.question(
                    self, title, f"Replace {CHANNELS[ch]} {destination.currentText()} "
                    f"with “{doc['preset_name']}”?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
                if previous:
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                    backup = Path(self.hw.config_dir) / "backups" / f"{stamp}-{'button' if button else 'user'}-{slot}.json"
                    write_json(backup, previous)

            self._set_status("Writing and verifying preset", "#ffc361")
            self.status_lbl.repaint()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                if button:
                    result = assign_button(self.hw, ch, slot, doc, previous, packets)
                    self.button_presets[slot] = result
                    index = slot % 2
                    self.mic_presets[ch].setItemText(index, f"Button {index+1} · {result['preset_name']}")
                    self._sync_mic_presets(selected=ch)
                else:
                    result = store_preset(self.hw, ch, slot, doc, previous)
                    self.bank[slot] = result
                    self.fc_panel.show_button(ch, result)
                    self.overrides[ch] = f"device:{slot}"
            finally:
                QApplication.restoreOverrideCursor()
            self._refresh_presets()
            self._schedule_save()
            self._set_status(f"Verified · {CHANNELS[ch]} · {destination.currentText().split(' · ')[0]}", "#3ddc84")
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, OverflowError) as error:
            self._set_status(f"{title} failed")
            QMessageBox.warning(self, title, str(error))
        finally:
            if dialog is not None:
                dialog.deleteLater()
            if scanning:
                self.scan_timer.start()

    def _save_preset(self, ch):
        doc = self.fc_panel.presets[ch]
        name, ok = QInputDialog.getText(self, "Save Local Preset", "Preset Name:", text=doc["preset_name"])
        name = name.strip()
        if not ok:
            return
        if not name or "/" in name or name in (".", "..") or "\x00" in name:
            QMessageBox.warning(self, "Invalid Preset Name", "Enter a file name without slashes.")
            return
        path = self.library.directory(ch) / (name + ".json")
        if path.exists() and QMessageBox.question(self, "Save Local Preset", f"Replace {path.name}?") != QMessageBox.StandardButton.Yes:
            return
        try:
            saved = validate(dict(doc, preset_name=name))
            write_json(path, saved)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Cannot Save Preset", str(error))
            return
        self.fc_panel.show_button(ch, saved)
        self.overrides[ch] = str(path)
        self._refresh_presets()
        self._schedule_save()

    def closeEvent(self, event):
        if getattr(self, "tray", None) and self.tray.isVisible() and not getattr(self, "_force_quit", False):
            event.ignore()
            self.hide()
            return
        if self.calibration is not None:
            self.calibration.reject()
        save_on_close = self._save_timer.isActive() or not self._device_session
        self._save_timer.stop()
        self.scan_timer.stop()
        self.meter_timer.stop()
        try:
            if save_on_close:
                self._save_last_state()
        except OSError as exc:
            print(f"Could not save mixer settings: {exc}", file=sys.stderr)
        self.hw.disconnect()
        event.accept()
        QApplication.quit()


    def _scenes_dir(self) -> Path:
        d = Path(self.last_state_path).parent / "scenes"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _refresh_total_scenes(self):
        if not hasattr(self, "scene_combo"): return
        cur = self.scene_combo.currentText()
        self.scene_combo.clear()
        for p in sorted(self._scenes_dir().glob("*.json")):
            self.scene_combo.addItem(p.stem, str(p))
        if cur and self.scene_combo.findText(cur) >= 0:
            self.scene_combo.setCurrentIndex(self.scene_combo.findText(cur))
        if hasattr(self, "tray_scenes_menu"):
            self._rebuild_tray_scenes_menu()

    def _save_total_scene(self):
        name, ok = QInputDialog.getText(self, "Save Total Scene", "Scene name:", text=self.scene_combo.currentText() or "Live Scene 1")
        safe = "".join(c for c in (name or "").strip() if c not in '/\\:*?"<>|').strip()
        if not ok or not safe: return
        write_json(self._scenes_dir() / f"{safe}.json", self._collect_state())
        self._refresh_total_scenes()
        self.scene_combo.setCurrentIndex(self.scene_combo.findText(safe))
        self._set_status(f"Saved Total Scene: {safe}", "#3ddc84")

    def _load_total_scene(self, scene_path: str | None = None):
        p = Path(scene_path or self.scene_combo.currentData() or "")
        if not p.is_file(): return
        try:
            self._apply_state_dict(json.loads(p.read_text(encoding="utf-8")))
            self._save_last_state()
            self._set_status(f"Loaded Total Scene: {p.stem}", "#3ddc84")
        except Exception as err:
            QMessageBox.warning(self, "Load Total Scene", f"Could not load scene: {err}")

    def _delete_total_scene(self):
        p, name = self.scene_combo.currentData(), self.scene_combo.currentText()
        if not p or not name: return
        if QMessageBox.question(self, "Delete Total Scene", f"Delete total scene '{name}'?") == QMessageBox.StandardButton.Yes:
            Path(p).unlink(missing_ok=True)
            self._refresh_total_scenes()
            self._set_status(f"Deleted Total Scene: {name}", "#ffae42")

    def _delete_local_preset(self, ch: int):
        files = self.library.files(ch)
        if not files:
            QMessageBox.information(self, "Delete Local Preset", f"No local presets found for {CHANNELS[ch]}.")
            return
        names = [f.stem for f in files]
        choice, ok = QInputDialog.getItem(self, f"Delete {CHANNELS[ch]} Preset", "Select preset to delete:", names, 0, False)
        if ok and choice and QMessageBox.question(self, "Confirm Delete", f"Delete '{choice}'?") == QMessageBox.StandardButton.Yes:
            target = self.library.directory(ch) / f"{choice}.json"
            target.unlink(missing_ok=True)
            if self.overrides.get(ch) == str(target): self.overrides.pop(ch, None)
            self._refresh_presets(); self._schedule_save()
            self._set_status(f"Deleted {CHANNELS[ch]} preset: {choice}", "#ffae42")



    def _autostart_file(self) -> Path:
        return Path.home() / ".config/autostart/revelator-control.desktop"

    def _is_autostart_enabled(self) -> bool:
        return self._autostart_file().is_file()

    def _toggle_autostart(self, enabled: bool):
        f = self._autostart_file()
        if enabled:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(
                "[Desktop Entry]\nType=Application\nName=Revelator Control (IO 44)\n"
                f"Exec={Path.home() / '.local/bin/revelator-control'} --tray\n"
                f"Icon={Path.home() / '.local/share/revelator_control/revelator_icon.png'}\n"
                "Terminal=false\nCategories=AudioVideo;Audio;Mixer;\nX-GNOME-Autostart-enabled=true\n",
                encoding="utf-8",
            )
            self._set_status("Autostart in System Tray enabled", "#3ddc84")
        else:
            f.unlink(missing_ok=True)
            self._set_status("Autostart disabled", "#ffae42")
        for act_name in ("autostart_action", "tray_autostart_action"):
            act = getattr(self, act_name, None)
            if act and act.isChecked() != enabled:
                act.blockSignals(True); act.setChecked(enabled); act.blockSignals(False)

    def _setup_tray(self, app: QApplication):
        self._force_quit = False
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        icon = next((QIcon(str(p)) for p in (
            Path(__file__).resolve().parent.parent / "assets/revelator_icon.png",
            Path(__file__).resolve().parent / "revelator_icon.png",
        ) if p.is_file()), self.windowIcon())
        self.tray = QSystemTrayIcon(icon, app)
        self.tray.setToolTip("Revelator IO 44 Control Panel")
        tmenu = QMenu()
        act_toggle = tmenu.addAction("Show / Hide Mixer", self._toggle_window_visibility)
        font = act_toggle.font(); font.setBold(True); act_toggle.setFont(font)
        tmenu.addSeparator()
        self.tray_mute_main = tmenu.addAction("Mute Main Out (Line 1/2)")
        self.tray_mute_main.setCheckable(True)
        self.tray_mute_main.toggled.connect(lambda m: self.masters[0].mute_btn.setChecked(m))
        self.masters[0].mute_btn.toggled.connect(self.tray_mute_main.setChecked)
        self.tray_scenes_menu = tmenu.addMenu("Load Total Scene")
        self._rebuild_tray_scenes_menu()
        tmenu.addSeparator()
        self.tray_autostart_action = tmenu.addAction("Start Minimized at Login (Autostart)")
        self.tray_autostart_action.setCheckable(True)
        self.tray_autostart_action.setChecked(self._is_autostart_enabled())
        self.tray_autostart_action.toggled.connect(self._toggle_autostart)
        tmenu.addSeparator()
        tmenu.addAction("Quit", self._quit_app)
        self.tray.setContextMenu(tmenu)
        self.tray.activated.connect(lambda r: self._toggle_window_visibility() if r in (
            QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.tray.show()

    def _rebuild_tray_scenes_menu(self):
        if not hasattr(self, "tray_scenes_menu"): return
        self.tray_scenes_menu.clear()
        scenes = sorted(self._scenes_dir().glob("*.json"))
        if not scenes:
            e = self.tray_scenes_menu.addAction("(No saved scenes)"); e.setEnabled(False); return
        for p in scenes:
            self.tray_scenes_menu.addAction(p.stem, lambda checked=False, sp=str(p): self._load_total_scene(sp))

    def _toggle_window_visibility(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal(); self.raise_(); self.activateWindow()

    def _quit_app(self):
        self._force_quit = True
        if getattr(self, "tray", None):
            self.tray.hide()
        self.close()


def _configure_kde_theme():
    if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":"):
        return

    # PyInstaller replaces QT_PLUGIN_PATH. Keep its plugins first, and only
    # use host integration built for the same Qt release as the bundle.
    for lib in map(Path, ("/usr/lib", "/usr/lib64", "/usr/lib/x86_64-linux-gnu")):
        plugins = lib / "qt6/plugins"
        if not (lib / f"libQt6Core.so.{qVersion()}").is_file():
            continue
        if not (plugins / "platformthemes/KDEPlasmaPlatformTheme6.so").is_file():
            continue
        bundled = os.environ.get("QT_PLUGIN_PATH")
        os.environ["QT_PLUGIN_PATH"] = os.pathsep.join(filter(None, (bundled, str(plugins))))
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "kde")
        break



if __name__ == "__main__":
    if sys.argv[1:2] == ["--volume"]:
        from revelator_volume import main as volume_main
        sys.exit(volume_main(sys.argv[2:], prog=f"{Path(sys.argv[0]).name} --volume"))

    if getattr(sys, "frozen", False):
        _configure_kde_theme()
    QApplication.setDesktopFileName("revelator-control")
    app = QApplication(sys.argv)
    app.setApplicationDisplayName(APP_NAME)
    start_tray = "--tray" in sys.argv[1:]
    app.setQuitOnLastWindowClosed(not start_tray)
    w = RevelatorMainWindow()
    w._setup_tray(app)
    if getattr(w, "tray", None) and w.tray.isVisible():
        app.setQuitOnLastWindowClosed(False)
    volume_service = VolumeService(w.hw)
    volume_service.register()
    if not start_tray:
        w.show()
    sys.exit(app.exec())
