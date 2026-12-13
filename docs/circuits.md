# Electrical circuits

Since 6.1 SimFactory simulates relay and contactor circuits (`vfactory/circuit`): the control circuits of motors and
machines that electricians wire, measure and troubleshoot. A circuit runs on its own as a lesson, or as a part of a
control cell next to a PLC.

## Simulator

- **Solver:** complex-phasor modified nodal analysis (numpy) for AC, DC and an ohmmeter network in one framework. The
  circuit is stepped from event to event inside 20 ms ticks and solved again only when something switches; the result
  does not depend on the order of the devices. Coils pick up in about 20 ms and drop out in about 10 ms (adjustable per
  device).
- **Devices:** three-phase and DC supplies, switches and breakers (with shunt trip), fuses, overload relays,
  contactors, relays, timers, current and speed relays, push buttons (NO, NC, combined), E-stops, limit switches, cam
  and selector switches, handles, lamps, solenoids and brakes, motors (star, delta, star-delta, two-speed), control
  transformers, rectifiers, resistors, connectors, terminal strips and PLC terminals. Mechanical parts (shafts, axes,
  clamps, handles with positions, brakes) drive limit switches and speed relays in machine circuits.
- **Protection:** a fuse blows on a short circuit, so two contactors switched on together without an interlock blow
  it; an overload relay trips on current and is reset on the panel.
- **Faults:** 14 kinds, such as an open wire, a contact that does not close, an open coil, a blown fuse, a tripped
  overload relay or a missing motor phase. A netlist lists numbered fault points with the symptom a trainee would
  see; each fault has repair actions.
- **Safety:** power on and off, lockout with a tag, the cabinet door. Every action and safety event is logged.

## Multimeter

A 10 MΩ meter is added to the circuit as one more element and the circuit is solved again. Ranges: AC volts, DC volts,
ohms, continuity. The red and black probes are placed on terminals, and a button can be held while measuring.

## Netlists

Netlists are YAML or JSON (`format: vf-circuit`). Three open examples are in `vfactory/circuit/examples`: start-stop,
forward/reverse with double interlock, star-delta. A netlist has:

- `sheets`: the drawings (for example main circuit and control circuit) with their column zones;
- `components`: id, type, label, parameters and where each part is drawn (a contactor's main contacts on the main
  circuit, its coil and auxiliary contacts on the control circuit);
- `wires`: terminal to terminal with a wire number, optionally with bends;
- `machine`: values shown under the schematic (motor speed, current);
- `panel`: the operating panel layout;
- `fault_points`: numbered faults with their symptoms;
- `tests`: functional tests (operate, wait, expect, inject), used to check the netlist and to grade wiring tasks.

Netlists are found in the examples, in the folders of `VF_CIRCUIT_PATH`, in add-ons and in the data folder. Content
maps in `vfactory/circuit/examples/i18n` translate labels and symptoms.

## Circuit panel

The circuit panel (left sidebar, also a floating window that opens by itself for students) shows the schematic with
GB/T 4728-style symbols drawn by SimFactory: wire and terminal numbers, device codes (textbook codes or the new GB
codes), column zones, the contact index under every coil and cross-sheet references. Live wires are coloured (the
teacher can turn this off), energised coils, running motors, blown fuses and lit lamps are marked. Next to it are the
operating panel, power, lockout, cabinet door, the multimeter, component information with repairs and the event log.

## Wiring tasks

A wiring task removes wires from a drawing (one sheet, all wires or a list). Students add wires from terminal to
terminal; right click removes one. The check compares the networks (which terminals are connected, not how the wires
run) and runs the netlist's functional tests with power on, so a wrong short blows the fuse and is reported.

## In a control cell

A cell can contain a circuit part: the PLC terminals of the netlist become the cell's I/O, faults are injected as
`circuit:<kind>@<target>` or `circuit:point@<no>`, and scoring rules can test circuit states (`circ`). Circuit lessons
open as scenes `circuit_<netlist id>`.

## API

Under `/api/p/<plant>/cells/<cell>/circuit`: `GET /state` (live state), `POST /operate` (`{dev, action, hold}`), and
routes for the netlist view, measuring, power, lockout, the cabinet door, repairs, adding and removing wires, the event
log (`?since=`), the wiring check and reset (see `vfactory/circuit/api.py`). Fault injection, fault lists and the
live-wire switch are for staff only; students do not see injections in the event log.

## Checks

`tests/circuit_check.py`, `wiring_task_check.py` (offline), `circuit_api_check.py` (server).
