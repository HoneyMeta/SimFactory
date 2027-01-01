# SDAP v1: SimFactory Device Adapter Protocol

An **adapter** is a separate program that connects SimFactory to devices its built-in drivers do not cover: a vendor
DLL, a CNC or robot SDK, a private protocol, a database. The adapter offers one or more **driver types**. SimFactory
(the **server** below) then opens connections on those drivers exactly like on built-in ones: the same connection
dialog, point tables, quality, safety gate, packet trace.

This document describes the protocol as implemented in SimFactory 6.0 (`vfactory/devio/adapter.py`, protocol string
`sdap/1`). It is meant to be enough to write an adapter in any language without an SDK. SDKs for Python, Node.js, C#
and C++ are in `sdk/adapter/` ([SDKs](#sdks-examples-and-templates)).

> Tested only with the SDK examples and simulated devices (the "sim feeder" station, SQLite, the edge agent against the
> virtual bench). No adapter was tested against a real device.

## Overview

```
SimFactory server                                   adapter process
-----------------                                   ---------------
                      <- hello  (adapter, drivers)
  welcome (accepted) ->
  ping {t} every 500 ms ->                          <- pong {t}
  open {id, conn, driver, config} ->                <- ack {id}
  define {id, conn, tags, watchdog_ms, safe} ->     <- ack {id, errors}
                                                    <- status {conn, state: online}
                                                    <- data {conn, values}   (on change, and periodically)
  write {id, conn, items, deadline_ms} ->           <- ack {id, results}
  browse {id, conn, path} ->                        <- ack {id, items}
  close {conn} ->
```

- Every message is one JSON object, UTF-8, with a string field `op`.
- A message from the server with an integer `id` is a **request**; the adapter answers with
  `{"op": "ack", "id": <same id>, ...}`. An `error` string in the ack means the request failed.
- A message without `id` is a notification and gets no answer.
- One adapter session can carry many connections. Each message about a connection has `conn`: the connection id, a
  string chosen by the server.
- Values on the wire are **raw** device values. Scaling, inversion, dead band and limits are applied by the server.

## Transports

### stdio (the server starts the adapter)

An admin registers the command under **Device access → Adapters** (or
`PUT /api/devio/adapters/<id>` with `{"cmd": "...", "cwd": "...", "env": {...}, "enabled": true}`). The server runs
it with the server's account.

- stdin (server → adapter) and stdout (adapter → server) carry one JSON object per line, terminated by `\n`. A line may
  be up to 4 MiB.
- stdout is for protocol messages only. Write logs to stderr; the server keeps the last 300 stderr lines and shows
  them on the **Adapters** tab.
- The server adds `PYTHONUNBUFFERED=1` and `PYTHONIOENCODING=utf-8` to the environment unless set. Flush stdout after
  every line.
- `hello` must arrive within 10 s; otherwise the process is stopped and restarted.
- When the process exits, the server restarts it after 1, 2, 5, 10, 10, … s. The delay resets after a run of more than
  30 s.
- To stop an adapter the server closes stdin, waits 2 s, then kills the process. An adapter should exit when stdin is
  closed.
- `VF_DEVIO_ADAPTERS=0` on the server: registered stdio adapters are not started.

### WebSocket (the adapter dials in)

The adapter connects to `ws://<host>:8800/api/adapter/v1` (or `wss://` behind an HTTPS proxy). It can run on another
machine, for example the workshop PC that has the vendor software installed.

- One JSON object per text frame.
- Authentication: `Authorization: Bearer <token>` or the query parameter `?token=<token>`. Accepted: an API token with
  the scope **adapter** (Settings → API tokens), or a token of an admin or engineer. A token with the scope adapter is
  accepted only on this endpoint.
- Rejected sockets: bad or missing token (close code 4401), device access switched off with `VF_DEVIO=0` (4403). The
  server closes before it accepts the WebSocket, so most client libraries report a failed handshake (HTTP 403) rather
  than the close code.
- `hello` must arrive within 10 s.
- When the socket drops, the adapter should dial again. The SDKs wait 1, 2, 5, 10 s.
- If an adapter id is already connected, a new session with the same id replaces the old one.
- Connection settings, including secret fields (passwords, tokens), are sent in `open` in clear text. Use `wss://`
  when the adapter is not on the server machine.

## Handshake

### `hello` (adapter → server, first message)

```json
{"op": "hello", "protocol": "sdap/1",
 "adapter": {"id": "focas-lab2", "name": "FOCAS adapter, lab 2", "version": "1.0.0",
             "vendor": "Example", "lang": "csharp", "sdk": "1.0.0"},
 "drivers": [
   {"type": "focas", "label": "FANUC FOCAS",
    "caps": ["read", "write", "trace"],
    "config_schema": {"type": "object", "required": ["host"],
                      "properties": {"host": {"type": "string", "title": "CNC address", "x-order": 1},
                                     "port": {"type": "integer", "title": "Port", "default": 8193},
                                     "poll_ms": {"type": "integer", "title": "Poll period (ms)", "default": 200}}},
    "address_help": "MACRO:500  PMC:D100  STATE:run",
    "tag_templates": [{"tag": "RUN", "address": "STATE:run", "dtype": "BOOL", "access": "r"}]}
 ]}
```

| Field | Rule |
|---|---|
| `protocol` | `sdap/<major>[.<minor>]`. The major version must be 1. |
| `adapter.id` | 1–64 characters, `^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$`. Stable across restarts. |
| `adapter.name`, `version`, `vendor`, `lang`, `sdk` | Free text, shown in the UI. |
| `drivers[].type` | 1–64 characters, `^[a-z0-9][a-z0-9_.\-]{0,63}$`. This is the driver name used in connections. |
| `drivers[].label` | Shown in the driver list. Default: the type. |
| `drivers[].caps` | Any of `read`, `write`, `browse`, `subscribe`, `trace`. Default `["read"]`. The server sends `write` only if `write` is listed and `browse` only if `browse` is listed. |
| `drivers[].config_schema` | JSON Schema object of the connection settings; the UI generates the settings form from it. Built-in drivers use `type`, `title`, `default`, `enum`, `minimum`, `maximum`, `required`, `x-order`, and `"x-secret": true` (stored encrypted, shown masked). Include `poll_ms` and `timeout_ms` if they apply. |
| `drivers[].address_help` | One line of address examples, shown next to the point table. |
| `drivers[].tag_templates` | Example points `{tag, address, dtype, access, scan_ms?}`. The conformance tool tests them when no `--tags` are given. |

### `welcome` (server → adapter)

```json
{"op": "welcome", "protocol": "sdap/1", "server": "SimFactory", "version": "6.0.0",
 "accepted": ["focas"], "rejected": {}, "ping_ms": 500}
```

A driver type is rejected (with a reason in `rejected`) if:

- the type does not match the pattern;
- it has the name of a built-in driver while built-in drivers run in the server (the default; with
  `VF_DEVIO_INPROC=0` an adapter may offer `s7`, `modbus_tcp`, … — this is how the edge agent works);
- another adapter that is still connected already offers it.

A session with no accepted driver stays open.

### `error` (server → adapter)

```json
{"op": "error", "code": "protocol", "msg": "..."}
```

| `code` | Cause | Then |
|---|---|---|
| `hello_expected` | The first message was not `hello`. | The server closes the session. |
| `protocol` | The major protocol version is not 1. | The server closes the session. |
| `adapter_id` | `adapter.id` is missing or invalid. | The server closes the session. |

## Heartbeat

- The server sends `{"op": "ping", "t": <unix ms>}` every 500 ms. The adapter answers `{"op": "pong", "t": <same t>}`.
- The adapter may also send `ping`; the server answers with `pong`.
- **Server side:** if the server receives no message at all from the adapter for 5 s, it drops the session. All
  connections on it go offline (points read `bad`).
- **Adapter side (watchdog):** `define` carries `watchdog_ms`. If the adapter receives no message from the server for
  longer than `watchdog_ms`, it must write the connection's `safe` list to the device and report
  `status degraded`. When server messages arrive again, it reports `status online`. Since the server pings every
  500 ms, silence longer than `watchdog_ms` means the server or the network is gone.

## Connections

### `open` (server → adapter, request)

```json
{"op": "open", "id": 7, "conn": "cnc1", "driver": "focas",
 "config": {"host": "192.168.10.21", "port": 8193, "poll_ms": 200, "timeout_ms": 2000}}
```

`config` is the connection's settings: the defaults of the device template channel (if any) overlaid with the user's
settings, secrets decrypted. Connect to the device, then answer `{"op": "ack", "id": 7}`, or
`{"op": "ack", "id": 7, "error": "connection refused"}`. On error the server retries after 1, 2, 5, 10 s. The server
waits `timeout_ms` + 1 s for the ack of `open`, `define` and `browse`. An `open` for a `conn` that is already open
replaces it.

### `define` (server → adapter, request)

Sent after every successful `open`.

```json
{"op": "define", "id": 8, "conn": "cnc1",
 "tags": [{"tag": "RUN",   "address": "STATE:run", "dtype": "BOOL", "access": "r",  "scan_ms": 200, "deadband": 0},
          {"tag": "SPEED", "address": "MACRO:500", "dtype": "REAL", "access": "rw", "scan_ms": 200, "deadband": 0.5},
          {"tag": "LAMP",  "address": "PMC:Y10.0", "dtype": "BOOL", "access": "w",  "scan_ms": 200, "deadband": 0}],
 "watchdog_ms": 2000,
 "safe": [["LAMP", false]]}
```

| Field | Meaning |
|---|---|
| `tags[].tag` | Point name, unique in the connection. Used in `data`, `write`, `trace`. |
| `tags[].address` | Address in the driver's own syntax. |
| `tags[].dtype` | `BOOL INT DINT UINT UDINT WORD DWORD BYTE SINT USINT REAL LREAL STRING`. |
| `tags[].access` | Seen from SimFactory: `r` = read from the device, `w` = write to the device, `rw` = both. |
| `tags[].scan_ms` | Requested read period (the point's own, or the connection's `poll_ms`). |
| `tags[].deadband` | Report a numeric change only if it is at least this large (optional for the adapter). |
| `watchdog_ms` | Adapter-side watchdog time. From the connection setting `watchdog_ms`, default 2000. |
| `safe` | `[tag, raw value]` pairs to write when the watchdog trips. |

Answer with the points whose address is invalid:

```json
{"op": "ack", "id": 8, "errors": {"SPEED": "MACRO number out of range"}}
```

Always include `errors` (an empty object if all points are valid). Points with errors read `bad` and the connection
shows as degraded. After `define` the adapter reports `status online` and starts reading. An `error` string in the ack
fails the whole connection, which is then reopened with backoff.

### `status` (adapter → server)

```json
{"op": "status", "conn": "cnc1", "state": "online", "peer": "192.168.10.21:8193", "latency_ms": 12}
```

| `state` | Server reaction |
|---|---|
| `online` | Connection online. |
| `degraded` | Connection degraded (logged with `error`). Report `online` when it recovers. |
| `offline` | Logged. On its next cycle the server treats the connection as broken: it sends `close`, and `open` + `define` again after 1, 2, 5, 10 s. |

`error`, `peer`, `latency_ms` are optional and shown in the UI. Two more optional fields go with `degraded`; send them
again (or leave them out when all is well) with every `status`:

| Field | Meaning |
|---|---|
| `tag_errors` | `{tag: reason}` for points that cannot be read at the moment. The other points stay usable. |
| `halted` | Reason text when communication works but the device is not running (a PLC in STOP). Its values count as `stale` and no write permit is given until it runs again. |

### `data` (adapter → server)

```json
{"op": "data", "conn": "cnc1", "t": 1765280000123,
 "values": [["RUN", true, "good", 1765280000101],
            ["SPEED", 1180.5, "good", null],
            ["LAMP", null, "bad", null]]}
```

Each row is `[tag, value, quality, timestamp]`:

| Element | Rule |
|---|---|
| tag | A point from `define`. Unknown names are ignored. |
| value | Raw value: JSON boolean, number or string. With quality `bad` and value `null`, the last value is kept. |
| quality | `good`, `uncertain`, `bad`, `stale`. `null` = good. Any other string, including `sim`, is stored as `bad` (`sim` is reserved for SimFactory's virtual stand-in). |
| timestamp | Device time, Unix epoch, or `null`. Numbers above 1e11 are read as milliseconds, others as seconds. |

The server also accepts rows of 2 or 3 elements (missing quality = good), but the conformance tool requires exactly 4.

Report rules:

- Report every readable point (`r` or `rw`) once after `define`, then on change.
- Report every readable point again at least every 30 s even if unchanged. The server marks a point `stale` after
  max(30 s, 3 × poll period) without a sample. The SDKs send a full set every 5 s.
- `t` is the adapter's send time in ms (informational).

### `write` (server → adapter, request)

```json
{"op": "write", "id": 9, "conn": "cnc1", "items": [["LAMP", true], ["SPEED", 1200]], "deadline_ms": 3000}
```

```json
{"op": "ack", "id": 9, "results": [["LAMP", true, ""], ["SPEED", false, "CNC rejected write: not in MDI mode"]]}
```

- Values are raw. The server has already applied the safety gate (permit, limits, interlocks, e-stop); see
  [safety.md](safety.md). The adapter should still refuse unknown and read-only points.
- `results` has one `[tag, ok, error]` row per item. An item without a row counts as failed. An `error` string in the
  ack fails all items.
- Finish within `deadline_ms` (the connection's `timeout_ms`). If the ack has not arrived after `deadline_ms` + 0.5 s
  (or 1.5 × `deadline_ms`, if that is shorter), the server treats the connection as broken and reopens it.
- The server writes heartbeat points and safe values with ordinary `write` requests.
- Writes are not repeated after a reconnect.

### `browse` (server → adapter, request, only with cap `browse`)

```json
{"op": "browse", "id": 10, "conn": "cnc1", "path": ""}
```

```json
{"op": "ack", "id": 10,
 "items": [{"node_id": "ns=2;s=Line1", "name": "Line1", "kind": "folder"},
           {"node_id": "ns=2;s=Line1.Speed", "name": "Speed", "kind": "variable", "type": "Float"}]}
```

`path` is empty for the root, otherwise a `node_id` from an earlier answer. The built-in OPC UA driver returns these
fields (at most 500 items per level); use the same ones.

### `close` (server → adapter, notification)

```json
{"op": "close", "conn": "cnc1"}
```

Stop reading, disconnect from the device, forget the connection. No answer is required (the SDKs answer with an ack
only if an `id` is present).

### `safe_state` (reserved)

```json
{"op": "safe_state", "id": 11, "conn": "cnc1", "reason": "stop all"}
```

The SDKs, the edge agent and the conformance tool handle this request: write the `safe` list, then ack. The SimFactory
6.0 server does **not** send it; it writes safe values with `write`. Adapters should accept it for forward
compatibility.

### `trace` (adapter → server, optional)

```json
{"op": "trace", "conn": "cnc1", "dir": "tx", "t": 1765280000123, "hex": "0a0b0c", "text": "read MACRO 500"}
```

Raw frames for the packet viewer. `dir`: `tx` (to the device) or `rx`. `hex` is the raw bytes; without `hex`, `text`
is the payload. Stored only while packet recording is on for the connection. In pcap exports, a driver type without a
known port uses the placeholder TCP port 40999.

### `log` (adapter → server, optional)

```json
{"op": "log", "level": "warn", "msg": "CNC alarm 1001", "conn": "cnc1"}
```

`level`: `debug`, `info`, `warn`, `error`. Kept in the adapter log (last 500 entries) and, with `conn`, in that
connection's log.

### Other messages

- The server logs and ignores messages with an unknown `op`, a repeated `hello`, and lines that are not a JSON object
  (counted as bad messages).
- An adapter should answer an unknown request that has an `id` with `{"op": "ack", "id": ..., "error": "unknown op"}`
  and ignore unknown notifications. It must not exit.

## Lifecycle rules

- **Adapter gone** (process exit, socket closed, 5 s silence): every connection on its drivers goes offline; points
  read `bad`; a `device` block falls back to its virtual stand-in.
- **Adapter back**: connections are opened again (`open`, `define`) with a new epoch. Write permits are bound to the
  epoch and must be granted again; queued writes are discarded.
- **Server gone**: the adapter's watchdog writes the safe values and reports `degraded` (the report reaches the server
  once it is back). On stdio, stdin closes: the SDKs write the safe values of every connection and exit.

## Versioning

`protocol` is `sdap/<major>.<minor>`; this document is `sdap/1`. The server accepts any `1.x` and rejects other major
versions with `error protocol`. Within major version 1, new optional fields and new `op` values may be added. Both
sides must ignore unknown fields; adapters must answer unknown requests with an error ack.

## Conformance tool

```bash
# stdio: start the adapter and test it
python -m vfactory devio conformance --cmd "python sdk/adapter/examples/sim-bench/sim_feeder_adapter.py"

# WebSocket: wait for the adapter on ws://127.0.0.1:9771/api/adapter/v1;
# --launch starts it with SDAP_URL / SDAP_TOKEN set
python -m vfactory devio conformance --listen 127.0.0.1:9771 --launch "node sdk/adapter/node/examples/sim_feeder.js"

# a real device: give the open config and the points to test
python -m vfactory devio conformance --cmd "..." --driver focas --config '{"host": "192.168.10.21"}' \
    --tags '[{"address": "PMC:Y10.0", "dtype": "BOOL", "access": "rw"}]' [--json]
```

The tool plays the server. Without `--tags` it uses the driver's `tag_templates`; without `--config`, the schema
defaults; without `--driver`, the first driver in `hello`. Checks, in order:

| Check | Result if not met |
|---|---|
| `hello` is the first message (within 10 s); protocol `sdap/1`; `adapter.id` set; at least one driver; each driver has a `caps` list and a `config_schema` object | FAIL |
| `ping` → `pong` echoing `t` | FAIL |
| `open` → ack | FAIL |
| `define` → ack with `errors` object; tag errors | FAIL; WARN |
| `status online` (or degraded) within 5 s after `define` | WARN |
| every readable point reported within 7 s; every row is exactly `[tag, value, quality, ts or null]` with a valid quality | FAIL |
| `write` of 1 / true → result true; `write` of an unknown point → result false, no crash | FAIL |
| the written value is read back | WARN |
| watchdog: no server message for 1500 ms → `status degraded` | FAIL |
| watchdog: safe value 0 / false written (read back); `status online` after the server is back | WARN |
| `safe_state` handled, adapter still alive | FAIL |
| unknown op with `id` → ack with `error`; adapter still alive | WARN; FAIL |
| `browse` → ack with `items` list (only with cap `browse`) | FAIL |
| `close` handled, adapter still alive | FAIL |
| `open` of an unknown driver → ack with `error` | FAIL |
| stdio: the adapter exits when stdin closes | WARN |

The exit code is 1 if any check fails. **The write and watchdog checks really write to the device** (1 / true, then
the safe value 0 / false). On real equipment, choose test addresses that are safe to switch.

`python -m vfactory devio drivers` lists built-in and plugin drivers and any load errors.

## SDKs, examples and templates

| Language | Path | Transports | Tested |
|---|---|---|---|
| Python | `sdk/adapter/python/simfactory_adapter.py` | stdio, WebSocket | conformance passes (Windows) |
| Node.js | `sdk/adapter/node/` | stdio, WebSocket (Node 22+, token in `?token=`) | conformance passes (Windows, stdio and WebSocket) |
| C# | `sdk/adapter/csharp/` | stdio, WebSocket (`Authorization` header) | conformance passes (Windows: net8.0 stdio and WebSocket, net48 x86 stdio) |
| C++ | `sdk/adapter/cpp/` | stdio only | builds and passes conformance with clang on macOS; MSVC / CMake on Windows not tested |

A driver in an SDK implements `open`, `read`, `write`, `close` (and optionally `browse`, address checking). The SDK
does the handshake, acks, polling at `scan_ms` with change reports and a full report every 5 s, write deadlines,
heartbeat, the adapter-side watchdog, device reconnects (1, 2, 5, 10 s) and WebSocket redial. Python example:

```python
from simfactory_adapter import Adapter, Driver

class MyDriver(Driver):
    type = 'mydev'
    label = 'My device'
    caps = ['read', 'write']
    config_schema = {'type': 'object', 'required': ['host'], 'properties': {'host': {'type': 'string'}}}

    async def open(self, config): ...                # connect; raise on failure
    async def read(self, tags): return {}            # {tag: value} or {tag: (value, quality[, ts_ms])}
    async def write(self, items): return {}          # items [(tag, value)] → {tag: '' (ok) or error}
    async def close(self): ...

if __name__ == '__main__':
    Adapter('my-adapter', 'My adapter', '1.0.0').add(MyDriver).run()
    # stdio: started by SimFactory;  WebSocket: --server ws://host:8800/api/adapter/v1 --token vf_xxx
    # (or SDAP_URL / SDAP_TOKEN)
```

Examples (no real device): `sim_feeder` in every language (a simulated feeder station),
`sdk/adapter/examples/sim-bench/sim_feeder_adapter.py`, and `sdk/adapter/examples/sqlite/` (SQLite cells as points,
address `table.column@rowid`).

Templates in `sdk/adapter/templates/`: `ethernetip-python`, `fanuc-focas-csharp`, `hslcommunication-csharp`,
`kuka-python`, `vendor-dll-csharp-x86`. They are skeletons: they contain no vendor libraries and were **never run
against a device**. Read each README first. Vendor DLLs, SDKs and licence keys are supplied by the customer, stay on
the customer's machine (`lib\` in the template folder) and are never committed to the repository.

The edge agent (`python -m vfactory edge`, see [device-access.md](device-access.md#edge-agent)) is itself an SDAP
adapter that offers the built-in drivers.

## Licence

The SDKs, examples and templates in `sdk/adapter/` are Apache-2.0 (`sdk/adapter/LICENSE`): they can be copied into
closed-source and commercial programs. SimFactory itself is AGPL-3.0. An additional permission
([ADDITIONAL-PERMISSION.md](../ADDITIONAL-PERMISSION.md)) states that a program that talks to SimFactory only through
SDAP (stdio or WebSocket), the HTTP / WebSocket API, or the industrial protocol endpoints is not covered by the AGPL.
Driver plugins loaded into the server process form a combined work with SimFactory and are covered by the AGPL.
