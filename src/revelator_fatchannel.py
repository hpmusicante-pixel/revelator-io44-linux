import copy
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
    QLabel, QPushButton, QButtonGroup, QScrollArea
)
from PyQt6.QtCore import Qt
from revelator_widgets import ResetSlider
from revelator_dsp import (
    build_hpf_packets, build_eq_band_packets,
    build_comp_payload, build_gate_payload, build_limiter_payload
)

DEFAULT_FC_CHANNEL = {
    "hpf_on": True, "hpf_freq": 80,
    "gate_on": False, "gate_th": -55, "gate_rng": -40, "gate_rel": 120,
    "comp_on": True, "comp_th": -18, "comp_rat": 25, "comp_att": 10, "comp_rel": 150, "comp_mk": 0,
    "eq_on": True,
    "eq_bands": [
        {"freq": 100, "gain": 0, "q": 10},
        {"freq": 400, "gain": 0, "q": 12},
        {"freq": 2500, "gain": 0, "q": 12},
        {"freq": 8000, "gain": 0, "q": 10},
    ],
    "lim_on": True, "lim_th": -1,
}

class FatChannelPanel(QWidget):
    def __init__(self, send_payload_cb, on_state_changed_cb):
        super().__init__()
        self.send_payload = send_payload_cb
        self.on_changed = on_state_changed_cb
        self.cur_ch = 0
        self.ch_states = {
            0: copy.deepcopy(DEFAULT_FC_CHANNEL),
            1: copy.deepcopy(DEFAULT_FC_CHANNEL),
            2: copy.deepcopy(DEFAULT_FC_CHANNEL),
        }
        self._loading_ui = False
        self._build_ui()
        self._load_ch_to_ui(0)

    def _make_slider_row(self, parent_layout, title: str, vmin: int, vmax: int, vdef: int, fmt_fn, on_val_fn):
        row = QHBoxLayout()
        lbl = QLabel(fmt_fn(vdef))
        lbl.setMinimumWidth(145)
        sl = ResetSlider(Qt.Orientation.Horizontal, default_val=vdef)
        sl.setRange(vmin, vmax)
        sl.setValue(vdef)
        def handle(v):
            lbl.setText(fmt_fn(v))
            if not self._loading_ui:
                on_val_fn(v)
                self.on_changed()
        sl.valueChanged.connect(handle)
        row.addWidget(lbl)
        row.addWidget(sl)
        parent_layout.addLayout(row)
        return sl, lbl, fmt_fn

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        # Barra selettore canale Fat Channel
        sel_bar = QHBoxLayout()
        sel_bar.addWidget(QLabel("<b>Fat Channel Input:</b>"))
        self.ch_group = QButtonGroup(self)
        self.ch_btns = {}
        for cname, cid in [("Mic 1 (XLR)", 0), ("Mic 2 (Headset)", 1), ("Line In 3/4", 2)]:
            b = QPushButton(cname)
            b.setCheckable(True)
            b.setObjectName("fatBtn")
            b.setMinimumWidth(115)
            b.setStyleSheet("font-size: 11px; padding: 5px 10px;")
            if cid == 0:
                b.setChecked(True)
            self.ch_group.addButton(b, cid)
            self.ch_btns[cid] = b
            sel_bar.addWidget(b)
        sel_bar.addStretch()
        self.ch_group.idClicked.connect(self._switch_channel)
        outer.addLayout(sel_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        grid = QGridLayout(container)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        # 1. HPF & Noise Gate
        g_hg = QGroupBox("1. HPF & Noise Gate")
        l_hg = QVBoxLayout(g_hg)
        r_hg_btn = QHBoxLayout()
        self.btn_hpf = QPushButton("HPF ON"); self.btn_hpf.setCheckable(True); self.btn_hpf.setObjectName("fatBtn")
        self.btn_hpf.toggled.connect(lambda v: self._upd("hpf_on", v, self._push_hpf))
        self.btn_gate = QPushButton("Gate ON"); self.btn_gate.setCheckable(True); self.btn_gate.setObjectName("fatBtn")
        self.btn_gate.toggled.connect(lambda v: self._upd("gate_on", v, self._push_gate))
        r_hg_btn.addWidget(self.btn_hpf); r_hg_btn.addWidget(self.btn_gate)
        l_hg.addLayout(r_hg_btn)

        self.s_hpf_f = self._make_slider_row(l_hg, "HPF Freq", 20, 400, 80, lambda v: f"HPF Freq: {v} Hz", lambda v: self._upd("hpf_freq", v, self._push_hpf))
        self.s_gate_th = self._make_slider_row(l_hg, "Gate Thresh", -80, -10, -55, lambda v: f"Gate Thresh: {v} dB", lambda v: self._upd("gate_th", v, self._push_gate))
        self.s_gate_rng = self._make_slider_row(l_hg, "Gate Range", -80, 0, -40, lambda v: f"Gate Range: {v} dB", lambda v: self._upd("gate_rng", v, self._push_gate))
        grid.addWidget(g_hg, 0, 0)

        # 2. Studio Compressor
        g_cp = QGroupBox("2. Studio Compressor")
        l_cp = QVBoxLayout(g_cp)
        self.btn_comp = QPushButton("Compressor ON"); self.btn_comp.setCheckable(True); self.btn_comp.setObjectName("fatBtn")
        self.btn_comp.toggled.connect(lambda v: self._upd("comp_on", v, self._push_comp))
        l_cp.addWidget(self.btn_comp)
        self.s_cp_th = self._make_slider_row(l_cp, "Thresh", -40, 0, -18, lambda v: f"Threshold: {v} dB", lambda v: self._upd("comp_th", v, self._push_comp))
        self.s_cp_rat = self._make_slider_row(l_cp, "Ratio", 15, 100, 25, lambda v: f"Ratio: {v/10:.1f}:1", lambda v: self._upd("comp_rat", v, self._push_comp))
        self.s_cp_att = self._make_slider_row(l_cp, "Attack", 1, 50, 10, lambda v: f"Attack: {v} ms", lambda v: self._upd("comp_att", v, self._push_comp))
        self.s_cp_mk = self._make_slider_row(l_cp, "Makeup", 0, 180, 0, lambda v: f"Makeup Gain: +{v/10:.1f} dB", lambda v: self._upd("comp_mk", v, self._push_comp))
        grid.addWidget(g_cp, 0, 1)

        # 3. Equalizzatore Parametrico 4 Bande
        g_eq = QGroupBox("3. 4-Band Parametric EQ (Double-Click = 0 dB)")
        l_eq = QVBoxLayout(g_eq)
        self.btn_eq = QPushButton("EQ 4 Bande ON"); self.btn_eq.setCheckable(True); self.btn_eq.setObjectName("fatBtn")
        self.btn_eq.toggled.connect(lambda v: self._upd("eq_on", v, self._push_all_eq))
        l_eq.addWidget(self.btn_eq)

        self.eq_controls = []
        band_specs = [("Low", 40, 400, 100), ("Low-Mid", 150, 2000, 400), ("High-Mid", 800, 8000, 2500), ("High", 2500, 16000, 8000)]
        for bi, (bname, fmin, fmax, fdef) in enumerate(band_specs):
            sf = self._make_slider_row(l_eq, f"{bname} Freq", fmin, fmax, fdef, lambda v, n=bname: f"{n} Freq: {v} Hz", lambda v, idx=bi: self._upd_eq(idx, "freq", v))
            sg = self._make_slider_row(l_eq, f"{bname} Gain", -120, 120, 0, lambda v, n=bname: f"{n} Gain: {v/10:+.1f} dB", lambda v, idx=bi: self._upd_eq(idx, "gain", v))
            self.eq_controls.append((sf, sg))
        grid.addWidget(g_eq, 1, 0)

        # 4. Limiter + Slots per Reverb Sends / Voice FX (inseriti dal main window)
        self.right_bottom_col = QVBoxLayout()
        g_lim = QGroupBox("4. Hardware Limiter")
        l_lim = QVBoxLayout(g_lim)
        self.btn_lim = QPushButton("Limiter Protection ON (0 dBFS)"); self.btn_lim.setCheckable(True); self.btn_lim.setObjectName("fatBtn")
        self.btn_lim.toggled.connect(lambda v: self._upd("lim_on", v, self._push_lim))
        l_lim.addWidget(self.btn_lim)
        self.right_bottom_col.addWidget(g_lim)
        grid.addLayout(self.right_bottom_col, 1, 1)

    def _switch_channel(self, cid: int):
        self.cur_ch = cid
        self._load_ch_to_ui(cid)

    def _upd(self, key: str, val, push_fn):
        if self._loading_ui:
            return
        self.ch_states[self.cur_ch][key] = val
        push_fn(self.cur_ch)
        self.on_changed()

    def _upd_eq(self, band_idx: int, field: str, val: int):
        if self._loading_ui:
            return
        self.ch_states[self.cur_ch]["eq_bands"][band_idx][field] = val
        self._push_eq_band(self.cur_ch, band_idx)
        self.on_changed()

    def _push_hpf(self, ch: int):
        st = self.ch_states[ch]
        for pkt in build_hpf_packets(ch, st['hpf_on'], st['hpf_freq']):
            self.send_payload(pkt)

    def _push_gate(self, ch: int):
        st = self.ch_states[ch]
        self.send_payload(build_gate_payload(ch, st["gate_on"], st["gate_th"], st["gate_rng"], st["gate_rel"]))

    def _push_comp(self, ch: int):
        st = self.ch_states[ch]
        self.send_payload(build_comp_payload(ch, st["comp_on"], st["comp_th"], st["comp_rat"]/10.0, st["comp_att"], st["comp_rel"], st["comp_mk"]/10.0))

    def _push_eq_band(self, ch: int, bi: int):
        st = self.ch_states[ch]
        b = st['eq_bands'][bi]
        for pkt in build_eq_band_packets(ch, bi, st['eq_on'], b['freq'], b['gain']/10.0, b['q']/10.0):
            self.send_payload(pkt)

    def _push_all_eq(self, ch: int):
        for bi in range(4):
            self._push_eq_band(ch, bi)

    def _push_lim(self, ch: int):
        st = self.ch_states[ch]
        self.send_payload(build_limiter_payload(ch, st["lim_on"], st["lim_th"]/10.0))

    def push_all_channels(self):
        for ch in (0, 1, 2):
            self._push_hpf(ch)
            self._push_gate(ch)
            self._push_comp(ch)
            self._push_all_eq(ch)
            self._push_lim(ch)

    def _load_ch_to_ui(self, ch: int):
        self._loading_ui = True
        try:
            st = self.ch_states[ch]
            self.btn_hpf.setChecked(st["hpf_on"]); self.btn_gate.setChecked(st["gate_on"])
            for (sl, lbl, fn), val in [
                (self.s_hpf_f, st["hpf_freq"]), (self.s_gate_th, st["gate_th"]), (self.s_gate_rng, st["gate_rng"]),
                (self.s_cp_th, st["comp_th"]), (self.s_cp_rat, st["comp_rat"]), (self.s_cp_att, st["comp_att"]),
                (self.s_cp_mk, st["comp_mk"])
            ]:
                sl.setValue(int(val)); lbl.setText(fn(int(val)))
            self.btn_comp.setChecked(st["comp_on"]); self.btn_eq.setChecked(st["eq_on"]); self.btn_lim.setChecked(st["lim_on"])
            for bi, (sf, sg) in enumerate(self.eq_controls):
                b = st["eq_bands"][bi]
                sf[0].setValue(int(b["freq"])); sf[1].setText(sf[2](int(b["freq"])))
                sg[0].setValue(int(b["gain"])); sg[1].setText(sg[2](int(b["gain"])))
        finally:
            self._loading_ui = False

    def export_state(self) -> dict:
        return {str(k): v for k, v in self.ch_states.items()}

    def import_state(self, data: dict):
        for k_s, val in data.items():
            cid = int(k_s)
            if cid in self.ch_states:
                self.ch_states[cid].update(val)
        self._load_ch_to_ui(self.cur_ch)
