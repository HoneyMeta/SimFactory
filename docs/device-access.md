# Device access and hybrid lines

SimFactory 6.0 can read from and write to real equipment: PLCs, remote I/O, scanners, scales, HTTP devices, MQTT
sensors, and anything else an adapter can reach. A plant can then mix real and virtual parts: a real PLC controlling a
virtual line, a soft PLC controlling a real training bench, a real station inside a virtual line, and so on.

> **Verification status.** Every driver and every hybrid mode in this document was tested only against protocol
> simulators: the device test rig (`tests/devrig.py`), the virtual training bench of the Training Edition, pymodbus,
> asyncua, the python-snap7 server, pymcprotocol, and our own protocol faces. Nothing was tested on real equipment.
> Before the first connection to a real device, read [safety.md](safety.md) and work through
> [首次真机联调清单.md](首次真机联调清单.md).

> **Editions.** Everything in this document is part of open-source SimFactory except three features of **SimFactory
> Training Edition** (智能仿真工厂 实训版), HoneyMeta's commercial add-on for vocational training: the virtual training
> bench (a zero-hardware protocol simulator of a training bench), [classroom benches](#classroom-benches-training-edition)
> (bench table, queue, teacher board, "virtual first") and the [wiring check](#wiring-check-training-edition). The
> Training Edition is activated with a HoneyMeta Cloud account; without it these features are not shown and their API
> calls return 403. The open-source core works the same either way.

Related documents: [adapter-protocol.md](adapter-protocol.md) (SDAP v1, for writing adapters), [safety.md](safety.md)
(write protection), [hmi-scada.md](hmi-scada.md) (WinCC / MCGS on a
virtual line), [protocols.md](protocols.md) (the plant's own protocol servers).

## Concepts

| Term | Meaning | Where it lives |
|---|---|---|
| Site | All device connections of one server. There is one site, named `default` (the API also accepts `-`). | settings table, key `devio:default` |
| Device template | The point table of one kind of device: channels, points, watchdog, interlocks, virtual stand-in, bench model. | `templates/devices/<id>.yaml`, and `<VF_HOME>/devices/*.yaml` |
| Channel | One communication path of a template. A bench with a PLC and a serial scanner has two channels. Each channel has one driver. | template `channels: [{id, driver, label, defaults, tags}]` |
| Connection | One configured link to one device channel: driver, address, access mode, points. | site, edited on **Device access** |
| Point (tag) | One value on the device: a name, an address, a type, a direction. | template, or the connection's own point table |
| Quality | How trustworthy the current value of a point is. | every value |
| Binding | A block in a plant model that uses connections (`device`, `shadow`, `real_station`, `handoff`, or an external PLC with protocol `devio`). | plant model |

A template with one channel may write `driver`, `defaults` and `tags` at the top level instead of under `channels`.
Template files are re-read at most every 2 s. Other template keys: `id`, `label`, `desc`, `version`,
`watchdog: {tag, period_ms, timeout_ms}`, `interlocks: [{write, allow_if}]`, `twin: {cell: <control cell scene>}`,
`bench: {faces, model, init, gadgets}`.

Built-in templates:

| Template | Channels and drivers | Stand-in scene |
|---|---|---|
| `sort-s7` | `main`: s7 | `s04_sort_color` |
| `conveyor-modbus` | `io`: modbus_tcp; `vfd`: modbus_rtu | `s03_conveyor` |
| `feed-fx5u` | `main`: slmp | `s08_timed_feed` |
| `lift-cp` | `main`: fins | `s11_lift` |
| `station-id` | `main`: modbus_tcp; `rfid`: modbus_rtu; `scanner`, `scale`: serial_text; `vision`: http; `env`: mqtt | none |

These are generic layouts defined by SimFactory. They do not describe any vendor's product.

### Point fields

`access` is seen from the software: `r` = device to software (sensors, states), `w` = software to device (commands),
`rw` = both.

| Field | Meaning | Default |
|---|---|---|
| `name` | Point name. For a `device` block this is the I/O name the soft PLC sees. | required |
| `address` | Driver-specific address (see the driver table). | required |
| `dtype` | `BOOL INT DINT UINT UDINT WORD DWORD BYTE SINT USINT REAL LREAL STRING` | `BOOL` |
| `access` | `r`, `w`, `rw` | `r` |
| `label`, `unit` | Text for the UI. | |
| `scan_ms` | Poll period of this point; 0 = the connection's `poll_ms`. | 0 |
| `deadband` | A numeric change counts only if the absolute change is at least this. | 0 |
| `scale` | `{raw: [lo, hi], eng: [lo, hi], clamp: true/false}`; linear, eng = e0 + (raw − r0)(e1 − e0)/(r1 − r0). | none |
| `invert` | Invert a BOOL. | false |
| `safe` | Value written in the safe state. | BOOL outputs: `false`; numeric: not written; STRING: none |
| `risk` | `none`, `motion`, `process`. An unknown value is read as `motion`. | `none` |
| `limits` | `{min, max, max_per_s, min_dwell_ms}` for writes. | none |
| `role` | `estop` (true = stop) or `estop_nc` (normally closed: false = stop). | none |
| `stretch_ms` | A rising BOOL edge is held at least this long, so short pulses are not lost. | 0 |
| `internal` | Internal point (heartbeat etc.); not given to the PLC. | false |
| `io` | I/O name on the virtual stand-in, if different from `name`. | = `name` |
| `channel` | Channel of the point. | the connection's channel |

Unknown keys are kept and passed through. Writes of NaN or infinity are rejected; integer writes are range-checked
for their type.

### Quality

| Quality | UI label | Meaning |
|---|---|---|
| `good` | Good | Read from the device in time. |
| `uncertain` | Uncertain | The device or adapter reported it; an unknown quality from a driver is also stored as `uncertain`. |
| `bad` | Bad | Read error, or the connection is not online. Every point of a connection that is not online or degraded reads `bad`. |
| `stale` | Stale | The device is stopped (its values are frozen), or quality was good, but no new sample for max(3 × poll period, 0.5 s). For push drivers (MQTT, adapters): max(30 s, 3 × poll period). |
| `sim` | Simulated | The value comes from the virtual stand-in, not from the device. |

Write-only points show the last value written (quality good while online). If a `rw` point does not read back the
written value within max(1 s, 4 × poll period), the connection log says the write did not take effect.

### Connection states

`disabled` → `connecting` → `online` or `degraded` → `offline`. A connection counts as online only after the first
complete read; until then, and after a loss, reconnect waits 1, 2, 5, 10 s. `degraded` means that communication works, but

- some points have address errors or cannot be read (each point shows its reason; the others stay usable),
- the device is stopped. `s7` asks the CPU for its run / stop state once a second, `opcua` reads the server state and, if
  the PLC's own server offers it, the operating mode of the CPU. The values then count as `stale`. A PLC or gateway that
  does not answer the question stays `online`,
- the heartbeat point is refused, so the watchdog on the device side does not work, or
- the adapter reported `degraded`.

While the device is stopped or the heartbeat is refused, no write permit is given, and an existing one ends. Every
time a connection comes online its `epoch` increases by one; write permits are bound to the epoch, so a reconnect ends
them. Writes still queued when the link drops are discarded; nothing is written "late" after a reconnect.

A connection belongs to at most one running plant at a time. Statistics per connection: polls, errors, last and p95
cycle time (last 200 cycles), writes OK / failed, bytes sent / received, reconnects. The log keeps the last 2000
entries. Request timeout = 1.5 × `timeout_ms` (at least 0.2 s).

`access` is `ro` (default) or `rw`. A `ro` connection never writes a byte, not even safe values or the heartbeat.

If the template has a `watchdog` and the connection is `rw`, the connection toggles the watchdog point every
`period_ms` (default 200 ms) while it is online, whether or not a plant uses it. The device side is expected to switch
its outputs off when the toggling stops for `timeout_ms` (see [safety.md](safety.md)).

Secrets in driver settings (fields marked secret: passwords, tokens) are encrypted with a key in `data/devio.key`. The
API returns them as `******`; sending `******` back means "unchanged".

## Built-in drivers

Every driver also has `poll_ms` (default 100, range 10–60000; HTTP: default 500, from 50) and `timeout_ms` (default
2000, range 50–60000). The settings form in the UI is generated from each driver's schema;
`GET /api/devio/drivers` returns the schemas.

| Driver | Protocol | Settings (default) | Address examples | Tested against |
|---|---|---|---|---|
| `s7` | Siemens S7comm (ISO-on-TCP) for S7-1200/1500 with PUT/GET, S7-300/400 | `host`, `port` 102, `rack` 0, `slot` 1 (1200/1500: 1; S7-300: 2), `local_tsap`, `remote_tsap` (hex, e.g. `0x0100`) | `I0.0 Q0.1 M10.2 MB5 MW10 MD20 DB1.DBX0.0 DB1.DBB0 DB1.DBW2 DB1.DBD4` (REAL uses `DBD`) | our S7 face; the face is cross-checked with python-snap7 |
| `modbus_tcp` | Modbus TCP | `host`, `port` 502, `unit` 1, `word_swap` false | `CO0 DI0 IR0 HR0`, `HR10@2` (unit 2) | our Modbus face; cross-checked with pymodbus |
| `modbus_rtu` | Modbus RTU on a serial port or through a serial server (RTU over TCP) | `device` (`COM3`, `/dev/ttyUSB0`; empty for a serial server), `host`, `port` 4001, `unit` 1, `baudrate` 9600, `parity` N/E/O, `stopbits` 1/2, `bytesize` 7/8, `word_swap` | as Modbus TCP | RTU over TCP only, our face; cross-checked with pymodbus (RTU framer). A real serial port was not tested. |
| `opcua` | OPC UA client (asyncua) | `endpoint` (e.g. `opc.tcp://192.168.0.1:4840`; KEPServerEX uses 49320), `username`, `password`, `mode` poll/subscribe (poll), `publish_ms` 100 | `ns=3;s="DB_Line"."Start"`, `ns=4;s=\|var\|CODESYS Control Win V3 x64.Application.GVL.Start`, `ns=2;i=1001` | our OPC UA face; cross-checked with asyncua |
| `mqtt` | MQTT client of a broker | `host`, `port` 1883, `username`, `password`, `client_id`, `qos` 0/1, `write_suffix` `/set`, `retain_write` false | `line1/temp`, `line1/state#result.ok` | our MQTT face |
| `slmp` | Mitsubishi SLMP / MC protocol 3E binary (iQ-R, iQ-F, Q, L) | `host`, `port` 5007, `xy_octal` false (FX5U: true), `network` 0, `station` 255 | `X0 Y10 M100 L5 B1F D200 D200.3 W1A R0 ZR100 SM400 SD210` | our SLMP face; cross-checked with pymcprotocol |
| `fins` | Omron FINS over UDP or TCP | `host`, `port` 9600, `transport` udp/tcp (udp), `dest_node` 0, `src_node` 0 (0 = last octet of the IP) | `D100 D100.05 W10 W10.03 H5 CIO20 20.07` | our FINS face only; the face was checked against byte vectors written from the public manual. No independent implementation was used. |
| `http` | HTTP GET of a JSON document | `url`, `write_url`, `write_method` POST/PUT, `token` (sent as Bearer) | JSON path: `temp`, `result.ok`, `items[0].code` | our HTTP face (stdlib client) |
| `serial_text` | Line-based ASCII on a serial port, RFC 2217 or TCP (scanners, scales) | `device` (`COM3`, `/dev/ttyUSB0`, `rfc2217://host:port`), `host`, `port` 4001, `baudrate`, `parity`, `bytesize`, `stopbits`, `eol` `\r\n`/`\r`/`\n`, `encoding` ascii/utf-8/gbk | see below | our serial face over TCP. A real serial port was not tested. |

Driver notes:

- **s7**: classic S7comm only. Optimised data blocks cannot be read (the PLC answers "address out of range"); use
  non-optimised DBs or OPC UA. On S7-1200/1500, enable "Permit access with PUT/GET communication from remote partner";
  without it the connection opens, but every read and write is refused. Writing the `I` area only has an effect on
  addresses without an input module (the PLC overwrites the process image every cycle). For S7-200 SMART and LOGO!,
  set `local_tsap` / `remote_tsap` by hand: there are no presets, and no TSAP values were tested.
- **modbus_tcp / modbus_rtu**: protocol addresses start at 0 (`HR0` is the first holding register, often written as
  40001). 32-bit values are ABCD; `word_swap: true` gives CDAB. `DI` and `IR` are read-only.
- **opcua**: security policy `None` only; anonymous or user name and password. `mode: subscribe` uses an OPC UA
  subscription with `publish_ms`; if the server grants only a slower interval, the connection test and the log say so.
- **mqtt**: address = topic, or `topic#json.path` to pick a field from a JSON payload. Wildcards are rejected. A write
  publishes to `<topic><write_suffix>`; with `#path` the payload is `{"path": value}`.
- **slmp**: `X`, `Y`, `B`, `W` are hexadecimal unless `xy_octal`. 32-bit values: low word first. In GX Works3, the
  Ethernet port needs an "SLMP connection device" and "allow write during RUN".
- **fins**: 32-bit values: low word first. With FINS/TCP the node numbers come from the handshake.
- **http**: one GET per cycle; a write POSTs (or PUTs) `{path: value}` to `write_url` (default: `url`).
- **serial_text**: three address forms. A regular expression matches lines the device sends by itself
  (`CODE:(\w+)`, group 1 is the value). `command => regex` sends a query and parses the reply
  (`W => ST,GS,([+-]?[\d.]+)`). A template with `{v}` is a write (`SET speed={v}`); a reply `ERR` or `NG` is a failure.
- **mem**: in-memory loopback for tests. Hidden unless `VF_DEVIO_MEM=1`.

More drivers:

- **Plugins** (in the server process): a Python package with the entry point group `simfactory.drivers`, or a file in
  `<VF_HOME>/drivers/*.py`. `python -m vfactory devio drivers` lists all drivers and any load errors. In-process
  plugins form a combined work with SimFactory (AGPL).
- **Adapters** (separate programs, any language): see [adapter-protocol.md](adapter-protocol.md). EtherNet/IP,
  FANUC FOCAS, KUKA, HslCommunication and vendor DLLs exist only as skeletons in `sdk/adapter/templates/`. They contain
  no vendor code and were never run against a device.

## Creating a connection

### In the UI

1. **System → Device access** (`/devices`; admin, engineer, teacher). Tabs: **Connections**, **Adapters**,
   **Packet trace**.
2. **New connection**. Pick a **Device template** and channel (the points come from the template), or pick a
   **Driver** and enter points yourself.
3. Fill in the **Driver settings** (address, port, …). Leave **Read only** unless the connection must write.
4. **Test connect** opens the connection, reads every readable point once, and writes nothing. It shows the time,
   address errors and the values read.
5. Save. The connection starts at once and appears in the list with its state.

Points from a template are read-only in the dialog; **Customize** makes an editable copy for this connection.

### With the REST API

```bash
# a connection from a template, read-only
curl -X PUT http://<host>:8800/api/devio/sites/default/connections/bench1 \
  -H "Authorization: Bearer vf_xxx" -H "Content-Type: application/json" \
  -d '{"label": "Sort bench 1", "template": "sort-s7", "channel": "main", "access": "ro",
       "config": {"host": "192.168.0.10"}}'

# a connection with its own points
curl -X PUT http://<host>:8800/api/devio/sites/default/connections/rio1 \
  -H "Authorization: Bearer vf_xxx" -H "Content-Type: application/json" \
  -d '{"label": "Remote I/O", "driver": "modbus_tcp", "access": "ro",
       "config": {"host": "192.168.0.20", "unit": 1, "poll_ms": 100},
       "tags": [{"name": "B1", "address": "DI0", "dtype": "BOOL", "access": "r"},
                {"name": "LAMP", "address": "CO0", "dtype": "BOOL", "access": "w"}]}'

# test it (reads once, writes nothing)
curl -X POST http://<host>:8800/api/devio/sites/default/connections/bench1/test -H "Authorization: Bearer vf_xxx"
# → {"ok": true, "ms": 41.2, "errors": {}, "notes": [], "values": {"S1": {...}, ...}}
# a point that cannot be read, or a stopped device → "ok": false with "error"; "errors" and "values" are still there
```

Body of `PUT`: `{label, driver?, template?, channel?, access: "ro"|"rw", enabled, config: {...}, tags?: [...]}`.
Either `driver` or `template` is required. With a template, `config` overrides the channel's `defaults`, and `tags`
(if given) replaces the template's points. The connection id may contain letters, digits, `-`, `_`, `.` (at most 64).
`POST /api/devio/test` tests an unsaved configuration (same body).

### Address allow-list

Before connecting, the device address (host name or IP) is checked against `VF_DEVIO_ALLOW`. Default: private
networks only (`127.0.0.0/8, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, 100.64.0.0/10, ::1/128,
fc00::/7, fe80::/10`). A host name is resolved; every address it resolves to must be allowed. `*`, `any` or `all`
turns the check off.

### Environment switches

| Variable | Effect |
|---|---|
| `VF_DEVIO=0` | Device access off: no connections, the adapter endpoint closes new sockets. |
| `VF_DEVIO_ALLOW` | Address allow-list (see above). |
| `VF_DEVIO_INPROC=0` | No device connections from the server process. Drivers with the same names are taken from an adapter (the edge agent). |
| `VF_DEVIO_ADAPTERS=0` | Adapters registered for stdio are not started. |
| `VF_DEVIO_PLUGINS=0` | No plugins from `<VF_HOME>/drivers`. |
| `VF_DEVIO_MEM=1` | Shows the test driver `mem`. |

## Point tables

### Excel

- **Export Excel** in the connection dialog (`GET .../connections/<id>/points.xlsx`).
- **Import Excel** reads a sheet and fills the point table in the dialog; save the connection to keep it
  (`POST /api/devio/points/import`, body: the xlsx file, or `{"xlsx": "<base64>"}`; parses only, saves nothing).
- An empty template sheet: `POST /api/devio/points/template.xlsx`.

The first row holds the column names. The `点名` (name) and `地址` (address) columns are required. Columns may use the
Chinese headers of the exported sheet or these English keys: `name address dtype access label unit scale_raw_lo
scale_raw_hi scale_eng_lo scale_eng_hi scale_clamp invert safe risk role scan_ms deadband stretch_ms io internal
channel limits extra`. `limits` and `extra` are JSON text. Duplicate names are rejected.

### OPC UA browse

For a saved OPC UA connection that is online, **Browse device** in the connection dialog walks the server's address
space and adds the picked nodes as points (`POST .../connections/<id>/browse {"path": ""}`). Only drivers with the
`browse` capability support it (built-in: `opcua`; adapters may declare it).

## Hybrid modes

| Mode | What runs where | Implemented by |
|---|---|---|
| A1 status mirror | A real station runs on its own; its running/fault/count signals drive a virtual block, so OEE, Gantt and `_mes` messages include it. Read only. | block `shadow` |
| A2 motion mirror | A real PLC controls a real machine; the virtual line follows the PLC outputs, and the real inputs are compared with the virtual sensors. Read only. | external PLC, protocol `devio`, **Monitor mode** (`monitor: true`) |
| B hardware in the loop | A real PLC controls a virtual line. Virtual sensors are written to the PLC; PLC outputs drive virtual actuators. | external PLC (protocols `modbus_server`, `modbus`, `opcua_server`, `opcua`, `s7`, `devio`) |
| C soft PLC → real device | The soft PLC program controls a real device. | block `device` wired to a PLC block |
| D mixed line | Some stations are real, the rest virtual; parts are handed over with a handshake. | blocks `real_station`, `handoff` |
| E real HMI / SCADA | A real HMI or SCADA connects to the virtual line. | the plant's OPC UA / Modbus / MQTT servers; PLC block parameter `s7_server` ([hmi-scada.md](hmi-scada.md)) |

Blocks are added in the flow editor like other blocks. Their parameters:

### `device` (mode C)

| Parameter | Meaning | Default |
|---|---|---|
| `template` | Device template. | |
| `slot` | Bench: `auto` = the bench assigned to the student's sandbox (Training Edition, see [Classroom benches](#classroom-benches-training-edition); without it `auto` means the virtual stand-in), or a bench id. | `auto` |
| `conns` | `{channel: connection id}`. | |
| `conn` | Connection of the `main` channel (short form). | |
| `fallback` | `twin` = run the virtual stand-in when the device is not online; `hold` = keep last values, quality bad, block alarm. | `twin` |
| `twin` | Stand-in scene. | the template's `twin.cell` |
| `substep_ms` | Stand-in sub-step. | 20 |
| `follow_shifts`, `idle_kw` | As for other blocks. | |

The block exposes `IO/<point>`, `Panel/<id>`, `Device/Mode` (`real`, `twin`, `hold`, `none`), `Device/Online`,
`Device/Switches`. Its I/O names are the template's point names. Connect it to a PLC block with a signal link and
**all I/O**. In real mode, every pump cycle reads the points, runs the PLC scan, and sends changed outputs through the
safety gate (a write permit is needed; see [safety.md](safety.md)). A value is not sent again until it changes, the
connection reconnects, or safe values were written. Writes to `IO/<point>` from the UI or a protocol client go through
the same gate (source `hmi`); points wired to a PLC cannot be written from outside.

The plant **Devices** page and the live panel's **Device** tab show the connection, mode and values. The tab has
**Wiring check** and **Device access page** buttons.

### `shadow` (mode A1)

Parameters `template`, `slot`, `conns`, `conn`, and `points: {running: RUNNING, fault: FAULT, count: COUNT}` (point
names on the connection). Running → state Executing; fault → Stopped. Each increment of the count moves one part from
the upstream buffer to downstream (or creates a part if there is none upstream); the part record gets `real: true`.
Nothing is written.

### External PLC with protocol `devio` (modes A2 and B)

In the PLC workbench, set the cell's PLC to **External** and choose the protocol **devio**. Two ways to connect:

- **Site connection** (`{conn: <connection id>, mapping?: [{name, addr}]}`): uses a connection from **Device access**.
  Default mapping: I/O name = point name. The connection's points must allow what the PLC side needs: PLC outputs
  readable; in mode B, sensor points writable and the connection `rw`; in monitor mode, sensor points readable. A
  connection made from a device template has the directions of mode C (sensors `r`, commands `w`) and is rejected;
  use **Own driver** with the template instead, or customise the points.
- **Own driver** (`{driver, config, template?, channel?, mapping?}`): a private connection of this block. With a
  template, I/O names are matched to point names (or the point's `io`); without one, give an address per I/O.

Direction follows the PLC, as with the other external protocols: I/O with `dir: in` (virtual sensors) is written to
the PLC; I/O with `dir: out` (PLC outputs) is read. So a template's sensor points are *written* here, into the PLC's
input area (M or DB, see the S7 note above), and its command points are read.

Further settings: `stretch_ms` (minimum hold of a rising input edge; default 2 × poll period), `realtime` (default
true), `monitor`.

Only teachers, engineers and admins can change an external PLC; client protocols must pass the address allow-list.
Writes in mode B do not go through the write permit (see [safety.md](safety.md#what-the-gate-does-not-cover)).

**Monitor mode** (`monitor: true`, A2) writes nothing. The PLC outputs drive the virtual actuators. The PLC inputs are
read and compared with the virtual sensors. The panel table **Virtual vs real** pairs edges of the same direction that
are less than 2 s apart and shows per input: matched edges, mean / max / last time difference in ms (positive = the
real edge came later), unmatched edges, and the total time the two values differed.

**A2 limitation.** The virtual parts are created by the virtual line, not by the real one. Sensors that depend on a
part (on `sort-s7`: `V1_DETECT`, `S1`) switch when a *virtual* part arrives, which is not in step with the real part.
On the virtual bench these sensors differed by 0.5–1 s. Sensors that follow an actuator (cylinder end positions
`P1_FRONT`, `P1_BACK`) stayed below 100 ms; `tests/hybrid_ab.py` asserts below 200 ms for them. Read the deviation
table for actuator feedback; do not take part-sensor deviations as wiring or timing faults. Correcting virtual part
positions from real sensors is not implemented.

### `real_station` and `handoff` (mode D)

`real_station` is a processing block whose work is done by a real station. Ports `in`, `out`, `ng`.

| Parameter | Meaning | Default |
|---|---|---|
| `template`, `slot`, `conns`, `conn` | as for `device` | template `station-id` |
| `handshake` | `{arrived, part_no, start, ack, ready, busy, done, ok, ng, alarm, rfid}` → point names. Empty = the names of the `station-id` template (`ARRIVED PART_NO START ACK READY BUSY DONE OK NG ALARM TAG_UID`). | `{}` |
| `timeout_s` | Timeout of each handshake step. | 30 |
| `min_low_s` | Minimum low time of "part arrived" between two parts. | 0.3 |
| `fallback` | `virtual` = process parts virtually while the station is offline; `stop` = wait. | `virtual` |
| `cycle`, `ng_rate` | Cycle time (s) and NG rate of the virtual fallback. | 10, 0 |

Phases: idle → arrive → wait ready → wait done → wait clear → out. A step that times out raises an alarm and blocks
the station. **Confirm manually** (`Handshake/Confirm`) continues; **Abandon part** (`Handshake/Abandon`) scraps the
part with the reason 交接失败 (handoff failed). When the station reports an RFID / tag id that does not match the part,
the mismatch is logged and counted. Writes need a write permit.

`handoff` only marks a boundary. `dir: v2r` (virtual part arrives → it leaves the model, `REQUEST` is written, wait
for `ARRIVED`) or `r2v` (rising `ARRIVED` → a virtual part is created). Parameters: `handshake: {request, arrived}`
(default `REQUEST`, `ARRIVED`), `pair` (for `r2v`: the matching `v2r` handoff, whose parts are taken back first in,
first out), `min_low_s` 0.3, `transit_s` 10 (time in transit while the real side is offline), `timeout_s` 30,
`template`, `slot`, `conns`, `conn`.

### Mode E

See [hmi-scada.md](hmi-scada.md).

## Real-time lock

While real equipment is connected, the plant runs at 1× wall-clock speed. The lock is held while any of these is true:
a connection used by the plant is online; an external PLC is connected; a client is connected to a soft PLC's S7
server.

- The plant clock is set to real time and speed 1. Changing speed or clock returns 400 ("real equipment online,
  real time only"); the workbench shows **Real time (devices online)** and the chip **Devices x/y online**.
- After a pause or a stall, the plant does not catch up; the lost time is counted as slip (`slip_s` in
  `GET /api/p/<plant>/devio/status`, shown as "x s behind real time").
- The device pump runs every 20 ms while locked (40 ms otherwise). On Windows the timer resolution is set to 1 ms.
- The pump task starts with the first HTTP request the server handles.

## Virtual stand-in and fallback

A `device` block with `fallback: twin` runs the template's stand-in scene (a control cell model) when its connection
is not online, and the soft PLC keeps running against it. Points from the stand-in have quality `sim`. When the
connection comes back, the block switches to real again, takes the real-time lock, and sends its outputs again.
`Device/Switches` counts the switches. With `fallback: hold`, values are held, quality is `bad`, and the block raises
an alarm.

The stand-in is also used where there is no real device by design: plant copies for forecasts and experiments, the
warm-up period, and a sandbox without an assigned bench.

## Report section "Real vs. virtual"

Run reports have an optional section **Real vs. virtual** (虚实对比), exported to Word and PowerPoint. It lists the
real-type blocks (block, type, template, mode, connection, polls / errors, p95, switches) and one deviation table per
external PLC in monitor mode. The section is left out when the plant has neither.

## Recording and replay

Recordings (`data/recordings/*.jsonl.gz`) include real-type blocks (`device`, `real_station`, `shadow`, `handoff`)
every plant step; other blocks are sampled every 2 s. The recording's metadata lists the real block ids. A plant step
is `plant.dt` (default 1 s), so changes shorter than one step can be missing from a recording.

Replay pauses the plant. Pausing writes safe values on connections with a write permit, so a replay never drives real
equipment.

## Packet trace

Each connection keeps a ring buffer of the last 2000 packets. Recording is off by default; switch it on for at most
10 minutes (it switches itself off).

- UI: **Device access → Packet trace**, the **Packets** button of a connection, or the plant **Devices** page →
  **Diagnostics**.
- API: `POST .../connections/<id>/trace {"on": true, "minutes": 10, "clear": true}`, then
  `GET .../connections/<id>/trace?format=json|csv|pcap&since=<seq>&limit=500`.
- CSV columns: time, direction, length, hex, text, explanation. The explanation decodes S7, Modbus TCP / RTU, FINS and
  SLMP frames.
- pcap: each payload is wrapped in Ethernet / IPv4 / TCP between 10.0.0.1 and 10.0.0.2 on the protocol's port (S7 102,
  Modbus TCP 502, SLMP 5007, FINS 9600; FINS/UDP is wrapped in UDP), so Wireshark applies its dissectors. Other
  drivers use placeholder ports: modbus_rtu 40502, serial_text 40001, http 40080, mqtt 41883, opcua 44840, others
  40999. Wireshark decodes S7comm, Modbus TCP and FINS this way; SLMP may show as raw TCP data.

tshark is not required. `tests/devio_fault_trace.py` runs tshark on an exported pcap if it finds it (`PATH`,
`VF_TSHARK`, or `C:\Program Files\Wireshark\tshark.exe`) and otherwise skips that check. Without a local install,
tshark can run in a container:

```bash
docker run --rm -v "$PWD:/data" alpine sh -c "apk add -q tshark && tshark -r /data/bench1.pcap -V"
```

Adapter connections show the packets the adapter reports (`trace` messages). The edge agent sends them only when
started with `--trace`.

## Southbound fault injection

**Signal centre → Communication faults** has the protocol **devio** (device access) with the modes `freeze`, `bad`,
`disconnect`, `stuck`, `drift`, `drop` (drop = writes are dropped). Device = the block that uses the connection;
point = the point name in the connection. These faults change only what the simulation sees (device blocks, soft PLC,
external PLC mapping). They never write to the device to create a fault. A simulated disconnect writes safe values
only if the connection has a write permit. The plant **Devices** page links to it (**Open signal center**);
`GET /api/p/<plant>/devio/faults` lists active faults.

## Wiring check (Training Edition)

The **Wiring check** (plant **Devices** page, or the live panel's **Device** tab) walks through the points of a
device block on a connected device:

- Inputs: the named sensor must switch once (block the light barrier, press the button) and then go back. The check
  detects swapped and shorted inputs. It waits 0.3 s for a value to settle and 15 s for the release.
- Outputs (optional, needs a write permit): **Jog** switches the output on for 0.5 s through the safety gate; confirm
  **Saw it move** or **Did not move**.
- Points can be skipped. Keep the device still while checking (PLC program stopped, no parts moving).

The report is saved to `<VF_HOME>/devio/wiring/<plant>-<block>.json`. Students may run the check.

## Classroom benches (Training Edition)

For a class with several real benches, **Teaching → Benches** (not shown on SaaS) holds the bench table and the
teacher board.

- Bench table: `[{id, name, conns: {channel: connection id}, minutes, template, note}]`. A connection can belong to
  one bench only. `minutes` (default 40) is the time per student.
- A `device` block with `slot: auto` in a student's sandbox uses the bench assigned to that student. A student without
  a bench works on the virtual stand-in.
- Students ask for a bench and wait in a queue; a free bench goes to the next student. When the time is up, the bench
  is released (safe values are written if there was a write permit).
- A task can require real equipment: `requires: {template, gate, pass}`. With `gate: virtual_pass` the student can
  apply for a write permit, and the teacher can grant it, only after the *same* program (same program hash) has a
  scored submission with at least `pass` points (default 60) on the stand-in. Until then `POST .../permit` returns
  409; an admin can override with `force`.
- Teacher board: **Edit bench table**, **Assign**, **Set time**, **Release**, **Grant permit**, **Revoke**,
  **Stop all writes** (all benches).
- Submissions record whether they ran on real, mixed or virtual equipment.

API (teacher, engineer, admin unless noted): `GET / PUT /api/teach/benches`, `POST /api/teach/benches/<bench>/assign`
`|release|extend`, `POST /api/teach/benches/stop`; for students: `GET /api/teach/benches/my?aid=`,
`POST / DELETE /api/teach/benches/request`, `POST /api/teach/benches/apply`.

## Edge agent

Use the edge agent when the server cannot reach the devices: the server is in a data centre or cloud, the benches are
in a workshop network. The agent runs the built-in drivers (and local plugins) on a workshop PC and dials out to the
server as an adapter over one WebSocket. No inbound port is needed in the workshop.

```bash
python -m vfactory edge --server https://sim.example.com --token vf_xxx [--id edge-lab2] [--name "Lab 2"]
                        [--trace] [--mem] [--log INFO]
```

- `--server` (`VF_EDGE_SERVER`): `https://host` is turned into `wss://host/api/adapter/v1`; a `ws://` / `wss://` URL is
  used as given.
- `--token` (`VF_EDGE_TOKEN`): an API token with the scope **adapter** (Settings → API tokens), or a token of an admin
  or engineer.
- `--id` (`VF_EDGE_ID`): adapter id, default `edge-<hostname>`.
- `--trace`: also send raw packets to the server's packet viewer.
- `--mem`: also offer the test driver `mem`.

Set `VF_DEVIO_INPROC=0` on the server. The server then does not connect to devices itself, and connections with
driver `s7`, `modbus_tcp`, … are served by the edge agent without changing their configuration. The address
allow-list is checked on the edge PC (its own `VF_DEVIO_ALLOW`). If the server stays silent longer than the
connection's `watchdog_ms` (default 2000), the agent writes the safe values itself and reports `degraded`. After the
agent reconnects, connections reopen with a new epoch; write permits must be granted again.

## Adapters

An adapter is a separate program that brings drivers the server does not have. It talks SDAP v1 over stdio (started by
the server) or WebSocket (dials in). **Device access → Adapters** lists connected adapters and lets an admin register
stdio adapters (command, working directory, environment). The command runs on the server with the server's account.
Protocol, SDKs and the conformance tool: [adapter-protocol.md](adapter-protocol.md).

## Desktop client

The desktop client's local server starts device access like any other server (unless `VF_DEVIO=0`), and its built-in
drivers connect from the student's PC. When the desktop client is logged in to a server, requests to `/api/devio/...`
are forwarded to that server, so connections and permits are the server's. There is no device-access code specific to
the desktop client. See [desktop-client.md](desktop-client.md).

## Licence

Device access is the licence feature `devio`. It is on unless the licence file sets it off for the organisation. When
off, every `/api/devio/...` and `/api/p/<plant>/devio/...` call returns 403, and an external PLC cannot use the
protocol `devio`. **Stop all writes** (`POST /api/p/<plant>/devio/stop`) works even then.

## Latency budget

Each stage, as implemented:

| Stage | Upper bound | Set by |
|---|---|---|
| Device value changes → driver reads it | one poll period + one request round trip | connection `poll_ms` (default 100; built-in templates 20–50; HTTP 500) |
| Driver → device block / external PLC | one pump period, 20 ms while locked | fixed |
| Soft PLC scan | one scan period | PLC `scan_ms` (default 20) |
| Output → device | the write is sent at once (it wakes the connection loop) + one round trip | — |
| Device reacts | the device's own cycle (PLC scan, passthrough program, valve) | the device |

With `poll_ms` 20 a sensor-to-output loop is bounded by roughly 60 ms plus round trips and the device's cycle; with
`poll_ms` 100, roughly 140 ms. On a 0.3 m/s conveyor 150 ms is 45 mm. This is enough for lamps, cylinders, stoppers,
slow conveyors and sorting exercises. It is not suitable for position synchronisation, servo control or any safety
function.

Measured, loopback only (the virtual bench on the same Windows PC, `tests/hybrid_c.py --quick`, S7, `poll_ms` 20):
1411 polls, 0 errors, p95 poll cycle 2.1 ms. Monitor mode on the same setup: see the A2 limitation above. Pulse
stretching: a 30 ms button pulse survived with `poll_ms` 100 and `stretch_ms` 200 (`tests/hybrid_ab.py`). Real
networks and real devices were not measured.

## REST API

`S` = `/api/devio/sites/default/connections`, `P` = `/api/p/<plant>/devio`. GET calls need any logged-in user; writes
need the role shown. All calls return 403 if the licence feature `devio` is off, except `P/stop`.

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/devio/drivers` | any | Drivers with capabilities and settings schema |
| `GET /api/devio/templates` | any | Device templates, channels, points |
| `GET /api/devio/adapters` | any | Adapter sessions and stdio adapters |
| `PUT / DELETE /api/devio/adapters/<id>` | admin | Register (`{cmd, cwd, env, enabled}`) or remove a stdio adapter |
| `GET S[?values=1]` | any | Connections with state and statistics |
| `GET S/<id>` | any | One connection, with values and the last 200 log lines |
| `PUT S/<id>` | admin, engineer, teacher | Create or replace a connection |
| `DELETE S/<id>` | admin, engineer, teacher | Delete; plants using it switch to the stand-in |
| `POST S/<id>/test` | admin, engineer, teacher | Test connect (optional body = unsaved config) |
| `POST /api/devio/test` | admin, engineer, teacher | Test an unsaved configuration |
| `POST S/<id>/browse` | admin, engineer, teacher | Browse (`{path}`) |
| `GET S/<id>/points.xlsx` | any | Export the point table |
| `POST /api/devio/points/import` | admin, engineer, teacher | Parse an Excel point table |
| `POST /api/devio/points/template.xlsx` | any | Empty point table (or from `{tags}`) |
| `POST S/<id>/trace` | admin, engineer, teacher | Packet recording on/off (`{on, minutes ≤ 10, clear}`) |
| `GET S/<id>/trace` | any | Packets, `format=json\|csv\|pcap`, `since`, `limit` |
| `GET P/status` | any | Connections, permits, blocks, slip, S7 servers |
| `GET P/trace?conn=` / `POST P/trace` | any / admin, engineer, teacher | Packets of a connection the plant uses |
| `POST P/permit` | admin, engineer, teacher | Grant (`{conn, points?, minutes?, user?, note?, program_hash?, force?}`) or revoke (`{revoke: true, conn?, reason?}`) |
| `POST P/stop` | any logged-in user | Stop all writes (`{reason}`) |
| `GET P/audit?limit=&days=` | any | Audit log (limit ≤ 5000, days ≤ 90) |
| `GET P/faults` | any | Active southbound faults |
| `POST P/wiring` | admin, engineer, teacher, student | Training Edition: start a wiring check (`{block?, channel?, points?, outputs?}`) |
| `GET P/wiring[?block=]` | any | Training Edition: progress or the last report |
| `POST P/wiring/{skip,jog,confirm,stop}` | admin, engineer, teacher, student | Training Edition: step the check (`{block, point, ok, note}`) |
| `WS /api/adapter/v1` | adapter token | Adapter dial-in ([adapter-protocol.md](adapter-protocol.md)) |

`P/...` calls return 409 if the plant is not running. Classroom bench calls (`/api/teach/benches...`, Training Edition)
are listed under [Classroom benches](#classroom-benches-training-edition).

The soft PLC's S7 server: `GET /api/p/<plant>/cells/<block>/plc/s7server` (status and layout) and
`.../plc/s7server/layout.csv`.

## Checks

`tests/devio_core.py`, `devio_drivers.py`, `devio_safety.py`, `devio_fault_trace.py`, `devio_api.py`,
`faces_cross.py`, `adapter_conformance.py`, `edge_agent.py`, `plc_s7server.py`; browser walk-through
`tests/devio_ui.py`. They run against protocol simulators and the device test rig `tests/devrig.py` (protocol ports and
a point memory, no physics) on temporary ports. The virtual bench, the hybrid-mode suites with bench physics, classroom
benches and the end-to-end demo are tested in the Training Edition repository.
