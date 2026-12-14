"""
Compares the oscilloscope captures (paper/bench/captures/*.csv, Scientech 402 /
Siglent SDS1000 over USB) with the firmware model, and writes bench_metrics.txt.
"""
import json
import os

import numpy as np
from scipy.signal import stft, hilbert

import firmware_model as fw

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", "bench", "captures")
FS_DAC = float(fw.FS)
log = []

PRESETS = {
    "p0_lfm_narrow_2ms":   ("LFM 100-150 kHz, 2 ms", lambda: fw.lfm(100e3, 150e3, 2e-3, 1.0), 1.0),
    "p1_lfm_wide_2ms":     ("LFM 100-500 kHz, 2 ms", lambda: fw.lfm(100e3, 500e3, 2e-3, 1.0), 1.0),
    "p2_exp_wide_2ms":     ("Exponential 100-500 kHz, 2 ms", lambda: fw.exp_sweep(100e3, 500e3, 2e-3, 1.0), 1.0),
    "p3_barker_2ms":       ("Barker-13, 100 kHz, 2 ms", lambda: fw.barker13(100e3, 2e-3, 1.0), 1.0),
    "p3_barker_2ms_rep":   ("Barker-13 (repeat)", lambda: fw.barker13(100e3, 2e-3, 1.0), 1.0),
    "p4_lfm_wide_5ms":     ("LFM 100-500 kHz, 5 ms", lambda: fw.lfm(100e3, 500e3, 5e-3, 1.0), 1.0),
    "p5_lfm_wide_2ms_A05": ("LFM 100-500 kHz, 2 ms, A=0.5", lambda: fw.lfm(100e3, 500e3, 2e-3, 0.5), 0.5),
    "p6_lfm_wide_2ms_A01": ("LFM 100-500 kHz, 2 ms, A=0.1", lambda: fw.lfm(100e3, 500e3, 2e-3, 0.1), 0.1),
}


def load(name):
    d = np.loadtxt(os.path.join(CAP, name + ".csv"), delimiter=",", skiprows=1)
    fs = json.load(open(os.path.join(CAP, name + ".json")))["fs_Sa_s"]
    t, a, b = d.T
    return t, a, b, fs


def gated(name):
    t, a, b, fs = load(name)
    g = a > 1.6
    i0 = np.argmax(g)
    return b, i0, int(g.sum()), fs


def model_at(dac, fs_scope, n):
    """ZOH reconstruction of the DAC codes, sampled at the scope rate, AC (V)."""
    v = dac.astype(float) / 4095 * 3.3
    idx = np.floor(np.arange(n) / fs_scope * FS_DAC).astype(int)
    out = np.where(idx < len(v), v[np.minimum(idx, len(v) - 1)], v.mean())
    return out - v.mean()


def align_corr(meas, ref):
    """Best lag (within +-40 samples) and normalised correlation."""
    best = (-2, 0)
    for lag in range(-40, 41):
        if lag >= 0:
            x, y = meas[lag:lag + len(ref)], ref[:len(meas) - lag]
        else:
            x, y = meas[:len(ref) + lag], ref[-lag:]
        n = min(len(x), len(y))
        r = np.corrcoef(x[:n], y[:n])[0, 1]
        if r > best[0]:
            best = (r, lag)
    return best


log.append("Waveform agreement, measured DAC pin vs firmware model (ZOH), gated by PB0:")
log.append(f"{'capture':<34}{'gate (us)':>10}{'N/fs (us)':>10}{'corr':>8}{'Vpp meas':>10}{'Vpp model':>10}")
for name, (desc, gen, A) in PRESETS.items():
    b, i0, ng, fs = gated(name)
    dac = gen()
    seg = b[i0 - 20:i0 + ng + 20]
    seg = seg - np.mean(b[i0:i0 + ng])
    ref = model_at(dac, fs, ng + 40)
    ref = np.concatenate([np.zeros(20), ref[:ng + 20]])
    r, lag = align_corr(seg, ref)
    vpp_m = np.ptp(b[i0:i0 + ng])
    vpp_r = np.ptp(dac.astype(float) / 4095 * 3.3)
    log.append(f"{desc:<34}{ng/fs*1e6:10.1f}{len(dac)/FS_DAC*1e6:10.1f}{r:8.3f}{vpp_m:10.2f}{vpp_r:10.2f}")

# ---- sample rate from the Barker carrier (phase slope over the pulse) ----
for name in ("p3_barker_2ms", "p3_barker_2ms_rep"):
    b, i0, ng, fs = gated(name)
    s = b[i0 + 50:i0 + ng - 50]
    s = s - s.mean()
    tt = np.arange(len(s)) / fs
    z = hilbert(s) * np.exp(-2j * np.pi * 100e3 * tt)
    ph = np.unwrap(np.angle(z))
    # remove the pi phase flips: work with doubled phase (BPSK -> 2x angle)
    ph2 = np.unwrap(np.angle(z ** 2)) / 2
    slope = np.polyfit(tt, ph2, 1)[0] / (2 * np.pi)
    f_meas = 100e3 + slope
    log.append(f"{name}: carrier {f_meas:.1f} Hz -> fs_meas = {FS_DAC * f_meas / 100e3:.0f} Sa/s "
               f"({(f_meas/100e3 - 1)*1e6:+.0f} ppm; includes scope timebase error)")

# ---- sweep law from STFT ridge ----
log.append("\nSweep law (STFT ridge, kHz) measured vs theory:")
for name, law in (("p1_lfm_wide_2ms", lambda x: 100 + 400 * x),
                  ("p2_exp_wide_2ms", lambda x: 100 * 5 ** x),
                  ("p4_lfm_wide_5ms", lambda x: 100 + 400 * x),
                  ("p0_lfm_narrow_2ms", lambda x: 100 + 50 * x)):
    b, i0, ng, fs = gated(name)
    s = b[i0:i0 + ng] - b[i0:i0 + ng].mean()
    T = ng / fs
    f, tt, Z = stft(s, fs, nperseg=256, noverlap=192, nfft=8192)
    m = (f > 50e3) & (f < min(600e3, fs / 2))
    fr = f[m][np.argmax(np.abs(Z[m]), axis=0)] / 1e3
    xs = np.linspace(0.1, 0.9, 17)
    err = [fr[np.argmin(abs(tt / T - x))] - law(x) for x in xs]
    log.append(f"  {name:<20} RMS error {np.sqrt(np.mean(np.square(err))):.2f} kHz, max {np.max(np.abs(err)):.2f} kHz "
               f"(bin {fs/8192/1e3:.2f} kHz)")

# ---- amplitude loss vs frequency for three amplitudes (slew limit) ----
log.append("\nEnvelope loss vs sweep frequency (measured / ideal Hamming envelope, dB):")
log.append("  f (kHz)   A=1.0   A=0.5   A=0.1   ZOH")
rows = {}
for name, A in (("p1_lfm_wide_2ms", 1.0), ("p5_lfm_wide_2ms_A05", 0.5), ("p6_lfm_wide_2ms_A01", 0.1)):
    b, i0, ng, fs = gated(name)
    s = b[i0:i0 + ng] - b[i0:i0 + ng].mean()
    e = np.abs(hilbert(s))
    w = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(ng) / (ng - 1))
    out = []
    for x in np.linspace(0.15, 0.85, 8):
        i = int(x * ng)
        sl = slice(i - 250, i + 250)
        out.append(20 * np.log10(np.median(e[sl]) / np.median(1.65 * A * w[sl])))
    rows[A] = out
for k, x in enumerate(np.linspace(0.15, 0.85, 8)):
    f = 100 + 400 * x
    log.append(f"  {f:6.0f}  {rows[1.0][k]:6.2f}  {rows[0.5][k]:6.2f}  {rows[0.1][k]:6.2f}  "
               f"{20*np.log10(np.sinc(f*1e3/FS_DAC)):5.2f}")
np.save(os.path.join(HERE, "slew_rows.npy"), np.array([rows[1.0], rows[0.5], rows[0.1]]))

# ---- heartbeat ----
t, a, b, fs = load("hb_pb1_100us")
g = a > 1.6
for nm, m in (("inside", g), ("outside", ~g)):
    hi = (b[m] > 1.6).astype(int)
    log.append(f"PB1 heartbeat {nm} gate: {np.abs(np.diff(hi)).sum()} transitions over {m.sum()/fs*1e3:.2f} ms")

with open(os.path.join(HERE, "bench_metrics.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(log) + "\n")
print("\n".join(log))
