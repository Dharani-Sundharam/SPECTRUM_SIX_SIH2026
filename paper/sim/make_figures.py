"""
Generates every simulated figure and metric used in the paper.
Run from anywhere:  python paper/sim/make_figures.py
Outputs: paper/figures/*.pdf, paper/figures/photo_*.jpg, paper/sim/metrics.txt
"""
import os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.signal import spectrogram, correlate
from PIL import Image

import firmware_model as fw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FIG = os.path.join(HERE, "..", "figures")
os.makedirs(FIG, exist_ok=True)

# ---------- MATLAB-like look ----------
MC = ["#0072BD", "#D95319", "#EDB120", "#7E2F8E", "#77AC30"]
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 8,
    "axes.labelsize": 8, "legend.fontsize": 7, "xtick.labelsize": 7,
    "ytick.labelsize": 7, "axes.grid": True, "grid.color": "#d9d9d9",
    "grid.linewidth": 0.5, "axes.linewidth": 0.6, "lines.linewidth": 0.8,
    "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True,
    "ytick.right": True, "axes.prop_cycle": matplotlib.cycler(color=MC),
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02, "pdf.fonttype": 42,
})
COL = 3.5      # IEEE single column width (in)
FS = float(fw.FS)
log = []


def db(x, ref=None):
    x = np.abs(x)
    return 20 * np.log10(x / (ref if ref is not None else x.max()) + 1e-12)


def spectrum(sig, fs, nfft=1 << 16):
    X = np.fft.rfft(sig, nfft)
    return np.fft.rfftfreq(nfft, 1 / fs), db(X)


# Nominal operating points used throughout
T_NOM, A_NOM = 2.0e-3, 1.0
narrow = fw.lfm(100e3, 150e3, T_NOM, A_NOM)        # POT1 at minimum
wide = fw.lfm(100e3, 500e3, T_NOM, A_NOM)          # POT1 at maximum
hfm = fw.exp_sweep(100e3, 500e3, T_NOM, A_NOM)     # exponential (geometric) sweep
bark = fw.barker13(100e3, T_NOM, A_NOM)            # revised: ramped rectangular envelope
bark_old = fw.barker13_hamming(100e3, T_NOM, A_NOM)  # earlier build (scope captures)

log.append(f"fs_actual = {FS:.1f} Hz  (target 1.25 MHz, error {(FS-1.25e6)/1.25e6*100:+.3f} %)")
log.append(f"Buffer = {fw.CHIRP_BUFFER_LEN} x uint16 = {fw.CHIRP_BUFFER_LEN*2} B, "
           f"max on-air duration = {fw.CHIRP_BUFFER_LEN/FS*1e3:.3f} ms")
log.append(f"Samples/cycle at 500 kHz = {FS/500e3:.2f}")
log.append(f"ZOH droop at 500 kHz = {20*np.log10(np.sinc(500e3/FS)):.2f} dB")
log.append(f"DMA bus load: {FS/1e6:.3f} M half-word transfers/s")

# =====================================================================
# Fig. 2 : time-domain waveforms of the three modes (sim of PA4 pin)
# =====================================================================
fig, axs = plt.subplots(3, 1, figsize=(COL, 2.7), sharex=True)
for ax, sig, name in zip(axs, [wide, hfm, bark],
                         ["(a) LFM 100-500 kHz", "(b) Exponential 100-500 kHz",
                          "(c) Barker-13 BPSK (ramped rect.), 100 kHz"]):
    t = np.arange(len(sig)) / FS * 1e3
    ax.plot(t, sig.astype(float) / 4095 * 3.3, lw=0.35)
    ax.set_ylabel("PA4 (V)")
    ax.set_title(name, loc="left", pad=2)
    ax.set_ylim(0, 3.3)
axs[-1].set_xlabel("Time (ms)")
fig.tight_layout(h_pad=0.4)
fig.savefig(os.path.join(FIG, "fig_time_modes.pdf"))
plt.close(fig)

# =====================================================================
# Fig. 3 : spectrograms LFM vs exponential (instantaneous frequency law)
# =====================================================================
fig, axs = plt.subplots(1, 2, figsize=(COL, 1.8), sharey=True)
for ax, sig, name in zip(axs, [wide, hfm], ["(a) LFM", "(b) Exponential"]):
    f, tt, S = spectrogram(fw.ac(sig), FS, window="hann", nperseg=128, noverlap=112)
    ax.pcolormesh(tt * 1e3, f / 1e3, 10 * np.log10(S / S.max() + 1e-9),
                  vmin=-50, vmax=0, cmap="parula" if "parula" in plt.colormaps() else "viridis",
                  shading="auto", rasterized=True)
    ax.set_title(name, pad=2)
    ax.set_xlabel("Time (ms)")
    ax.set_ylim(0, 626)
    ax.grid(False)
axs[0].set_ylabel("Frequency (kHz)")
fig.tight_layout(w_pad=0.3)
fig.savefig(os.path.join(FIG, "fig_spectrogram.pdf"), dpi=300)
plt.close(fig)

# =====================================================================
# Fig. 4 : simulated spectra on the same axes as the scope FFT
#          (0-250 kHz, 25 kHz/div, 10 dB/div)
# =====================================================================
T_SCOPE = 1.2e-3   # burst length seen in Fig. photo (approx.)
cases = [("(a) LFM, POT1 min (100-150 kHz)", fw.lfm(100e3, 150e3, T_SCOPE, 1.0)),
         ("(b) LFM, POT1 max (100-500 kHz)", fw.lfm(100e3, 500e3, T_SCOPE, 1.0)),
         ("(c) Barker-13 (Hamming build), 100 kHz", fw.barker13_hamming(100e3, T_SCOPE, 1.0))]
fig, axs = plt.subplots(3, 1, figsize=(COL, 3.6), sharex=True)
for ax, (name, sig) in zip(axs, cases):
    f, S = spectrum(fw.ac(sig), FS)
    ax.plot(f / 1e3, S)
    ax.axvline(145, color="k", ls=":", lw=0.6)
    ax.set_ylim(-60, 3)
    ax.set_yticks(np.arange(-60, 1, 10))
    ax.set_ylabel("|X| (dB)")
    ax.set_title(name, loc="left", pad=2)
axs[-1].set_xlim(0, 250)
axs[-1].set_xticks(np.arange(0, 251, 25))
axs[-1].set_xlabel("Frequency (kHz)")
fig.tight_layout(h_pad=0.4)
fig.savefig(os.path.join(FIG, "fig_spec_compare.pdf"))
plt.close(fig)

for name, sig in cases:
    f, S = spectrum(fw.ac(sig), FS)
    band = f[S > -10]
    log.append(f"{name}: -10 dB occupancy {band.min()/1e3:.1f}-{band.max()/1e3:.1f} kHz, "
               f"peak at {f[np.argmax(S)]/1e3:.1f} kHz")

# =====================================================================
# Fig. 5 : bare-DAC (ZOH) wideband spectrum showing images near fs
# =====================================================================
z, fz = fw.zoh(wide, up=20)
z = z - z.mean()
f, S = spectrum(z, fz, nfft=1 << 20)
# Equal-component unity-gain Sallen-Key (R = 2.7 kOhm, C = 100 pF):
# H(s) = 1 / (1 + sRC)^2  ->  |H| = 1 / (1 + (f/fc)^2),  Q = 0.5
R_SK, C_SK = 2.7e3, 100e-12
FC_SK = 1 / (2 * np.pi * R_SK * C_SK)
H_SK = 20 * np.log10(1 / (1 + (f / FC_SK) ** 2))
S_f = S + H_SK
S_f -= S_f[(f > 50e3) & (f < 600e3)].max()
fig, ax = plt.subplots(figsize=(COL, 1.9))
ax.plot(f / 1e3, S, lw=0.5, label="raw DAC (ZOH)")
ax.plot(f / 1e3, S_f, lw=0.6, color=MC[3], label="after Sallen-Key LPF")
ax.legend(loc="lower left", fontsize=6, frameon=True, framealpha=1, edgecolor="#999",
          bbox_to_anchor=(0.0, 0.12))
for x, lab in [(FS / 2e3, r"$f_s/2$"), (FS / 1e3, r"$f_s$")]:
    ax.axvline(x, color="k", ls="--", lw=0.6)
    ax.text(x + 8, -8, lab, fontsize=7)
ax.axvspan(100, 500, color=MC[4], alpha=0.12, lw=0)
ax.axvspan(FS / 1e3 - 500, FS / 1e3 - 100, color=MC[1], alpha=0.12, lw=0)
ax.text(300, -75, "baseband", ha="center", fontsize=7)
ax.text(FS / 1e3 - 300, -75, "1st image", ha="center", fontsize=7)
ax.set_xlim(0, 1250)
ax.set_xticks(np.arange(0, 1251, 125))
ax.set_ylim(-80, 3)
ax.set_xlabel("Frequency (kHz)")
ax.set_ylabel("|X| (dB)")
fig.tight_layout()
fig.savefig(os.path.join(FIG, "fig_zoh_images.pdf"))
plt.close(fig)

img_lvl = S[(f > (FS - 500e3)) & (f < (FS - 100e3))].mean() - S[(f > 100e3) & (f < 500e3)].mean()
log.append(f"ZOH: mean image band level relative to baseband = {img_lvl:.1f} dB")
img_lvl_f = S_f[(f > (FS - 500e3)) & (f < (FS - 100e3))].mean() - S_f[(f > 100e3) & (f < 500e3)].mean()
hsk = lambda x: 20 * np.log10(1 / (1 + (x / FC_SK) ** 2))
log.append(f"Sallen-Key: fc = {FC_SK/1e3:.1f} kHz, Q = 0.5; |H| at 100 kHz {hsk(100e3):.2f} dB, "
           f"500 kHz {hsk(500e3):.2f} dB, 754 kHz {hsk(FS-500e3):.2f} dB, fs {hsk(FS):.2f} dB, "
           f"2fs {hsk(2*FS):.2f} dB")
log.append(f"Sallen-Key: in-band tilt 100->500 kHz = {hsk(500e3)-hsk(100e3):.2f} dB; "
           f"mean image level after filter = {img_lvl_f:.1f} dB (vs {img_lvl:.1f} dB raw)")


# =====================================================================
# Fig. 6 + Table : matched-filter (pulse-compression) output
# =====================================================================
def analytic_unwindowed(kind, N):
    n = np.arange(N)
    t = n / FS
    T = N / FS
    if kind == "lfm":
        return np.cos(2 * np.pi * (100e3 * t + 0.5 * (400e3 / T) * t * t))
    if kind == "exp":
        r = 5.0
        return np.cos(2 * np.pi * 100e3 * T / np.log(r) * (r ** (t / T) - 1))
    spc = N // 13
    chip = np.minimum(n // spc, 12)
    return np.cos(2 * np.pi * 100e3 * t + np.where(fw.BARKER13[chip] < 0, np.pi, 0))


def mf_metrics(x):
    x = x - x.mean()
    r = np.abs(correlate(x, x, mode="full"))
    # envelope via analytic signal to avoid carrier ripple
    from scipy.signal import hilbert
    r = np.abs(hilbert(correlate(x, x, mode="full")))
    r = r / r.max()
    c = np.argmax(r)
    # -3 dB main-lobe width
    half = r >= 10 ** (-3 / 20)
    lo = c
    while lo > 0 and half[lo - 1]:
        lo -= 1
    hi = c
    while hi < len(r) - 1 and half[hi + 1]:
        hi += 1
    w3 = (hi - lo + 1) / FS
    # first nulls -> sidelobe region
    l = c
    while l > 0 and r[l - 1] < r[l]:
        l -= 1
    h = c
    while h < len(r) - 1 and r[h + 1] < r[h]:
        h += 1
    side = np.concatenate([r[:l], r[h + 1:]])
    pslr = 20 * np.log10(side.max())
    islr = 10 * np.log10(np.sum(side ** 2) / np.sum(r[l:h + 1] ** 2))
    return r, c, w3, pslr, islr


N = fw.CHIRP_BUFFER_LEN
rows = []
fig, axs = plt.subplots(3, 1, figsize=(COL, 3.6))
for ax, (kind, sig, name) in zip(axs, [("lfm", wide, "(a) LFM"), ("exp", hfm, "(b) Exponential"),
                                       ("bpsk", bark, "(c) Barker-13")]):
    r_w, c_w, w3w, pw, iw = mf_metrics(fw.ac(sig))
    r_r, c_r, w3r, pr, ir = mf_metrics(analytic_unwindowed(kind, len(sig)))
    lag_w = (np.arange(len(r_w)) - c_w) / FS * 1e6
    lag_r = (np.arange(len(r_r)) - c_r) / FS * 1e6
    ax.plot(lag_r, db(r_r), color=MC[1], lw=0.5, label="rectangular")
    ax.plot(lag_w, db(r_w), color=MC[0], lw=0.7, label="firmware window")
    ax.set_ylim(-60, 3)
    ax.set_xlim(*((-2000, 2000) if kind == "bpsk" else (-200, 200)))
    ax.set_ylabel("MF out (dB)")
    ax.set_title(name, loc="left", pad=2)
    rows.append((name[4:], w3r * 1e6, pr, ir, w3w * 1e6, pw, iw))
r_o, c_o, w3o, po, io = mf_metrics(fw.ac(bark_old))
rows.append(("Barker-13 (old Hamming build)", np.nan, np.nan, np.nan, w3o * 1e6, po, io))
axs[0].legend(loc="upper left", frameon=True, framealpha=1, edgecolor="#999", fontsize=6, handlelength=1.2)
for ax in axs:
    ax.set_xlabel(r"Delay ($\mu$s)", labelpad=1)
fig.tight_layout(h_pad=0.4)
fig.savefig(os.path.join(FIG, "fig_matched_filter.pdf"))
plt.close(fig)

c_sound = 1500.0
log.append("\nMatched filter (T = 2.0 ms, c = 1500 m/s):")
log.append("waveform | rect: w3dB(us) PSLR ISLR | firmware window: w3dB(us) PSLR ISLR | range res (cm, firmware)")
for r in rows:
    log.append(f"{r[0]:<30}| {r[1]:7.2f} {r[2]:6.1f} {r[3]:6.1f} | {r[4]:7.2f} {r[5]:6.1f} {r[6]:6.1f} | "
               f"{c_sound*r[4]*1e-6/2*100:5.2f}")

# =====================================================================
# Fig. 7 : Doppler tolerance  (time-scale model s((1+eta)t), eta = 2v/c)
# =====================================================================
def model(kind, t, T):
    if kind == "bpsk":
        w = np.ones_like(t)                       # revised firmware: rectangular
    else:
        w = 0.54 - 0.46 * np.cos(2 * np.pi * t / T)
    w[(t < 0) | (t > T)] = 0
    if kind == "lfm":
        ph = 2 * np.pi * (100e3 * t + 0.5 * (400e3 / T) * t * t)
    elif kind == "exp":
        ph = 2 * np.pi * 100e3 * T / np.log(5) * (5 ** (t / T) - 1)
    elif kind == "hfm":
        # true hyperbolic FM (linear period), 100 -> 500 kHz: NOT in firmware
        f0, f1 = 100e3, 500e3
        kk = (f1 - f0) / (f1 * T)
        ph = -2 * np.pi * f0 / kk * np.log(np.clip(1 - kk * t, 1e-9, None))
    else:
        chip = np.clip((t / (T / 13)).astype(int), 0, 12)
        ph = 2 * np.pi * 100e3 * t + np.where(fw.BARKER13[chip] < 0, np.pi, 0)
    return w * np.exp(1j * ph)


T = T_NOM
fs_hi = 4 * FS
t = np.arange(int(T * fs_hi * 1.05)) / fs_hi
v = np.linspace(-10, 10, 81)
fig, ax = plt.subplots(figsize=(COL, 1.8))
for kind, name in [("lfm", "LFM"), ("exp", "Exponential"), ("hfm", "true HFM (ref.)"), ("bpsk", "Barker-13")]:
    ref = model(kind, t, T)
    e0 = np.sum(np.abs(ref) ** 2)
    loss = []
    for vi in v:
        eta = 2 * vi / c_sound
        echo = model(kind, t * (1 + eta), T)
        r = np.abs(np.fft.ifft(np.fft.fft(echo, 2 * len(t)) * np.conj(np.fft.fft(ref, 2 * len(t)))))
        loss.append(20 * np.log10(r.max() / e0))
    loss = np.array(loss)
    ax.plot(v, loss, label=name, lw=1.0, ls="--" if kind == "hfm" else "-")
    log.append(f"Doppler loss at |v| = 5 m/s, {name}: {np.interp(5, v, loss):.2f} dB; "
               f"10 m/s: {np.interp(10, v, loss):.2f} dB")
ax.set_xlabel("Radial velocity (m/s)")
ax.set_ylabel("MF peak loss (dB)")
ax.set_ylim(-11, 0.5)
ax.set_xlim(-10, 10)
ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4, fontsize=6, frameon=False,
          borderaxespad=0.1, handlelength=1.8, columnspacing=1.0)
fig.tight_layout()
fig.savefig(os.path.join(FIG, "fig_doppler.pdf"))
plt.close(fig)

# =====================================================================
# Quantisation SNR vs amplitude setting (12-bit DAC)
# =====================================================================
log.append("\nQuantisation SNR (in-band, LFM 100-500 kHz, 2 ms):")
for a in [0.1, 0.25, 0.5, 1.0]:
    q = fw.lfm(100e3, 500e3, T_NOM, a).astype(np.float64)
    Nq = len(q)
    n = np.arange(Nq)
    tt = n.astype(np.float64) / FS
    ideal = 2047.5 + 2047.0 * a * (0.54 - 0.46 * np.cos(2 * np.pi * n / (Nq - 1))) * \
        np.cos(2 * np.pi * (100e3 * tt + 0.5 * (400e3 / T_NOM) * tt * tt))
    err = q - ideal
    err -= err.mean()
    snr = 10 * np.log10(np.var(ideal) / np.var(err))
    log.append(f"  amplitude {a:4.2f}: SQNR = {snr:5.1f} dB (ENOB-equiv {(snr-1.76)/6.02:.1f} bit)")

# =====================================================================
# Crop scope photographs to the screen area
# =====================================================================
photos = {
    "photo_lfm_burst.jpg": ("WhatsApp Image 2026-09-05 at 13.47.45.jpeg", (295, 185, 1430, 830)),
    "photo_fft_wideband.jpg": ("WhatsApp Image 2026-09-05 at 13.47.48.jpeg", (130, 180, 1600, 990)),
    "photo_burst_rect_80us.jpg": ("WhatsApp Image 2026-09-05 at 14.07.46.jpeg", (180, 235, 1365, 880)),
    "photo_burst_rect_200us.jpg": ("WhatsApp Image 2026-09-05 at 14.14.43.jpeg", (190, 285, 1320, 905)),
    "photo_fft_narrow.jpg": ("WhatsApp Image 2026-09-07 at 10.54.52.jpeg", (95, 160, 1100, 725)),
    "photo_fft_wide.jpg": ("WhatsApp Image 2026-09-07 at 10.54.53.jpeg", (125, 155, 1090, 700)),
    "photo_fft_barker.jpg": ("WhatsApp Image 2026-09-07 at 10.55.30.jpeg", (105, 210, 1080, 765)),
}
for out, (src, box) in photos.items():
    im = Image.open(os.path.join(ROOT, src)).convert("RGB").crop(box)
    im.thumbnail((1000, 1000))
    im.save(os.path.join(FIG, out), quality=90)

with open(os.path.join(HERE, "metrics.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(log) + "\n")
print("\n".join(log))
