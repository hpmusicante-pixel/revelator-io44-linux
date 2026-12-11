import sys, os, json, struct
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTabWidget, QGroupBox, QComboBox, QInputDialog, QFrame, QRadioButton, QButtonGroup, QSystemTrayIcon, QMenu
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon, QPixmap, QAction
from revelator_usb import RevelatorIO44
from revelator_widgets import ResetSlider, ChannelStrip, StudioKnob, PhantomLedButton, CenterPanSlider
from revelator_fatchannel import FatChannelPanel
from revelator_dsp import build_reverb_payload

DARK_STYLE = """
QMainWindow, QWidget { background-color: #121519; color: #dce3ec; font-family: 'Noto Sans', sans-serif; font-size: 12px; }
QGroupBox {
    border: 1px solid #28384a;
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: bold;
    color: #5ea8e6;
    background-color: #161a20;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
QPushButton { background-color: #1e232c; border: 1px solid #2c3645; border-radius: 4px; padding: 6px 10px; color: #e2e8f0; }
QPushButton:hover { background-color: #252c38; border-color: #3b82c4; }
QPushButton:checked { background-color: #c93436; border-color: #e05254; font-weight: bold; }
QPushButton#fatBtn:checked { background-color: #1864ab; border-color: #339af0; font-weight: bold; }
QTabWidget::pane { border: 1px solid #28384a; border-radius: 5px; background-color: #161a20; }
QTabBar::tab { background-color: #1a1f26; color: #8fa3b8; padding: 8px 14px; border-top-left-radius: 4px; border-top-right-radius: 4px; margin-right: 2px; border: 1px solid #232b36; border-bottom: none; }
QTabBar::tab:selected { background-color: #1864ab; color: #ffffff; font-weight: bold; border-color: #2b7bc4; }
QComboBox { background-color: #1e232c; border: 1px solid #2c3c4f; border-radius: 4px; padding: 5px 8px; }
QRadioButton::indicator { width: 13px; height: 13px; border-radius: 7px; border: 1px solid #35506b; background: #0e1115; }
QRadioButton::indicator:checked { background: #228be6; border: 2px solid #d0ebff; }
QRadioButton#phantomBtn { color: #dce3ec; font-weight: bold; font-size: 11px; }
QRadioButton#phantomBtn::indicator { width: 14px; height: 14px; border-radius: 7px; border: 1px solid #6b2c2e; background: #160d0e; }
QRadioButton#phantomBtn::indicator:checked { background: rgba(235, 59, 62, 0.85); border: 2px solid rgba(255, 145, 145, 0.95); }

QSlider::groove:horizontal, ResetSlider::groove:horizontal {
    background: #0c0e12; height: 5px; border-radius: 2px; border: 1px solid #202936;
}
QSlider::sub-page:horizontal, ResetSlider::sub-page:horizontal {
    background: #1864ab; border-radius: 2px;
}
QSlider::handle:horizontal, ResetSlider::handle:horizontal {
    background: #339af0; border: 1px solid #10141a; width: 13px; height: 13px; margin: -5px 0; border-radius: 6px;
}
QSlider::handle:horizontal:hover, ResetSlider::handle:horizontal:hover { background: #5cb3ff; }

QSlider::groove:vertical, ResetSlider::groove:vertical {
    background: #0c0e12; width: 5px; border-radius: 2px; border: 1px solid #202936;
}
QSlider::add-page:vertical, ResetSlider::add-page:vertical {
    background: #1864ab; border-radius: 2px;
}
QSlider::handle:vertical, ResetSlider::handle:vertical {
    background: #339af0; border: 1px solid #10141a; width: 15px; height: 11px; margin: 0 -6px; border-radius: 3px;
}
QSlider::handle:vertical:hover, ResetSlider::handle:vertical:hover { background: #5cb3ff; }
"""

class RevelatorMainWindow(QMainWindow):
    # (Nome, input_id, stereo)
    CHANNELS = [
        ("Mic 1", 3, False), ("Mic 2", 4, False), ("Line 3/4", 6, True),
        ("Playback", 0, True), ("Virtual A", 1, True), ("Virtual B", 2, True), ("Reverb Ret", 5, True)
    ]
    BUSES = [("Main Out (Line 1/2)", 0), ("Stream Mix A", 1), ("Stream Mix B", 2)]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Revelator IO 44 — Hardware & DSP Control")
        self.setWindowIcon(QIcon("/home/hugo/.local/share/revelator_control/revelator_icon.png"))
        self.resize(1120, 620)
        self.hw = RevelatorIO44()
        self.last_state_path = os.path.join(self.hw.config_dir, "last_state.json")
        self.strips: dict[tuple[int, int], ChannelStrip] = {}
        self.active_preset_name = ""
        self._is_loading_preset = False
        self.masters: dict[int, ChannelStrip] = {}
        self.rev_sliders: dict[int, ResetSlider] = {}

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_last_state)

        self._build_ui()
        self._connect_device(initial=True)

        # Motore grafico 60 FPS (16ms) con decadimento balistico
        self.meter_timer = QTimer(self)
        self.meter_timer.timeout.connect(self._update_meters)
        self.meter_timer.start(16)
        self._really_quit = False
        self._setup_tray()

    def _schedule_save(self):
        if not getattr(self, "_is_loading_preset", False) and self.active_preset_name:
            idx = self.preset_combo.currentIndex()
            if idx >= 0 and not self.preset_combo.itemText(idx).endswith(" *"):
                self.preset_combo.setItemText(idx, f"{self.active_preset_name} *")
        self._save_timer.start(400)

    def _build_ui(self):
        root = QWidget(); self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)

        top = QHBoxLayout()
        logo_lbl = QLabel()
        logo_lbl.setPixmap(QPixmap("/home/hugo/.local/share/revelator_control/revelator_icon.png").scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        top.addWidget(logo_lbl)
        self.status_lbl = QLabel("Status: Disconnected")
        self.status_lbl.setStyleSheet("font-weight: bold; color: #ff6b6b;")
        top.addWidget(self.status_lbl)

        for lbl, cb in [
            ("Reconnect USB", lambda: self._connect_device(initial=False)),
            ("Reinit DSP", self._reinit_dsp),
            ("Reset 0 dB", self._apply_default_routing),
        ]:
            b = QPushButton(lbl); b.clicked.connect(cb); top.addWidget(b)
        top.addStretch()

        top.addWidget(QLabel("Preset:"))
        self.preset_combo = QComboBox(); self.preset_combo.setMinimumWidth(180)
        self._refresh_presets(); top.addWidget(self.preset_combo)
        for lbl, cb in [("Load", self._load_preset), ("Save...", self._save_preset)]:
            b = QPushButton(lbl); b.clicked.connect(cb); top.addWidget(b)
        main_layout.addLayout(top)

        body = QHBoxLayout()
        left = QVBoxLayout()

        self.gain_knobs = {}
        self.rev_knobs = {}
        self.pan_sliders = {}
        self.pan_labels = {}
        self.fat_btns = {}

        ch_configs = [
            ("Mic 1 (XMAX-L)", 0, 3, 600, 240, True),
            ("Mic 2 (Headset)", 1, 4, 250, 140, False),
            ("Line In 3/4 (Stereo)", 2, 6, 240, 0, False),
        ]
        for title, hw_ch, in_id, gmax, gdef, has_48v in ch_configs:
            gb = QGroupBox(title)
            gl = QVBoxLayout(gb)
            gl.setSpacing(4)

            kr = QHBoxLayout()
            gk = StudioKnob(
                "GAIN", 0, gmax, gdef,
                lambda v: f"+{v/10:.1f} dB",
                lambda v, c=hw_ch: (self._safe(lambda: self.hw.set_mic_gain(c, v/10)), self._schedule_save())
            )
            rk = StudioKnob(
                "REVERB SEND", -960, 60, -960,
                lambda v: "-∞ dB" if v <= -955 else f"{v/10:+.1f} dB",
                lambda v, i=in_id: (self._safe(lambda: self.hw.set_reverb_send(i, v/10)), self._schedule_save())
            )
            self.gain_knobs[hw_ch] = gk
            self.rev_knobs[in_id] = rk
            kr.addWidget(gk)
            if has_48v:
                self.b48_1 = PhantomLedButton("+48V")
                self.b48_1.toggled.connect(lambda v: (self._safe(lambda: self.hw.set_phantom_48v(0, v)), self._schedule_save()))
                kr.addWidget(self.b48_1, alignment=Qt.AlignmentFlag.AlignCenter)
            kr.addWidget(rk)
            gl.addLayout(kr)

            plbl = QLabel("Pan: Center (C)"); plbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            psl = CenterPanSlider(default_val=50)
            psl.valueChanged.connect(lambda v, c=hw_ch: self._on_pan(c, v))
            self.pan_labels[hw_ch] = plbl
            self.pan_sliders[hw_ch] = psl
            gl.addWidget(plbl); gl.addWidget(psl)

            fb = QPushButton("Fat Channel")
            fb.setObjectName("fatBtn")
            fb.setCheckable(True)
            fb.setChecked(True)
            fb.toggled.connect(lambda v, c=hw_ch: (self._safe(lambda: self.hw.set_fat_channel_enabled(c, v)), self._schedule_save()))
            self.fat_btns[hw_ch] = fb
            gl.addWidget(fb)
            left.addWidget(gb)

        gp = QGroupBox("Headset & Phones Monitoring")
        lp = QVBoxLayout(gp)
        lp.addWidget(QLabel("Headset Monitor Source:"))
        self.ph_src_group = QButtonGroup(self)
        self.ph_radios = {}
        for r_lbl, r_id in [("Main Out (Line 1/2)", 0), ("Stream Mix A", 1), ("Stream Mix B", 2)]:
            rb = QRadioButton(r_lbl)
            if r_id == 0:
                rb.setChecked(True)
            self.ph_src_group.addButton(rb, r_id)
            self.ph_radios[r_id] = rb
            lp.addWidget(rb)
        self.ph_src_group.idClicked.connect(lambda rid: (self._safe(lambda: self.hw.set_phones_source(rid)), self._schedule_save()))


        left.addWidget(gp); left.addStretch()
        body.addLayout(left, 1)

        self.tabs = QTabWidget()
        for bname, bid in self.BUSES:
            tab = QWidget(); tl = QHBoxLayout(tab)
            for cname, cid, is_st in self.CHANNELS:
                st = ChannelStrip(cname, cid, bid, self._on_strip_change, stereo=is_st, is_master=False)
                self.strips[(cid, bid)] = st
                tl.addWidget(st)
            sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine); sep.setStyleSheet("color: #3a404c;")
            tl.addWidget(sep)
            mst = ChannelStrip("MASTER OUT", bid, bid, self._on_master_change, stereo=True, is_master=True)
            self.masters[bid] = mst
            tl.addWidget(mst)
            self.tabs.addTab(tab, bname)

        self.fc_panel = FatChannelPanel(
            lambda payload: self._safe(lambda: self.hw.send_raw_payload(payload)),
            self._schedule_save
        )
        g_rev_m = QGroupBox("5. Master Reverb DSP")
        lrm = QVBoxLayout(g_rev_m)
        self.rev_ctrl = {}
        for rkey, rmin, rmax, rdef, rfmt in [
            ("decay", 10, 98, 65, lambda v: f"Room Size / Decay: {v}%"),
            ("predelay", 0, 200, 50, lambda v: f"Pre-Delay: {v} ms"),
        ]:
            row = QHBoxLayout()
            lbl = QLabel(rfmt(rdef)); lbl.setMinimumWidth(165)
            sl = ResetSlider(Qt.Orientation.Horizontal, default_val=rdef)
            sl.setRange(rmin, rmax); sl.setValue(rdef)
            sl.valueChanged.connect(lambda v, l=lbl, fn=rfmt: (l.setText(fn(v)), self._push_reverb_params()))
            self.rev_ctrl[rkey] = (sl, lbl, rfmt)
            row.addWidget(lbl); row.addWidget(sl)
            lrm.addLayout(row)
        self.fc_panel.right_bottom_col.addWidget(g_rev_m)
        self.tabs.addTab(self.fc_panel, "Fat Channel & FX")
        body.addWidget(self.tabs, 2)
        main_layout.addLayout(body)

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            self.status_lbl.setText(f"Status: {e}")
            self.status_lbl.setStyleSheet("font-weight: bold; color: #ff6b6b;")

    @staticmethod
    def _fmt_pan(v: int) -> str:
        if v == 50: return "Center (C)"
        return f"L {50-v}%" if v < 50 else f"R {v-50}%"

    def _on_pan(self, ch: int, v: int):
        self.pan_labels[ch].setText(f"Pan: {self._fmt_pan(v)}")
        self._safe(lambda: self.hw.set_channel_pan(ch, v / 100.0))
        self._schedule_save()

    def _push_reverb_params(self):
        dec = self.rev_ctrl["decay"][0].value() / 100.0
        pre = self.rev_ctrl["predelay"][0].value()
        self._safe(lambda: self.hw.send_raw_payload(build_reverb_payload(True, 1, dec, pre, 175.0)))
        self._schedule_save()

    def _on_strip_change(self, mix_id: int, input_id: int, db: float):
        self._safe(lambda: self.hw.set_mixer_send(mix_id, input_id, db))
        self._schedule_save()

    def _on_master_change(self, mix_id: int, _key: int, db: float):
        # DCA Master: applica l'attenuazione/mute master a tutti gli ingressi di questo mix
        for (cid, bid), st in self.strips.items():
            if bid == mix_id:
                eff_db = -96.0 if (db <= -95.5 or st.mute_btn.isChecked()) else max(-96.0, min(10.0, (st.slider.value() / 10.0) + db))
                self._safe(lambda b=bid, c=cid, d=eff_db: self.hw.set_mixer_send(b, c, d))
        self._schedule_save()

    def _connect_device(self, initial: bool = False):
        ok, msg = self.hw.connect(auto_init=True)
        self.status_lbl.setText(f"Status: {msg}")
        self.status_lbl.setStyleSheet("font-weight: bold; color: #3ddc84;" if ok else "font-weight: bold; color: #ff6b6b;")
        if ok:
            if os.path.exists(self.last_state_path):
                self._is_loading_preset = True
                try:
                    self._apply_state_dict(json.load(open(self.last_state_path, "r")))
                finally:
                    self._is_loading_preset = False
            else:
                self.gain_knobs[0].setValue(int(round(self.hw.live_gain1 * 10)))
                self.gain_knobs[1].setValue(int(round(self.hw.live_gain2 * 10)))

    def _reinit_dsp(self):
        n = self.hw.init_dsp_from_capture()
        if os.path.exists(self.last_state_path):
            self._apply_state_dict(json.load(open(self.last_state_path, "r")))
        self.status_lbl.setText(f"Status: DSP Reinitialized ({n} pkt) + State Restored")

    def _apply_default_routing(self):
        for mix_id in (0, 1, 2):
            mst = self.masters.get(mix_id)
            if mst:
                mst.mute_btn.setChecked(False); mst.slider.setValue(0)
            for in_id in (0, 3):
                st = self.strips.get((in_id, mix_id))
                if st:
                    st.mute_btn.setChecked(False); st.slider.setValue(0)
        self._schedule_save()

    def _update_meters(self):
        if not self.hw.connected:
            return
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
            "pans": {str(c): s.value() for c, s in self.pan_sliders.items()},
            "fat_on": {str(c): b.isChecked() for c, b in self.fat_btns.items()},
            "p48_1": self.b48_1.isChecked(),
            "ph_src": self.ph_src_group.checkedId(), "reverb_dsp": {"decay": self.rev_ctrl["decay"][0].value(), "predelay": self.rev_ctrl["predelay"][0].value()},
            "rev_sends": {str(i): k.value() / 10.0 for i, k in self.rev_knobs.items()},
            "mixer": {f"{c}:{b}": st.slider.value() / 10.0 for (c, b), st in self.strips.items()},
            "mutes": {f"{c}:{b}": st.mute_btn.isChecked() for (c, b), st in self.strips.items()},
            "masters": {str(b): mst.slider.value() / 10.0 for b, mst in self.masters.items()},
            "master_mutes": {str(b): mst.mute_btn.isChecked() for b, mst in self.masters.items()},
            "fat_channels": self.fc_panel.export_state(),
            "active_preset": self.active_preset_name,
        }

    def _apply_state_dict(self, st: dict):
        gains = st.get("gains", {"0": st.get("m1", 24.0), "1": st.get("m2", 18.0), "2": st.get("line_trim", 0.0)})
        for c_s, db in gains.items():
            c = int(c_s)
            if c in self.gain_knobs:
                self.gain_knobs[c].setValue(int(round(float(db) * 10)), emit=False)
                self._safe(lambda ch=c, g=float(db): self.hw.set_mic_gain(ch, g))

        pans = st.get("pans", {"0": st.get("pan1", 50), "1": st.get("pan2", 50), "2": 50})
        for c_s, pv in pans.items():
            c = int(c_s)
            if c in self.pan_sliders:
                self.pan_sliders[c].blockSignals(True); self.pan_sliders[c].setValue(int(pv)); self.pan_sliders[c].blockSignals(False)
                self.pan_labels[c].setText(f"Pan: {self._fmt_pan(int(pv))}")
                self._safe(lambda ch=c, p=int(pv)/100.0: self.hw.set_channel_pan(ch, p))

        fats = st.get("fat_on", {"0": st.get("fat_1", True), "1": True, "2": True})
        if isinstance(fats, dict):
            for c_s, on in fats.items():
                c = int(c_s)
                if c in self.fat_btns:
                    self.fat_btns[c].blockSignals(True); self.fat_btns[c].setChecked(bool(on)); self.fat_btns[c].blockSignals(False)
                    self._safe(lambda ch=c, v=bool(on): self.hw.set_fat_channel_enabled(ch, v))

        self.b48_1.setChecked(bool(st.get("p48_1", False)))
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

        mutes = st.get("mutes", {})
        for k, db in st.get("mixer", {}).items():
            c, b = map(int, k.split(":"))
            strip = self.strips.get((c, b))
            if strip:
                strip.mute_btn.setChecked(bool(mutes.get(k, False)))
                strip.slider.setValue(int(round(float(db) * 10)))

        rd = st.get("reverb_dsp")
        if isinstance(rd, dict):
            for rk in ("decay", "predelay"):
                if rk in rd:
                    sl, lbl, fn = self.rev_ctrl[rk]
                    sl.blockSignals(True); sl.setValue(int(rd[rk])); lbl.setText(fn(int(rd[rk]))); sl.blockSignals(False)
            self._push_reverb_params()
        if "fat_channels" in st:
            self.fc_panel.import_state(st["fat_channels"])
        ap = st.get("active_preset", "")
        if ap:
            self.active_preset_name = ap
            for i in range(self.preset_combo.count()):
                if self.preset_combo.itemText(i).rstrip(" *") == ap:
                    self.preset_combo.setItemText(i, ap)
                    self.preset_combo.setCurrentIndex(i)
                    break

        mmutes = st.get("master_mutes", {})
        for b_s, db in st.get("masters", {}).items():
            b = int(b_s)
            mst = self.masters.get(b)
            if mst:
                mst.mute_btn.setChecked(bool(mmutes.get(b_s, False)))
                mst.slider.setValue(int(round(float(db) * 10)))

    def _save_last_state(self):
        with open(self.last_state_path, "w") as f:
            json.dump(self._collect_state(), f, indent=2)

    def _refresh_presets(self):
        self.preset_combo.clear()
        udir = os.path.join(self.hw.config_dir, "presets")
        for fn in sorted(os.listdir(udir)):
            if fn.endswith(".json"):
                self.preset_combo.addItem(fn[:-5], os.path.join(udir, fn))

    def _load_preset_from_path(self, path: str):
        idx = self.preset_combo.findData(path)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self._load_preset()

    def _load_preset(self):
        path = self.preset_combo.currentData()
        if path and os.path.exists(path):
            self._is_loading_preset = True
            try:
                name = os.path.splitext(os.path.basename(path))[0]
                self.active_preset_name = name
                self.preset_combo.setItemText(self.preset_combo.currentIndex(), name)
                self._apply_state_dict(json.load(open(path, "r")))
                self._save_last_state()
            finally:
                self._is_loading_preset = False

    def _save_preset(self):
        name, ok = QInputDialog.getText(self, "Save Preset", "Preset name:")
        if ok and name.strip():
            sname = "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()
            self.active_preset_name = sname
            with open(os.path.join(self.hw.config_dir, "presets", f"{sname}.json"), "w") as f:
                json.dump(self._collect_state(), f, indent=2)
            self._refresh_presets()
            idx = self.preset_combo.findText(sname)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
            self._save_last_state()
            self._rebuild_tray_presets()

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(QIcon("/home/hugo/.local/share/revelator_control/revelator_icon.png"), self)
        self.tray.setToolTip("Revelator IO 44 — Hardware & DSP Control")
        self.tray_menu = QMenu()

        act_toggle = QAction("Show / Hide Control Panel", self)
        act_toggle.triggered.connect(self._toggle_window)
        self.tray_menu.addAction(act_toggle)

        self.tray_presets_menu = self.tray_menu.addMenu("Load Preset")
        self._rebuild_tray_presets()

        act_reset = QAction("Reset Mixer to 0 dB", self)
        act_reset.triggered.connect(self._apply_default_routing)
        self.tray_menu.addAction(act_reset)

        self.tray_menu.addSeparator()
        self.act_autostart = QAction("Start Automatically at Login", self)
        self.act_autostart.setCheckable(True)
        autostart_file = os.path.expanduser("~/.config/autostart/revelator-control.desktop")
        self.act_autostart.setChecked(os.path.exists(autostart_file))
        self.act_autostart.toggled.connect(self._toggle_autostart)
        self.tray_menu.addAction(self.act_autostart)

        self.tray_menu.addSeparator()
        act_quit = QAction("Quit Revelator Control", self)
        act_quit.triggered.connect(self._quit_completely)
        self.tray_menu.addAction(act_quit)

        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _rebuild_tray_presets(self):
        if not hasattr(self, "tray_presets_menu"):
            return
        self.tray_presets_menu.clear()
        udir = os.path.join(self.hw.config_dir, "presets")
        files = [f for f in sorted(os.listdir(udir)) if f.endswith(".json")]
        if not files:
            empty_a = QAction("(No saved presets)", self)
            empty_a.setEnabled(False)
            self.tray_presets_menu.addAction(empty_a)
            return
        for fn in files:
            p_full = os.path.join(udir, fn)
            a = QAction(fn[:-5], self)
            a.triggered.connect(lambda _, path=p_full: self._load_preset_from_path(path))
            self.tray_presets_menu.addAction(a)

    def _toggle_window(self):
        if self.isVisible():
            self.hide()
        else:
            self.showNormal()
            self.activateWindow()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._toggle_window()

    def _toggle_autostart(self, enabled: bool):
        adir = os.path.expanduser("~/.config/autostart")
        afile = os.path.join(adir, "revelator-control.desktop")
        if enabled:
            os.makedirs(adir, exist_ok=True)
            desk_src = os.path.expanduser("~/.local/share/applications/revelator-control.desktop")
            if os.path.exists(desk_src):
                txt = open(desk_src).read()
                txt = txt.replace("revelator-control", "revelator-control --tray")
                open(afile, "w").write(txt + "\nX-GNOME-Autostart-enabled=true\n")
        else:
            if os.path.exists(afile):
                os.remove(afile)

    def _quit_completely(self):
        self._really_quit = True
        self._save_last_state()
        self.tray.hide()
        self.hw.disconnect()
        QApplication.quit()

    def closeEvent(self, event):
        self._save_last_state()
        if not getattr(self, "_really_quit", False) and hasattr(self, "tray") and self.tray.isVisible():
            event.ignore()
            self.hide()
            return
        self.hw.disconnect()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv); app.setStyleSheet(DARK_STYLE)
    w = RevelatorMainWindow()
    if "--tray" not in sys.argv:
        w.show()
    sys.exit(app.exec())
