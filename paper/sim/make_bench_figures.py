"""
Figures from the oscilloscope captures of the revised firmware (bench presets).
Outputs: paper/figures/fig_meas_time.pdf, fig_meas_spec.pdf
"""
import json
import os

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.signal import hilbert

import firmware_model as fw

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", "bench", "captures")
FIG = os.path.join(HERE, "..", "figures")
FS_DAC = float(fw.FS)
MC = ["#0072BD", "#D95319", "#EDB120", "#7E2F8E", "#77AC30"]
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8,
    "legend.fontsize": 6.5, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.grid": True,
    "grid.color": "#d9d9d9", "grid.linewidth": 0.5, "axes.linewidth": 0.6, "lines.linewidth": 0.8,
    "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02, "pdf.fonttype": 42,
})
COL = 3.5


def load(name):
    d = np.loadtxt(os.path.join(CAP, name + ".csv"), delimiter=",", skiprows=1)
    fs = json.load(open(os.path.join(CAP, name + ".json")))["fs_Sa_s"]
    t, a, b = d.T
    return t, a, b, fs


def model_at(dac, fs_scope, n):
    v = dac.astype(float) / 4095 * 3.3
    idx = np.floor(np.arange(n) / fs_scope * FS_DAC).astype(int)
    out = v[np.minimum(idx, len(v) - 1)]
    return out - v.mean()


def spec(x, fs, nfft=1 << 16):
    x = (x - x.mean()) * np.hanning(len(x))
    X = np.abs(np.fft.rfft(x, nfft))
    return np.fft.rfftfreq(nfft, 1 / fs), 20 * np.log10(X / X.max() + 1e-12)



def top_legend(ax, ncol):
    """Legend above the axes, right-aligned, so it never covers a trace."""
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=ncol, frameon=False,
              fontsize=6.5, borderaxespad=0.1, handlelength=1.6, columnspacing=0.7,
              handletextpad=0.4)

# ---------------------------------------------------------------- Fig: time
fig, axs = plt.subplots(3, 1, figsize=(COL, 3.55))
# (a) full wide-LFM burst with PB0 gate and ideal Hamming envelope
t, a, b, fs = load("p1_lfm_wide_2ms")
g = a > 1.6
i0 = np.argmax(g); ng = g.sum()
tm = (np.arange(len(b)) - i0) / fs * 1e3
ax = axs[0]
ax.plot(tm, a, color="0.45", lw=0.7, label="PB0 gate (CH1)")
ax.plot(tm, b - b[g].mean(), color=MC[0], lw=0.25, label="DAC pin (CH2)")
w = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(ng) / (ng - 1))
ax.plot(tm[i0:i0 + ng], 1.65 * w, "--", color=MC[1], lw=0.8, label="ideal env.")
ax.set_xlim(-0.2, 2.3); ax.set_ylim(-2, 2.6)
ax.set_ylabel("V"); ax.set_xlabel("Time (ms)", labelpad=1)
ax.set_title("(a)", loc="left", pad=2)
top_legend(ax, 3)

# (b) zoom: measured vs model, narrow LFM
t, a, b, fs = load("p0_lfm_narrow_2ms")
g = a > 1.6; i0 = np.argmax(g); ng = g.sum()
seg = b[i0:i0 + ng] - b[i0:i0 + ng].mean()
ref = model_at(fw.lfm(100e3, 150e3, 2e-3, 1.0), fs, ng)
best = max(range(-20, 21), key=lambda L: np.dot(np.roll(ref, L), seg))
ref = np.roll(ref, best)
z0 = int(0.95e-3 * fs); z1 = z0 + int(40e-6 * fs)
tz = np.arange(z0, z1) / fs * 1e6
ax = axs[1]
ax.plot(tz, seg[z0:z1], color=MC[0], lw=0.9, label="measured")
ax.plot(tz, ref[z0:z1], "--", color=MC[1], lw=0.9, label="firmware model (ZOH)")
ax.set_ylabel("V"); ax.set_xlabel(r"Time from gate rise ($\mu$s)", labelpad=1)
ax.set_title("(b)", loc="left", pad=2)
top_legend(ax, 2)

# (c) Barker: demodulated carrier phase vs the code
t, a, b, fs = load("p3_barker_2ms")
g = a > 1.6; i0 = np.argmax(g); ng = g.sum()
s = b[i0:i0 + ng] - b[i0:i0 + ng].mean()
tt = np.arange(ng) / fs
bb = hilbert(s) * np.exp(-2j * np.pi * 100e3 * tt)
k = 200
bbs = np.convolve(bb, np.ones(k) / k, mode="same")
ph = np.angle(bbs * np.conj(bbs[int(0.04 * ng)]))
ax = axs[2]
ax.plot(tt * 1e3, np.cos(ph), color=MC[0], lw=0.9, label="measured (demod.)")
code = np.repeat(fw.BARKER13, ng // 13 + 1)[:ng]
ax.step(tt * 1e3, code * 1.0, "--", color=MC[1], lw=0.8, where="post", label="Barker-13 code")
ax.set_ylim(-1.3, 1.3); ax.set_yticks([-1, 0, 1])
ax.set_ylabel(r"cos $\Delta\phi$"); ax.set_xlabel("Time (ms)", labelpad=1)
ax.set_title("(c)", loc="left", pad=2)
top_legend(ax, 2)
fig.tight_layout(h_pad=0.5)
fig.savefig(os.path.join(FIG, "fig_meas_time.pdf"))
plt.close(fig)

# ---------------------------------------------------------- Fig: spectra + slew
fig, axs = plt.subplots(2, 1, figsize=(COL, 3.0), gridspec_kw=dict(height_ratios=[1.25, 1]))
ax = axs[0]
cases = [("p0_lfm_narrow_2ms", fw.lfm(100e3, 150e3, 2e-3, 1.0), "LFM 100–150 kHz", MC[0]),
         ("p6_lfm_wide_2ms_A01", fw.lfm(100e3, 500e3, 2e-3, 0.1), "LFM 100–500 kHz, $A$=0.1", MC[4]),
         ("p3_barker_2ms", fw.barker13(100e3, 2e-3, 1.0), "Barker-13", MC[3])]
for name, dac, lab, c in cases:
    t, a, b, fs = load(name)
    g = a > 1.6
    f, S = spec(b[g], fs)
    fm, Sm = spec(model_at(dac, fs, g.sum()), fs)
    ax.plot(f / 1e3, S, color=c, lw=0.7, label=lab)
    ax.plot(fm / 1e3, Sm, "--", color="k", lw=0.45)
ax.plot([], [], "--", color="k", lw=0.45, label="model")
ax.set_xlim(0, 700); ax.set_ylim(-55, 5); ax.set_yticks(np.arange(-50, 1, 10))
ax.set_xlabel("Frequency (kHz)", labelpad=1); ax.set_ylabel("dB")
ax.set_title("(a)", loc="left", pad=2)
top_legend(ax, 2)

rows = np.load(os.path.join(HERE, "slew_rows.npy"))
fx = 100 + 400 * np.linspace(0.15, 0.85, 8)
ax = axs[1]
for r, A, c in zip(rows, (1.0, 0.5, 0.1), (MC[1], MC[2], MC[4])):
    ax.plot(fx, r, "o-", ms=2.5, color=c, label=f"A = {A}")
ff = np.linspace(150, 460, 100)
ax.plot(ff, 20 * np.log10(np.sinc(ff * 1e3 / FS_DAC)), "--", color="k", lw=0.7, label="ZOH theory")
ax.set_xlabel("Instantaneous sweep frequency (kHz)", labelpad=1); ax.set_ylabel("Envelope error (dB)")
ax.set_ylim(-8.5, 0.5)
ax.set_title("(b)", loc="left", pad=2)
top_legend(ax, 4)
fig.tight_layout(h_pad=0.5)
fig.savefig(os.path.join(FIG, "fig_meas_spec.pdf"))
plt.close(fig)
print("figures written")
