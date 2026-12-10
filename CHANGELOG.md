# Changelog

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
