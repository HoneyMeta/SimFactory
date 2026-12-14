"""Frequency converter (7.0 V1): a V/f drive with motor and load, three parameter dialects, a keypad, and the places it plugs in.

  model.py      the drive: ramps, V/f, motor and load mechanics, DC link, protection (OC OV LU OL LP LF), terminals
  dialects.py   parameter tables: generic F00…, Siemens-style P0003…P2000, Mitsubishi-style Pr.1…ALLC; fault codes; cross reference
  keypad.py     the keypad: display and keys, operated the way the selected dialect's drives are operated
  parts.py      control-cell parts: 'vfd' (drives a conveyor or pump like a motor), 'pump' (pump + pipe network), 'pressure_tx'
  circuit_dev.py  the drive as a device in the relay-circuit simulator (mains in, motor out, DI / relay terminals)
  tasks.py      six auto-graded drive tasks (scenes 'drive_*')
  wofaults.py   work-order fault category 'vfd' (wrong drive parameters)
  api.py        HTTP: keypad, parameters, cross reference
Docs: docs/drives.md.
"""
from .model import Drive  # noqa: F401
