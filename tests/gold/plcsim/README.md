# Gold data from PLCSIM Advanced

`tests/plc_gold_check.py` compares the soft PLC (Siemens dialect) with data recorded on a simulated S7-1500.

| File | What it is |
|---|---|
| `Sources/2_FB_FC/01_GoldSeq.scl` | FB with multi-instance TON / TOF / TP / TONR, CTU / CTD / CTUD, R_TRIG / F_TRIG |
| `Sources/3_DB/GoldSeq_DB.db` | its instance DB |
| `Sources/4_OB/Main.scl` | OB1: rounding (ROUND, CEIL, FLOOR, TRUNC), NORM_X / SCALE_X (INT and REAL), conversions, INT / DINT / REAL arithmetic with overflow and division by zero, MOD, ABS, LIMIT, MIN / MAX, SEL, shifts and rotates, SWAP, word logic, comparisons (NaN) |
| `tags.csv` | tag table (`name;type;address`); everything is in the M area, inputs MB100..MB130, outputs MB200..MB341 |
| `gold.json` | the recording: target CPU and firmware, the source hashes, the memory layout, `vectors` and `scenarios` |
| `exported/` | the same program exported again by the Siemens programming software (instance declarations carry `{InstructionName := ...}` attributes); the check imports it too |

The sources are written in the same layout as SimFactory's SCL export package, UTF-8 with BOM.

## How it was recorded

1. The sources were imported into the Siemens programming software as external sources, blocks generated, compiled
   for a CPU 1511-1 PN (firmware V2.9) with simulation support enabled, and downloaded to a PLCSIM Advanced V21 instance
   (TCP/IP single adapter, IP reachable from the recording computer), CPU in RUN.
2. `python tests/gold/plcsim/record.py <instance IP> gold.json` (`layout.py` is the memory map; it uses SimFactory's own S7 client):
   - **vectors**: for each input vector, one write of MB100..MB130, wait until OB1 has run at least 3 more times
     (scan counter `out_scans`, MD310), read MB200..MB341. The order matters: the check replays the same order on one
     runtime (timers and counters keep running in the background).
   - **scenarios**: on the same PLC right after the vectors, the timer / counter / edge inputs M130.0..3 are switched on
     a time line and MB310..MB341 is sampled about every 20 ms. Event and sample times are the measured ones.
3. Raw bytes are stored next to the decoded values (`out_hex`, `hex`).

To record again (for example for another firmware), keep the sources unchanged or record a new `gold.json` with them:
the hashes in `gold.json` → `sources` must match the files here.

## Two things to know when reading the scenarios

- PLCSIM ran OB1 about every 1.03 ms. A sample taken right after an input write may or may not see that write, so the
  check skips samples taken within 4 ms of a write (on both sides).
- In the recording the simulated CPU's clock ran about 4 % slower than the recording computer's (it ran in a VM): a
  500 ms timer ended about 20 ms "late" in wall-clock time. Timer outputs are therefore compared with a 60 ms window,
  in time and in value.

## What the recording showed (and the soft PLC now does in the Siemens dialect)

- Counter instances: CTU's Q is read as `#inst.QU`, CTD's as `#inst.QD` (`#inst.Q` does not compile). The call
  parameter stays `Q => ...`.
- ROUND, REAL_TO_INT, REAL_TO_DINT round half to even (2.5 → 2, -1.5 → -2).
- A REAL → integer conversion that does not fit (also NaN, ±infinity, CEIL / FLOOR / TRUNC) gives the REAL's bit
  pattern cut to the target width: REAL_TO_INT(40000.0) = 16#4000, ROUND(3.0E9) = 16#4F32D05E.
- Integer division and MOD by zero give 0; REAL division by zero gives NaN (also 1.0 / 0.0); SQRT of a negative
  number gives NaN. The CPU does not stop.
- NORM_X and SCALE_X with MIN >= MAX return VALUE. SCALE_X to INT: above 32767 → 32767, below -32768 → wraps to
  16 bits, NaN / infinity → 0; ties round half to even, computed from the REAL input in double precision.
- LIMIT with MN > MX returns IN.
- INT / DINT arithmetic wraps; DINT_TO_INT keeps the low 16 bits; SHL / SHR by 16 or more give 0; ROL / ROR count
  modulo 16.
- REAL results beyond the REAL range become ±infinity.
- TOF keeps ET = PT after it has run out; TP keeps ET = PT while IN stays on after the pulse and resets it when IN
  is off.
