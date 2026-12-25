# PLC projects (Siemens style)

Since 6.1 a soft-PLC program can be a **project** with several blocks, in the style of the Siemens S7-1200/1500
programming software. A 6.0 program (one ladder or Structured Text program) is simply a project with only OB1: it
compiles, runs and hashes exactly as before, and the `/program` routes keep working on OB1.

SimFactory follows Siemens conventions for addresses, instructions and behaviour; it is not the Siemens software, and
its screens and help are its own.

## What a project holds

```json
{"format": "vf-plc-project", "version": 1, "dialect": "siemens",
 "device": {"cpu": "c14", "board": null, "modules": [{"slot": 2, "type": "ai4aq2"}],
            "sysmem": {"enable": true, "byte": 1}, "clockmem": {"enable": true, "byte": 0}},
 "tags": [{"name": "StartCmd", "type": "Bool", "addr": "%M0.0"}],
 "udts": [],
 "blocks": [{"name": "Main", "kind": "OB", "number": 1, "lang": "SCL", "vars": [],
             "source": "\"Motor1_DB\"(Start := \"StartCmd\", Stop := \"StopCmd\", Run => \"Running\");"},
            {"name": "Motor", "kind": "FB", "number": 1, "lang": "SCL",
             "vars": [{"name": "Start", "type": "Bool", "section": "VAR_INPUT"},
                      {"name": "Run", "type": "Bool", "section": "VAR_OUTPUT"},
                      {"name": "T1", "type": "TON", "section": "VAR"}],
             "source": "..."}],
 "dbs": [{"name": "Motor1_DB", "number": 1, "kind": "instance", "of": "Motor"},
         {"name": "Data", "number": 2, "kind": "global", "vars": [{"name": "count", "type": "Int", "init": 0}]}],
 "watch": [], "force": []}
```

- **Blocks:** OB1 (main cycle), OB100 (start-up, runs once after STOP → RUN), OB30 (cyclic interrupt, by simulation
  time); function blocks with instance DBs and multi-instances; functions (no static data). Blocks are LAD or SCL.
  Calls nest up to 16 deep; recursion is refused.
- **Data:** global DBs (optimized: by name only; non-optimized: also by absolute address such as `%DB2.DBW0`), PLC data
  types, the tag table. I, Q, M and non-optimized DBs are a big-endian byte image shared with the S7 driver and the S7
  server: `MB10` is the high byte of `MW10`, Real is single precision.
- **Dialects:** `siemens` and `iec`. The Siemens dialect has Siemens SR/RS priorities, P/N contacts with their own edge
  memory bits, counter outputs `.QU` / `.QD`, warm restart (non-retentive data cleared, OB100 first), memory reset
  (MRES), forcing of peripheral I/O only (`%I0.0:P`; M and DB values are changed with *Modify* in a watch table) and a
  diagnostic buffer. Errors such as division by zero can write the diagnostic buffer instead of stopping the CPU.

## Device configuration

CPU 1211C, 1212C, 1214C and 1215C, signal boards and eight signal modules (DI8, DI16, DQ8, DQ16, DI16/DQ16, AI4,
AQ2, AI4/AQ2). Addresses are assigned automatically: the CPU's own I/O from `I0.0` / `IW64`, a signal board from
`I4.0` / `IW80`, slot 2 from `I8.0` / `IW96`, then 4 bytes (digital) or 16 bytes (analog) per slot. System memory
(first scan, always 1, always 0) and clock memory (10 Hz … 0.5 Hz) can be switched on at a chosen byte. The download
checks the program against the configuration: unknown hardware and slot errors block the download, addresses without
hardware and programs that write system or clock memory give warnings.

## Instruction behaviour

The Siemens dialect was checked against a reference program recorded on PLCSIM Advanced V21 (CPU 1511-1 PN): timers,
counters, edges, rounding, conversions, NORM_X / SCALE_X, INT / DINT / REAL arithmetic with overflow and division by
zero, shifts and comparisons. The recording (116 input vectors and 8 timer and counter scenarios) is in
`tests/gold/plcsim`, and `tests/plc_gold_check.py` replays it against the soft PLC in CI. REAL is single
precision everywhere (temporaries, expressions, optimized DBs); LREAL is double precision. Not in the recording: the
overflow rules of LREAL and the unsigned types, which follow REAL and INT.

## Project view

A PLC whose project has more than OB1 opens in the project view: project tree (device configuration, PLC tags, blocks,
DBs, PLC data types, watch and force tables, diagnostic buffer), tabbed editors, an instruction tree, block interface
tables with online values, online values per FB instance, the call stack when stopped at a breakpoint, and a download
dialog that compares online and offline blocks. **Simple view** switches back to the 6.0 editor, which edits OB1 alone.

## Rule check

`vfactory/plc/lint.py` checks a project or a 6.0 program against 15 rules without running it: double coils, a stop
button or E-stop wired as NO (from the I/O table), missing forward/reverse and star-delta interlocks, reused
instances, variables written but never read, written inputs, unused variables, global I/O inside an FB or FC,
overlapping addresses, reused edge memory bits, temp variables read before written, analog outputs without a limit,
and a PID_Compact left in manual mode because the program never writes its Mode.
An assignment can switch rules off or change their severity; a student sandbox uses its assignment's settings.

## Sequential function charts

A model of steps and transitions (N, S and R actions, parallel branches and joins, one initial step) is converted to
ladder by the set/reset method: one network per transition in reverse order, so a step is never passed twice in one
scan; outputs are collected at the end. The result is an FB with an instance DB called from OB1, or rungs straight in
OB1. The model is kept in the block, so regenerating replaces only the generated parts.

## SCL export and import

**Export** writes one external source file per block, DB and PLC data type (UTF-8 with BOM, callees first), a tag table
`PLC_Tags.xlsx` (I/O in the table `VF_IO`), `IO_map.csv`, a README with the import steps for the Siemens programming
software, and a manifest. LAD blocks are translated to SCL network by network. All 31 reference programs shipped with
SimFactory were imported and compiled there without errors and exported again; `tests/tia_roundtrip_check.py` imports
those re-exported files in CI and compares their behaviour with the originals.

**Ladder export** (`export.zip?lad=1`, "Sample program (ladder)" in the PLCSIM wizard) writes the same package, but
ladder blocks become block files (SimaticML, V21 format, `.xml`) that the Siemens programming software imports as ladder
networks. Covered: contacts, coils, set/reset, edges, compare, MOVE, math, conversions, NORM_X / SCALE_X, timers,
counters, FB and FC calls. A block with anything else (SR / RS boxes, jumps, PID_Compact, an expression as an operand)
stays SCL; the package README lists it with the reason.

**Import** restores files that match the manifest exactly (LAD stays LAD) and reads edited files and files without a
manifest as an SCL subset (FUNCTION_BLOCK, FUNCTION, ORGANIZATION_BLOCK, DATA_BLOCK, TYPE). A ladder block file is
restored only while it is unchanged; an edited one is skipped with a message. A standard-access global DB without
`NON_RETAIN` is read as retentive.

To run the exported program on PLCSIM Advanced and let it control the virtual line, see
[plcsim-advanced.md](plcsim-advanced.md).

## API

Under `/api/p/<plant>/cells/<plc>`:

| Route | Purpose |
|---|---|
| `GET` / `PUT /project` | read or save the project |
| `POST /project/compile`, `/project/preview`, `/project/download` | compile, download preview, download (warm or cold, run after) |
| `GET /project/compare` | online/offline comparison per block |
| `GET /online?block=&instance=&watch=` | online values of a block or FB instance, watch expressions |
| `GET /diag?since=` | diagnostic buffer |
| `POST /project/lint` | rule check |
| `POST /project/sfc` | sequential function chart to ladder |
| `GET` / `POST /project/export.zip`, `POST /project/import` | SCL export (`lad=1`: ladder blocks as block files) and import (`?save=1` saves the imported project) |

Site-wide: `GET /api/plc/hw` (hardware catalogue), `POST /api/plc/hw/layout` (address layout of a configuration),
`GET /api/plc/lint/rules`, `POST /api/plc/sfc/check`.

## Checks

`tests/project_check.py`, `siemens_instr_check.py`, `plc_gold_check.py`, `lint_check.py`, `sfc_check.py`,
`scl_io_check.py`, `tia_roundtrip_check.py`, `plc_golden.py check` (offline); `plc_api_check.py` (server); browser
walk-through `plc_project_ui.js`.
