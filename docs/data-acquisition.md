# Data acquisition training

Since 7.2 SimFactory has a virtual collection gateway and virtual field devices (`vfactory/daq`) for practising the work
of an industrial data engineer without hardware: read the manual of a device, set up the connection, enter the point
list, and check that the collected values are the ones on the device's own display. The built-in course **Industrial Data
Acquisition** (`data_acquisition`, Chinese and English) is made of these tasks: seven chapters with eighteen labs and
eight quizzes. Modbus TCP and RTU came with 7.2.0, OPC UA and MQTT with 7.2.1, devices without a register map with 7.2.2,
troubleshooting with 7.2.3, the upload to a platform and tasks made by teachers with 7.2.4.

This is a training model inside the simulation. The gateway reads the virtual devices of the task; it does not open
network connections. To connect SimFactory to real equipment see [device-access.md](device-access.md); to read a running
virtual factory over real OPC UA, Modbus TCP and MQTT see [protocols.md](protocols.md).

## What a student does

1. **Read the manual.** Every device has a page with its communication settings and register map, written the way real
   manuals are: some count addresses from 0, some from 1, some in hexadecimal or with the 4xxxx notation. An OPC UA
   machine has an address space instead of a register map, an MQTT device a topic and the fields of its message.
2. **Add the connections.** Modbus TCP: address, port, unit ID. Modbus RTU: serial port, baud rate, parity, stop bits,
   station. All serial connections on one port share one bus. OPC UA: address, port, login, subscription or polling.
   MQTT: address and login of the server; all MQTT devices share this one connection.
3. **Add the points.** Register area, address, data type (16 to 64 bit integers, floating point, single bits), byte order
   (ABCD, CDAB, BADC, DCBA), scale, offset, unit and interval. For OPC UA a node ID, for MQTT a topic and a field such as
   `d.vib.rms` or `values.0.v`; both can be clicked in the address space or in a message once the connection is online.
   Changes take effect at once. The window shows the raw data and how the value was calculated from it.
4. **Compare and check.** The displays of the devices show the true values. *Check* says for every point what is wrong:
   neighbouring register, wrong byte order, signed or unsigned, a similar variable in another folder, a typo in the
   topic, wrong scale, too slow.
5. **Submit.** The configuration is run against the devices for 60 simulated seconds and graded: devices online 20,
   correct values 60 (per point), intervals 10, no faulty connections or points 10.

The message list shows every request and answer; clicking one takes it apart byte by byte, with the transaction number,
function code, addresses, data and checksum. OPC UA services and MQTT packets are listed by name with their content.

## Devices without a register map

Many old installations have lost their documents. Three tasks practise what is done then: of the hot water station and the
mixing tank only the range of registers is known, and the manual of the chiller belongs to an older firmware.

The tool for it is *Registers* at the bottom of the gateway window. It reads a range (area, first address, up to 125) once
a second and shows every register in hexadecimal, as bits, and as 16-bit and 32-bit integers and floating point, the
32-bit ones in a byte order of choice. *Remember values* marks from then on what has changed, down to the single bit, so
operating the device shows which register belongs to it; *Only changed* hides the rest. A click on a number fills area,
address, data type and byte order into the open point, a click on a bit the bit number. The scale stays the student's work.

While such a configuration is graded the devices are operated (set point, valves, stop and start), so a register that only
happens to show a similar number at one moment does not pass. *Check* never names the right address; it says what kind of
mistake it is. Reading a range is not part of the configuration and does not count in the grade.

## Troubleshooting

Three tasks start with a configuration that somebody else made and that has stopped working. The faults are the ones that
come up in real plants, in the settings of the gateway and at the devices:

| Fault | What it looks like |
|---|---|
| Instrument without power | No answer, its display is dark |
| Two instruments with one station number | Garbled answers, and nobody under the other number |
| An instrument was removed, its connection was not | The whole bus slows down: every few seconds it waits for a timeout |
| Signed value read as unsigned, a missing transformer ratio | A value far from the display |
| A 32-bit total read as 16 bits | Starts again at 0 after 65535 |
| Communication part of an instrument hangs | Online, no alarm, but the value never changes |
| Interval too long | The right value, minutes old |
| Two MQTT clients with one client ID | The server cuts the gateway off every few seconds and says why |
| Old messages on the MQTT server | A value although the device is gone or its battery is empty; the window shows how old it is |
| Changed password | The server refuses the login |

Work at the devices is done under *On site* below each device: power, station number, baud rate, restarting the communication
module, replacing the battery. Every device of a kind offers the same, so the list does not tell where the fault is. This
work is part of what is handed in. *Scan stations* in the settings of a serial connection lists the station numbers that
answer. In these tasks *Check* names the symptom of a point, not the cause. Graded are the points that did not work at the
start (80) and whether anything was broken or left behind (20).

## Upload to a platform

In three tasks the collected points have to get to a platform outside the factory. The gateway sends all good points together
in one JSON message, `{"ts": 1793606412000, "values": {"ac1_pressure": 0.71, …}}`, over MQTT. The student enters what the
platform has given out: server, port, client ID, user name, password and topic; and decides on the interval, QoS, the time
stamp and the size of the cache. *Platform* at the bottom of the window shows the other end: which values have arrived, for
which time, and their curves.

*Cut the network* there takes down the line to the outside, and the devices are still collected. What the curve looks like
after the network is back shows whether the settings are right:

| Setting | After an outage |
|---|---|
| Cache 0 | The data of the outage is missing |
| Cache too small | The oldest messages are gone, the gap is at the start |
| QoS 0 | A gateway notices an outage only after some seconds; what it sent in these seconds is lost |
| No time stamp | The platform files everything it gets later under the time of arrival |
| Time stamp in seconds where milliseconds are expected | The data is filed under January 1970 |

Grading runs the configuration, cuts the line for a while and counts the messages that are missing on the platform. A task
says how long a real outage may last (for example 8 hours); whether the cache is large enough for that is calculated from
the interval.

## Tasks made by teachers

The lesson type *Data acquisition* in the course editor takes one of the built-in tasks, or a task of your own: *Make your
own* starts as a copy of the task chosen before.

- **Devices:** up to eight of the thirteen types, each with its address or serial settings. Two devices cannot have the same
  address, and all devices on a serial port need the same baud rate.
- **Points:** tick what has to be collected. Names are filled in and can be changed; the interval is per point.
- **What students find:** nothing, or everything set up. In a finished configuration up to eight faults can be put in: at a
  device (no power, changed station number or baud rate, communication module hangs, battery empty), in its connection (wrong
  address or password) or in a point (address, 32-bit value read as 16, byte order, scale, interval).
- **Upload:** whether the points have to go to a platform, how often, and how long an outage may last without losing data.

The editor says at once what is missing or cannot work, for example a fault that does not show. Everything else is made by
the system: the task text with devices and points below your introduction, the grading (what counts follows from the task;
criteria can be left out), the check and the reference. The trial run grades the start and the reference, and *Preview as
Student* opens the lesson the way students see it. The task is part of the lesson, so it goes along when a course is copied
or exported as a course package.

![The form for an acquisition task in the course editor](images/daq-own-task.webp)

## The gateway

- Points of one connection with the same area and interval whose addresses touch are read with one request.
- A TCP connection has its own line. On a serial port one request runs at a time and takes as long as its bytes need at
  the baud rate, so a slow bus or a station that does not answer delays the others; the window shows the bus load.
- A device that does not answer costs one timeout. After three timeouts in a row the connection counts as offline and is
  tried again every 5 s.
- A device answers with Modbus exception codes for a wrong function, address or quantity.
- OPC UA: a login the server refuses, an unknown node and a folder are reported as such. With a subscription the server
  sends a value only when it has changed; with polling every value is read at every interval.
- MQTT: devices publish at their own interval; the gateway cannot ask for more. The server keeps the last message of a
  topic and sends it to a new subscriber at once. A topic without messages is not an error, so a typo shows up only as
  missing data.
- Everything runs on simulation time and gives the same result every time.

## Devices and tasks

Thirteen devices: compressor controller, pump drive, three-phase power meter, cold store controller, flow meter, and a
temperature and humidity transmitter with Modbus; hot water station, mixing tank and chiller with Modbus, but without a
register map that fits; filling machine and injection moulding machine with OPC UA; wireless vibration sensor and water
meter with MQTT. Each has a small process model, so values move: the compressor loads and
unloads, the filling machine counts bottles, the cold store warms up when its door is opened from the window.

| Task | Practises |
|---|---|
| `daq_m01_compressor` | First connection, scale, a status bit |
| `daq_m02_pump` | Addresses counted from 1, bits of a status word |
| `daq_m03_meter` | 32-bit values, word order, current transformer ratio |
| `daq_m04_cold_flow` | Negative temperatures, totals, two devices |
| `daq_m05_rs485` | Three instruments on one serial bus |
| `daq_m06_station` | A compressor station: five devices, twelve points, TCP and serial |
| `daq_m07_opcua` | OPC UA: browse the address space of a filling machine, tell similar variables apart |
| `daq_m08_mqtt` | MQTT: two wireless sensors on one server, topics, fields in a JSON message |
| `daq_m09_moulding` | A moulding shop: OPC UA with login, MQTT and Modbus TCP together, ten points |
| `daq_m10_unknown` | Hot water station: 24 registers nobody has described, six points |
| `daq_m11_mixer` | Mixing tank: 32-bit values without a data type, signals in a status word |
| `daq_m12_old_manual` | Chiller: the printed register map is older than the control board |
| `daq_m13_bus_faults` | Troubleshooting on a serial bus: power, station numbers, a removed instrument |
| `daq_m14_wrong_values` | Troubleshooting: everything online, six of ten values wrong |
| `daq_m15_wireless_faults` | Troubleshooting with MQTT and OPC UA: client ID, old messages, battery, password |
| `daq_m16_platform` | Upload: log in to a platform, topic, interval, time stamp |
| `daq_m17_outage` | Upload: an outage of eight hours without losing data |
| `daq_m18_final` | Final exercise: finish and repair a configuration of five devices and send it to a platform |

A teacher can assign each task from the publish wizard, or put it into a course of their own with another introduction and
other hints.

## Files and API

`vfactory/daq/`: `codec.py` (values, registers, messages), `field.py` (device models), `engine.py` (gateway), `sessions.py`
(OPC UA and MQTT connections), `upload.py` (upload and platform), `tasks.py` (scenes and grading), `own.py` (tasks made by
teachers), `parts.py` (cell components), `api.py`;
`manuals/devices.json` (register maps) and `jobs/*.json` (tasks), with English texts in `i18n/` next to them.

Under `/api/p/<plant>/cells/<cell>/daq`: `GET` (task, devices with manuals, configuration), `GET /state?since=` (values,
states, messages), `PUT /work` (the configuration), `POST /check`, `POST /operate` (`{dev, op}`), `POST /look` (`{conn, area, addr, qty}`: read a range
of registers once a second, the answer is in `look` of the state; `{}` stops), `POST /scan` (`{conn}`:
station numbers that answer on its serial port), `POST /wan` (`{on}`: cut or connect the line to the outside).

Course editor: `GET /api/teach/authoring/daq/library` (device types, what can be collected and which faults fit), `POST
/api/teach/authoring/daq/task` (`{daq, title}`: what is missing, and the grading criteria). A lesson keeps its definition in
`daq`; the task files made from it are in `data/teach/daq_tasks` and are made again when they are missing.

## Checks

`tests/daq_check.py` (offline: byte orders, messages, bus timing, devices, grading, every task empty and with the
reference configuration); `daq_course_ui.js` (browser: the first lab from the empty window to 100 points, the serial
station, the narrow sidebar, Chinese and English), `daq_names_ui.js` (OPC UA and MQTT: browsing, clicking values, the
mistakes *Check* names, three protocols together), `daq_regs_ui.js` (the register viewer: remembering values, operating the
device, clicking numbers and bits, byte orders) `daq_faults_ui.js` (troubleshooting: the scan, work on site, old values),
`daq_upload_ui.js` (the platform, outages, the final exercise) and `daq_own_ui.js` (a task made in the course editor, solved
by a student).
