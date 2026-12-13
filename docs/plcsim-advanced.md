# Controlling a cell from PLCSIM Advanced

A control cell can be driven by an S7-1500 that runs in Siemens **PLCSIM Advanced** instead of the built-in soft
PLC. You write the program in the Siemens programming software and download it to a simulator instance; SimFactory
writes the sensor and button states into the instance's inputs (I area) and reads its outputs (Q area) to drive the
actuators, over ordinary S7 communication (PUT/GET, TCP port 102).

In the UI: open the cell's **PLC** panel → **External PLC**, protocol **PLCSIM Advanced**. The **Connection wizard**
button walks through the steps below, with the tag table and the program export at hand.

## What you need

- **PLCSIM Advanced** (its own licence; the newer PLCSIM with the *Advanced* licence type works the same way). It
  simulates the S7-1500 only.
- The **standard PLCSIM** cannot be used: it has no network interface, only the programming software on the same
  computer can reach it.
- The simulator and SimFactory can run on the same computer or on two computers in the same network. With two
  computers the firewall on the simulator side must allow TCP port 102.

## 1. Simulator

1. Start PLCSIM Advanced and set the instance's communication to **TCP/IP (single adapter)** on the network card
   that connects to the SimFactory server (not the local-only communication mode).
2. Create an instance with the **S7-1500** CPU type and give it an unused IP address in that card's subnet (card at
   `192.168.0.10` → instance at `192.168.0.50`, mask `255.255.255.0`).
3. Power the instance on. From the SimFactory server, `ping` the instance's address should answer.

## 2. CPU settings in the programming software

1. New project, add an S7-1500 CPU (for example CPU 1511-1 PN). PROFINET interface → IP address = the instance's IP.
2. Protection & Security → **Access level**: full access (no protection).
3. Protection & Security → Connection mechanisms → **Permit access with PUT/GET communication from remote partner**.
4. Project properties → Protection → **Support simulation during block compilation**. Without it the download stops
   with "block cannot be simulated".
5. If the software asks for a password for confidential PLC configuration data, simulation practice can go without
   one.
6. Signals mapped to a data block (DB) need a DB with **optimized block access** turned off. The default mapping uses
   I and Q addresses only.

## 3. Tags and program

- **Download tag table** (External PLC panel or wizard) gives `PLC_Tags.xlsx`: one row per I/O of the cell in tag
  table `VF_IO`, with the cell's addresses (`%I0.2`, `%Q0.1`, `%IW64` …). Import it under *PLC tags → Import*; the
  program then uses the same names as the cell (`"START"`, `"M1_RUN"`).
- To start from the cell's own program (written in SimFactory, or a scene's reference answer), use **Export SCL**
  (Program menu, or *Export the cell's program* in the wizard). The zip holds external source files; add the files
  under `Sources` as external sources and *Generate blocks from source* in the order `1_UDT`, `2_FB_FC` (by number),
  `3_DB`, `4_OB`. `README.txt` in the zip lists the steps.

## 4. Download and connect

1. Compile the CPU (hardware and software) and download it. In the download dialog choose the PN/IE interface of the
   network card the instance is bound to; the first connection asks whether to trust the PLC's certificate.
2. Switch the CPU to **RUN**.
3. In SimFactory enter the instance IP and press **Test connection**. It reads the CPU's order number, firmware,
   operating state and PDU size, and reads every mapped address once. It writes nothing and does not change the
   cell's control mode.
4. **Apply**. The cell is now controlled by the simulator, and the plant runs in real time (1×) while it is connected.
   Forcing outputs from the PLC panel still works.

## Analog values

SimFactory's analog I/O (`INT`) already carry the raw S7 value, 0…27648 for the measuring range; scale them in the
program with `NORM_X` / `SCALE_X` as on a real analog module. A `REAL` signal mapped to a word address (`%IW` / `%QW`)
is converted to and from that raw range: 0…27648 ↔ 0…100 by default, or the range given in the mapping row
(`"scale": {"raw": [0, 27648], "eng": [0, 50]}`).

## When it does not connect

| Message or symptom | Check |
|---|---|
| Connection times out | Instance powered on; communication mode TCP/IP on the right card; same IP in both places; `ping` from the server; port 102 open |
| Connected, then refused or every read fails | PUT/GET allowed and access level *full access*; download the hardware configuration again after changing them |
| Test shows STOP | Switch the CPU to RUN in the simulator or the programming software |
| "Address cannot be read" for a DB | The DB exists in the program, is large enough, and has optimized block access turned off |
| Download fails: block cannot be simulated | Project properties → Protection → simulation support during block compilation |

## Tested with

PLCSIM Advanced V21 (CPU 1511-1 PN, firmware V2.9) in a virtual machine with TCP/IP single-adapter communication,
SimFactory on the host: tag table import, the SCL export of training scene `s01_motor_latch` built and downloaded,
and the scene run through the simulator (`tests/plc_plcsim_e2e.py` with `VF_PLCSIM_IP`).

API: `POST /api/p/<plant>/cells/<cell>/plc/external/test` (connection test),
`GET /api/p/<plant>/cells/<cell>/plc/external/tags.xlsx?protocol=plcsim` (tag table), `PUT …/plc/external` with
`{"mode": "external", "protocol": "plcsim", "endpoint": "<instance IP>", "rack": 0, "slot": 1}`.
