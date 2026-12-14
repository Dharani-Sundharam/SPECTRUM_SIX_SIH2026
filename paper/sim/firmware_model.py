"""
Arithmetically equivalent model of the SONAR_CHIRP firmware sample generators.

Mirrors, in single precision like the Cortex-M4 FPU (the cosine comes from the same
1024-point interpolated table; NumPy's expf/logf may differ from newlib's in the
last bit, so exponential-sweep codes can occasionally differ by 1 LSB):
  chirp_gen_compute_var()   -> lfm()
  geometric_sweep_compute() -> exp_sweep()          (exponential / geometric FM)
  phase_coded_compute()     -> barker13()           (revised: ramped rectangular envelope)
                               barker13_hamming()   (earlier build: Hamming envelope)
  sensors_read()            -> pots_to_params()
from SONAR_CHIRP/Core/Src/chirp_gen.c and sensors.c.
"""
import numpy as np

F32 = np.float32
TIMER_CLOCK_HZ = 84_000_000
TIM6_ARR = 66
FS = F32(TIMER_CLOCK_HZ) / F32(TIM6_ARR + 1)          # 1 253 731.3 Hz
CHIRP_BUFFER_LEN = 6272                                # revised firmware (was 2508)
BARKER_RAMP_SAMPLES = 16
TWO_PI = F32(6.28318530717958647692)
PI = F32(3.14159265358979)
DAC_VREF = 3.3

# 1024-point cosine table + guard, as in SONAR_CHIRP/Core/Inc/cos_lut.h
COS_LUT_SIZE = 1024
COS_LUT = np.cos(2 * np.pi * np.arange(COS_LUT_SIZE + 1) / COS_LUT_SIZE).astype(F32)


def cos_cycles(c):
    """cos_cycles(): table lookup with linear interpolation, argument in cycles."""
    c = np.asarray(c, dtype=F32)
    frac = (c - np.trunc(c).astype(F32)).astype(F32)
    frac = np.where(frac < 0, frac + F32(1.0), frac).astype(F32)
    x = (frac * F32(COS_LUT_SIZE)).astype(F32)
    i = np.minimum(x.astype(np.uint32), COS_LUT_SIZE - 1)
    fr = (x - i.astype(F32)).astype(F32)
    return (COS_LUT[i] + fr * (COS_LUT[i + 1] - COS_LUT[i])).astype(F32)


BARKER13 = np.array([1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1], dtype=np.int8)


def _clamp(duration_s, amplitude, min_samples, buf_len=CHIRP_BUFFER_LEN):
    """clamp_pulse(): clamp duration BEFORE the sweep rate is computed."""
    d = F32(duration_s)
    d = min(d, F32(buf_len) / FS)
    d = max(d, F32(min_samples) / FS)
    a = F32(min(max(amplitude, 0.1), 1.0))
    n = int(F32(d) * FS)
    n = min(max(n, min_samples), buf_len)
    return F32(d), a, n


def _hamming(n, N):
    return F32(0.54) - F32(0.46) * cos_cycles(n.astype(F32) * (F32(1.0) / F32(N - 1)))


def _to_dac(val):
    val = np.clip(val, 0.0, 4095.0)
    return val.astype(np.uint16)            # (uint16_t) truncation


def lfm(f0, f1, duration_s, amplitude):
    d, a, N = _clamp(duration_s, amplitude, 10)
    k = (F32(f1) - F32(f0)) / d
    dt = F32(1.0) / FS
    n = np.arange(N)
    t = (n.astype(F32) * dt).astype(F32)
    cyc = (t * (F32(f0) + F32(0.5) * k * t)).astype(F32)
    val = F32(2047.5) + F32(2047.0) * a * _hamming(n, N) * cos_cycles(cyc)
    return _to_dac(val)


def exp_sweep(f0, f1, duration_s, amplitude):
    d, a, N = _clamp(duration_s, amplitude, 10)
    dt = F32(1.0) / FS
    ln_ratio = np.log(F32(f1) / F32(f0)).astype(F32)
    cyc_coef = F32(F32(f0) * d) / ln_ratio
    rate = F32(ln_ratio / d)
    n = np.arange(N)
    t = (n.astype(F32) * dt).astype(F32)
    cyc = (cyc_coef * (np.exp((rate * t).astype(F32)) - F32(1.0))).astype(F32)
    val = F32(2047.5) + F32(2047.0) * a * _hamming(n, N) * cos_cycles(cyc)
    return _to_dac(val)


def _barker_phase(f0, N):
    dt = F32(1.0) / FS
    n = np.arange(N)
    t = (n.astype(F32) * dt).astype(F32)
    spc = N // 13
    chip = np.minimum(n // spc, 12)
    cyc = (F32(f0) * t).astype(F32)
    return n, (cyc + np.where(BARKER13[chip] == -1, F32(0.5), F32(0.0))).astype(F32)


def barker13(f0, duration_s, amplitude):
    """Revised firmware: rectangular envelope with raised-cosine end ramps."""
    R = BARKER_RAMP_SAMPLES
    d, a, N = _clamp(duration_s, amplitude, 2 * R + 13)
    n, phase = _barker_phase(f0, N)
    env = np.ones(N, dtype=F32)
    env[:R] = F32(0.5) - F32(0.5) * cos_cycles(F32(0.5) * n[:R].astype(F32) / F32(R))
    tail = n >= N - R
    env[tail] = F32(0.5) - F32(0.5) * cos_cycles(F32(0.5) * (N - 1 - n[tail]).astype(F32) / F32(R))
    val = F32(2047.5) + F32(2047.0) * a * env * cos_cycles(phase)
    return _to_dac(val)


def barker13_hamming(f0, duration_s, amplitude):
    """Earlier firmware build (used for the oscilloscope captures): Hamming envelope."""
    d, a, N = _clamp(duration_s, amplitude, 13)
    n, phase = _barker_phase(f0, N)
    val = F32(2047.5) + F32(2047.0) * a * _hamming(n, N) * cos_cycles(phase)
    return _to_dac(val)


def pots_to_params(raw1, raw2, raw3):
    m = lambda r, lo, hi: lo + (r / 4095.0) * (hi - lo)
    return dict(f0=100e3, f1=m(raw1, 150e3, 500e3),
                duration=m(raw2, 0.5e-3, 5e-3), amplitude=m(raw3, 0.1, 1.0))


def ac(dac):
    """DAC codes -> zero-mean float waveform in volts."""
    v = dac.astype(np.float64) / 4095.0 * DAC_VREF
    return v - v.mean()


def zoh(dac, up=20):
    """Zero-order-hold reconstruction (what the bare DAC pin outputs)."""
    return np.repeat(dac.astype(np.float64) / 4095.0 * DAC_VREF, up), FS * up
