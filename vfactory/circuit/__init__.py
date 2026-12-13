"""Relay-and-contactor circuit simulator (7.0, open source): netlists with a schematic, a complex-phasor MNA solver on the
simulation clock, a virtual multimeter, faults, mechanical primitives, an event log, and a wiring-task grader.

    from vfactory.circuit import Circuit, netlist
    c = Circuit('start_stop')            # vfactory/circuit/examples/start_stop.yaml (or a Training Edition machine)
    c.operate('QS', 'on'); c.operate('SB2', 'press', hold=0.3); c.run(1.0)
    c.get('KM1'), c.measure('KM1:A1', 'KM1:A2', 'acv'), c.events

Modules: solver (MNA), devices (component models), mech (shaft / axis / clamp), engine (Circuit), faults, functest
(operate / expect scripts), wiring (wiring tasks), netlist (files, search path, cross references), api (HTTP), scenes (example scenes).
"""
from . import netlist
from .engine import MODES, Circuit
from .faults import KINDS as FAULT_KINDS
from .netlist import NetlistError

__all__ = ['Circuit', 'MODES', 'FAULT_KINDS', 'NetlistError', 'netlist']
