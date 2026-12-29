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
- **Mechanics (7.0):** an axis can have an `enable` condition (the arm of a radial drill moves only while its clamp is
  released). A `two_way` clamp is turned by a reversing motor: forward turns release it to one side, reverse turns
  clamp it and then release it to the other side; it moves only while the motor is driven, not while it coasts. Its
  state shows `released`, `clamped`, `open_pos` and `open_neg`, so a drum switch can clamp the arm again by turning the
  motor the other way. A position switch can give each contact its own actuation (`{t: '11-12', kind: NC, act: {axis:
  ARM, ge: 590}}`), for a combined upper / lower limit switch.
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

Netlists are YAML or JSON (`format: vf-circuit`). Ten open examples are in `vfactory/circuit/examples`, the motor
control circuits of the electrician textbooks: start-stop, forward/reverse with double interlock, star-delta, jog and
run, sequential start (M2 only after M1), two-place control, DC injection braking, two-speed (delta / double star),
automatic return between two limit switches and plug braking with a speed relay. A netlist has:

- `sheets`: the drawings (for example main circuit and control circuit) with their column zones;
- `components`: id, type, label, parameters and where each part is drawn (a contactor's main contacts on the main
  circuit, its coil and auxiliary contacts on the control circuit);
- `wires`: terminal to terminal with a wire number, optionally with bends;
- `machine`: values shown under the schematic (motor speed, current);
- `panel`: the operating panel layout;
- `fault_points`: numbered faults with their symptoms;
- `tests`: functional tests (operate, wait, expect, inject), used to check the netlist and to grade wiring tasks;
- `wiring_tasks`: ready-made wiring tasks (see below);
- `plc_lesson`: for a netlist with PLC terminals, a PLC programming lesson (see "In a control cell").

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

A netlist can declare ready-made tasks under `wiring_tasks` (`{id, name, desc, remove}`, where `remove` is a sheet id,
`all` or a list of wire ids). The examples have 11, such as "wire the control circuit of start-stop" or "wire the main
circuit of star-delta". Each task opens as the scene `circuit_<netlist id>__<task id>`: the circuit with the task's
wires removed.

**As a course:** *Teaching > Courses > Motor Control Circuits: Wiring* takes students through eleven of these tasks, from
start-stop to star-delta, with a quiz per chapter. In the course editor a lesson of the type *Wiring* holds any wiring
task, with your own introduction and hints.

**Assign one to a class:** in *Teaching > Individual Assignments*, the wiring tasks are listed after the PLC scenes.
Students wire on the drawing and click *Submit for Grading*. 60 points go to the connections, by the share that is
right (a wrong connection cancels a right one), and 40 points to the power-on tests. Unfinished work can be handed in.
*Show next step* names a missing connection, and the teacher can open a submission with the student's wiring in it.
Weights can be changed like those of any other task.

## In a control cell

A cell can contain a circuit part: the PLC terminals of the netlist become the cell's I/O, faults are injected as
`circuit:<kind>@<target>` or `circuit:point@<no>`, and scoring rules can test circuit states (`circ`). Circuit lessons
open as scenes `circuit_<netlist id>`.

A netlist with PLC terminals can carry a `plc_lesson`: `reference` (`{st: program}`, a 6.0 program or a PLC project),
`test` (timed steps), `scoring` (rules) and `task_md`. Its scene is then graded like any PLC scene, for example a
machine whose relay control circuit was replaced by a PLC. Test steps operate circuit devices with
`{"t": 0, "op": ["EC1:QS1", "on"]}` or `{"t": 3, "op": ["EC1:H1", "select", "out"]}` (any operation, with an
optional value and hold time); `press`, `release` and `set` also accept `EC1:<device>`. The scene list shows the
number of scoring rules as `plc_lesson`.

## PLC I/O wiring diagram

For a PLC cell, SimFactory can draw the wiring diagram of the PLC from the cell's I/O table
(`vfactory/circuit/iodiagram.py`). The diagram is a real netlist with sheets:

- `pwr`: the 220 V supply of the PLC through a two-pole breaker QF1;
- `di0`, `di1` ...: one sheet per input byte. The 24 V sensor supply L+ / M of the PLC is the top rail. There is one
  field device per BOOL input, wired to its DI terminal with its address. Buttons and E-stops are drawn as SB, and
  selector switches as SA; a three-position switch has positions L / 0 / R and two contacts. Sensors are 3-wire
  switches (brown, black, blue) and cylinder end switches are 2-wire. Turntable and lift positions are limit switches
  SQ. Motor feedback is the overload contact FR 95-96 (NC) or a rotation monitor KS. The common 1M is on the last input
  sheet.
- `dq0` ...: relay outputs, five on one common (1L: Q0.0-Q0.4, 2L: Q0.5-Q1.1 ...), each with its load on a 24 V DC
  supply G1. Motors get a contactor KM, lamps HL, valves a solenoid YV, everything else an interface relay KA.

Two styles: PNP (sourcing: sensors switch +24 V, 1M on M) and NPN (sinking: sensors switch 0 V, 1M on L+).

The diagram is linked to the cell, not a copy of it:

- the cell buttons and switches drive the contacts in the diagram, and sensor contacts follow the parts in the cell;
- the PLC inputs come from the voltage at the DI terminals, and a PLC output closes its relay contact;
- the cell actuators follow the load: a motor runs only if its contactor picks up.

Pressing a button in the circuit panel presses the cell button. Sensors and feedback contacts follow the machine and
cannot be operated. At rest the inputs are the same as without the diagram, so programs and scoring do not change.
The multimeter measures 24 V on a pressed input.

**Faults.** On such a cell, the `wire_break` fault of a part or an I/O point opens the wires of that point in the
diagram (wire numbers = terminals, for example `I0.2` or `Q0.0`). It is not stored in the cell as well. The fault
list, the I/O table and work orders show it as a cell fault (`via` the diagram part); clearing the cell faults closes
the wires. All circuit faults (open coil, contact that does not close, blown fuse ...) can be injected in the diagram
as in any circuit part.

**Turning it on.** A scene opts in with `circuit_layer: {style: pnp|npn}` (in `control/scenes/build.py`): s01
(PNP), s02 (NPN) and s16 (PNP) carry it, and the other scenes keep the layer off. In the teach workspace, staff switch
the diagram of a cell on or off in the circuit panel (`POST .../circuit/io_layer {on, style}`). The diagram is the
cell part `EIO` with `params.io_link`, and the netlist is generated again when the cell loads.

**Review.** The diagram follows common practice for S7-1200-style DC-input / relay-output CPUs. These values are
marked `review: true` for a technician to check:

- the PLC supply (220 V AC) and the breaker QF1 (2 poles, 6 A);
- the 24 V DC load supply G1;
- the DC coil ratings of KM (6 W) and YV (4.8 W);
- one common 1M for all inputs.

No hardware interlock is drawn between forward and reverse contactors; the program does the interlock, as the
scenes grade it.

## API

Under `/api/p/<plant>/cells/<cell>/circuit`: `GET /state` (live state), `POST /operate` (`{dev, action, hold}`), and
routes for the netlist view, measuring, power, lockout, the cabinet door, repairs, adding and removing wires, the event
log (`?since=`), the wiring check, reset and the PLC I/O diagram switch `io_layer` (see `vfactory/circuit/api.py`). Fault injection, fault lists and the
live-wire switch are for staff only; students do not see injections in the event log.

## Checks

`tests/circuit_check.py`, `wiring_task_check.py`, `motor_circuits_check.py` (the ten example circuits: functional
tests, fault points, interlocks, timing), `io_diagram_check.py` (the PLC I/O diagram: drawing rules, PNP / NPN,
links, faults, and the 16 scene reference programs scoring 100 with the diagram on), all offline;
`circuit_api_check.py` (server).
