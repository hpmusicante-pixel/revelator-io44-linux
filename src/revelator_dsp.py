import math
import struct

FS = 48000.0

def biquad_hpf(freq: float, q: float = 0.7071, fs: float = FS) -> tuple[float, float, float, float, float]:
    freq = max(20.0, min(1000.0, float(freq)))
    w0 = 2.0 * math.pi * freq / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    b0 = ((1.0 + cos_w0) / 2.0) / a0
    b1 = (-(1.0 + cos_w0)) / a0
    b2 = ((1.0 + cos_w0) / 2.0) / a0
    neg_a1 = (2.0 * cos_w0) / a0
    neg_a2 = (-(1.0 - alpha)) / a0
    # Ordine reale verificato su Revelator IO 44: [b0, -a1, b1, -a2, b2]
    return b0, neg_a1, b1, neg_a2, b2

def biquad_peaking(freq: float, gain_db: float, q: float = 1.0, fs: float = FS) -> tuple[float, float, float, float, float]:
    if abs(gain_db) < 0.05:
        return 1.0, 0.0, 0.0, 0.0, 0.0
    freq = max(20.0, min(20000.0, float(freq)))
    q = max(0.3, min(8.0, float(q)))
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * freq / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha / A
    b0 = (1.0 + alpha * A) / a0
    b1 = (-2.0 * cos_w0) / a0
    b2 = (1.0 - alpha * A) / a0
    neg_a1 = (2.0 * cos_w0) / a0
    neg_a2 = (-(1.0 - alpha / A)) / a0
    # Ordine reale verificato su Revelator IO 44: [b0, -a1, b1, -a2, b2]
    return b0, neg_a1, b1, neg_a2, b2

def _build_mbdf_and_bqdf(tag: bytes, ch: int, idx_or_en: int, coeffs_44: tuple, coeffs_48: tuple) -> list[bytes]:
    # 1. Pacchetto MBdf da 512 byte (520 con header USB 8B)
    mb = bytearray(512)
    mb[0:4] = b"PteS"
    mb[4:8] = tag
    mb[8:12] = struct.pack("<I", ch)
    mb[12:16] = b"fdBM"
    mb[16:24] = struct.pack("<II", 500, 0)
    mb[24:28] = struct.pack("<I", idx_or_en if tag == b"  qe" else 0)
    mb[28:48] = struct.pack("<5f", *coeffs_44)
    mb[48:52] = struct.pack("<f", 44100.0)
    mb[52:72] = struct.pack("<5f", *coeffs_48)
    mb[72:76] = struct.pack("<f", 48000.0)
    mb[76:96] = struct.pack("<5f", *coeffs_48)
    mb[96:100] = struct.pack("<f", 96000.0)
    mb[100:120] = struct.pack("<5f", *coeffs_48)

    # 2. Pacchetto Bqdf da 48 byte (56 con header USB 8B)
    bq = (
        b"PteS" + tag + struct.pack("<I", ch) + b"fdqB"
        + struct.pack("<III5f", 0x24, 0, idx_or_en, *coeffs_48)
    )
    return [bytes(mb), bq]

def build_hpf_packets(ch: int, enabled: bool, freq: float) -> list[bytes]:
    c44 = biquad_hpf(freq, fs=44100.0) if enabled else (1.0, 0.0, 0.0, 0.0, 0.0)
    c48 = biquad_hpf(freq, fs=48000.0) if enabled else (1.0, 0.0, 0.0, 0.0, 0.0)
    return _build_mbdf_and_bqdf(b"tlif", ch, 1 if enabled else 0, c44, c48)

def build_eq_band_packets(ch: int, band: int, enabled: bool, freq: float, gain_db: float, q: float) -> list[bytes]:
    c44 = biquad_peaking(freq, gain_db, q, fs=44100.0) if enabled else (1.0, 0.0, 0.0, 0.0, 0.0)
    c48 = biquad_peaking(freq, gain_db, q, fs=48000.0) if enabled else (1.0, 0.0, 0.0, 0.0, 0.0)
    return _build_mbdf_and_bqdf(b"  qe", ch, band, c44, c48)

def build_comp_payload(ch: int, enabled: bool, thresh_db: float, ratio: float, attack_ms: float, release_ms: float, makeup_db: float) -> bytes:
    att_c = 1.0 - math.exp(-1.0 / max(1.0, (attack_ms / 1000.0) * FS))
    rel_c = 1.0 - math.exp(-1.0 / max(1.0, (release_ms / 1000.0) * FS))
    makeup_lin = 10.0 ** (makeup_db / 20.0)
    return (
        b"PteS" + b"pmoc" + struct.pack("<I", ch) + b"txpc"
        + struct.pack("<IIfIIII6fII",
            0x40, 0, 1.0, 0, 0, 0, 0,
            att_c, rel_c, 0.8462, float(ratio), float(thresh_db), makeup_lin,
            1 if enabled else 0, 0
        )
    )

def build_gate_payload(ch: int, enabled: bool, thresh_db: float, range_db: float, release_ms: float) -> bytes:
    th_lin = 10.0 ** (thresh_db / 20.0)
    rng_lin = 10.0 ** (range_db / 20.0)
    rel_c = math.exp(-1.0 / max(1.0, (release_ms / 1000.0) * FS))
    return (
        b"PteS" + b"etag" + struct.pack("<I", ch) + b"etag"
        + struct.pack("<IIffI8fIII",
            0x48, 0, 0.0039, 1.9883, 0, -0.9922, -0.0039,
            th_lin, 1000.0, 0.0140, rng_lin, rel_c, 0.9991,
            0 if enabled else 1, 1, 0
        )
    )

def build_limiter_payload(ch: int, enabled: bool, thresh_db: float) -> bytes:
    # 0 = Limiter Attivo, 1 = Bypass; thresh_lin = 10 ** (-thresh_db / 20)
    thresh_lin = max(1.0, min(16.0, 10.0 ** (-float(thresh_db) / 20.0)))
    return (
        b"PteS" + b" mil" + struct.pack("<I", ch) + b" mil"
        + struct.pack("<IIff", 0x18, 0, 0 if enabled else 1, thresh_lin)
        + struct.pack("<f", 0.9997)
    )

def build_reverb_payload(enabled: bool, rev_type: int, decay: float, predelay_ms: float, hpf_freq: float) -> bytes:
    b0, na1, b1, na2, b2 = biquad_hpf(hpf_freq, fs=FS)
    predelay_s = max(0.0, min(0.25, float(predelay_ms) / 1000.0))
    decay_val = max(0.10, min(0.98, float(decay)))
    return (
        b"PteS" + b"\xca\x00\x00\x00" + struct.pack("<I", 0) + b"bvrv"
        + struct.pack("<IIIfI3f5f",
            0x38, 0, 1 if enabled else 0, 1.0, int(rev_type),
            predelay_s, decay_val, float(hpf_freq),
            b0, na1, b1, na2, b2
        )
    )
