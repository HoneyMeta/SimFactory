"""Data acquisition training (7.2): a virtual collection gateway and the field devices it reads.

The student configures the gateway as on a real one: connections (protocol, address, serial settings) and a point table (address,
data type, byte order, scale, period). The field devices answer from register maps like those of real instruments; every request
and answer is a real Modbus frame, shown byte by byte in the frame log. Grading runs the student's configuration against the same
devices and compares what the gateway collected with the true values.

  codec    data types, byte orders, Modbus frames and CRC
  field    the devices: small process models + register maps (data/devices.json), how they answer a request
  engine   the gateway: connections, block reads, bus timing, qualities, frame log
  tasks    acquisition tasks (tasks/*.json) as control scenes 'daq_<task>', the hand-in, scoring and what is wrong with a point
  catalog_ext, parts   the two parts of a control cell: the gateway cabinet and a field device
  api      HTTP routes for the gateway window (web/src/panels/daq)

No network is opened: the gateway and the devices live inside the student's sandbox. SimFactory's own OPC UA, Modbus TCP and MQTT
servers (vfactory/protocols) and the access to real equipment (vfactory/devio) are separate from this package.
"""
