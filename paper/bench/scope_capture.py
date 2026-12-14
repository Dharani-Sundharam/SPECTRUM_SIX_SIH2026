"""
Single-shot capture from the Scientech 402 DSO (a rebranded Siglent SDS1000,
*IDN? = SDS107X) over USB/VISA.

What it does for every shot:
  1. (optional) sets timebase / volts-per-div / trigger on the scope
  2. arms a SINGLE acquisition and waits for you to press K0 on the board
  3. downloads CH1 (PB0 gate) and CH2 (PA4 / filter output) as raw samples
  4. saves  <name>.csv  (time, CH1 V, CH2 V)
            <name>.json (all scope settings + UART line, for the shot log)
            <name>.png  (quick-look plot: time domain + FFT of CH2)
            <name>_screen.bmp (scope screenshot, if --screenshot)

Usage (from paper/bench):
  python scope_capture.py --name lfm_wide_2ms --tdiv 200us
  python scope_capture.py --name barker_2ms --tdiv 200us --uart COM7
  python scope_capture.py --name filt_after --tdiv 200us --c2vdiv 0.5 --screenshot
  python scope_capture.py --name noconfig --no-setup      (keep front-panel settings)
  python scope_capture.py --probe                          (just print settings)
"""
import argparse
import json
import os
import re
import sys
import time

import numpy as np
import pyvisa

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "captures")
HDIV = 18           # SDS1000 (old series): 18 horizontal divisions
CODES_PER_DIV = 25  # 8-bit sample codes per vertical division


def find_scope(rm):
    for r in rm.list_resources("USB?*INSTR"):
        if "0xF4EC" in r.upper() or "0XF4EC" in r.upper() or "F4EC" in r.upper():
            return r
    sys.exit("Scope not found on USB. Check the cable and that NI MAX sees it.")


def num(resp):
    """'C1:VDIV 5.00E-01V' -> 0.5 ; 'SARA 500.0KSa' -> 500000.0"""
    m = re.search(r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([kKmMuUnG]?)", resp.split(" ", 1)[-1])
    if not m:
        return float("nan")
    scale = {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "u": 1e-6, "U": 1e-6, "n": 1e-9}
    v = float(m.group(1))
    unit = m.group(2)
    # 'M' after a number in SARA means mega, in VDIV it never appears
    return v * scale.get(unit, 1)


def q(s, cmd):
    return s.query(cmd).strip()


def settings(s):
    keys = ["SARA?", "TDIV?", "TRDL?", "C1:VDIV?", "C1:OFST?", "C2:VDIV?", "C2:OFST?",
            "C1:CPL?", "C2:CPL?", "C1:ATTN?", "C2:ATTN?", "TRSE?", "C1:TRLV?", "TRMD?",
            "SANU? C1", "SANU? C2"]
    out = {}
    for k in keys:
        try:
            out[k] = q(s, k)
        except pyvisa.errors.VisaIOError:
            out[k] = "ERR"
            try:
                s.clear()
            except Exception:
                pass
    return out


def tdiv_seconds(txt):
    m = re.fullmatch(r"\s*([\d.]+)\s*(NS|US|MS|S)?\s*", txt.upper())
    if not m:
        sys.exit(f"bad --tdiv {txt!r}; use e.g. 100us, 500us, 1ms")
    return float(m.group(1)) * {"NS": 1e-9, "US": 1e-6, "MS": 1e-3, "S": 1, None: 1}[m.group(2)]


def setup(s, a):
    want = tdiv_seconds(a.tdiv)
    cmds = [
        "CHDR SHORT",
        f"C1:ATTN {a.attn}", f"C2:ATTN {a.attn}",   # must match the probe x1/x10 switch
        f"TDIV {want:.2E}S",
        "TRDL 0",                          # trigger at screen centre
        f"C1:VDIV {a.c1vdiv}V", "C1:OFST 0V", "C1:CPL D1M",
        f"C2:VDIV {a.c2vdiv}V", "C2:OFST 0V", f"C2:CPL {'D1M' if a.dc else 'A1M'}",
        "TRSE EDGE,SR,C1,HT,OFF",
        "C1:TRSL POS",
        f"C1:TRLV {a.trlv}V",
        "C1:TRA ON", "C2:TRA ON",
    ]
    for c in cmds:
        s.write(c)
        time.sleep(0.05)
    got = num(q(s, "TDIV?"))
    if abs(got - want) > 0.01 * want:
        sys.exit(f"Scope refused timebase: asked {want:g} s/div, it is at {got:g} s/div. "
                 f"Set it on the front panel and rerun with --no-setup.")
    # Record = 20480 points. With TRDL 0 the trigger sits mid-record; a POSITIVE
    # delay moves it earlier (measured on this scope), so put it ~10 % in.
    fs = num(q(s, "SARA?"))
    rec = 20480 / fs
    s.write(f"TRDL {0.4 * rec:.6E}S")
    time.sleep(0.2)
    print(f"timebase {got*1e6:g} us/div, {fs/1e6:g} MSa/s, record {rec*1e3:.2f} ms", flush=True)


def wait_for_trigger(s, timeout_s):
    s.write("TRMD SINGLE")
    s.write("ARM")
    print(">>> Armed. Press K0 (fire) on the board now ...", flush=True)
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        st = q(s, "SAST?")
        if "Stop" in st or "STOP" in st:
            return True
        time.sleep(0.2)
    return False


def fetch(s, ch):
    s.write(f"{ch}:WF? DAT2")
    raw = s.read_raw()
    i = raw.find(b"#9")
    if i < 0:
        raise RuntimeError(f"{ch}: no block header in reply ({raw[:40]!r})")
    n = int(raw[i + 2:i + 11])
    return np.frombuffer(raw[i + 11:i + 11 + n], dtype=np.int8).astype(float)


def screenshot(s, path):
    s.write("SCDP")
    raw = s.read_raw()
    j = raw.find(b"BM")
    with open(path, "wb") as fh:
        fh.write(raw[j:] if j >= 0 else raw)


def read_uart(port, seconds=1.5):
    import serial
    lines = []
    with serial.Serial(port, 115200, timeout=0.2) as ser:
        t0 = time.time()
        while time.time() - t0 < seconds:
            ln = ser.readline().decode(errors="replace").strip()
            if ln:
                lines.append(ln)
    return lines


def plot(path, t, v1, v2, fs, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(2, 1, figsize=(7, 5))
    ax[0].plot(t * 1e3, v1, lw=0.6, label="CH1 PB0 gate")
    ax[0].plot(t * 1e3, v2, lw=0.4, label="CH2 output")
    ax[0].set_xlabel("Time (ms)"); ax[0].set_ylabel("V"); ax[0].legend(fontsize=7); ax[0].grid(alpha=.3)
    gate = v1 > 0.5 * (v1.max() + v1.min())
    seg = v2[gate] if gate.sum() > 64 else v2
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    X = np.abs(np.fft.rfft(seg, 1 << 16))
    f = np.fft.rfftfreq(1 << 16, 1 / fs)
    ax[1].plot(f / 1e3, 20 * np.log10(X / X.max() + 1e-12), lw=0.6)
    ax[1].set_xlim(0, fs / 2e3); ax[1].set_ylim(-70, 3)
    ax[1].set_xlabel("Frequency (kHz)"); ax[1].set_ylabel("dB (gated CH2)"); ax[1].grid(alpha=.3)
    fig.suptitle(title, fontsize=9)
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--name", default=time.strftime("shot_%Y%m%d_%H%M%S"))
    p.add_argument("--tdiv", default="100US", help="100US gives 5 MSa/s over ~4 ms (pulses up to ~3 ms); use 500US only for the 5 ms gate width")
    p.add_argument("--c1vdiv", type=float, default=2.0)
    p.add_argument("--c2vdiv", type=float, default=0.5)
    p.add_argument("--attn", type=int, default=1, help="probe attenuation set on BOTH probes (1 or 10)")
    p.add_argument("--trlv", type=float, default=1.5, help="CH1 trigger level (V)")
    p.add_argument("--dc", action="store_true", help="DC-couple CH2 (default AC)")
    p.add_argument("--no-setup", action="store_true", help="keep front-panel settings")
    p.add_argument("--uart", help="board USART1 COM port, e.g. COM7")
    p.add_argument("--screenshot", action="store_true")
    p.add_argument("--timeout", type=float, default=60, help="seconds to wait for trigger")
    p.add_argument("--probe", action="store_true", help="print settings and exit")
    a = p.parse_args()
    a.tdiv = a.tdiv.upper()

    rm = pyvisa.ResourceManager()
    s = rm.open_resource(find_scope(rm), timeout=20000)
    s.write_termination = "\n"
    s.chunk_size = 1 << 20
    print(q(s, "*IDN?"))

    if a.probe:
        for k, v in settings(s).items():
            print(f"{k:10s} {v}")
        return
    if not a.no_setup:
        setup(s, a)

    uart_lines = []
    if a.uart:
        import threading
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("l", read_uart(a.uart, a.timeout)))
        th.daemon = True
        th.start()

    if not wait_for_trigger(s, a.timeout):
        sys.exit("No trigger. Check: CH1 on PB0, trigger level, and that the board fired.")
    time.sleep(0.3)

    st = settings(s)
    fs = num(st["SARA?"])
    tdiv = num(st["TDIV?"])
    trdl = num(st["TRDL?"])
    c1 = fetch(s, "C1")
    c2 = fetch(s, "C2")
    v1 = c1 * num(st["C1:VDIV?"]) / CODES_PER_DIV - num(st["C1:OFST?"])
    v2 = c2 * num(st["C2:VDIV?"]) / CODES_PER_DIV - num(st["C2:OFST?"])
    n = min(len(v1), len(v2))
    v1, v2 = v1[:n], v2[:n]
    for name, c in (("CH1", c1), ("CH2", c2)):
        if np.abs(c).max() >= 100:   # 4 div * 25 codes = top/bottom of screen
            print(f"WARNING: {name} is clipping (off screen). Increase its V/div, or check the "
                  f"probe x1/x10 switch matches the channel's Probe menu.")
    # time zero = PB0 rising edge found in the data (robust to the scope's delay conventions)
    thr = 0.5 * (np.percentile(v1, 5) + np.percentile(v1, 95))
    edge = np.argmax(v1 > thr) if (v1 > thr).any() else 0
    t = (np.arange(n) - edge) / fs

    if a.uart:
        time.sleep(1.0)
        uart_lines = res.get("l", [])

    os.makedirs(OUT, exist_ok=True)
    base = os.path.join(OUT, a.name)
    np.savetxt(base + ".csv", np.column_stack([t, v1, v2]), delimiter=",",
               header="time_s,ch1_pb0_V,ch2_out_V", comments="", fmt="%.9g")
    meta = dict(name=a.name, time=time.strftime("%Y-%m-%d %H:%M:%S"), idn=q(s, "*IDN?"),
                fs_Sa_s=fs, points=n, settings=st, uart=uart_lines,
                note="t=0 at PB0 rising edge (from data); volts = code*VDIV/25 - OFST")
    with open(base + ".json", "w") as fh:
        json.dump(meta, fh, indent=2)
    if a.screenshot:
        try:
            screenshot(s, base + "_screen.bmp")
        except Exception as e:
            print("screenshot failed:", e)
    gate = v1 > 0.5 * (v1.max() + v1.min())
    width = gate.sum() / fs
    plot(base + ".png", t, v1, v2, fs, f"{a.name}  fs={fs/1e6:.3g} MSa/s  gate={width*1e3:.3f} ms")
    print(f"saved {base}.csv/.json/.png   points={n}  fs={fs/1e6:.3g} MSa/s  "
          f"PB0 gate width={width*1e6:.0f} us")
    if fs < 2.2e6:
        print("WARNING: sample rate below ~2.2 MSa/s; content near 500 kHz and above will alias. "
              "Use a faster --tdiv.")
    for ln in uart_lines:
        print("UART:", ln)


if __name__ == "__main__":
    main()
