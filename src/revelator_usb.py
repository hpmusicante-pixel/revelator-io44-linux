import os, json, struct, threading, time
import usb.core, usb.util

class RevelatorIO44:
    VID, PID, INTF, ALT, EP_OUT, EP_IN = 0x194F, 0x0424, 5, 1, 0x01, 0x81

    def __init__(self):
        self.dev = None
        self.seq = 1
        self.connected = False
        self.lock = threading.Lock()
        # Dizionario meter: ogni chiave restituisce (L, R) in 0.0..1.0
        self.meters: dict[str, tuple[float, float]] = {}
        self.live_gain1 = 24.0
        self.live_gain2 = 18.0
        self._stop_evt = threading.Event()
        self._pause_poll = False
        self._poll_thread = None
        self.config_dir = os.path.expanduser("~/.config/revelator_io44")
        os.makedirs(os.path.join(self.config_dir, "presets"), exist_ok=True)

    def _unlock_xmos(self):
        with self.lock:
            for bmReq, bReq, wVal, wIdx, wLen in [
                (0xC0, 0xA5, 0x0000, 0x0004, 16),
                (0xC0, 0xA5, 0x0000, 0x0004, 112),
                (0xA1, 0x02, 0x0100, 0x0005, 1),
                (0xA1, 0x01, 0x0100, 0x0005, 4),
                (0xC1, 0x00, 0x0000, 0x0005, 2),
                (0xC1, 0x01, 0x0000, 0x0005, 4),
                (0xC1, 0x01, 0x0100, 0x0005, 4),
            ]:
                try:
                    self.dev.ctrl_transfer(bmReq, bReq, wVal, wIdx, wLen, timeout=300)
                except Exception:
                    pass

    def connect(self, auto_init: bool = True) -> tuple[bool, str]:
        self.disconnect()
        try:
            dev = usb.core.find(idVendor=self.VID, idProduct=self.PID)
            if dev is None:
                return False, "Revelator IO 44 not detected on USB"
            if dev.is_kernel_driver_active(self.INTF):
                dev.detach_kernel_driver(self.INTF)
            usb.util.claim_interface(dev, self.INTF)
            dev.set_interface_altsetting(interface=self.INTF, alternate_setting=self.ALT)
            self.dev = dev
            self.connected = True
            self._unlock_xmos()
            self._drain_in()
            if auto_init:
                self.init_dsp_from_capture()
            try:
                self.set_voice_fx(0)
            except Exception:
                pass
                # Annulla i -102 dB catturati nei bus 1/2 di unlock_59.json riaprendo subito i 3 Master Bus a 0 dB!
                self.set_phones_mute(False)
                for b in (0, 1, 2):
                    self.set_bus_master(b, 0.0)
            self.poll_once()
            self._start_polling()
            return True, f"Connected & Ready (Bus {dev.bus}, Addr {dev.address})"
        except Exception as e:
            self.dev = None
            self.connected = False
            return False, f"USB Error: {e}"

    def disconnect(self):
        self._stop_evt.set()
        if self._poll_thread and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=0.5)
        if self.dev is not None:
            try:
                usb.util.release_interface(self.dev, self.INTF)
            except Exception:
                pass
        self.dev = None
        self.connected = False

    def _drain_in(self):
        if not self.dev:
            return
        with self.lock:
            for _ in range(12):
                try:
                    self.dev.read(self.EP_IN, 4096, timeout=15)
                except Exception:
                    break

    def _next_seq(self) -> int:
        s = self.seq
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        return s if s != 0 else 1

    def send_raw_payload(self, body: bytes, read_reply: bool = True) -> bytes:
        with self.lock:
            if not self.connected or self.dev is None:
                raise RuntimeError("Device not connected")
            seq = self._next_seq()
            pkt = struct.pack("<HBBI", 8 + len(body), 0x01, 0x01, seq) + body
            try:
                self.dev.write(self.EP_OUT, pkt, timeout=250)
            except usb.core.USBTimeoutError:
                return b""
            if not read_reply:
                return b""
            try:
                return bytes(self.dev.read(self.EP_IN, 4096, timeout=150))
            except usb.core.USBTimeoutError:
                return b""

    @staticmethod
    def _norm(v: float) -> float:
        if v != v or v <= 0.065:
            return 0.0
        return min(1.0, (v - 0.065) / 2.35)

    def poll_once(self):
        jast_body = b"PteG" + b"lppA" + struct.pack("<I", 0) + b"tSaJ" + struct.pack("<I", 0xdc) + (b"\x00" * 212)
        resp = self.send_raw_payload(jast_body, read_reply=True)
        if len(resp) >= 240 and resp[20:24] == b"tSaJ":
            v = struct.unpack("<53f", resp[28:240])
            n = self._norm
            self.meters = {
                "in_3": (n(v[6]), n(v[6])),    # Mic 1 (Mono)
                "in_4": (n(v[8]), n(v[8])),    # Mic 2 (Mono)
                "in_6": (n(v[12]), n(v[13])),  # Line 3/4 (Stereo)
                "in_0": (n(v[0]), n(v[1])),    # Playback (Stereo)
                "in_1": (n(v[2]), n(v[3])),    # Virtual A (Stereo)
                "in_2": (n(v[4]), n(v[5])),    # Virtual B (Stereo)
                "in_5": (n(v[10]), n(v[11])),  # Reverb Ret (L+R reali)
                "out_0": (n(v[14]), n(v[15])), # Master Main Out (Stereo)
                "out_1": (n(v[16]), n(v[17])), # Master Stream A (Stereo)
                "out_2": (n(v[18]), n(v[19])), # Master Stream B (Stereo)
            }
            if 0.0 <= v[48] <= 60.0:
                self.live_gain1 = round(v[48], 1)
            if 0.0 <= v[49] <= 60.0:
                self.live_gain2 = round(v[49], 1)

    def _start_polling(self):
        self._stop_evt.clear()
        def loop():
            while not self._stop_evt.is_set() and self.connected:
                if not self._pause_poll:
                    try:
                        self.poll_once()
                    except Exception:
                        pass
                time.sleep(0.03)  # ~33 Hz polling USB -> 60 FPS smooth decay su GUI
        self._poll_thread = threading.Thread(target=loop, daemon=True)
        self._poll_thread.start()

    def init_dsp_from_capture(self) -> int:
        self._pause_poll = True
        try:
            self._drain_in()
            ufile = os.path.join(self.config_dir, "unlock_59.json")
            if not os.path.exists(ufile):
                return 0
            burst = json.load(open(ufile, "r"))
            sent = 0
            for h in burst:
                raw = bytes.fromhex(h)
                if len(raw) >= 12:
                    self.send_raw_payload(raw[8:], read_reply=True)
                    sent += 1
            return sent
        finally:
            self._pause_poll = False

    def set_phantom_48v(self, mic_idx: int, enabled: bool):
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"iraP" + struct.pack("<IIII", 0x14, mic_idx, 0, 1 if enabled else 0))

    def set_mic_gain(self, mic_idx: int, gain_db: float):
        gain_db = max(0.0, min(60.0, float(gain_db)))
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"araP" + struct.pack("<IIIf", 0x14, mic_idx, 3, gain_db))

    def set_fat_channel_enabled(self, mic_idx: int, enabled: bool):
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"araP" + struct.pack("<IIIf", 0x14, mic_idx, 4, 1.0 if enabled else 0.0))

    def set_phones_source(self, src_id: int):
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"iraP" + struct.pack("<IIII", 0x14, 0, 11, max(0, min(2, int(src_id)))))

    def set_phones_mute(self, muted: bool):
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"iraP" + struct.pack("<IIII", 0x14, 0, 15, 1 if muted else 0))

    def set_monitor_blend(self, ratio: float):
        self.send_raw_payload(b"PteS" + b"lppA" + struct.pack("<I", 0) + b"araP" + struct.pack("<IIIf", 0x14, 0, 1, max(0.0, min(1.0, float(ratio)))))

    def set_bus_master(self, mix_id: int, db: float):
        # Master Out=0, Stream Mix A=1, Stream Mix B=2 (-145..0 dB)
        db = max(-145.0, min(6.0, float(db)))
        self.send_raw_payload(b"PteS" + struct.pack("<II", 0, 0) + b"araP" + struct.pack("<IIIf", 0x14, mix_id, 1, db))

    def set_reverb_send(self, input_id: int, db: float):
        hw_ch = {3: 0, 4: 1, 6: 2}.get(input_id, 0)
        db = max(-96.0, min(6.0, float(db)))
        self.send_raw_payload(b"PteS" + struct.pack("<II", 0, 0) + b"araP" + struct.pack("<IIIf", 0x14, hw_ch, 1, db))

    def set_mixer_send(self, mix_id: int, input_id: int, db: float):
        db = max(-96.0, min(10.0, float(db)))
        targets = (6, 7) if input_id == 6 else (input_id,)
        for tid in targets:
            payload = bytearray(508)
            payload[0:4] = b"PteS"; payload[4:8] = b"\x64\x00\x00\x00"
            payload[8:12] = struct.pack("<I", mix_id); payload[12:16] = b"mrpm"
            payload[20:28] = struct.pack("<II", 0, tid); payload[28:32] = struct.pack("<f", db)
            payload[504:508] = struct.pack("<I", 1)
            self.send_raw_payload(bytes(payload))

    def set_voice_fx(self, fx_id: int):
        fx_id = max(0, min(5, int(fx_id)))
        # Spegne prima tutti gli effetti Voice FX dedicati per evitare sovrapposizioni
        self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"vdog" + struct.pack("<III4f", 0x20, 0, 0, 0.5, 0.5, 0.5, 0.5))
        self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"hcev" + struct.pack("<III3f", 0x1c, 0, 0, 0.5, 0.25, 0.125))
        if fx_id == 0:
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 0))
        elif fx_id == 1:  # Doubler (godv ON = 1)
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 0))
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"vdog" + struct.pack("<III4f", 0x20, 0, 1, 0.5, 0.5, 0.5, 0.5))
        elif fx_id == 2:  # Detune (VoFx = 1)
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 1))
        elif fx_id == 3:  # Vocoder (VoFx = 3 + botb)
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 3))
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"btob" + struct.pack("<IIfffIff", 0x28, 0, 30.0, 0.5, 1.0, 1, 50.0, 0.5))
        elif fx_id == 4:  # Ring Mod (VoFx = 4 + botc)
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 4))
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"ctob" + struct.pack("<III5f", 0x28, 0, 1, 0.675, 0.6, 0.5, 1.0, 0.5))
        elif fx_id == 5:  # Filter/Echo (VoFx = 5 + vech ON = 1)
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"xFoV" + struct.pack("<III", 0x10, 0, 5))
            self.send_raw_payload(b"PteS" + b"\xc9\x00\x00\x00" + struct.pack("<I", 0) + b"hcev" + struct.pack("<III3f", 0x1c, 0, 1, 0.5, 0.25, 0.125))

    def set_limiter(self, ch: int, enabled: bool, thresh_db: float = -1.0):
        gain_lin = 10.0 ** (-thresh_db / 20.0)
        self.send_raw_payload(b"PteS" + b" mil" + struct.pack("<I", ch) + b" mil" + struct.pack("<IIff", 0x18, 0, 1 if enabled else 0, gain_lin) + struct.pack("<f", 1.0))

    def set_channel_pan(self, hw_ch: int, pan: float):
        pan = max(0.0, min(1.0, float(pan)))
        self.send_raw_payload(b"PteS" + struct.pack("<II", 0, 0) + b"araP" + struct.pack("<IIIf", 0x14, hw_ch, 2, pan))
