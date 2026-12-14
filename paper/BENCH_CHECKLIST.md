# Bench checklist: measurements still needed for the paper

Every item below fills a gap a reviewer will ask about. Each one names the
paper section it updates. Do them in order: items 0–2 take about 15 minutes and
unblock everything else.

## Before you start

- [ ] **Check PB1 is free on the DevEBox board.** It is the new heartbeat pin.
      If something is wired to it, change `CHIRP_HEARTBEAT_GPIO_PIN` in
      `chirp_gen.h` to a free pin.
- [ ] **Rebuild and flash** the revised firmware in STM32CubeIDE: *Project →
      Clean*, then *Build*. Do not reuse the old `Debug/` folder. Expected size:
      about 31.8 KB flash and 13.0 KB RAM.
- [ ] Open a serial terminal on USART1 (115200 8N1). On every fire you should
      see two lines:
      ```
      raw1=.... raw2=.... raw3=....  |  f0=100kHz f1=...kHz dur=...us amp=..% mode=N
        synth=...us (... cycles)  N=... samples  heartbeat_toggles_during_burst=...
      ```
- [ ] **Log every shot.** Keep a sheet with these columns: shot #, mode, the
      UART lines, scope settings and file name. Save **CSV + PNG** from the scope
      (USB stick, *Save → CSV*) instead of phone photos. CSVs let us overlay
      measured and simulated traces exactly.

## Scope settings (use for everything unless noted)

| Setting | Value |
|---|---|
| CH1 | PB0 gate, DC, 2 V/div, trigger rising edge, normal mode |
| CH2 | PA4 (or filter output), 500 mV/div |
| CH2 coupling | **AC** for every FFT; DC only for time-domain envelope shots |
| Acquisition | single shot, max memory depth, sample rate ≥ 10 MSa/s for time domain |
| FFT | Hanning window, dB, 10 dB/div; span 0–250 kHz and 0–1.25 MHz |
| Probe | ×10, short ground spring (long ground leads ring at these frequencies) |

## 1. Sample rate (Section IV-B)

- [ ] Temporarily set the LFM to a constant tone (or use Barker mode with a
      carrier at 100 kHz) and measure the carrier with the scope's frequency
      counter or cursors over ≥ 50 cycles.
- [ ] Expected: f_s = 1 253 731 Sa/s, i.e. a 100.0 kHz carrier. Record the
      measured value and its error in ppm (crystal tolerance).

## 2. CPU is free during transmission (Section IV-B)

- [ ] Probe **PB0 on CH1** and **PB1 on CH2** (DC, 2 V/div), trigger on PB0.
- [ ] Expected: a fast square wave on PB1 for the whole time PB0 is high.
      Screenshot it at a 1 ms/div and 1 µs/div zoom.
- [ ] Record `heartbeat_toggles_during_burst` from UART for a 2 ms and a 5 ms
      pulse. A non-zero count that scales with pulse length is the proof.

## 3. Synthesis time and the LUT speed-up (Sections IV-E, IV-F)

- [ ] For each mode, at 0.5 ms, 2 ms and 5 ms, record `synth=...us` from UART
      (3 shots each, take the median). This is the cosine-LUT build.
- [ ] *Optional, but it makes a good table:* check out the previous `chirp_gen.c`
      (with `cosf`) and repeat. This gives "LUT is X× faster" with measured
      numbers.
- [ ] Note the build type: Debug (-O0). If you have time, repeat with
      Release (-O2), because reviewers know -O0 timings are pessimistic.

## 4. Supply current (only measure; the paper makes no power claim yet)

- [ ] USB power meter or a 1 Ω shunt in the 5 V line.
- [ ] Record three states: idle in the main loop, during synthesis, and during
      the burst. Use a scope on the shunt if the USB meter is too slow.

## 5. Full 5 ms sweep (Section VII-A, confirms the truncation fix)

- [ ] LFM mode, POT1 max (f1 = 500 kHz), POT2 max (5 ms). UART should show
      `dur=5000us` (it is clamped to 5003 µs) and `N=6272`.
- [ ] Capture the PB0 gate width (expected ≈ 5.0 ms) and an FFT (AC, 0–1.25 MHz).
      The spectrum must now reach 500 kHz, not stop at 260 kHz.

## 6. Barker with the new envelope (Section VI-B, Fig. 4c)

- [ ] Barker mode, 2 ms, A = 1. Time domain: the envelope should be **flat**
      with short ramps, not bell-shaped. Zoom in on a chip boundary to show the
      180° phase flip.
- [ ] FFT 0–250 kHz, AC. Save the CSV; this replaces the old Hamming-build
      capture in Fig. 4(c).

## 7. Re-take the spectral comparison with known settings (Fig. 4)

The old captures did not log the pulse length (the paper currently *assumes*
1.2 ms). Redo them with UART logged:

- [ ] LFM, POT1 min, 2 ms, A = 1. FFT 0–250 kHz.
- [ ] LFM, POT1 max, 2 ms, A = 1. FFT 0–250 kHz and 0–1.25 MHz.
- [ ] Exponential sweep, POT1 max, 2 ms. FFT 0–1.25 MHz. (There is no
      hardware capture of this mode at all yet.)

## 8. Sallen-Key filter output (Section VI-B, Fig. 5)

- [ ] Same shot (LFM 100–500 kHz, 2 ms), measured **before** (PA4) and **after**
      the filter on CH2, AC-coupled, FFT 0–1.25 MHz.
- [ ] Read three numbers with cursors: the level at 500 kHz, the image near
      754–1154 kHz and the 1.25 MHz line. Compare with the simulated values:
      −4.7 dB at 500 kHz, −8.4 dB at 754 kHz and −14.8 dB at f_s.
- [ ] Time-domain shot of the filter output: the staircase should be smooth.
- [ ] Check that the ICL7660 −5 V rail is within ±0.3 V under load, and look
      for charge-pump ripple (~10 kHz) on the output.

## 9. Amplitude control (Section VI-E)

- [ ] LFM, 2 ms, POT3 at minimum, middle and maximum. Measure the peak-to-peak
      voltage at PA4 and compare with 2047·A codes (A = 0.1, 0.55, 1.0 →
      about 0.33, 1.81 and 3.30 Vpp).

## 10. Optional, but makes the paper much stronger: bucket echo test

- [ ] Any 200 kHz fish-finder transducer (or two, TX and RX), a bucket of water
      and a flat target (a steel plate) at 20–40 cm.
- [ ] Drive the transducer from the filter output (through a power stage if you
      have one). Record the received signal on CH2 at a high sample rate (CSV).
- [ ] Even with only offline matched filtering in Python, a compressed echo
      peak at the right range turns the paper from "electrical validation" into
      a sonar result. Send the CSVs and the sim scripts will do the rest.

## What to send back

The CSV/PNG folder, the shot log sheet, the UART logs, and a photo of the
setup. Figures 4 and 5, the resource and timing numbers, and the "Scope of
Validation" paragraph will be updated from these.
