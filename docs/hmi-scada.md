# HMI and SCADA on a virtual line (mode E)

A real HMI or SCADA (WinCC, MCGS, a touch panel, KingView, Ignition, …) can connect to a running virtual line as if
it were a real plant. Nothing on the SimFactory side is specific to one product; the HMI uses one of the standard
endpoints below.

> **Not verified in WinCC or MCGS.** The endpoints were tested with independent client libraries only: asyncua (OPC
> UA), pymodbus (Modbus TCP) and python-snap7 (S7), in the checks listed at the end, in place of MCGS and WinCC. The step lists below were written from the products' documentation and have not
> been tried in the products. Menu names differ between versions.

## Endpoints

| Endpoint | Address | What it serves | Notes |
|---|---|---|---|
| OPC UA | `opc.tcp://<host>:4840/vfactory/` | every point of every plant: `ns=2;s=<plant>/<device>/<point>` | anonymous, security policy None |
| Modbus TCP (plant) | `<host>:<modbus_port>`, one port per plant from 5020 | every numeric point; holding registers from 1000, `float32` ABCD by default; one unit id per device | addresses in the point table |
| Soft PLC as S7 server | `<host>:102` (configurable), rack 0, slot 1 | the variables of one soft PLC, S7-300/400 style | only standalone PLC blocks, see below |
| Modbus TCP (external PLC server) | `<host>:1502` (default) | the I/O of one control cell whose PLC is set to **External**, protocol `modbus_server` | meant for a real PLC as client; an HMI can read it too |
| MQTT | `<host>:1883` | every point, `vfactory/<plant>/<area>/<device>/<point>` | for SCADA with MQTT |

Point addresses: **Signal centre → Points** (export as Excel or CSV, or OPC UA NodeSet2), or
`GET /api/p/<plant>/points/v2`. Data types and Modbus word order per point: **Signal centre → Protocol settings**.
Writable points (set-points, commands) accept writes; see [protocols.md](protocols.md).

Speed: OPC UA, Modbus and MQTT clients do not lock the plant to real time. Run the plant at 1× during HMI lessons, or
timers and trends on the HMI will not match the wall clock. A client on the S7 server does lock the plant to real
time (see [device-access.md](device-access.md#real-time-lock)).

## Soft PLC as S7 server

Many courses connect WinCC or a panel to the PLC over the S7 channel. A soft PLC can serve its variables as a classic
S7 (S7comm, ISO-on-TCP) server, so the HMI configuration is the same as for an S7-300/400.

Enable it in the PLC workbench: menu **S7 server (for HMI / SCADA)…** → port, rack, slot, listen address. This sets
the PLC block parameter `s7_server: {port: 102, rack: 0, slot: 1, host: "0.0.0.0"}` (port 0 or empty = off). The card
shows **Listening on host:port**, the number of clients, reads and writes, and the variable layout; **Download DB
layout (CSV)** gives the layout (`GET /api/p/<plant>/cells/<block>/plc/s7server/layout.csv`; columns: name, type, DB
address, I/Q/M address, IEC address, comment; UTF-8 with BOM).

Mapping:

- Variables with an `%I`, `%Q` or `%M` address keep it: `%IX0.0` → `I0.0`, `%QW2` → `QW2`, `%MD10` → `MD10`.
- All global variables are also laid out in **DB1** in declaration order, packed like a non-optimised DB: BOOLs as
  consecutive bits, other types by byte with 2- and 4-byte values on even addresses. Function block instances, arrays,
  STRING and LREAL are not in DB1.
- Client writes to Q, M and DB1 are applied before the next PLC scan (the program can overwrite them, as on a real
  PLC). Client writes to I are overwritten by the next input read. Constants are read-only; a write to them is undone
  after the next scan.
- After a new program download, the layout is rebuilt for the new program; download the CSV again.

Limits:

- Only the soft PLC of a standalone **PLC block** can serve S7. The PLC inside a control cell and an external PLC
  cannot. For control-cell lessons use OPC UA or Modbus.
- Absolute addressing only. There is no symbolic (S7-1200/1500 optimised) access and no S7-1200/1500 connection type.
- WinCC and panels cannot change the S7 port; the server must listen on 102. Only one process can use port 102 per IP
  address: other S7 software on the same PC (PLCSIM Advanced, some Siemens services) may already hold it. With several
  soft PLCs, give each its own listen address (`host`).
- On Linux, ports below 1024 need root. Use 1102 with a port redirect from 102, or grant the server the capability to
  bind low ports.
- The server exists only while the plant runs (not in forecast or experiment copies).

## WinCC V7 (classic)

Not verified in WinCC.

OPC UA:

1. Tag Management → Add new driver → **OPC UA WinCC Channel** (WinCC V7.4 SP1 and later).
2. New connection: server URL `opc.tcp://<host>:4840/vfactory/`, security policy None, message security mode None,
   anonymous.
3. Create tags by browsing the server, or with the NodeId as address: `ns=2;s=<plant>/<device>/<point>`.

Modbus TCP:

1. Tag Management → Add new driver → **Modbus TCPIP**.
2. New connection: IP address of the SimFactory server, port = the plant's Modbus port (5020, …), slave address = the
   device's unit id from the point table.
3. Tags: holding registers at the addresses from the point table. If WinCC counts registers from 1, add 1.
   `float32` points are two registers, ABCD unless changed in **Protocol settings**.

S7 (soft PLC S7 server):

1. Tag Management → Add new driver → **SIMATIC S7 Protocol Suite** → channel unit **TCP/IP** (ISO-on-TCP, RFC 1006).
2. New connection: IP address of the SimFactory server (or the S7 server's listen address), rack 0, slot 1 (as set in
   the S7 server card).
3. Tags with absolute addresses from the layout CSV: `DB1.DBX0.0`, `DB1.DBW2`, `M10.0`, `Q0.0`, …

## WinCC in TIA Portal (panels, Comfort / Advanced / Professional / Unified)

Not verified in WinCC.

S7:

1. Connections editor → add a connection, communication driver **SIMATIC S7 300/400**.
2. Interface Ethernet; HMI address = the panel's IP; PLC address = the SimFactory server; rack 0, slot 1.
3. HMI tags: connection = this one, absolute addresses from the layout CSV.

OPC UA (Advanced, Professional, Unified; not Basic panels):

1. Connections editor → communication driver **OPC UA**, server `opc.tcp://<host>:4840/vfactory/`, security None,
   anonymous.
2. HMI tags with the NodeIds from the point table.

## MCGS (昆仑通态)

Not verified in MCGS.

Modbus TCP (the usual path for MCGS):

1. Device window → add a Modbus TCP master (client) device. In MCGS Embedded this is a TCP/IP parent device with a
   Modbus TCP child device; the driver names vary by version.
2. Remote IP = the SimFactory server, remote port = the plant's Modbus port (5020, …), device / station address = the
   device's unit id from the point table.
3. Channels: holding registers (area 4) at the addresses from the point table; MCGS usually counts from 1, so add 1.
   32-bit floats with byte order ABCD (or the order set in **Protocol settings**).
4. Link the channels to MCGS data objects and run in the simulator or on the panel.

S7: if your MCGS version has a Siemens S7-300/400 Ethernet (ISO-on-TCP) driver, connect it to the soft PLC's S7
server as to an S7-300: rack 0, slot 1, port 102, addresses from the layout CSV.

## Checks

`tests/plc_s7server.py` (python-snap7 client against the S7 server: %Q matches the online view, writing an %M start
bit sets the motor output, DB1 matches the layout CSV, a connected client takes the real-time lock), and the protocol
checks `tests/check_protocols.py`, `tests/protocol_check2.py` and `tests/protocol_check3.py` (asyncua and pymodbus
clients). The Training Edition's end-to-end demo also drives these endpoints with pymodbus and asyncua as stand-ins for
MCGS and WinCC.
