import json, sys, numpy as np
name = sys.argv[1]
d = np.loadtxt(f'captures/{name}.csv', delimiter=',', skiprows=1); t, a, b = d.T
fs = json.load(open(f'captures/{name}.json'))['fs_Sa_s']
g = a > 0.5 * (np.percentile(a, 2) + np.percentile(a, 98))
s = b[g]
print(f'gate {g.sum()/fs*1e6:.0f} us | CH2 burst p-p {s.max()-s.min():.3f} V (A ~ {(s.max()-s.min())/3.3:.2f})')
x = (s - s.mean()) * np.hanning(len(s)); X = np.abs(np.fft.rfft(x, 1 << 16)); f = np.fft.rfftfreq(1 << 16, 1 / fs)
m = (f > 30e3) & (f < 600e3); db = 20 * np.log10(X / X[m].max())
band = f[m & (db > -10) & (f > 50e3)]
print(f'in-band peak {f[m][np.argmax(X[m])]/1e3:.0f} kHz | -10 dB band {band.min()/1e3:.0f}-{band.max()/1e3:.0f} kHz')
# instantaneous frequency from zero crossings over the burst
z = np.where(np.diff(np.sign(s - s.mean())) > 0)[0]
if len(z) > 10:
    per = np.diff(z) / fs; fi = 1 / per; n = len(fi)
    q = lambda lo, hi: np.median(fi[int(lo*n):int(hi*n)]) / 1e3
    print(f'inst. freq: start ~{q(0.05,0.15):.0f} kHz, middle ~{q(0.45,0.55):.0f} kHz, end ~{q(0.85,0.95):.0f} kHz')
