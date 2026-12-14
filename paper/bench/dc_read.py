"""
Read the DC voltage on CH2 (no trigger needed), e.g. a potentiometer wiper.
  python dc_read.py               -> one reading
  python dc_read.py --watch 20    -> print a reading every 0.5 s for 20 s
Converts to the 12-bit ADC code the STM32 would see (0-4095 for 0-3.3 V).
"""
import argparse
import time

import numpy as np
import pyvisa

from scope_capture import find_scope, num, q, fetch

p = argparse.ArgumentParser()
p.add_argument("--watch", type=float, default=0)
p.add_argument("--attn", type=int, default=1)
p.add_argument("--ch", default="C2", help="C1 or C2")
a = p.parse_args()

rm = pyvisa.ResourceManager()
s = rm.open_resource(find_scope(rm), timeout=20000)
s.write_termination = "\n"
s.chunk_size = 1 << 20
CH = a.ch.upper()
for c in ["CHDR SHORT", f"{CH}:ATTN {a.attn}", f"{CH}:CPL D1M", f"{CH}:VDIV 0.5V", f"{CH}:OFST -1.65V",
          "TDIV 1.00E-03S", "TRMD AUTO", f"{CH}:TRA ON"]:
    s.write(c)
    time.sleep(0.05)
time.sleep(1.0)


def read():
    s.write("STOP")
    time.sleep(0.15)
    v = fetch(s, CH) * num(q(s, f"{CH}:VDIV?")) / 25 - num(q(s, f"{CH}:OFST?"))
    s.write("TRMD AUTO")
    return v


t0 = time.time()
while True:
    v = read()
    m = float(np.mean(v))
    clip = " (CLIPPED: off scale)" if np.abs(v).max() > 3.7 else ""
    print(f"{time.time()-t0:5.1f}s  mean {m:6.3f} V  noise p-p {np.ptp(v)*1000:5.0f} mV  "
          f"-> ADC code ~{max(0, min(4095, round(m/3.3*4095))):4d}{clip}", flush=True)
    if time.time() - t0 >= a.watch:
        break
    time.sleep(0.35)
