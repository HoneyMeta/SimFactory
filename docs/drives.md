# Variable-frequency drive

SimFactory 7.0 has a V/f variable-frequency drive with its motor and load (`vfactory/drive`). It drives conveyors and
pumps in control cells, is a device in the relay-circuit simulator, has a keypad panel, and is set with parameters in
one of three numbering styles. Six auto-graded drive tasks and the work-order fault category *drive parameters*
(`vfd`) build on it. Scene s17 (constant-pressure water supply) uses it with a pump and a pressure transmitter.

## Parameter styles

One drive model, three ways of numbering and operating it. The style belongs to each drive part and can be switched
in the drive panel. Each style's parameter values are turned into the same model settings
(`dialects.canon`).

| Style | Numbering | Habits |
|---|---|---|
| Generic | F00 … F50 | every parameter visible; keypad MODE, SET, ▲▼, FWD / REV / RUN, STOP/RST |
| Siemens style | P0003 … P2000 | user access level P0003 hides parameters; nameplate P0304 … P0311 only in quick commissioning (P0010 = 1); the drive does not run unless P0010 = 0; factory reset P0970 after P0010 = 30; faults F0001 … |
| Mitsubishi style | Pr.1 … Pr.250, ALLC | simple mode unless Pr.160 = 0; operation mode Pr.79 (PU, External, combined) and the PU/EXT key; writing a parameter while running shows Er2; faults E.OC1 … |

The interface shows the style names only (Generic / Siemens style / Mitsubishi style) and names no drive product or
model. Parameter numbers, ranges and fault codes follow the manuals of common small drives of each style. They were
checked against the manuals in December 2026; see [Checked against the manuals](#checked-against-the-manuals).

## Cross-reference table

The same function in the three styles. The drive panel shows this table on its *Cross reference* tab; the CSV comes
from `GET /api/drive/xref?format=csv`.

| Function | Generic | Siemens style | Mitsubishi style |
|---|---|---|---|
| Command source (what starts the drive) | F00 | P0700 | Pr.79 |
| Frequency reference source | F01 | P1000 | Pr.79 (the same parameter as the command source) |
| Keypad frequency setpoint | F02 | P1040 | turn the dial in monitor mode and press SET (no parameter number) |
| Maximum frequency | F03 | P1082 | Pr.1 |
| Minimum frequency | F04 | P1080 | Pr.2 |
| Base frequency | F43 (motor rated frequency) | P0310 (motor rated frequency) | Pr.3 |
| Acceleration time | F05 | P1120 | Pr.7 |
| Deceleration time | F06 | P1121 | Pr.8 |
| Reference frequency of the ramp times | F03 (maximum frequency) | P1082 (maximum frequency) | Pr.20 |
| Stop mode | F07 | OFF1 ramps to stop; an OFF2 coast stop comes from DI function 3 | Pr.250 |
| DI1 … DI6 terminal function | F10 … F15 | P0701 … P0706 | Pr.178 … Pr.182, Pr.184 (RES) |
| Multi-speed 1 … 3 | F21 … F23 | P1001 … P1003 | Pr.4 (high), Pr.5 (middle), Pr.6 (low) |
| Multi-speed 4 … 7 | F24 … F27 | P1004 … P1007 | Pr.24 … Pr.27 |
| Analog input type / range | F16 | P0756 | Pr.73 (terminal 2 voltage range); for 4–20 mA use terminal 4 and switch AU on |
| Analog scaling: minimum input | F17 | P0757 | — (terminal 2 starts at 0 V) |
| Analog scaling: frequency at minimum input | F18 | P0758 (% of P2000) | — (0 Hz) |
| Analog scaling: maximum input | F19 | P0759 | — (Pr.73 selects 5 V / 10 V) |
| Analog scaling: frequency at maximum input | F20 | P0760 (% of P2000) | Pr.125 |
| Analog output full-scale frequency | F08 | P2000 | Pr.55 |
| Relay output function | F30 | P0731 | Pr.192 |
| Second output function | F31 | P0732 | Pr.190 |
| Motor rated voltage | F41 | P0304 | — |
| Motor rated current | F42 | P0305 | Pr.9 (set the electronic thermal protection to the motor rated current) |
| Motor rated power | F40 | P0307 | — |
| Motor rated frequency | F43 | P0310 | Pr.3 |
| Motor rated speed | F44 | P0311 | — |
| Motor overload protection current | F45 | P0305 (I²t protection based on the motor rated current) | Pr.9 |
| Restore factory settings | F50 | P0970 | ALLC |
| Parameter display range | — (all shown) | P0003 | Pr.160 |
| Commissioning state | — | P0010 | — |

Multi-speed selection: in the Generic style the multi-speed terminals form a binary number (terminal 1 = 1, 2 = 2,
3 = 4); in the Siemens style the fixed-frequency inputs select directly (15, 16) or binary (17); in the Mitsubishi
style RL, RM, RH select low, middle and high speed and their combinations select speeds 4 … 7.

## Faults

| Fault | Cause in the model | Generic | Siemens style | Mitsubishi style |
|---|---|---|---|---|
| Overcurrent | output current above 2.4 × rated: acceleration too short for the inertia, jammed load, stall | OC | F0001 | E.OC1 / 2 / 3 |
| Overvoltage | DC link above 800 V: deceleration too short (no braking resistor; the automatic ramp extension of real drives is switched off) | OV | F0002 | E.OV1 / 2 / 3 |
| Undervoltage | DC link below 65 % while running: mains lost | LU | F0003 | E.UVT |
| Motor overload | motor I²t: current above the overload setting for a while (150 % for 60 s) | OL | F0011 | E.THM |
| Drive overload | drive I²t: current above the drive's rating for a while | OL2 | F0005 | E.THT |
| Input phase loss | a mains phase missing under load | LP | F0020 | E.ILF |
| Output phase loss | a motor lead open | LF | F0023 | E.LF |

In the Mitsubishi style the digit after E.OC and E.OV is the phase: 1 accelerating, 2 constant speed, 3 decelerating.
A trip switches the output off and the fault relay on. A fault can be reset (keypad, reset terminal, power cycle)
once its cause is gone; a start from the terminals then needs a new edge. A drive that loses its supply while running
shows the undervoltage fault after power returns and has to be reset.

## Keypad

The drive panel (side panel *Drive*, also as a floating window) follows the cell selected in the workbench. It shows
a drawn keypad with an LED display, the monitor values (output frequency, setpoint, current, DC link, speed, command
and reference source), the terminal states, and three tabs: parameters (click a value to change it; same rules as the
keypad), fault history, cross reference. Students can use it in the teaching workspace; it is read-only without edit
rights.

| Style | Keys |
|---|---|
| Generic | MODE: monitor ↔ parameter list. SET: list → edit → write. ▲▼: parameter, value or keypad frequency. FWD / REV: keypad direction. RUN, STOP/RST (stops and resets a fault) |
| Siemens style | P: monitor → r0000 → parameter number → value → write. Fn: next monitored value, back to r0000, acknowledges a fault. ▲▼ in the monitor change the motorized-potentiometer setpoint P1040 (P1000 = 1). ⇄ reverses. I starts, O stops (no reset) |
| Mitsubishi style | MODE: monitor → parameter setting (P. 0 … ALLC) → monitor. Dial (▲▼) and SET: value, written with a flicker. In PU monitor the dial sets the frequency and SET writes it. PU/EXT switches the operation mode (Pr.79 = 0, stopped). RUN, STOP/RESET |

## The drive in a control cell

Part type `vfd` (catalog *Drive*). A conveyor or a pump names it under *Motor-Driven* and follows its speed.

- PLC outputs `DI1` … `DI6` (the drive's digital inputs; functions set by parameters) and `AI` (frequency reference,
  word 0–27648 = 0–10 V or 4–20 mA, see *Analog reference signal*).
- PLC inputs `RUN` (output terminal, default: running), `FAULT` (relay, default: fault) and `AO` (output frequency,
  word 0–27648).
- Part parameters: parameter style, parameter values (kept up to date by the panel), PU operation mode, task start
  parameters per style, motor rated speed and current, load inertia, constant-torque load, fan/pump load, analog
  reference signal.
- Part faults: drive supply lost, supply phase loss, one motor phase open.

`pump`: centrifugal pump plus pipe network with a pressure tank: pressure rises with the square of the speed, the
demand follows a time profile plus ±6 % noise. `pressure_tx`: two-wire 4–20 mA transmitter on an analog input module
(word 0–27648 over its range); faults *zero drift (reads high)* and *blocked impulse line (slow reading)*. Statistics
for grading: `drives.VF1.hz`, `drives.VF1.trips`, `water.PU1.in_band`, … (`CellSim.stats()`).

The drive's parameters are part of the student's work: they travel with a submitted program under `vf_cell` and are
applied to the cell before a scoring run.

## The drive in the circuit simulator

Device type `vfd` in a netlist: L1 L2 L3 (mains in), U V W (to the motor), +24 / COM (internal 24 V for the digital
inputs), DI1 … DI6, TA-TC (fault relay, closes on fault) / TB-TC (opens on fault), RA-RC (run relay). Parameter
`motor` names the motor device it feeds; that motor follows the drive's speed.

## Drive tasks

Six auto-graded scenes `drive_*` (levels 1–3, listed with the PLC training scenes). Each has the drive VF1 driving conveyor
C1, an operator panel and a given PLC program; the start parameters are wrong in the way the task is about, in every
style. The student changes drive parameters (on the keypad or in the parameter list); grading replays the test
sequence with the submitted parameters.

| Scene | Task |
|---|---|
| `drive_keypad` | keypad start/stop and frequency setpoint: 30 Hz, ramps 3 s, no trips |
| `drive_terminal` | command source: the keypad starts the drive but SB1 does not |
| `drive_multispeed` | three speeds: only low speed works (terminal functions, hidden parameters) |
| `drive_ramp` | ramp times: overcurrent at start, overvoltage at stop; reach 50 Hz and stop within 6 s |
| `drive_analog` | analog reference: 0–10 V = 0–50 Hz, minimum 10 Hz, maximum 45 Hz |
| `drive_fault` | fault diagnosis: overload protection set wrong, reset terminal without function |

`REF[task][style]` in `vfactory/drive/tasks.py` is the reference path (parameter writes in keypad order);
`tests/drive_check.py` replays it with key presses in every style and expects full marks; the start state must score
below full marks.

## Work-order faults

Category `vfd` (*drive parameters*): a work-order variant presets wrong drive parameters; the student finds and fixes
them on the keypad.

```json
{"cat": "vfd", "target": "VF1", "param": "f_max", "value": 35.0, "ok": {"ge": 48.0}}
{"cat": "vfd", "target": "VF1", "param": "ref", "values": {"generic": 0, "siemens": 1, "mitsubishi": 1},
 "ok_by": {"generic": {"eq": 1}, "siemens": {"eq": 2}, "mitsubishi": {"in": [0, 2]}}}
```

- `param`: a parameter id of the drive's style (P1120, Pr.7, F05) or a cross-reference key (`acc`, `dec`, `cmd`,
  `ref`, `f_min`, `f_max`, `ai_y2`, `ol`, `di1` … `di6`, `ff1` … `ff7`, …) that works whatever style the drive is set to.
- `value`, or `values` per style when the numbers differ.
- `ok` / `ok_by`: when the fault counts as fixed (`ge`, `le`, `eq`, `ne`, `in`); default: the parameter no longer has
  the wrong value.
- `fault`: the cause for the diagnosis vocabulary, derived from `param` when missing: `vfd_ramp`, `vfd_cmd`,
  `vfd_terminal`, `vfd_scale`, `vfd_protect`.

The fix is the student's own keypad work (no lockout needed); the work order logs the action *change parameters on the
drive keypad* once the parameter is right. The water-supply parts add the part faults `tx_offset` and `tx_damping`
(causes `tx_drift`, `tx_clog`; repair action *calibrate the transmitter*, which needs lockout).

The sample work order `vfactory/teach/workorders/wo_water_01.json` (scene s17, *water supply pressure problem*) has six
variants:

| Variant | Fault | Fix |
|---|---|---|
| `pid_gain` | program: PID gain in OB100 set to 0.5 | edit the project, cold-start download |
| `ai_scale` | program: SCALE_X range 16 bar instead of 10 | edit the program, download |
| `tx_offset` | part: PT1 zero drift | lock out, calibrate, reset the drive's undervoltage fault |
| `tx_damping` | part: PT1 impulse line blocked | lock out, clean the impulse line, reset the drive |
| `vfd_ref` | drive: frequency source set to the keypad | set the frequency source back to analog (stopped) |
| `vfd_fmax` | drive: maximum frequency 35 Hz | set it back to 50 Hz (stopped) |

A teacher trying the work order can pick the variant: `POST /api/teach/assignments/<id>/wo/accept`
`{"restart": true, "variant": "vfd_fmax"}`. Tests: `VF_WO=wo_water_01 python tests/wo_check.py` runs every variant
(`VF_WO_VARIANTS=vfd_ref,vfd_fmax` for some).

## API

| Route | |
|---|---|
| `GET /api/drive/dialects` | parameter tables, fault codes, keys (texts translated) |
| `GET /api/drive/xref[?format=csv]` | cross-reference table (CSV download) |
| `GET /api/drive/tasks` | the six drive tasks (teacher, engineer, admin) |
| `GET /api/p/{pid}/cells/{bid}/drive[?comp=]` | keypad view, monitor values, parameters, fault history of one drive |
| `POST /api/p/{pid}/cells/{bid}/drive/key` | `{comp, key, n?}` a keypad key |
| `POST /api/p/{pid}/cells/{bid}/drive/param` | `{comp, id, value}` write a parameter (same rules as the keypad) |
| `POST /api/p/{pid}/cells/{bid}/drive/dialect` | `{comp, dialect}` switch the style (the drive returns to that style's task start parameters) |

Students reach only their own sandboxes. Parameter changes are stored in the part's parameters (cell definition and
model), so they survive a reload.

## Checked against the manuals

All parameter numbers, ranges, defaults and fault codes of the two styles were checked against the manufacturers'
public manuals in December 2026 (facts only: number, name, range, default, codes). The Siemens style follows the
numbering of the larger small-drive parameter list (six digital inputs P0701 … P0706, fault codes with leading zeros);
the Mitsubishi style follows the 50 Hz market versions of the common compact drives (base, gain and monitoring
frequencies default to 50 Hz). Where SimFactory deliberately differs:

- **P0732** (function of digital output 2): the factory setting is 52.7 (warning active). The model has no warnings,
  so SimFactory starts with 52.2 (drive running); 52.3 (fault) is the other choice.
- **P2000** (reference frequency): range 1.00 … 650.00 Hz as in the larger parameter list; the smallest drives of this
  style stop at 550 Hz.
- **Pr.160**: behaves as on the smaller compact drives (extended function display selection, initial 9999 = simple-mode
  parameters only, 0 = all). Some larger drives use Pr.160 for the user group read selection with initial value 0.
- **Pr.73** and **Pr.250** offer only the values the model uses (Pr.73: 0 = terminal 2 0–10 V, 1 = 0–5 V; Pr.250:
  9999 = decelerate to stop, 0 = coast to stop).
- **E.ILF** (input phase loss): on drives that have it, a parameter switches the detection; in SimFactory it is always on.

## Checks

`tests/drive_check.py` (model, styles, keypad in every style, circuit device, tasks: reference paths at full marks,
start states below), `tests/drive_api_check.py` (keypad and parameter API, cross-reference CSV, access rules, style
switch, a submission with drive parameters), `tests/control_check.py` (scene s17),
`VF_WO=wo_water_01 tests/wo_check.py` (every variant of the water-supply work order, including the `vfd` faults).
