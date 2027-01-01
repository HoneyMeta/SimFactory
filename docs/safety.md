# Safety model for real equipment

This document describes what SimFactory 6.0 does to avoid unintended writes to real equipment, and what it does not
do. It applies to device access ([device-access.md](device-access.md)), adapters
([adapter-protocol.md](adapter-protocol.md)) and external PLCs.

## SimFactory is not a safety system

> **SimFactory is not a safety-related control system.** It is not rated to any safety standard (no SIL, no PL). It
> runs on a general-purpose operating system and network with no guaranteed timing. Everything in this document
> reduces the chance of a wrong or unintended write; none of it protects people.
>
> Emergency stops, guard doors, light curtains, two-hand controls, limit switches and every other function that
> protects people or machines must be built in hardware and in the device's own (safety) controller, and must work
> with SimFactory switched off, disconnected or misbehaving.
>
> All mechanisms below were tested only against simulators (the device test rig, the Training Edition's virtual
> training bench, pymodbus, asyncua, the python-snap7 server and others). None was tested on real equipment.

## Layers

| Layer | Where | What it does |
|---|---|---|
| Hardwired safety | the device | E-stop, guards, limits. Not part of SimFactory. |
| Passthrough program | the device's PLC | Output = command AND heartbeat OK AND NOT e-stop AND interlock. Recommended; see below. |
| Read-only by default | connection | A connection is `ro` unless an admin, engineer or teacher makes it `rw`. A `ro` connection never writes a byte. |
| Safety gate | server | Every write from a soft PLC, the UI or a protocol client passes the gate. |
| Write permit | server | Writes need a permit: who, which points, how long, for which program. |
| Heartbeat and safe values | server, adapter, device | Outputs go to safe values when the server, the plant or the link stops. |
| Stop all writes | server | One button, any logged-in user. |
| Audit log | server | Every write, denial, permit and stop is recorded. |

## Recommended device-side wiring

Do not let SimFactory write the PLC's physical outputs directly. Put a small **passthrough program** in the device's
PLC:

```
physical output = command from SimFactory
                  AND heartbeat OK          (the watchdog point toggled within timeout_ms)
                  AND NOT e-stop            (for outputs that move something)
                  AND interlock satisfied
```

Then the e-stop, limits and interlocks stay in the PLC and in the wiring, and the outputs switch off by themselves
when SimFactory stops toggling the heartbeat. The device test rig (`tests/devrig.py`) and the Training Edition's virtual
bench implement this logic. A TIA Portal SCL version for the `sort-s7` layout is in
[examples/s7-passthrough.scl](examples/s7-passthrough.scl) (not tested on a real PLC).

Without a PLC, use remote I/O modules that switch their outputs off after a communication timeout, and set that
timeout.

Suitable outputs: lamps, cylinders, stoppers, small conveyor motors. Robots, servo axes and CNC machines: only status
reading and handshakes (start, program number), never motion control.

## Read-only and read/write connections

- `access: ro` (default): nothing is written, not even safe values or the heartbeat. A soft PLC that wants to write
  gets "shadow" writes (recorded, not sent).
- `access: rw`: set by an admin, engineer or teacher in the connection dialog. Writes are still subject to the gate
  and the permit.
- If the device template has a `watchdog`, an `rw` connection toggles the watchdog point every `period_ms` (default
  200 ms) while it is online.

## The safety gate

Every write by a `device` block (source `plc`), by the UI, or by a protocol client writing `IO/<point>` of a device
block (source `hmi`) is checked in this order. The first rule that applies decides.

| # | Rule | Result |
|---|---|---|
| 1 | The point does not exist, or is not writable. | deny |
| 2 | The connection is `ro`. | shadow (source plc), deny (others) |
| 3 | **Stop all writes** was pressed for this connection. | shadow (plc), deny (others) |
| 4 | The point has `risk: motion`, the value is not "off", and the e-stop is active. "Off" = BOOL false, or the point's `safe` value. The e-stop is active if an `estop` point is true, an `estop_nc` point is false, or either of them reads `bad` or `stale`. | deny |
| 5 | A numeric value outside `limits.min` / `limits.max`. | deny |
| 6 | An interlock `allow_if` expression of this point is false or cannot be evaluated, and the value is not BOOL false. | deny |
| 7 | No valid write permit covers the point. | shadow |
| 8 | More than `limits.max_per_s` writes in the last second, or less than `limits.min_dwell_ms` since the last change. | deny |
| — | otherwise | allow: queued and sent |

- **shadow**: not sent; kept in memory (last 300) and shown on the plant **Devices** page → **Safety** →
  **Shadowed writes** ("what the program wanted to write but was not sent").
- **deny**: not sent; written to the audit log (the same reason at most once every 5 s).
- Interlocks come from the device template: `interlocks: [{write: <point>, allow_if: "<expression>"}]`. The
  expression may use point names of the same connection, constants, `true`/`false`, `and`, `or`, `not`, `!`, `&&`,
  `||`, comparisons and `+ - * /`. Anything else makes the expression invalid, and an invalid expression denies every
  write to its point. A connection without a template has no interlocks.
- Points of a `device` block that are wired to a PLC cannot be written from the UI or a protocol client.

## Write permits

A permit allows writes on one connection that a running plant uses.

| Field | Meaning |
|---|---|
| connection | One connection. The connection must be `rw`. |
| points | All writable points (default) or a list. |
| duration | 0.5–480 minutes, default 20. |
| user | Optional: only this user's writes. |
| program hash | The PLC program the permit was granted for (taken automatically). |
| granted by, note | Recorded in the audit log. |

A permit ends when it expires, when the connection reconnects (new epoch), when the device is stopped (a PLC in STOP)
or refuses the heartbeat, when the PLC program changes, on **Revoke**, and on **Stop all writes**. When a permit ends
early (revoke, program change, stopped device, reconnect detected at the next write), safe values are written. After the
device runs again, a new permit is needed.

Who grants: admins, engineers and teachers (`POST /api/p/<plant>/devio/permit`; UI: plant **Devices** page →
**Grant write permit**, or the teacher's bench board in the Training Edition). For a classroom task with
`gate: virtual_pass` (Training Edition), the permit is refused (409) until the same program has passed on the virtual
stand-in; an admin can override with `force`
([device-access.md](device-access.md#classroom-benches-training-edition)).

## Safe values

Safe values are written at the front of the write queue:

| Event | Connections | Points |
|---|---|---|
| The connection comes online (first connect and every reconnect), before the first heartbeat | every `rw` connection | BOOL outputs and `risk: motion` points (setpoints keep their value) |
| Plant paused (also during replay), or the plant loop stalled for more than 0.5 s | with a permit | all writable |
| E-stop becomes active (rising edge) | used by the plant, with an e-stop point | `risk: motion` |
| The controlling soft PLC is not in RUN (STOP, HALT, ERROR) | of that `device` block | all writable |
| Permit revoked or ended early | that connection | all writable |
| **Stop all writes** | all used by the plant | all writable |
| The plant releases the connection (block removed, plant stopped) | with a permit | all writable |
| A simulated disconnect (southbound fault) starts | with a permit | all writable |
| Bench time is up (classroom benches, Training Edition) | with a permit | all writable |
| Adapter or edge agent: no message from the server for `watchdog_ms` | all on that adapter | the `safe` list |

Which value: the point's `safe` if set; otherwise `false` for BOOL outputs; numeric points without `safe` are not
written; internal points (heartbeat) only if `safe` is set. A `ro` connection writes nothing.

Safe values bypass the gate (they are the off state). They are written only while the connection is online: if the
link is down, they cannot reach the device. That is why the device-side heartbeat check is needed.

On connect, the commands (BOOL outputs and `risk: motion` points) go to their safe values before the heartbeat starts
toggling. Commands left in the device from before a disconnect or a server restart are therefore cleared before a
passthrough program sees the heartbeat again. Numeric setpoints are left as they are; on their own they do not make
the device move.

## Heartbeat

The template's `watchdog: {tag, period_ms, timeout_ms}` names a point that SimFactory toggles every `period_ms` on an
`rw` connection. The device's passthrough program switches its outputs off if the point has not toggled for
`timeout_ms` (the virtual bench also treats "no toggle yet since start" as timed out).

The heartbeat shows that the server process and the link are alive. It does not show that the plant or the PLC
program is running; those cases are covered by the pause / stall and "PLC not in RUN" rules above. Heartbeat writes do
not pass through the gate and need no permit.

Adapters and the edge agent have their own watchdog in the other direction (`watchdog_ms` in `define`, default
2000 ms): without messages from the server they write the safe list themselves and report `degraded`.

## Stop all writes

- Buttons: **Stop writes** in the workbench top bar, **Stop all writes** on the plant **Devices** page, and, in the
  Training Edition, **Stop all writes** on the teacher's bench board (all benches).
- Effect: for every connection the plant uses, the permit is removed, the connection is marked stopped, and safe
  values are written. Further writes are shadowed (soft PLC) or denied until a new permit is granted.
- Any logged-in user may press it, including students, and also when the licence feature `devio` is off
  (`POST /api/p/<plant>/devio/stop`). The bench board's button (Training Edition, `POST /api/teach/benches/stop`) is for teachers,
  engineers and admins.

## What the gate does not cover

- **Mode B (external PLC)**. An external PLC writes the virtual sensor values into the real PLC's input area (M / DB
  for S7). With protocol `devio`, these writes go directly to the connection's write queue: no permit, no limits, no
  interlocks, and **Stop all writes does not stop them**; the connection is not listed as used by the plant. The
  other external protocols (`modbus`, `opcua`, `s7`, servers) behave as before 6.0. Protection here: only teachers,
  engineers and admins can configure an external PLC; addresses must pass the allow-list; a site connection must be
  `rw` when the external PLC is configured (monitor mode excepted), and if it is switched to `ro` later, the writes
  are refused; and the real PLC's program, not SimFactory,
  decides the physical outputs. Use monitor mode (read-only) when the PLC drives real actuators.
- **Heartbeat and safe-value writes** (by design).
- **Writes by anything else** to the device: other software, an engineering tool, an HMI.
- **Timing**. Writes take one or more network round trips and poll cycles (see
  [device-access.md](device-access.md#latency-budget)).

## Other protections

- **Address allow-list** `VF_DEVIO_ALLOW`: by default only private network addresses can be reached
  ([device-access.md](device-access.md#address-allow-list)).
- **Roles**: managing connections and packet traces: admin, engineer, teacher. Registering stdio adapters (commands
  run on the server): admin only. Viewing: any logged-in user.
- **Secrets** (passwords, tokens in driver settings) are encrypted at rest (`data/devio.key`) and masked in the API.
- **One owner**: a connection is used by at most one running plant at a time.
- **No catch-up writes**: writes queued when a link drops are discarded.
- **Fault injection never writes** to the device to create a fault.
- **Replay never writes**: replay pauses the plant, and pausing writes safe values.

## Audit log

`data/devio/audit-YYYYMMDD.jsonl`, one JSON object per line, also on the plant **Devices** page → **Write audit**
(`GET /api/p/<plant>/devio/audit?limit=&days=`). Events: `write` (queued), `deny`, `permit`, `revoke`, `stop_all`,
`estop`, `safe`, `conn_put`, `conn_delete`, and with the Training Edition `bench_*` (bench table, assignments,
applications). Shadowed writes
are not written to the file.

## On-site checklist (short)

The full field checklist is [首次真机联调清单.md](首次真机联调清单.md).

- [ ] The device's e-stop, guards and limits work with SimFactory disconnected.
- [ ] The passthrough program (or remote I/O communication timeout) is loaded, and outputs drop when the heartbeat
      stops (pull the network cable and watch).
- [ ] The connection is created `ro` first; **Test connect** and live values look right; the wiring check passes for
      inputs.
- [ ] Only the points that must be written are writable in the point table; `safe`, `risk: motion`, `limits` and
      the e-stop point (`estop` / `estop_nc`) are set.
- [ ] The connection is switched to `rw` only after the above, and the first permit is short and limited to a few
      points.
- [ ] Output jog in the wiring check, with a person at the device and a hand on the e-stop.
- [ ] **Stop all writes** tested once: outputs go to their safe values.
- [ ] Everyone in the room knows where the hardware e-stop is.
