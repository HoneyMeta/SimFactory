# Changelog

## 6.1.0 (2026-12-12)

The first part of the 7.0 work: Siemens-style PLC projects, electrical circuit simulation, troubleshooting work orders
and new teacher tools. Plants, 6.0 PLC programs, courses and homework packages keep working unchanged.

### Siemens-style PLC projects

- **Projects with several blocks.** A PLC program can now be a project: OB1, OB100 (start-up) and OB30 (cyclic
  interrupt), function blocks with instance DBs and multi-instances, functions, global DBs (optimized, or non-optimized
  with absolute addresses), PLC data types and a tag table. Calls nest up to 16 deep; recursion is refused. I, Q, M and
  non-optimized DBs live in a big-endian byte image shared with the S7 driver and the S7 server (MB10 is the high byte
  of MW10, Real is single precision). A 6.0 program is a project with only OB1: it compiles, runs and hashes exactly as
  before, and the `/program` routes keep acting on OB1.
- **Device configuration.** CPU 1211C to 1215C, signal boards and eight signal modules with automatic addresses (CPU
  I0.0 / IW64, board I4.0 / IW80, slot 2 from I8.0 / IW96), system and clock memory bytes. The download checks the
  program against the configuration.
- **Siemens dialect.** SCL in Siemens style (`#local`, `"global"`, REGION, GOTO, STRUCT, arrays, `=>` outputs) and LAD
  with CALL boxes, SR/RS with Siemens priorities, P/N contacts with edge memory bits, CONV, NORM_X / SCALE_X and
  JMP / JMPN / RET; new instructions TONR, SWAP, MOVE_BLK / FILL_BLK, ROUND / CEIL / FLOOR / TRUNC and a PID_Compact
  subset (no auto-tuning). Warm restart (STOP → RUN runs OB100 and clears non-retentive data), memory reset, forcing of
  peripheral I/O only (M and DB values change through Modify) and a diagnostic buffer. The IEC dialect is unchanged.
- **Instruction behaviour recorded on PLCSIM Advanced.** A reference program (timers, counters, edges, rounding,
  conversions, scaling, INT / DINT / REAL arithmetic with overflow and division by zero, shifts, comparisons) was run on
  PLCSIM Advanced V21 (CPU 1511-1 PN) and recorded: 116 input vectors and 8 timer and counter scenarios in
  `tests/gold/plcsim`, replayed against the soft PLC in CI. The Siemens dialect now follows the recording: half-way
  values round to even, division by zero gives 0 or NaN without stopping the CPU, counter outputs are read as .QU / .QD,
  and NORM_X, SCALE_X and LIMIT with crossed limits return VALUE or IN.
- **Project view.** A project opens in a project view: project tree (device configuration, tags, blocks, DBs, data
  types, watch and force tables, diagnostic buffer), tabbed editors, instruction tree, block interface tables, online
  values per block and FB instance, the call stack at a breakpoint, and a download preview that compares online and
  offline blocks. The simple 6.0 view still edits OB1 alone.
- **Rule check.** 14 rules, among them double coils, stop button or E-stop wired as NO, missing forward/reverse and
  star-delta interlocks, reused instances, written inputs, unused variables, global I/O inside an FB or FC, overlapping
  addresses, reused edge memory bits, temp variables read before written and analog outputs without a limit. Each rule
  can be switched off or given another severity per assignment; no shipped reference program has a finding above a
  hint.
- **Sequential function charts.** A model of steps and transitions (N/S/R actions, parallel branches and joins) is
  converted to ladder by the set/reset method, as an FB with an instance DB or straight into OB1, in either dialect.
- **SCL export and import.** A project exports as external source files (one per block, DB and data type, UTF-8 with
  BOM), a tag table (xlsx), an I/O map and import steps for the Siemens programming software. All 31 reference programs
  that ship with SimFactory were imported and compiled there without errors and exported again; CI imports those
  re-exported files and compares their behaviour with the originals. Unchanged files import back exactly, edited files
  are read as an SCL subset.
- **PLCSIM Advanced connector.** The new external PLC protocol `plcsim` lets an S7-1500 instance in PLCSIM Advanced
  control a cell over S7 (sensors write I, actuators read Q, analog values scaled to 0–27648), with a connection test
  that writes nothing, a tag table download and a four-step wizard. Guide: [docs/plcsim-advanced.md](docs/plcsim-advanced.md).

### Electrical circuits

- **Circuit simulator** (`vfactory/circuit`): relay and contactor circuits solved by complex-phasor nodal analysis
  (AC, DC and an ohmmeter network), stepped from event to event inside 20 ms ticks; the result does not depend on the
  order of the devices. Devices: supplies, switches and breakers (with shunt trip), fuses, overload relays, contactors,
  relays, timers, current and speed relays, buttons, limit switches, cam and selector switches, lamps, solenoids,
  motors (star, delta, star-delta, two-speed), control transformers, rectifiers, connectors, terminal strips, PLC
  terminals, and mechanical parts (shafts, axes, handles, clamps, brakes) for machine circuits. Netlists are YAML or
  JSON.
- **Faults and safety.** 14 fault kinds with symptoms and repair actions, fuses that blow on a short circuit, lockout
  and tag, a 10 MΩ multimeter (AC V, DC V, Ω, continuity; a button can be held while measuring) and an event log with
  safety events.
- **Circuit panel.** Schematics drawn with our own GB/T 4728-style symbols (wire and terminal numbers, column zones, a
  contact index under every coil), live wires in colour, the operating panel from the netlist, power, lockout, cabinet
  door, the multimeter with two probes, component information and repairs.
- **Wiring tasks.** Wires are removed from a drawing and students wire terminal to terminal; the result is checked for
  network equivalence and by a powered functional test, so a wrong short blows the fuse.
- **In a control cell.** A cell can contain a circuit part; the PLC terminals of the netlist become the cell's I/O.
  Three open example circuits: start-stop, forward/reverse with double interlock, star-delta.

### Troubleshooting work orders

- **Work-order framework** (`vfactory/teach/workorder.py`): the trainee accepts a repair request, investigates the
  running line, diagnoses, locks out (switch off, tag, test for dead), repairs, test-runs and writes the maintenance
  record. Each trainee and attempt gets a fault variant, injected silently; every step is logged and scored, with
  safety vetoes (★). Teachers see the class table and replay each run next to the standard path. Fault, checklist, diagnosis
  and hint entries are left out of the run log while a work order is open.
- **Food packaging line** (scene s16: filler, capper, labeler, vision check, reject) with a sample work order on its
  labeler (five variants).
- **Work-order editor.** Teachers write work orders in a form: the repair request, the test-run acceptance and up to 12
  fault variants (a part, an I/O point or a program defect). An automatic check runs every variant headless, and the
  generated standard path must score full marks before the work order can be saved.

### Teacher tools

- **Class board.** One card per student: current task, step, minutes on the step, score, faults, circuit power and
  lockout. Stuck students (alarm, fault not cleared, safety veto, repeated wrong attempts, too long on one step) come
  first, in red; a click opens the student's task and screen.
- **Remote faults.** Set a fault for one student or the whole class, one random fault each (reproducible when
  regrading); numbered fault switches for circuits.
- **Class control.** Pause the class, broadcast the teacher's sandbox read-only, reset the class's sandboxes.
- **Scoring.** Change the weight of each scoring item; scored submissions are regraded at once. Changing a score needs
  a reason, and every change is logged and shown on the submission, in the grade book and on the score sheet.
- **Paper score sheets.** A4 score sheets with items, points, deductions, the veto checklist and signature lines: blank,
  per student or for the whole class.
- **Publishing.** A course is published in three steps, with a choice of lessons.

### For add-ons

- Hooks `teach.guard`, `teach.card` and `teach.blind`, `student_path()` for an add-on's own student API, grouped
  assignments (`spec.parent`), the web slot `task.group`, route meta `student` and `title`, and `shell.hideAssistant`.
  SimFactory Training Edition uses them for exams and its question bank, which are not in this repository.

### Changed

- `POST /api/teach/submissions/{sub}/review`: changing an existing score by more than 0.05 needs a `reason`; restoring
  the automatic score and a teacher's first grade of a factory task do not.
- Remote fault injection no longer names the fault in the cell event log or the plant log.
- The S7 protocol entry no longer mentions PLCSIM Advanced, which has its own protocol.
- The checklist and run log poll every 10 s after the server refuses a read.
- The ASRS reference program (s13) interlocks the two fork directions.
- CI runs the new checks (projects, rule check, SFC, golden traces, PLCSIM Advanced recordings, SCL round trip,
  circuits, wiring tasks, work orders, the work-order editor, class board, class control, scoring, lesson picking);
  the circuit checks now fail the build when a check fails.

### Fixed

- SCL `GOTO` crashed the compiler.
- The 3D view no longer builds a scene after a fast plant switch unmounted it.
- English: run-log kinds no longer run into the message, scores read "90 pts" instead of "90 min", and the publish
  dialog has a space after "Published to:".

## 6.0.0 (2026-12-09)

### Device access and hybrid lines

SimFactory can now talk to real equipment: read and write points of PLCs, controllers and devices, mix real and virtual
stations in one line, and let customers connect protocols that are not built in. Everything in this release was
verified against protocol simulators and a virtual training bench only, **not on real equipment**. SimFactory is
not a safety system: hardware E-stops and interlocks must stay wired independently. See
[docs/device-access.md](docs/device-access.md), [docs/safety.md](docs/safety.md) and
[docs/首次真机联调清单.md](docs/首次真机联调清单.md) (first connection to a real device, checklist).

- **Connections and points.** A site keeps connections to devices (**Device access** page, `/devices`). A connection
  uses a built-in driver or a device template (`templates/devices/*.yaml`: channels, point table, defaults). Points have
  data type, scaling, deadband, quality (`good`, `uncertain`, `bad`, `stale`, `sim`) and timestamps. Point tables can be
  edited in the UI, exported and imported as Excel, and picked from an OPC UA server by browsing. Test-connect reads
  every point once and writes nothing.
- **Built-in drivers:** Siemens S7 (PUT/GET), Modbus TCP and RTU, OPC UA, MQTT, Mitsubishi SLMP (MC 3E binary), Omron FINS
  (TCP and UDP), HTTP/JSON and serial text. The driver settings form is generated from each driver's schema.
- **Device adapters (SDAP v1).** Devices that need a vendor SDK, a DLL or a private protocol are connected through an
  adapter: a small separate program that speaks JSON over stdio (started by SimFactory) or WebSocket
  (`/api/adapter/v1`, dials in with an API token of the new scope `adapter`). SDKs for Python, Node.js, C# and C++
  (Apache-2.0) and examples are in `sdk/adapter/`; skeletons for EtherNet/IP, FANUC FOCAS and others contain no vendor
  code and are unverified. `python -m vfactory devio conformance` checks an adapter against the protocol. The adapter
  boundary is covered by an additional permission to the AGPL ([ADDITIONAL-PERMISSION.md](ADDITIONAL-PERMISSION.md)).
  Specification: [docs/adapter-protocol.md](docs/adapter-protocol.md).
- **Edge agent.** `python -m vfactory edge` runs the built-in drivers on a workshop PC and dials out to the server as an
  adapter, for devices the server cannot reach directly.
- **Hybrid lines.** Four new blocks: `device` (a real device in the flow, with a virtual stand-in that takes over when
  the device is offline), `shadow` (mirrors a real station's counters into the virtual line), `real_station` (a real
  station in a virtual line, with a part handshake) and `handoff` (passes parts between virtual and real segments).
  An external PLC can now be any device-access connection (`protocol: devio`), also in read-only monitor mode, which
  mirrors the real controller's outputs into the virtual line and builds a real-vs-virtual deviation table; short
  pulses are stretched so they are not lost between polls. The soft PLC can serve its I/O as an S7 server (classic
  S7comm, absolute addressing), so HMI and SCADA software can connect to the virtual line over S7.
- **Real-time lock.** While real equipment is connected to a plant, the plant runs at 1× and cannot be sped up; after a
  pause it does not catch up. The workbench shows the lock and the number of devices online.
- **Editions.** Three features of this release belong to **SimFactory Training Edition** (智能仿真工厂 实训版),
  HoneyMeta's commercial add-on for vocational training, activated with a HoneyMeta Cloud account: the virtual training
  bench (`python -m vfactory bench`: a zero-hardware protocol simulator of a training bench with a physical model and a
  panel page), classroom benches (below) and the wiring check. The core has extension points for add-ons
  (`vfactory/plugins.py`, `GET /api/ext`, web slots in `web/src/addons/`); without an add-on these features are simply
  absent. The open test suite uses a device test rig (`tests/devrig.py`: protocol ports and a point memory, no physics).
- **Safety.** Connections are read-only by default. Writing needs a write permit (who, which points, how long), granted
  by a teacher, engineer or administrator and bound to the PLC program it was granted for; it lapses when the program
  changes or the connection reconnects. Limits, rate limits, interlocks, a watchdog, safe values on connect, pause or stop,
  an address allow-list (`VF_DEVIO_ALLOW`), an audit log of every write and permit, and **Stop all writes** (workbench,
  plant device page, teaching board; any logged-in user may press it).
- **Teaching (Training Edition).** Classroom benches: a bench table, assignment of students to benches, a queue, time limits, and a
  teacher board. A task can require real equipment (`requires: {template, gate, pass}`); with `gate: virtual_pass` a
  student goes to the real bench only after the same program passed on the virtual stand-in. Students without a free
  bench work on the stand-in. Submissions record whether they ran on real or virtual equipment. A wiring check walks
  through the points and reports swapped or dead wires.
- **Diagnosis.** Packet trace per connection (decoded text, CSV and pcap export for S7, Modbus, FINS, SLMP; raw bytes for
  other protocols), connection log, and southbound fault injection (freeze, bad quality, disconnect, stuck, drift,
  dropped writes) in the signal centre.
- **Reports and recordings.** Run reports have an optional **Real vs. virtual** section (devices, deviation statistics
  per point). Recordings include the values of real points, and replay never writes to equipment.
- **API.** `/api/devio/...` (drivers, templates, adapters, connections, test, browse, point tables, trace) and
  `/api/p/<plant>/devio/...` (status, permit, stop, audit, faults, trace, wiring). The licence file has a new feature
  `devio`.
- **Web UI.** New pages **Device access** (site) and **Devices** (per plant), a device tab in the live panel, a device
  badge on flow blocks, the real-time lock and **Stop all writes** in the workbench top bar, the external PLC panel
  with connection picker, monitor switch, deviation table and S7 server card, source and quality columns in the PLC I/O
  table, and (Training Edition) the training-bench board in Teaching.

### Changed

- An external PLC now puts the plant under the real-time lock while it is connected (no speed change, no catching up
  after a pause).
- `PUT /api/p/<plant>/cells/<cell>/plc/external` is limited to teachers, engineers and administrators and checks the
  address allow-list.
- Points from real devices carry their quality into the plant: the OPC UA server reports it as the status code
  (`Good`, `Uncertain`, `Bad`), and MQTT messages carry it in `quality`.
- `GET /api/teach/my` and `/api/teach/my/courses` include each task's `requires`.
- New `VF_BIND`: the address the web server listens on (default `0.0.0.0`; `127.0.0.1` behind a reverse proxy on the
  same host).

### Notes

- New checks: `devio_core`, `devio_drivers`, `devio_safety`, `devio_fault_trace`, `devio_api`, `faces_cross`,
  `adapter_conformance`, `edge_agent`, `plc_s7server`, and the browser walk-through `tests/devio_ui.py`, against the
  device test rig `tests/devrig.py`. The checks of the virtual bench, the hybrid modes with bench physics, classroom
  benches and the end-to-end demo are in the Training Edition.
- Known limitation: in monitor mode, sensors that depend on the part flow (part present, photo-eyes) are not in step
  between the real and the virtual part flow (0.5–1 s); actuator feedback such as cylinder end positions follows within
  100 ms.

## 5.3.0 (2026-12-08)

### Reset and the simulation clock

A plant whose clock runs ahead of the real time (for example at 10× for a week) can now be put back on the current time,
and an MES connected to it can tell the runs apart.

- **Back to now.** Resetting a plant with `start: now` (the showcase, and any plant whose start time is "now") starts
  the clock at the current time. Before, a reset went back to the time of the first start of the server, so a plant
  that had been running for a day restarted a day in the past. The factory list and the workbench show
  "3 days ahead of real time · Back to now" when a `start: now` plant is more than 10 minutes off; the button resets the
  plant and keeps it running. **Reset simulation** in the factory list and **Reset** in the workbench do the same
  (the workbench reset still stops in edit mode).
- **Real time.** A new clock mode follows the real time: 1×, and after a pause the plant catches up with the current
  time. Pick **Real time** in the speed list of the workbench (or in Ctrl+K); picking a speed switches back to the free
  clock. A plant can also start in real time with `clock: realtime` under `plant:` in its YAML; the shipped plants keep
  their speed. Speed and clock mode are kept per plant over resets and server restarts.
- **Runs.** Every start of a plant (server start, reset, rebuild) is a new run with its own number. `run` is in every
  MQTT `_mes` message and in `_status`, and the first `_mes` message of a run is a `sim_reset` event with the reason and
  the previous simulation time. `_mes/part` and `_mes/event` also carry `ts` (the time chosen in the protocol settings),
  and `_status` carries `clock`, `offset_s` (how far ahead of the real time) and `version`; it is now also sent when
  the speed, pause or clock mode changes. See [docs/protocols.md](docs/protocols.md).
- **Serials do not repeat.** Part serials of a `start: now` plant start at run × 100000 (`SH261208300001` is part 1 of
  run 3), so a reset on the same day no longer issues the serials of the previous run again. Plants with a fixed start
  date keep their serials and stay reproducible.
- **No stall during a reset.** A `start: now` plant warms up in a worker thread, so the other plants, the protocol
  servers and the pages keep running during its few seconds of warm-up.
- New `GET /api/p/<plant>/status`: run, clock mode, speed, simulation and real time, offset. `POST /api/p/<plant>/sim`
  takes `{clock: "realtime" | "free"}`; `POST /api/p/<plant>/ctl/reset` takes `{run: true}` to keep running and
  `{reason}`; `POST /api/p/<plant>/restart` takes `{reason}` and returns the new run.
- The teaching MES (desktop client) follows the plant's clock at once after a reset, also backwards.
- New check `tests/reset_check.py` (CI, workbench group).

## 5.2.0 (2026-11-23)

### Renamed: HoneyFactory is now SimFactory (智能仿真工厂)

SimFactory was formerly called **HoneyFactory** (蜂元虚拟工厂). The new name says what the product does: it is a plant
simulator. Chinese: 智能仿真工厂. The copyright holder and licensor are the same: 蜂元科技（郑州）有限责任公司 (HoneyMeta
Technology (Zhengzhou) Co., Ltd.), dev@honeymeta.com.

- Repository: https://github.com/HoneyMeta/SimFactory.
- README (en/zh), docs, NOTICE, COMMERCIAL-LICENSE, CLA, CONTRIBUTING, SECURITY and THIRD-PARTY-NOTICES.
- UI: the page titles, login page, sidebar and the Chinese wordmark images (`web/public/brand/logo-light.png` and
  `logo-dark.png`). Help, tour, course and AI assistant texts, both web catalogues, the backend catalogue, and the
  Chinese source strings that name the product. Generic uses of "virtual factory" (虚拟工厂) are unchanged.
- Docker:
  - The image is `ghcr.io/honeymeta/simfactory` (local build `simfactory:local`).
  - The Compose project is `simfactory`, so containers are named `simfactory-factory-1` and so on.
  - The image variable is `SIMFACTORY_IMAGE` (was `HONEYFACTORY_IMAGE`).
  - The service names `factory` and `factory-test` are unchanged.
- Desktop client: the product name is SimFactory. This covers the window title, tray, Start-menu and desktop
  shortcuts, and the Apps & features entry. The installer is `SimFactory-Setup-<version>.exe` and the portable build is
  `SimFactory-Portable-<version>.zip`.
- OPC UA server application name: `SimFactory OPC UA Server (HoneyMeta)`.
- The operations console TOTP issuer is `SimFactory Ops`. This applies to new enrolments only; existing authenticator
  entries keep working.
- The sister MOM/MES product HoneyMOM is now **SmartMOM** (智能 MOM, https://github.com/HoneyMeta/SmartMOM). This
  changes:
  - links and texts;
  - the IT-layer MES node of the demo plant (`plants/foundry-housing.yaml`, `templates/showcase.yaml`) and its
    translations;
  - the example address in the flow catalogue.

### Kept unchanged for compatibility

These identifiers keep their old names on purpose. Existing installations, scripts, clients and MES integrations need
no change.

| Kept | Why |
|---|---|
| Python package `vfactory`, `python -m vfactory ...` | scripts, services, Docker commands and imports |
| Teaching MES: package `vfmes`, name 蜂元教学 MES / Teaching MES | a separate product inside SimFactory; not part of this rename |
| Environment variables `VF_*` (and `HM_*` set by the teaching MES sidecar) | existing deployments and services |
| Data directories `%LOCALAPPDATA%\HoneyVF`, `%LOCALAPPDATA%\HoneyVF-dev`, `VF_HOME` contents, database file names | the upgraded client and server find their existing data |
| Desktop `appId` `com.honeymeta.vfactory` | same uninstall entry, so upgrades and auto-updates install over the old client. An upgraded client stays in its old install folder; new installs go to `...\Programs\SimFactory` |
| Desktop executable `HoneyVF.exe`, ProgIDs `HoneyVF.Homework` / `HoneyVF.Plant`, package name `honeyvf-desktop` (electron-updater cache folder) | existing file associations, shortcuts and the update cache keep pointing at the right program |
| URL scheme `vfactory://`, file extensions `.vfhw`, `.vfplant`, `.vflic` | files and links already handed out |
| Browser storage keys (`vf_lang`, other `vf_*`) | users keep their settings |
| MQTT topics `vfactory/<plant>/...`, `vfactory/<plant>/_mes/part|event`, `vda5050/...`, and the VDA 5050 `manufacturer` value `VirtualFactory` | MES integrations and recorded datasets subscribe to them |
| OPC UA endpoint path `/vfactory/`, namespace URI `http://honeymeta.cn/vfactory`, root folder `VirtualFactory` and all NodeIds | clients resolve and browse by these |
| Point value `Identification/Manufacturer` = `VirtualFactory` | data value that clients may store or compare |
| PLCopen XML vendor namespace `http://honeymeta.cn/vfactory/ld`; delivery package format name `蜂元交付包 点表格式 v1` | exchanged file formats |
| Teaching-MES data source name `虚拟工厂（示范工厂）` stored in existing databases | still translated; new databases use `智能仿真工厂（示范工厂）` |

Docker volumes of a pre-release Compose test live under the old project name (`honeyfactory_vf-data`). To keep
using them, run `docker compose -p honeyfactory ...`, or copy the volume into `simfactory_vf-data`.

### Docs

- README (en/zh): screenshots of the English UI (workbench 3D, floor plan, soft PLC, signals, teaching, run report).
