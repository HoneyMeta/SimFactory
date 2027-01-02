<div align="center">

<img src="docs/images/banner-en.gif" alt="SimFactory: an open-source virtual factory with real OPC UA, Modbus and MQTT" width="100%" />

<h3>An open-source virtual factory that speaks real OPC UA, Modbus TCP and MQTT</h3>

<p>Process-model simulation of a whole plant, a 3D / floor-plan / flow-chart workbench, a soft PLC with ladder diagram, Structured Text and Siemens-style projects, relay-circuit simulation, and a teaching platform with troubleshooting work orders and automatic grading.<br/>Develop and test MES, SCADA and AI against it as if it were a real plant.</p>

[![Stars](https://img.shields.io/github/stars/HoneyMeta/SimFactory?style=flat-square&logo=github&color=yellow)](https://github.com/HoneyMeta/SimFactory/stargazers)
[![Release](https://img.shields.io/github/v/release/HoneyMeta/SimFactory?style=flat-square&color=blue)](https://github.com/HoneyMeta/SimFactory/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/HoneyMeta/SimFactory/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/HoneyMeta/SimFactory/actions/workflows/ci.yml)
[![Docker](https://img.shields.io/badge/image-ghcr.io%2Fhoneymeta%2Fsimfactory-2496ED?style=flat-square&logo=docker&logoColor=white)](https://github.com/HoneyMeta/SimFactory/pkgs/container/simfactory)
[![Python](https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![Vue](https://img.shields.io/badge/vue-3-42B883?style=flat-square&logo=vuedotjs&logoColor=white)](web/package.json)
[![License](https://img.shields.io/github/license/HoneyMeta/SimFactory?style=flat-square)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/HoneyMeta/SimFactory?style=flat-square)](https://github.com/HoneyMeta/SimFactory/commits)

**English** · [简体中文](README.zh-CN.md)

[Quick start](#-quick-start) · [Screenshots](#-screenshots) · [Features](#-features) · [Protocols](#-protocols) · [Architecture](#️-architecture) · [Docs](docs/) · [SmartMOM](https://github.com/HoneyMeta/SmartMOM)

</div>

<p align="center">
  <img src="docs/images/demo-en.gif" alt="Recorded in SimFactory: a frequency drive keypad in the PID water-supply scene, a palletizing robot cell, and a wiring task that ends with the motor running" width="960" />
</p>

> Formerly **HoneyFactory**: renamed to SimFactory; see [CHANGELOG.md](CHANGELOG.md) for what was kept for compatibility.

> [!TIP]
> **New in 7.2:** data acquisition training. Students read device manuals, set up Modbus, OPC UA and MQTT connections and a
> point list in a virtual gateway, find the registers of devices nobody has described, track down faults, send the data to a
> platform without losing any in an outage, and are graded automatically; teachers make their own acquisition tasks in the
> course editor ([details](docs/data-acquisition.md)). 7.1 brought a new look for every page, ladder programs as block files
> for the Siemens programming software, and a course on wiring motor control circuits.
> On Windows you can also run the [portable zip](#windows-portable-no-installation) without installing anything. See the
> [changelog](CHANGELOG.md).

SimFactory is an open-source virtual factory. It simulates a plant from process models (melting, moulding, machining,
inspection, conveyors, robots, AGVs, people) and publishes every signal over real OPC UA, Modbus TCP and MQTT servers,
so MES, SCADA, data platforms and AI algorithms can be developed and tested against it as if it were a real plant. A
browser workbench edits the plant in 3D, on a floor plan, as a flow chart and as a control and network architecture;
a built-in soft PLC (ladder diagram and Structured Text, from a single program to a Siemens-style project) and HMI
editor run the control layer, and a circuit simulator runs relay and contactor circuits with a multimeter. Courses,
classes, per-student sandboxes, troubleshooting work orders and automatic grading make it a training system for PLC
programming, electrical maintenance and production operations.
Since 6.0 it also connects to real PLCs and devices and runs real and virtual stations in one line.
The backend is Python (FastAPI, asyncua, pymodbus, amqtt), the web UI is Vue 3 with three.js. A demo plant, a
fictional ductile-iron foundry with machining, runs out of the box.

What makes the data useful for testing:

- **Causal signals.** Every point is computed from process formulas, and stations influence each other (a colder
  pour produces more cold shuts downstream, a worn tool grows the bore size).
- **Real protocols.** Standard clients connect directly; writes change the simulation.
- **Controllable.** Change parameters, inject equipment, component, network and protocol faults, add or remove devices
  while it runs.
- **Ground truth.** The full genealogy and the true defects of every part are recorded, so you can score an AI
  algorithm or an MES against what really happened.

It pairs with [SmartMOM](https://github.com/HoneyMeta/SmartMOM), the open-source MOM/MES from the same team: SmartMOM
onboards a SimFactory plant from its standard delivery package and consumes its `_mes` MQTT topics. In a SmartMOM
checkout, `docker compose --profile factory up` runs this image (`ghcr.io/honeymeta/simfactory`) with the demo plant
as SmartMOM's live data source.

<p align="center">
  <img src="docs/images/architecture-en.webp" alt="SimFactory architecture" width="100%" />
</p>

## 🚀 Quick start

### Windows portable (no installation)

Download `SimFactory-<version>-windows-x64.zip` from the
[latest release](https://github.com/HoneyMeta/SimFactory/releases/latest), unzip it and double-click `start.cmd`.
It brings its own Python, needs no administrator rights, keeps its data in the `data` folder next to `start.cmd` and
opens http://localhost:8800 with the demo accounts below. The web UI is reachable from this PC only; for a shared
server use Docker. To build the zip yourself: `tools\build_portable.ps1`.

### Docker (demo)

Requires Docker with Compose v2.

```bash
git clone https://github.com/HoneyMeta/SimFactory.git
cd SimFactory
docker compose up
```

The first run builds the image (a few minutes). Then open http://localhost:8800 and log in as `admin` with password
`honey123` (also `engineer` and the read-only `guest`, same password). The demo class has the teacher `demo_teacher`
(`teach123`) and the students `demo_s01` … `demo_s06` (`123456`). The demo plant `foundry-housing` is running; connect
an OPC UA client to `opc.tcp://localhost:4840/vfactory/`, an MQTT client to `localhost:1883` (topic `vfactory/#`) or
a Modbus client to `localhost:5020`.

For production (no demo accounts, the first start asks you to create the administrator):

```bash
cp docker/env.example .env        # VF_LANG, TZ, ports, AI endpoint ...
docker compose -f docker-compose.yml -f docker/compose.production.yml up -d
```

See [docs/deployment.md](docs/deployment.md) for production, HTTPS, backups and the SaaS mode.

### Manual setup (development)

Requires Python 3.12 and Node.js 20 or later.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cd web && npm ci && npm run build && cd ..

VF_DEMO=1 python -m vfactory serve   # Windows: set VF_DEMO=1 && python -m vfactory serve
```

Open http://localhost:8800. Without `VF_DEMO=1` you get a production install: no accounts; create the administrator
in the browser or with `python -m vfactory create-admin --username admin`. On Windows, `run.cmd` does the same
(`VF_PYTHON` selects the interpreter).

For front-end work, run `npm run dev` in `web/` (Vite dev server; `/api` and `/ws` are proxied to port 8800).

Without a server, fast-forward a plant and print its KPIs:

```bash
python -m vfactory sim --config plants/foundry-housing.yaml --hours 24
```

## 📸 Screenshots

Demo plant: a fictional ductile-iron foundry with machining.

| | |
|---|---|
| ![3D view of the running demo plant in the workbench](docs/images/workbench-3d.webp) | ![Floor plan view of the demo plant](docs/images/floor-plan.webp) |
| Workbench, 3D view: the demo plant running, with live state labels on stations, operators and AGVs | Floor plan view: zones, equipment, material flow links and the control cell |
| ![Soft PLC ladder diagram editor with online monitoring](docs/images/soft-plc-ladder.webp) | ![Signals page with OPC UA, Modbus TCP and MQTT addresses and a tag trend](docs/images/signals.webp) |
| Soft PLC: ladder diagram of the sorting cell with online monitoring, next to the I/O monitor | Signals: OPC UA, Modbus TCP and MQTT endpoints, the tag browser, one tag's addresses and trend, connected clients |
| ![Student sandbox with a graded PLC lesson](docs/images/teaching-sandbox.webp) | ![Run report with KPIs, conclusions, hourly throughput and bottleneck](docs/images/run-report.webp) |
| Teaching: a student's sandbox for a PLC lesson, graded automatically, with the operator panel and run log | Run report: KPIs, generated conclusions, hourly throughput and bottleneck analysis |
| ![PLC project view with the project tree, blocks and online values](docs/images/plc-project.webp) | ![Electrical circuit panel with the control circuit schematic and the multimeter](docs/images/circuit-multimeter.webp) |
| PLC project view (Siemens style): device configuration with a CPU 1214C and an analog module, automatic I/O addresses, system and clock memory | Electrical circuit: forward/reverse control circuit with live wires, operating panel and multimeter |
| ![Troubleshooting work order on the food packaging line](docs/images/work-order.webp) | ![Class board in the teacher console](docs/images/class-board.webp) |
| Troubleshooting work order on the food packaging line: repair request, steps, lockout and tagout, run log | Class board: what each student is doing, on which step and for how long; stuck students first |
| ![Drive keypad with the Siemens-style parameter list of the pump drive](docs/images/drive-keypad.webp) | ![HMI overview screen of the constant-pressure water supply](docs/images/hmi-screens.webp) |
| Frequency drive: keypad, monitor values, terminals and the Siemens-style parameter list of the pump drive (scene s17) | HMI: the water-supply overview with pressure, drive frequency and setpoint, and buttons to the trend and alarm screens |
| ![Palletizing robot handshake scene in 3D](docs/images/robot-handshake.webp) | ![Sensor bench with part numbers, mounting gap and output type](docs/images/sensor-bench.webp) |
| Robot handshake (s18): boxes go on to the palletizing robot only while its arm is clear of the conveyor | Sensor bench: sensors chosen by part number, mounting gap, contact and PNP/NPN output; the wiring diagram is one click away |
| ![Data acquisition gateway with connections, point list and message bytes](docs/images/daq-gateway.webp) | ![Compressor station with a gateway cabinet and five field devices in 3D](docs/images/daq-station.webp) |
| Data acquisition: connections, point list with raw bytes, the messages taken apart, and the device with its manual | The compressor station of the third chapter: gateway cabinet, network devices (blue) and serial instruments (orange) |
| ![OPC UA connection with the address space of a filling machine](docs/images/daq-opcua.webp) | ![MQTT messages of two wireless sensors with topics and JSON fields](docs/images/daq-mqtt.webp) |
| OPC UA: browse the address space of a machine and click the variable for a point | MQTT: topics and messages on the server; a click on a value fills in topic and field |
| ![Register viewer: a range of registers as hexadecimal, bits and numbers, changed ones marked](docs/images/daq-registers.webp) | ![Hot water station, mixing tank and chiller in 3D](docs/images/daq-devices.webp) |
| No register map: remember the values, operate the device and see which registers follow | Hot water station, mixing tank on load cells and chiller of the fifth chapter |
| ![Troubleshooting a serial bus: station scan and work on site](docs/images/daq-faults.webp) | ![Data on the platform with a gap from an outage](docs/images/daq-platform.webp) |
| Troubleshooting: two instruments answer under one station number, and nobody under the other | Upload: what has arrived at the platform; the line was cut, and the messages of that time are missing |

## 🧩 Features

### Simulation and models

- Generic blocks (source, process, batch, buffer, conveyor, inspection, rework, assembly, split, sink, warehouse,
  worker pool, transport fleet) and high-fidelity process models for a foundry and a machine shop: induction furnace
  energy balance, nodularising, sand plant control, defect models for castings, Kienzle cutting force, Taylor tool
  life, tool wear and bore size, borescope inspection with probability of detection. Details in
  [docs/modeling.md](docs/modeling.md).
- Parameters as distributions and formulas, custom formula points, data tables (routings, BOMs, release schedules),
  sub-models, shifts, breaks, products and orders, changeover matrices, Weibull failures, workers with skills who walk
  to the machines that need them.
- Action-level signals for machining centres, moulding lines and robots (door, clamp, spindle, NC block, cylinder
  strokes) published with millisecond timestamps, and action faults such as a leaking cylinder that slows the cycle.
- Several plants run at once; templates for a blank plant, foundry, machine shop, foundry + machining and the full
  demo plant.

### Workbench

- One model, four views: 3D, floor plan (CAD-like: walls, zones, dimensions, AGV road network, DXF underlay), flow
  chart and an architecture view (information systems, network, control, equipment).
- Edit while it runs, like a game-engine editor: run, pause, step, run to a time or a state, speed 1× to 3600×,
  breakpoints on states, values, alarms and KPIs, replay of the last 24 hours, draft → check → trial run → apply with
  undo/redo and versions.
- Runs and resets for MES work: "Back to now" restarts a plant on the current time as a new run, and the real-time
  clock mode keeps it on the wall clock. Part serials and MES messages carry the run number, and a `sim_reset` event
  tells the MES to close what the previous run left open.
- Object panel with every relation of a device: material flow, the PLC that controls it, signal wires with channel and
  live value, network links and the reporting path.
- Workspaces for general use, teaching, design and commissioning; English and Simplified Chinese UI.

### Control layer and soft PLC

- 38 device-level component types (conveyors, sensors, cylinders, stoppers, turntables, lifts, pick-and-place, stacker
  crane, palletizing robot, servo axis, frequency drive, pump, operator panels) with I/O tables and component faults;
  24 training scenes from a motor latch to a packaging line built from function blocks, a constant-pressure water
  supply, a robot handshake, a servo axis and a sensor bench.
- PLC, HMI, switch, gateway, SCADA and MES as separate devices connected by signal wires and network links.
- Soft PLC with its own compiler and virtual machine for ladder diagram and Structured Text: online monitoring,
  forcing, breakpoints, single step, download in run mode, PLCopen XML import/export, I/O timing diagram,
  cross-references. A real PLC can take over a cell over Modbus, OPC UA or S7.
- **Siemens-style projects:** OB1, OB100 and OB30, function blocks with instance DBs, functions, global DBs, PLC data
  types and tag tables; device configuration (CPU 1211C to 1215C, signal boards and modules, automatic addresses,
  system and clock memory); a project view with project tree, block interfaces, watch and force tables, diagnostic
  buffer and download preview. Instruction behaviour is checked in CI against recordings made on PLCSIM Advanced.
  Details in [docs/plc-projects.md](docs/plc-projects.md).
- Rule check (15 rules, such as missing interlocks or a stop button wired as NO), sequential function charts converted
  to ladder, SCL and ladder export and SCL import for the Siemens programming software, and a connector for PLCSIM Advanced
  ([docs/plcsim-advanced.md](docs/plcsim-advanced.md)).

### Electrical circuits

- Relay and contactor circuit simulator (complex-phasor nodal analysis, AC and DC): breakers, fuses, overload relays,
  contactors, timers, buttons, limit switches, motors, transformers, rectifiers and mechanical parts for machine
  circuits; 14 fault kinds with repairs; lockout and tag.
- Schematics with GB/T 4728-style symbols, live wires, an operating panel and a 10 MΩ multimeter with two probes.
- Wiring tasks checked by network equivalence and a powered test; a teacher can assign one to a class and it is graded
  automatically. A circuit can be part of a control cell, with its PLC terminals as the cell's I/O. Example circuits:
  start-stop, forward/reverse, star-delta. Details in [docs/circuits.md](docs/circuits.md).

### Teaching

- Built-in courses: Factory and Equipment Basics, Sensors and Actuators, Production Operations Basics, PLC Control
  Basics (15 lessons), Motor Control Circuits (11 wiring lessons, 4 quizzes), Industrial Data Acquisition (18 labs, 8
  quizzes), Production Line Simulation and Optimization (machining), Foundry Operations, MES Basics.
- Data acquisition labs: a virtual gateway and thirteen field devices; Modbus TCP and RTU with every message taken
  apart byte by byte, OPC UA with a browsable address space, MQTT with topics and JSON messages, a register
  viewer for devices without a register map, troubleshooting of buses, wrong values and MQTT, and the upload to a platform
  with outages. Teachers put together tasks of their own from the devices, points and faults they choose. Details in
  [docs/data-acquisition.md](docs/data-acquisition.md).
- Lesson types: PLC exercise, circuit wiring, data acquisition, production-line task graded by KPI, budget and limit rules, fault
  diagnosis, quiz, "point at the device" and MES tasks; teachers build their own courses in a course editor.
- Classes, roster import, assignments, one sandbox per student (sleeps when idle), automatic grading with anti-cheat
  checks, teacher review, fault injection for troubleshooting exercises, live class progress, grade book export.
- Troubleshooting work orders: accept a repair request, investigate the running line, diagnose, lock out, repair,
  test-run and write the maintenance record; scored with safety vetoes and replayed next to the standard path. A
  form-based editor checks every fault variant automatically before a work order is saved.
- Teacher tools: class board (who is stuck, on which step, for how long), faults for one student or the whole class,
  pause / broadcast / reset the class, adjustable scoring weights with an audit trail of score changes, A4 score sheets
  with signature lines.
- AI tutor that gives hints, not answers (optional), and AI-assisted grading suggestions for the teacher.
- A teaching MES (`vfmes/`: work orders, dispatch and reporting, OEE, quality, SPC, traceability, inventory) that the
  desktop client starts locally for MES lessons. Details in [docs/teaching.md](docs/teaching.md).

### Commissioning and integration

- Signal centre: browse all points with their OPC UA, Modbus and MQTT addresses, live values, trends and writes;
  communication faults per protocol × device × point (disconnect, bad quality, delay, jitter, loss, frozen, stuck,
  drift); recording and replay; message capture.
- Network model: link, switch and gateway faults act on all three protocols along the path device → gateway; gateways
  buffer MES reports while a link is down.
- **Standard delivery package** (`points.xlsx` point table, `layout.dxf` floor plan, `*.glb` 3D models, README), the
  same format SmartMOM's onboarding reads, and a **raw-site mode** that renames tags the way a real integrator would
  (`S7.PLC2.DB10.DBD4`) to test AI-assisted tag mapping against an answer key.
- Test scripts (step tables with assertions over REST, OPC UA and MQTT) in the UI or headless with JUnit output for CI.
- API tokens with scopes, plant restriction, expiry and IP allow-list; OpenAPI documentation at `/docs` and `/redoc`.

### Real equipment and hybrid lines

- **Device access:** read and write points of real PLCs, controllers and devices over Siemens S7, Modbus TCP and RTU,
  OPC UA, MQTT, Mitsubishi SLMP, Omron FINS, HTTP/JSON and serial text; point tables from device templates, Excel or
  OPC UA browsing.
- **Hybrid lines:** real devices and real stations in a virtual line (`device`, `shadow`, `real_station` and `handoff`
  blocks) with a virtual stand-in that takes over when a device is offline; an external PLC in monitor mode with a
  real-vs-virtual deviation table; the soft PLC served as an S7 server for HMI and SCADA software.
- **Your own protocols:** device adapters (SDAP v1, JSON over stdio or WebSocket) with SDKs for Python, Node.js, C# and
  C++ (Apache-2.0) and a conformance check; an edge agent for devices the server cannot reach.
- **Safety:** read-only by default; writing needs a time-limited write permit bound to the PLC program, plus limits,
  interlocks, a watchdog, safe values, an audit log and **Stop all writes**. Hardware E-stops must stay wired
  independently. Tested against protocol simulators only, not yet on real equipment. See
  [docs/device-access.md](docs/device-access.md) and [docs/safety.md](docs/safety.md).
- The virtual training bench, classroom benches, the wiring check, exams with a question bank and mock papers, and the
  machine-tool circuits are part of **SimFactory Training Edition**
  (智能仿真工厂 实训版), HoneyMeta's commercial add-on for vocational training; it is not in this repository.

### Analysis and design

- Time breakdown per device, WIP, lead times, OEE by period, shifting-bottleneck analysis, Sankey and Gantt charts,
  energy with peak demand and time-of-use tariffs.
- Experiments with replications and 95 % confidence intervals, full-factorial designs, multi-objective optimisation
  (genetic algorithm), "fork from now" what-if runs.
- Scenarios (timed faults and operator actions), datasets with ground-truth labels for AI work, reports in Excel, PDF,
  Word and PowerPoint (with your company template), SOP walk-throughs in 3D.

### Platform

- Roles: administrator, engineer, read-only guest, teacher, student, organisation administrator; audit log.
- Self-hosted (plants run on the server) or SaaS mode (accounts, organisations, seats, courses and grades on the server;
  plants run in the desktop clients), signed offline licence files for seats, an operations console with TOTP. See
  [docs/deployment.md](docs/deployment.md).
- Visitor trial for a public demo server (`VF_VISITOR=1`): "Try it without an account" on the login page gives a
  temporary student account for 30 minutes, deleted with its work afterwards. See
  [docs/deployment.md](docs/deployment.md#shared-and-public-servers).
- Windows desktop client (Electron) that runs plants locally, works offline and submits homework to a school server.
  See [docs/desktop-client.md](docs/desktop-client.md).

## 🔌 Protocols

| Service | Default address | Notes |
|---|---|---|
| Web UI and REST API | `http://<host>:8800` | `/api/...`, WebSocket `/ws/<plant>`, OpenAPI at `/docs` and `/redoc` |
| OPC UA | `opc.tcp://<host>:4840/vfactory/` | NodeId `ns=2;s=<plant>/<device>/<point>`, AnalogItemType with EU and range, HistoryRead (24 h), Alarms & Conditions events |
| Modbus TCP | `<host>:5020` and up | one port per plant, one unit per device, holding registers from 1000, `float32` ABCD by default |
| MQTT | `<host>:1883` | embedded broker; `vfactory/<plant>/<area>/<device>/<point>`, writes on `.../set` with `.../set/ack` |
| MQTT for MES | same broker | `vfactory/<plant>/_mes/part` (part events), `vfactory/<plant>/_mes/event` (production log) |
| Delivery package | `GET /api/p/<plant>/delivery.zip` | `points.xlsx`, `layout.dxf`, `models/*.glb`, `README.md` |

Payloads, gateways, faults, protocol settings and test scripts: [docs/protocols.md](docs/protocols.md).

## 🏗️ Architecture

The diagram at the top of this page shows the layers.

- `vfactory/core.py`, `vfactory/models/`: simulation kernel (clock, points, part records, buffers, failures) and
  process models; `vfactory/flow/`: block catalogue, model, edit commands, validation, expressions.
- `vfactory/protocols/`, `vfactory/netmodel.py`, `vfactory/comm.py`: OPC UA, Modbus and MQTT adapters, gateways and
  network faults, communication faults.
- `vfactory/control/`, `vfactory/plc/`: control layer, training scenes, soft PLC (compiler, runtime, projects, rule check,
  SFC, SCL export and import, PLCopen, external PLC drivers); `vfactory/circuit/`: circuit simulator and wiring tasks;
  `vfactory/daq/`: collection gateway, field devices and acquisition tasks.
- `vfactory/server.py`, `editor_api.py`, `runctl.py`, `analysis.py`, `experiment.py`, `report_export.py`,
  `delivery.py`: plant manager and HTTP API, workbench, run control, analysis, experiments, reports, delivery package.
- `vfactory/teach/`, `vfactory/courses/`, `vfactory/tutor.py`: teaching (classes, work orders, class board and control), courses, AI tutor;
  `vfactory/assistant.py`, `copilot.py`: AI assistant; `vfactory/tenancy/`: organisations, seats, licences, SaaS,
  operations console.
- `vfactory/locale/`, `vfactory/i18n.py`: backend translations; content maps in `*/i18n/*.en.json`.
- `vfmes/`: teaching MES; `desktop/`: Electron shell; `web/`: Vue 3 front end, built into `web/dist` and served by the
  backend.
- `plants/`, `templates/`: plant files and templates; `tests/`: offline and API checks (`*_check.py`), browser
  walk-throughs (`*_ui.js`), test scripts.

## ⚙️ Configuration

SimFactory reads environment variables at start-up. The most used ones:

| Variable | Default | Meaning |
|---|---|---|
| `VF_DEMO` | off | `1`: demo accounts (password `honey123`) and the demo class. Off: production install, no accounts. |
| `VF_LANG` | `en` | Server language, `en` or `zh-CN`: default for requests without a language and language of the running plants. |
| `VF_HOME` | program directory | Data directory: `data/` (database, drafts, versions, recordings, sandboxes), `plants/`, `config/`, `logs/`. |
| `VF_MODE` | `selfhost` | `selfhost` or `saas` (see [docs/deployment.md](docs/deployment.md)). Also `config/deploy.json`. |
| `VF_LLM_BASE_URL`, `VF_LLM_API_KEY`, `VF_LLM_MODEL` | – | OpenAI-compatible model endpoint for the AI features. |
| `VF_SANDBOX_MAX_ACTIVE`, `VF_SANDBOX_IDLE_S` | `40`, `600` | Student sandboxes running at once; idle seconds before a sandbox sleeps. |
| `VF_HTTPS` | off | `1`: treat requests as HTTPS behind a proxy that does not send `X-Forwarded-Proto`. |

`python -m vfactory serve` takes `--http` (default 8800), `--opcua` (4840), `--mqtt` (1883), `--modbus` (5020, first
Modbus port) and `--no-mqtt`. The full list, including security, SaaS and desktop-client variables, is in
[docs/configuration.md](docs/configuration.md).

## 🤖 AI configuration

The AI features (the modeling assistant on every page, the AI tutor for students, AI grading suggestions for
teachers) use the OpenAI chat-completions API format (`POST <base_url>/chat/completions`, with tool calling), so they
work with hosted services and with self-hosted servers such as vLLM, Ollama or LM Studio that offer an
OpenAI-compatible endpoint.

Configure the endpoint either with environment variables

```bash
VF_LLM_BASE_URL=https://api.example.com/v1
VF_LLM_API_KEY=...
VF_LLM_MODEL=your-model-name
```

or by copying `config/llm.example.json` to `config/llm.local.json` (in the data directory, git-ignored) and filling it
in. Environment variables take precedence over the file.

SimFactory ships with no model endpoint, model name or key, and no keys are stored in the repository. AI stays off
until all three values are configured; the tutor then falls back to the built-in hints. Model changes proposed by the
assistant are tried on a copy first and applied only after you confirm them. When a model is configured, prompts that
contain model data, plant data and student answers are sent to that endpoint. Desktop clients without their own
configuration use the server's AI proxy (`/api/ai/proxy`), so the key stays on the server.

## 🗺️ Roadmap

Possible next steps, not commitments; discussion and contributions are welcome in the issues:

- more process models and plant templates (injection moulding, assembly, process industry);
- more UI and content languages;
- running the browser walk-throughs (Playwright) in CI;
- a Helm chart;
- server-side re-scoring of homework submitted in SaaS mode;
- desktop clients for Linux and macOS.

## 🤝 Contributing

Bug reports, fixes, translations, process models, plant templates and courses are welcome. Read
[CONTRIBUTING.md](CONTRIBUTING.md) first. Contributors sign the [CLA](CLA.md) once; the CLA bot asks on your first pull
request. Please follow the [code of conduct](CODE_OF_CONDUCT.md) and report security problems privately as described in
[SECURITY.md](SECURITY.md).

Main repository: https://github.com/HoneyMeta/SimFactory. Read-only mirror for users in China: https://gitee.com/honeymeta/SimFactory (synced automatically).

## 📄 License

Copyright (C) 2026 蜂元科技（郑州）有限责任公司 (HoneyMeta Technology (Zhengzhou) Co., Ltd.)

SimFactory is licensed under the **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)). If you
run a modified version for users over a network, the AGPL requires you to offer them its source code.

A **commercial license** is available for organisations that want to use SimFactory without the AGPL obligations, for
example in a proprietary training product or a hosted service, and it can include support with an SLA. See
[COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md) or contact dev@honeymeta.com, https://www.honeymeta.com.

Third-party components and acknowledgements: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
