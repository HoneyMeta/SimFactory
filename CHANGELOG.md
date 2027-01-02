# Changelog

## 7.2.4 (2027-01-02)

The last part of the data acquisition training: getting the collected data to a platform without gaps. And teachers can make
acquisition tasks of their own.

### New

- **Upload to a platform.** The gateway sends the points as JSON messages to a platform on the other side of the factory's
  line to the outside: server, client ID, login, topic, interval, QoS, time stamp and the size of the cache are set by the
  student. *Platform* at the bottom of the window shows what has arrived there, as values with their times and as curves.
- **Store and forward.** The line can be cut and connected again. Whether the curves have a gap afterwards depends on the
  cache, on QoS and on the time stamp in the messages. Grading cuts the line as well and counts what is missing.
- **Chapter "Upload and final exercise"** in the course "Industrial Data Acquisition": connecting to a platform, an outage of
  eight hours, a quiz, and a final exercise with five devices, a half-finished configuration, faults and an upload. The
  course is complete now: seven chapters with eighteen labs and eight quizzes.
- **Teachers make their own acquisition tasks** in the course editor: choose devices, addresses and the points to collect,
  start empty or with a finished configuration that has faults in it (power, station number, baud rate, communication
  module, battery, addresses, password, register settings), with or without an upload. The editor says what is missing, the
  trial run grades the start and the reference, and the task text, the grading and the check are made by the system. Such
  lessons travel in course packages.

### Changed

- The course has four more lessons, so the demo class now has 64.
- Tests: `tests/daq_upload_ui.js`, `tests/daq_own_ui.js`; `tests/daq_check.py` covers the platform, outages and the tasks
  made by teachers.

## 7.2.3 (2027-01-01)

Troubleshooting in the data acquisition training: a system that used to work, and the faults that stop it. And device access
to real equipment tells you more about what is wrong with a connection.

### New

- **Chapter "Troubleshooting"** in the course "Industrial Data Acquisition": a serial bus after somebody worked on it, a board
  where everything is online and six of ten values are wrong, wireless sensors and OPC UA after weekend maintenance, and a
  quiz on getting from the symptom to the cause. The course now has six chapters with fifteen labs and seven quizzes.
- **On site**: in these tasks students can switch the power of a device on, set its station number and baud rate, restart its
  communication module or replace its battery. This work is saved and graded with the configuration.
- **Scan stations** in the settings of a serial connection lists the station numbers that answer, and those where two
  instruments answer at once.
- MQTT servers drop a client when another one logs in with the same client ID, and keep the last message of devices that are
  gone. Points with old values show how old they are.
- In troubleshooting tasks *Check* names the symptom of each point, not the cause.

### Changed

- The interval of a point is graded over the whole run, so pauses on a busy bus count as well. The interval shown starts
  again after a long pause, for example when a battery has been replaced.
- English texts put a space after the comma in lists of names.
- The course has four more lessons, so the demo class now has 60.
- Tests: `tests/daq_faults_ui.js`; `tests/daq_check.py` covers every fault and its repair.

### Fixed (device access)

- One refused point in a batch write no longer stops the other points; errors are shown per point.
- A PLC in STOP is noticed (S7 and OPC UA): the connection becomes degraded, values are marked stale and write permits end.
- If the PLC refuses the heartbeat, the connection becomes degraded and no write permit is given.
- S7: clear messages when PUT/GET access is not permitted, for optimised data blocks, a wrong slot and no free connection.
- S7: one unreadable point no longer marks its neighbours as bad.
- A connection counts as online only after the first complete read, and the connection test fails when a point cannot be
  read. Errors that stay the same are logged once instead of every cycle.
- OPC UA: errors show the name of the status code, a slower publishing interval is reported, and a broken subscription
  reconnects.
- The write permit dialog warns that outputs which are already on in the program switch on as soon as the permit is given.

## 7.2.2 (2026-12-31)

Devices nobody has described: a register viewer in the gateway window, and a chapter on finding points without a manual.

### New

- **Register viewer** in the gateway window (*Registers*, next to the messages): reads a range of registers once a second and
  shows each one in hexadecimal, as bits, and as 16-bit and 32-bit integers and floating point, in any byte order.
  *Remember values* marks what has changed since, down to the single bit. A click on a number or a bit fills it into the
  open point.
- **Chapter "Registers nobody has described"** in the course "Industrial Data Acquisition": a hot water station of which only
  the register range is known, a mixing tank with 32-bit values and a status word, a chiller whose manual is older than its
  control board, and a quiz. The course now has five chapters with twelve labs and six quizzes.
- While these tasks are graded the devices are operated, so a register that only happens to fit does not pass. *Check* says
  what kind of mistake it is without naming the address.
- Three devices with 3D shapes: hot water station, mixing tank on load cells (level, mixer and inlet valve move), chiller.

### Changed

- The course has four more lessons, so the demo class now has 56.
- Reading and checking wait until the last change has been saved.
- Tests: `tests/daq_regs_ui.js`; `tests/daq_check.py` covers the viewer, tasks with a script and their mistakes.

## 7.2.1 (2026-12-30)

OPC UA and MQTT in the data acquisition training: five more lessons and four new devices.

### New

- **Chapter "OPC UA and MQTT"** in the course "Industrial Data Acquisition": a filling machine with OPC UA, two wireless
  vibration sensors with MQTT, a moulding shop that needs OPC UA, MQTT and Modbus at the same time, and two quizzes. The
  course now has four chapters with nine labs and five quizzes.
- **OPC UA in the gateway**: login (anonymous or with a user name), subscription or polling, and the address space of the
  server to browse once the connection is online. A click on a variable fills its node ID into the open point.
- **MQTT in the gateway**: one connection to the server for all devices, topics with their latest messages, wildcards. A
  click on a value in a JSON message fills topic and field into the open point.
- *Check* knows the new mistakes too: a similar variable in another folder, a folder instead of a variable, a wrong
  login, a typo in the topic (the server does not complain about one), a wildcard that mixes two devices, a wrong field.
- The message list shows OPC UA services and MQTT packets by name with their content.
- Four devices with 3D shapes: filling machine, injection moulding machine, wireless vibration sensor, water meter.

### Changed

- "Devices online" in the gateway window counts devices, not connections: several MQTT devices share one connection.
- The course has five more lessons, so the demo class now has 52.
- Tests: `tests/daq_names_ui.js`; `tests/daq_check.py` covers login, browsing, subscriptions, topics and fields.

## 7.2.0 (2026-12-30)

Data acquisition training: a virtual collection gateway, six field devices with manuals, and a course.

### New

- **Course "Industrial Data Acquisition"** (`data_acquisition`): three chapters with six labs and three quizzes. Students
  read the manual of a compressor, a pump drive, a power meter, a cold store and serial instruments, set up Modbus TCP and
  Modbus RTU connections and a point list, and compare the collected values with the displays of the devices. Graded
  automatically; no PLC, no programming, no hardware. Chinese and English.
- **Gateway window**: connections with their state, raw bytes next to every value and how the value was calculated, and
  every message on the wire taken apart byte by byte. *Check* names the mistake of each point: neighbouring register,
  byte order, signed or unsigned, scale, interval.
- **Behaviour of real devices**: manuals that count addresses from 0, from 1 or in hexadecimal, four byte orders, timeouts,
  exception codes, one shared bus per serial port with the time each message needs at its baud rate.
- **Lesson type *Data acquisition*** in the course editor, and the six tasks in the publish wizard.
- The visitor trial and the demo class offer the new course (default of `VF_VISITOR_COURSES`:
  `plc_basics,motor_circuits,data_acquisition,machining`).
- Details in [docs/data-acquisition.md](docs/data-acquisition.md).

### Fixed

- **Wiring lessons: the circuit window could not be opened again after closing it.** In lessons without a PLC the
  activity bar now has the window of the lesson instead of the PLC panels.
- *Task Metrics* no longer shows empty PLC and I/O sections in lessons without a PLC.
- The "next step" note in the narrow course panel keeps its text next to the icon.
- `tests/icons_check.py` also looks at icon names inside expressions.
- Tests: `tests/daq_check.py`, `tests/daq_course_ui.js`.

## 7.1.2 (2026-12-29)

A built-in course on motor control circuits, and wiring lessons in the courses teachers build.

### New

- **Course "Motor Control Circuits: Wiring"** (`motor_circuits`): four chapters with 11 wiring lessons and 4 quizzes, from
  start-stop, jog and forward/reverse to star-delta, two-speed motors and braking. Students wire on the drawing and are
  graded on the connections and a power-on test; every quiz question has an explanation. No PLC and no programming.
  Chinese and English, with its own cover.
- **Wiring lessons in the course editor.** The lesson type *Wiring* holds any wiring task of the circuit library, with the
  teacher's own introduction and hints. The check before publishing tries it with nothing wired and wired as drawn, and a
  teacher can store their own wiring as the reference. Course cards and lesson lists mark wiring lessons as such.
- The visitor trial offers the new course (default of `VF_VISITOR_COURSES`: `plc_basics,motor_circuits,machining`), and so
  does the demo class.

### Fixed

- **A teacher's own assignment brief and hints of a PLC lab lesson were not shown to students**: they always got the text
  of the scene. Now the lesson's text is used; a lesson without one keeps the text of the scene.
- The trial run in the course editor answers in the language of the teacher, not in the language of the server.
- Tests: `tests/motor_course_check.py`, `tests/wiring_course_ui.js`.

## 7.1.1 (2026-12-27)

Wiring tasks are now assignments: a teacher picks a motor circuit in the publish wizard, students wire it on the
drawing, and the program grades it.

### New

- **Wiring tasks in the publish wizard.** Teaching > Individual Assignments lists the wiring tasks of the circuit library
  (start-stop, forward/reverse, star-delta and the other motor circuits) below the PLC scenes, with their task text and
  scoring rules. `GET /api/teach/scenes` returns them too, marked with `wiring` (the number of connections).
- **Wiring tasks are graded.** 60 points go to the connections, by the share that is right (a wrong connection cancels a
  right one); 40 points go to the power-on tests. The assignment has a task text and opens on the drawing to wire, "Show
  next step" names the next missing connection, teachers can open a submission with the student's wiring, and assignment
  packages carry the wiring.

### Fixed

- **Wiring assignments could not be handed in.** For a circuit without a PLC (`circuit_<netlist>__<task>`), "Submit for
  Grading" stayed grey and asked for a PLC program.
- Resetting the wiring in such an assignment goes back to its start instead of the finished drawing.
- **Linux and Docker: a submission could wait forever** when many students handed in at the same moment. The scoring
  processes were copies of the running server (`fork`), and a copy made while another thread held a lock never got past
  that lock. Scoring and experiment processes now start fresh, as they already did on Windows and macOS.
- Tests: `tests/pool_start_check.py`; the two checks of a broken MQTT link wait for the next report instead of a fixed
  time.

## 7.1.0 (2026-12-25)

A new look for every page, ladder programs as block files for the Siemens programming software, and a soft PLC that
computes REAL values in single precision like the real CPU.

### New look

- **One design for every page.** The side menu and top bar lie flat on a tinted desk; pages and panels are white rounded
  sheets on it. Switchers, tabs, buttons, tables, dialogs, tips and steps share one set of styles, and status is always a
  dot or a tinted card. Breadcrumbs moved into the top bar.
- **Fonts and icons ship with the program**, so it looks the same on Windows, macOS and Linux and without internet:
  HM Sans and HM Mono (built from IBM Plex) for Latin text and digits, and two-tone Phosphor icons.
- **New pictures** for the start page, sign-in page, course covers and empty pages: the real machine with its glass twin
  above.
- **Workbench:** the view fills the middle, and the tool strip, side panels and timeline float around it as separate
  sheets. The 3D view has softer light, cleaner floors and small labels with a status dot.
- **Factory cards show the factory.** `GET /api/plants?sketch=1` adds a small layout sketch to each plant, used on the
  factory cards and in the "New factory" dialog.
- **Ladder editor, teacher console, cell editor and circuit drawings** use the same style; the view-only cell editor uses
  the full width.
- **Empty lists and charts say so** with a picture and the next step instead of bare axes, a grey ring or a blank page.
- **Desktop client:** new start-up picture (sharp on high-resolution screens), installer pictures and error page. Builds
  under another brand get the same pictures with their own logo and name.

### Ladder export

- **Ladder blocks as block files.** The PLCSIM wizard has a second download, "Sample program (ladder)": ladder blocks
  are written as block files (SimaticML, V21 format, `.xml`) that the Siemens programming software imports as ladder
  networks, and every other block stays an SCL source. Contacts, coils, set/reset, edges, timers, counters, compare,
  MOVE, math, convert (`T_CONV` for time values), FB and FC calls are covered. A block that cannot be written as a
  block file stays SCL, and the package README says which one and why.
- **README in the ladder package.** It lists the block files, the import steps and the blocks kept as SCL. Cyclic
  interrupt OBs written as block files carry their number and cycle time; only the ones still in SCL are created by hand
  first.
- **Importing the package back.** A block file that is unchanged since the export (checked against the package
  manifest) is restored as the original ladder block. An edited block file is skipped with a message: make the same
  change in SimFactory.
- **API:** the cell's `project/export.zip` takes `?lad=1` (GET) or `"lad": true` (POST body).

### PID_Compact

- **Changed: PID_Compact starts in manual mode (Mode 4)**, like a new instance in the Siemens software: the output stays
  at ManualValue (0) until the program switches it to automatic. Write `"MyPid".Mode := 3;` in OB100 (the answer and the
  hint of the constant-pressure scene do). Programs that relied on the old start in automatic need this line.
- **Closer to the real instruction (V2.4).** The algorithm runs once every `Cycle` (`Retain.CtrlParams.Cycle`, default
  1.0 s) and holds the output in between, using the mean of the inputs since the last computation. Setpoint weighting for
  P and D, a first-order filter on the D part (`TdFiltRatio`), and anti-windup decided before the integral step. New
  instance members: `TdFiltRatio`, `PWeighting`, `DWeighting`, `Cycle`, `IntegralSum`.
- **Real instance paths** are accepted: `.Retain.CtrlParams.Gain`, `.Config.InputPerOn` and the other `Config.*` members.
- **Ladder box.** PID_Compact is an EN / ENO box in the ladder editor (instruction tree: Technology); it runs only with
  power flow. Empty optional inputs show as "...", and online values show on the pins. In the ladder export a block with
  PID_Compact stays SCL.
- **PLCopen XML** writes EN / ENO for the box, and pin names are matched in any case (`Setpoint` was dropped before).
- **Rule check: PID left in manual.** A 15th rule warns when a PID_Compact instance is called but the program never
  writes its `Mode`. The fix hint gives the line to put in OB100.

### Soft PLC

- **REAL in single precision.** REAL is 32-bit at every step: in temporaries, inside one expression and in FCs. A
  result beyond the REAL range is ±infinity, and a REAL literal next to a REAL is a REAL (0.1 is 0.100000001...).
  LREAL and arithmetic on literals only stay 64-bit. Subnormal values read from memory count as 0, a subnormal divisor
  is a division by zero, and subnormal REAL results become 0.
- **Retentive data blocks.** A standard-access global data block in an SCL source is retentive unless it says
  `NON_RETAIN`. Import reads it that way, and the export writes `NON_RETAIN` for a non-retentive one (before, the block
  became retentive in the Siemens software while the soft PLC reset it).

### Fixed

- **SPC page (teaching MES):** the control limits were rounded to two decimals and fell outside the chart. UCL, CL and
  LCL are now drawn at their real values. The specification limits are no longer drawn over subgroup means.
- **3D view:** alarm labels no longer cover each other. Each keeps the machine's name and moves up on a longer line when
  the place is taken; the alarm text shows where there is room.
- **Floor plan:** names no longer lie on icons, on each other or under the figures.
- **Signals page:** open groups in the tag tree stay open while the values refresh, and a search stays applied. Before, the
  tree closed again every three seconds.
- **Circuit window:** it no longer opens on top of the work order, and it shows the schematic and the meter side by side
  also when opened from the icon bar. Button names on the operating panel no longer run into each other.
- **Tips no longer block the button under them.**
- **Right-dragging in a view on macOS and Linux** no longer leaves the context menu open.
- Middle axis titles and end-of-axis units no longer overlap the legend or get cut off, and empty charts show their text.
- **Windows:** Chinese text in the status bar no longer overlaps. Long menus scroll inside a small window, and the
  timeline handle is whole on small laptops.
- The low 3D quality setting is as bright as the standard one.

### Tests

- `tests/ladxml_check.py` (structure of the block files), in CI.
- `tests/icons_check.py`; new checks in `tests/lint_check.py`, `tests/siemens_instr_check.py`, `tests/scl_io_check.py`,
  `tests/plc_api_check.py`, `tests/layer_ui.js` and `tests/workbench_ui.js`.

## 7.0.5 (2026-12-24)

Faster first load and assignment lists, resetting a factory no longer holds up everyone else, and labels and toolbars
that fit the screen.

- **Smaller first visit.** The server sends scripts and style sheets gzip-compressed, the page loads only the messages
  of its own language, and the chart library comes with the first chart: about 0.65 MB instead of 3.6 MB. Vue and the
  component library sit in their own file, which browsers keep across releases.
- **Assignment list and course map** no longer hold up the rest of the server. They run in worker threads, read the
  head of a course or scene instead of the whole lesson, and fetch a class's scores in one query: 0.1 s instead of
  0.9 s with 23 tasks.
- **Resetting a factory** no longer stops the whole server. Removing its OPC UA nodes took 40 to 50 s, and every other
  request waited meanwhile. A reset now takes about 10 s, and other requests wait less than half a second.
- **3D labels do not overlap.** All labels (equipment, route steps, zones, AGVs, stops, workers, the tracked part) avoid
  each other by priority. Equipment without room becomes a status-colored dot with its name on hover; other labels wait
  until there is room. The overview camera fits the equipment instead of the whole building.
- **Workbench toolbar fits every width.** When the second row does not fit (English labels are longer), it shortens the
  clock, then moves rarely used buttons into "More", then shows icons only. The property panel's tabs, labels and zone
  names fit in English too.
- **Side menu:** the "Current factory" fold (teachers since 7.0.2) is now there for engineers and administrators as
  well, so the whole menu fits a 1366×768 screen. It remembers its state and is always open on a factory page.
- **Teacher console opens on the lesson the class is at:** the first lesson of the newest course that fewer than half
  of the students have handed in (before: the last lesson). A lesson picked by hand is kept for the day.
- **AI assistant button** shrinks to its star after the first use or when the page scrolls, and pages end with room for
  it.
- **No bottleneck from too little data.** With less than one hour of production the report says so instead of naming a
  bottleneck, and gives no advice based on it. Values at the end of a bar are no longer cut off.
- **Audit log** keeps the reason when the server refuses a change (status 400 and above).
- **Fixed:** moving a multimeter probe or changing the range while a reading is on its way no longer shows the old
  reading at the new terminals.
- **Fixed:** after opening the workbench, the student lesson page was shifted under the breadcrumb and the avatar
  covered the user name until a reload (style rules of one page applied to another).
- Tests: `tests/teach_list_check.py` (list shortcuts give the same answers as the full computation),
  `tests/opcua_teardown_check.py` (a removed factory leaves no nodes, references or subscriptions) and
  `tests/css_clash_check.py` (finds style rules that leak from one page to another), all in CI.

## 7.0.4 (2026-12-23)

A visitor trial for public servers: people can try SimFactory in the browser without signing up.

- **Visitor trial (`VF_VISITOR=1`).** The login page gets "Try it without an account": a temporary student account
  (no password) in a "Visitor trial" class with the courses from `VF_VISITOR_COURSES` (default
  `plc_basics,machining`), all lessons open, for `VF_VISITOR_MINUTES` minutes (default 30). The header shows the time
  left and "End trial". When the time is up, or the visitor ends the trial or signs out, the account and its sessions,
  sandboxes, PLC programs, submissions and progress are deleted; trials that ran out while the server was down go at
  the next start.
  - Trial accounts cannot change a password, create API tokens or use the AI tutor (`VF_VISITOR_AI=1` allows it), and
    they take no seats.
  - Limits: `VF_VISITOR_MAX` trials at a time (default 20), `VF_VISITOR_PER_IP` per network address (default 2),
    `VF_VISITOR_COOLDOWN_S` seconds between two starts from one address (default 20).
  - While the trial is on, accounts that still use a well-known initial password (the demo accounts) can sign in only
    from this computer or a private network. Behind a reverse proxy the address comes from `X-Forwarded-For`; a
    proxied request without it counts as external.
  - Self-hosted servers only: it stays off in SaaS mode and in the desktop client. Visitors' PLC programs and
    simulations run on the server, so use a machine that hosts nothing else important.
  - Add-ons: a trial start goes through the `auth.login_block` and `auth.login` hooks, and `visitor.purge` runs when a
    trial account is deleted.
- **Docs.** `docs/deployment.md` and `docs/configuration.md` have a new section on shared and public servers: the plant
  limit (`VF_MAX_PLANTS`), `python -m vfactory prune`, a desktop client without standalone use (`VF_STANDALONE=0`)
  and the visitor trial.
- Tests: `tests/visitor_check.py` (44 checks, in CI).

## 7.0.3 (2026-12-22)

Clearer import steps in the SCL export package, drive parameters checked against the manuals, and faster sign-in
when a whole class logs in at once.

- **SCL export README.** The import steps now follow what happens in the Siemens programming software:
  - add only the CPU, no I/O modules: an input address that belongs to a configured input module is overwritten by the
    module every cycle, so the inputs SimFactory writes would never reach the program;
  - the tag import's warning about a missing version ID is harmless; the tags that are not I/O land in
    "Default tag table";
  - add the external source files one folder at a time, and generate the blocks folder by folder (all at once goes by
    file name and fails where a data block is not there yet);
  - a cyclic interrupt OB is created by hand first: its type is listed in English, and the cycle time is entered in
    µs (the README gives both);
  - the compiler warning about inputs and outputs not in use comes from leaving out the modules.
- **Faster sign-in for a whole class.** The password check ran on the server's main loop, so 40 students signing in
  together waited for each other, and live updates paused meanwhile. It now runs in a worker thread: in the 40-user
  load test on 4 cores, sign-in p95 went from 1.7 s to 0.6 s. Changing the initial password works the same way.
- **Drive parameters checked.** Every drive parameter and fault code that was marked for review was checked against the
  manufacturers' public manuals (number, name, range, default, codes). `docs/drives.md` lists where SimFactory differs
  on purpose.

## 7.0.2 (2026-12-20)

Analog signals, compile checks for the mistakes students make most, a tidier menu for teachers, and settings for
running one server for many users.

- **4–20 mA transmitter.** A new cell component: a two-wire transmitter (level, temperature, pressure, flow) on an
  analog input module. Its process value is set in engineering units with a slider on the operator panel or by a test
  step (`set`). The module reads the measuring range as 0 to 27648; outside it the reading stops at -4864 (1.185 mA)
  and 32511 (22.81 mA). Faults: zero drift (+5 % of span), stuck value and wire break. The operator panel shows the
  value and the loop current. The transmitter, the frequency drive and the pump are now drawn in 3D.
- **SCL: common student mistakes.** New errors: a function with a return value called as a statement (Siemens
  dialect), a constant array index outside the declared range, division by the constant 0, and an assignment to a
  constant of OB1 (was reported as "not declared"). An integer constant outside the range of its target type is a
  warning. In the Siemens dialect an FB call may leave out an IN_OUT parameter of an elementary type (the instance
  keeps its value); structured, array and string IN_OUT parameters must still be connected. A missing `THEN`, `DO`
  or `OF` is reported on the condition's line, a missing `END_IF` or `END_CASE` on the `IF` or `CASE` line. Clearer
  messages for an FB type called like a function and for recursion. `tests/student_errors_check.py` covers 36 such
  mistakes.
- **Teacher menu.** Teachers find the factory pages under a "Current factory" fold that starts closed and remembers
  its state; on a factory page it is open. Other roles see the menu as before. A class card names the teacher instead
  of showing the account, and shows no teacher on the teacher's own classes. `/teach?tab=...` opens that tab. Add-ons
  can put entries into the main menu (slot `nav.main`).
- **PLCSIM wizard.** Step 4 now explains that after a download the CPU runs with every input at 0 until SimFactory is
  connected. A program that latches an alarm when a normally closed contact opens (limit switch, emergency stop,
  overload relay) therefore shows that alarm once connected; pressing the reset button once clears it.
- **One server for many users.**
  - `VF_MAX_PLANTS` caps how many factories a server holds. Creating or copying one more is refused with a clear
    message, and `GET /api/plants` reports `max_plants`.
  - `python -m vfactory prune [--days 7] [--dry-run]` removes run data older than the given number of days: idle
    student sandboxes, recordings, drafts, delivery exports, the warm cache, orphan PLC programs, and old audit, test,
    work-order, progress and session rows. Then it compacts the database. Factories, accounts, courses and grades are
    kept. Run it while the service is stopped, for example from a scheduled task.
  - Desktop client: `"standalone": false` in `server.json` (or `VF_STANDALONE=0`) hides "use without a server" on the
    login page.
  - `tools/build_electron.ps1` takes `-Cloud`, `-NoStandalone` and `-Brand` (logo, product name, app id, shortcut and
    file names) to build a client for one organisation.

## 7.0.1 (2026-12-18)

A portable Windows build, and fixes found while checking the 7.0 reference programs in the Siemens programming
software.

- **Windows portable zip.** `SimFactory-7.0.1-windows-x64.zip` on the release page: unzip it and double-click
  `start.cmd`, and the browser opens. No installer, no administrator rights and no Python needed on the PC. Data stays
  in the `data` folder next to `start.cmd`, and the web UI listens on 127.0.0.1 only. Built by
  `tools/build_portable.ps1`.
- **Ladder: double coils.** The compiler's duplicate-coil warning counted every write in a rung, so two MOVE or ADD
  boxes writing the same variable under different conditions were reported as a double coil. Only real coils count
  now, as in the `double_coil` lint rule. The lint message shows a DB member (`"D".x`) as written.
- **SCL export: tag table.** A project that declares its I/O again in its own tag table got every I/O tag twice in
  `PLC_Tags.xlsx`, and the Siemens software stopped importing at the second one. Each name is written once now.
- **SCL export: semicolons.** A program that ends `IF`, `CASE`, `FOR`, `WHILE` or `REPEAT` without a semicolon
  (SimFactory accepts that) was exported the same way. The Siemens software generates and compiles such blocks, but
  after the project is saved and opened again, compiling it (for example before a download) reports "Semicolon
  missing" on each of those lines. The export now writes `END_IF;` and the others with a semicolon, as the Siemens
  software's own export does.
- **SCL export: cyclic interrupt OBs.** Generating blocks from an SCL source always makes a program cycle OB, so an
  exported cyclic interrupt OB (OB30 to OB38) lost its type and cycle time. The README in the exported package now
  says to create each cyclic interrupt OB by hand first, with the number and cycle time it lists (they are also in the
  first comment of the OB's source), and then generate the blocks.
- **Operator panel.** Clicking or dragging a potentiometer slider sent the old value, and the knob jumped back. The
  slider now sends the value it was moved to.
- **GitHub.** Issue forms for bugs, feature requests and questions (English / Chinese). The README starts with a short
  recording of the app.

## 7.0.0 (2026-12-14)

Realism for vocational training: frequency drives with a keypad, a multi-screen HMI with alarms, sensors chosen by
part number, robot and servo scenes, ten textbook motor circuits with wiring tasks, and work orders that grade the way
an electrician has to work (lock out, test for dead, several supplies, I/O checkout). Plants, PLC programs, courses
and homework packages from 6.x keep working unchanged.

### Drives

- **V/f frequency drive.** A drive model with motor slip, load inertia and torque, DC link and protection (over-current,
  over-voltage, under-voltage, overload, input and output phase loss), six digital inputs with configurable functions,
  an analog setpoint with scaling, relay and analog outputs. It drives conveyors and pumps in a cell and works as a
  device in relay circuits.
- **Three parameter styles.** Generic F-numbers, Siemens-style P-numbers and Mitsubishi-style Pr.-numbers, each with
  its fault codes and keypad habits, plus a cross-reference table (CSV download). Entries that still need a check
  against the manufacturers' manuals are marked for review in [docs/drives.md](docs/drives.md).
- **Keypad panel.** A drawn keypad per style with LED display, monitor values, terminals, the parameter list, fault
  history and the cross reference. Parameter changes reach a running drive without reloading the cell.
- **Six drive tasks** (`drive_*`: keypad, command source, multi-speed, ramps, analog reference, fault diagnosis); the
  student's work is the drive parameters.

### HMI

- **Several screens** with a start screen and screen-change buttons; 6.x one-screen HMIs migrate on load.
- **Alarms.** An alarm table on word bits with the classes alarm and warning, an alarm view widget with acknowledge,
  and a history with PLC and wall time.
- **Four HMI tasks** (`hmi_screens`, `hmi_alarms`, `hmi_operate`, `hmi_trend`), graded without a browser.

### New training scenes (24 in total)

- **s17 constant-pressure water supply:** pump on a drive, a 4–20 mA pressure transmitter on an analog module,
  PID_Compact in a 100 ms cyclic interrupt (OB30), an HMI with alarms, and the work order `wo_water_01` (PID gain,
  scaling, transmitter drift, blocked impulse line, drive setpoint source and maximum frequency).
- **s18 robot handshake:** a palletizing robot with its own controller (ready / busy / done / full / alarm); boxes are
  released past a stopper only while the arm is outside the conveyor danger zone.
- **s19 servo axis:** a servo slide with homing, absolute moves, jog and limits, programmed through an FB library with
  the pins of the MC_ motion instructions and the axis passed as an in/out parameter.
- **s20 packaging line in FBs:** the s16 beverage line rebuilt as five function blocks (fill, cap, label, reject,
  pack) with a new case packer.
- **s21–s24 sensor bench:** eleven sensor part numbers (inductive, capacitive, diffuse, retro-reflective, polarised,
  clear-object, through-beam) with rated distances and correction factors; sensor selection, wiring in the PLC I/O
  diagram, sensing distance and mounting gap, commissioning and troubleshooting.
- **Ladder answers.** The seven scenes that only had a Structured Text reference (s07, s09, s12, s15, s16, s17, s20) now
  have a ladder reference as well; each scores 100 and gives the same output trace, scan by scan, as the ST answer.
  s17 keeps its OB30 in SCL because the ladder editor has no PID_Compact box yet.

### Electrical circuits

- **Ten textbook motor circuits.** Seven new ones: jog and run, two motors in sequence with reverse-order stop,
  two-place control, DC injection braking, two-speed (Dahlander) motor, automatic back-and-forth with limit switches,
  and plug braking with a speed relay. Each has main and control sheets, wire numbers, functional tests and fault
  points.
- **Wiring tasks.** A circuit can declare tasks that remove the control circuit, the main circuit or chosen wires; the
  student wires them and the wiring check grades the result (eleven tasks over ten circuits).
- **PLC I/O wiring diagram.** A PLC cell can carry a wiring diagram generated from its I/O table (supply sheet, input
  sheets with buttons, 2- and 3-wire sensors and limit switches, relay output sheets; PNP or NPN). The diagram is live:
  buttons drive the inputs, outputs close relays, and a wire break opens only that point. s01, s02 and s16 use it.
- **Mechanics for machine tools:** two-way clamps, axes that move only while enabled, limit switches with several
  contacts, and PLC lessons on a circuit (used for machine-tool retrofits).

### Work orders

- **Circuit faults.** A work order can put faults into a relay circuit. The student measures with the multimeter,
  picks the fault point on the drawing, locks out, repairs and test-runs. Measuring ohms on a live circuit, jumpering
  an e-stop or overload contact and switching on a locked-out supply are safety vetoes.
- **I/O and drive faults.** New fault kinds on I/O points (proximity switch too far, burnt coil, a whole input group
  without its common) and on drive parameters; a test run can judge a reading (such as a frequency) by its final
  value.
- **Safety and commissioning.** A work order can add a safety block:
  - test for dead in three steps with a tester socket (prove the meter, measure at the work point, prove again), with
    a meter that may be faulty;
  - several supplies, each with its own switch, tag and lock;
  - somebody else's tag (contact the owner, or remove it: a veto);
  - the drive's DC link with its CHARGE lamp, discharging through the bleeder;
  - guards and people in the danger zone, a pre-start check, blind thermal-relay resets and an untried e-stop;
  - I/O checkout with the PLC stopped: actuate each input's field device, force each output, mark the points.
- New fault kinds: miswire, wrong sensor, jammed motor. Work orders without a safety block score exactly as before.
- The pre-start check reports every wire added across both terminals of one contact, whether placed with the jumper
  action or drawn by hand. In an I/O checkout work order the task panel's next step is to keep the PLC in STOP and
  check the points, not to run the PLC.

### Teaching and add-ons

- **Work-order lessons.** A course lesson can be a work order; publishing it makes a work-order assignment.
- **Add-on folders and hooks.** Add-ons can add course, scene and work-order folders (shown or hidden on every
  listing), pages outside the main layout and public pages, and hooks on logins, requests and deleted results. The
  scoring process pool loads add-ons in every worker.
- **Licence files** can bind to a machine, limit concurrent students and carry add-on features.
- **Teacher screens.** In the work-order editor a fresh draft no longer counts as an unsaved change, and a draft that
  was never saved is removed when the teacher copies from the library, picks another draft or closes the editor. The
  replay describes observation steps in words. The class board shows passed tasks with a tooltip on what is counted,
  and the course progress page explains sequential versus open unlocking.
- Add-ons can declare a web-only setup (students see no MES desktop-client entry) and choose the default role for new
  accounts. Without a configured model, the AI tutor says where to set one up (`config/llm.local.json` or `VF_LLM_*`).

### Reliability

- The scoring and experiment process pools exit when the server process is gone, so an upgrade can replace the
  program files.
- The server exits with code 1 when its web port cannot be bound, so the start-at-boot task can retry; before, it
  stayed up without a web server.
- Restoring power homes the label machine at once (a trial run right after could count one wasted label).
- Fixes in the drive and HMI panels, the user menu, cross-sheet labels and the circuit window position.

## 6.1.0 (2026-12-12)

The first part of the 7.0 work: Siemens-style PLC projects, electrical circuit simulation, troubleshooting work orders
and new teacher tools. Plants, 6.0 PLC programs, courses and homework packages keep working unchanged.

### Siemens-style PLC projects

- **Projects with several blocks.** A PLC program can now be a project: OB1, OB100 (start-up) and OB30 (cyclic
  interrupt), function blocks with instance DBs and multi-instances, functions, global DBs (optimized, or non-optimized
  with absolute addresses), PLC data types and a tag table. Calls nest up to 16 deep; recursion is refused. I, Q, M and
  non-optimized DBs live in a big-endian byte image shared with the S7 driver and the S7 server (MB10 is the high byte
  of MW10, Real is single precision). A 6.0 program is a project with only OB1: it compiles, runs and hashes exactly as
  before, and the `/program` routes keep acting on OB1.
- **Device configuration.** CPU 1211C to 1215C, signal boards and eight signal modules with automatic addresses (CPU
  I0.0 / IW64, board I4.0 / IW80, slot 2 from I8.0 / IW96), system and clock memory bytes. The download checks the
  program against the configuration.
- **Siemens dialect.** SCL in Siemens style (`#local`, `"global"`, REGION, GOTO, STRUCT, arrays, `=>` outputs) and LAD
  with CALL boxes, SR/RS with Siemens priorities, P/N contacts with edge memory bits, CONV, NORM_X / SCALE_X and
  JMP / JMPN / RET; new instructions TONR, SWAP, MOVE_BLK / FILL_BLK, ROUND / CEIL / FLOOR / TRUNC and a PID_Compact
  subset (no auto-tuning). Warm restart (STOP → RUN runs OB100 and clears non-retentive data), memory reset, forcing of
  peripheral I/O only (M and DB values change through Modify) and a diagnostic buffer. The IEC dialect is unchanged.
- **Instruction behaviour recorded on PLCSIM Advanced.** A reference program (timers, counters, edges, rounding,
  conversions, scaling, INT / DINT / REAL arithmetic with overflow and division by zero, shifts, comparisons) was run on
  PLCSIM Advanced V21 (CPU 1511-1 PN) and recorded: 116 input vectors and 8 timer and counter scenarios in
  `tests/gold/plcsim`, replayed against the soft PLC in CI. The Siemens dialect now follows the recording: half-way
  values round to even, division by zero gives 0 or NaN without stopping the CPU, counter outputs are read as .QU / .QD,
  and NORM_X, SCALE_X and LIMIT with crossed limits return VALUE or IN.
- **Project view.** A project opens in a project view: project tree (device configuration, tags, blocks, DBs, data
  types, watch and force tables, diagnostic buffer), tabbed editors, instruction tree, block interface tables, online
  values per block and FB instance, the call stack at a breakpoint, and a download preview that compares online and
  offline blocks. The simple 6.0 view still edits OB1 alone.
- **Rule check.** 14 rules, among them double coils, stop button or E-stop wired as NO, missing forward/reverse and
  star-delta interlocks, reused instances, written inputs, unused variables, global I/O inside an FB or FC, overlapping
  addresses, reused edge memory bits, temp variables read before written and analog outputs without a limit. Each rule
  can be switched off or given another severity per assignment; no shipped reference program has a finding above a
  hint.
- **Sequential function charts.** A model of steps and transitions (N/S/R actions, parallel branches and joins) is
  converted to ladder by the set/reset method, as an FB with an instance DB or straight into OB1, in either dialect.
- **SCL export and import.** A project exports as external source files (one per block, DB and data type, UTF-8 with
  BOM), a tag table (xlsx), an I/O map and import steps for the Siemens programming software. All 31 reference programs
  that ship with SimFactory were imported and compiled there without errors and exported again; CI imports those
  re-exported files and compares their behaviour with the originals. Unchanged files import back exactly, edited files
  are read as an SCL subset.
- **PLCSIM Advanced connector.** The new external PLC protocol `plcsim` lets an S7-1500 instance in PLCSIM Advanced
  control a cell over S7 (sensors write I, actuators read Q, analog values scaled to 0–27648), with a connection test
  that writes nothing, a tag table download and a four-step wizard. Guide: [docs/plcsim-advanced.md](docs/plcsim-advanced.md).

### Electrical circuits

- **Circuit simulator** (`vfactory/circuit`): relay and contactor circuits solved by complex-phasor nodal analysis
  (AC, DC and an ohmmeter network), stepped from event to event inside 20 ms ticks; the result does not depend on the
  order of the devices. Devices: supplies, switches and breakers (with shunt trip), fuses, overload relays, contactors,
  relays, timers, current and speed relays, buttons, limit switches, cam and selector switches, lamps, solenoids,
  motors (star, delta, star-delta, two-speed), control transformers, rectifiers, connectors, terminal strips, PLC
  terminals, and mechanical parts (shafts, axes, handles, clamps, brakes) for machine circuits. Netlists are YAML or
  JSON.
- **Faults and safety.** 14 fault kinds with symptoms and repair actions, fuses that blow on a short circuit, lockout
  and tag, a 10 MΩ multimeter (AC V, DC V, Ω, continuity; a button can be held while measuring) and an event log with
  safety events.
- **Circuit panel.** Schematics drawn with our own GB/T 4728-style symbols (wire and terminal numbers, column zones, a
  contact index under every coil), live wires in colour, the operating panel from the netlist, power, lockout, cabinet
  door, the multimeter with two probes, component information and repairs.
- **Wiring tasks.** Wires are removed from a drawing and students wire terminal to terminal; the result is checked for
  network equivalence and by a powered functional test, so a wrong short blows the fuse.
- **In a control cell.** A cell can contain a circuit part; the PLC terminals of the netlist become the cell's I/O.
  Three open example circuits: start-stop, forward/reverse with double interlock, star-delta.

### Troubleshooting work orders

- **Work-order framework** (`vfactory/teach/workorder.py`): the trainee accepts a repair request, investigates the
  running line, diagnoses, locks out (switch off, tag, test for dead), repairs, test-runs and writes the maintenance
  record. Each trainee and attempt gets a fault variant, injected silently; every step is logged and scored, with
  safety vetoes (★). Teachers see the class table and replay each run next to the standard path. Fault, checklist, diagnosis
  and hint entries are left out of the run log while a work order is open.
- **Food packaging line** (scene s16: filler, capper, labeler, vision check, reject) with a sample work order on its
  labeler (five variants).
- **Work-order editor.** Teachers write work orders in a form: the repair request, the test-run acceptance and up to 12
  fault variants (a part, an I/O point or a program defect). An automatic check runs every variant headless, and the
  generated standard path must score full marks before the work order can be saved.

### Teacher tools

- **Class board.** One card per student: current task, step, minutes on the step, score, faults, circuit power and
  lockout. Stuck students (alarm, fault not cleared, safety veto, repeated wrong attempts, too long on one step) come
  first, in red; a click opens the student's task and screen.
- **Remote faults.** Set a fault for one student or the whole class, one random fault each (reproducible when
  regrading); numbered fault switches for circuits.
- **Class control.** Pause the class, broadcast the teacher's sandbox read-only, reset the class's sandboxes.
- **Scoring.** Change the weight of each scoring item; scored submissions are regraded at once. Changing a score needs
  a reason, and every change is logged and shown on the submission, in the grade book and on the score sheet.
- **Paper score sheets.** A4 score sheets with items, points, deductions, the veto checklist and signature lines: blank,
  per student or for the whole class.
- **Publishing.** A course is published in three steps, with a choice of lessons.

### For add-ons

- Hooks `teach.guard`, `teach.card` and `teach.blind`, `student_path()` for an add-on's own student API, grouped
  assignments (`spec.parent`), the web slot `task.group`, route meta `student` and `title`, and `shell.hideAssistant`.
  SimFactory Training Edition uses them for exams and its question bank, which are not in this repository.

### Changed

- `POST /api/teach/submissions/{sub}/review`: changing an existing score by more than 0.05 needs a `reason`; restoring
  the automatic score and a teacher's first grade of a factory task do not.
- Remote fault injection no longer names the fault in the cell event log or the plant log.
- The S7 protocol entry no longer mentions PLCSIM Advanced, which has its own protocol.
- The checklist and run log poll every 10 s after the server refuses a read.
- The ASRS reference program (s13) interlocks the two fork directions.
- CI runs the new checks (projects, rule check, SFC, golden traces, PLCSIM Advanced recordings, SCL round trip,
  circuits, wiring tasks, work orders, the work-order editor, class board, class control, scoring, lesson picking);
  the circuit checks now fail the build when a check fails.

### Fixed

- SCL `GOTO` crashed the compiler.
- The 3D view no longer builds a scene after a fast plant switch unmounted it.
- English: run-log kinds no longer run into the message, scores read "90 pts" instead of "90 min", and the publish
  dialog has a space after "Published to:".

## 6.0.0 (2026-12-09)

### Device access and hybrid lines

SimFactory can now talk to real equipment: read and write points of PLCs, controllers and devices, mix real and virtual
stations in one line, and let customers connect protocols that are not built in. Everything in this release was
verified against protocol simulators and a virtual training bench only, **not on real equipment**. SimFactory is
not a safety system: hardware E-stops and interlocks must stay wired independently. See
[docs/device-access.md](docs/device-access.md), [docs/safety.md](docs/safety.md) and
[docs/首次真机联调清单.md](docs/首次真机联调清单.md) (first connection to a real device, checklist).

- **Connections and points.** A site keeps connections to devices (**Device access** page, `/devices`). A connection
  uses a built-in driver or a device template (`templates/devices/*.yaml`: channels, point table, defaults). Points have
  data type, scaling, deadband, quality (`good`, `uncertain`, `bad`, `stale`, `sim`) and timestamps. Point tables can be
  edited in the UI, exported and imported as Excel, and picked from an OPC UA server by browsing. Test-connect reads
  every point once and writes nothing.
- **Built-in drivers:** Siemens S7 (PUT/GET), Modbus TCP and RTU, OPC UA, MQTT, Mitsubishi SLMP (MC 3E binary), Omron FINS
  (TCP and UDP), HTTP/JSON and serial text. The driver settings form is generated from each driver's schema.
- **Device adapters (SDAP v1).** Devices that need a vendor SDK, a DLL or a private protocol are connected through an
  adapter: a small separate program that speaks JSON over stdio (started by SimFactory) or WebSocket
  (`/api/adapter/v1`, dials in with an API token of the new scope `adapter`). SDKs for Python, Node.js, C# and C++
  (Apache-2.0) and examples are in `sdk/adapter/`; skeletons for EtherNet/IP, FANUC FOCAS and others contain no vendor
  code and are unverified. `python -m vfactory devio conformance` checks an adapter against the protocol. The adapter
  boundary is covered by an additional permission to the AGPL ([ADDITIONAL-PERMISSION.md](ADDITIONAL-PERMISSION.md)).
  Specification: [docs/adapter-protocol.md](docs/adapter-protocol.md).
- **Edge agent.** `python -m vfactory edge` runs the built-in drivers on a workshop PC and dials out to the server as an
  adapter, for devices the server cannot reach directly.
- **Hybrid lines.** Four new blocks: `device` (a real device in the flow, with a virtual stand-in that takes over when
  the device is offline), `shadow` (mirrors a real station's counters into the virtual line), `real_station` (a real
  station in a virtual line, with a part handshake) and `handoff` (passes parts between virtual and real segments).
  An external PLC can now be any device-access connection (`protocol: devio`), also in read-only monitor mode, which
  mirrors the real controller's outputs into the virtual line and builds a real-vs-virtual deviation table; short
  pulses are stretched so they are not lost between polls. The soft PLC can serve its I/O as an S7 server (classic
  S7comm, absolute addressing), so HMI and SCADA software can connect to the virtual line over S7.
- **Real-time lock.** While real equipment is connected to a plant, the plant runs at 1× and cannot be sped up; after a
  pause it does not catch up. The workbench shows the lock and the number of devices online.
- **Editions.** Three features of this release belong to **SimFactory Training Edition** (智能仿真工厂 实训版),
  HoneyMeta's commercial add-on for vocational training, activated with a HoneyMeta Cloud account: the virtual training
  bench (`python -m vfactory bench`: a zero-hardware protocol simulator of a training bench with a physical model and a
  panel page), classroom benches (below) and the wiring check. The core has extension points for add-ons
  (`vfactory/plugins.py`, `GET /api/ext`, web slots in `web/src/addons/`); without an add-on these features are simply
  absent. The open test suite uses a device test rig (`tests/devrig.py`: protocol ports and a point memory, no physics).
- **Safety.** Connections are read-only by default. Writing needs a write permit (who, which points, how long), granted
  by a teacher, engineer or administrator and bound to the PLC program it was granted for; it lapses when the program
  changes or the connection reconnects. Limits, rate limits, interlocks, a watchdog, safe values on connect, pause or stop,
  an address allow-list (`VF_DEVIO_ALLOW`), an audit log of every write and permit, and **Stop all writes** (workbench,
  plant device page, teaching board; any logged-in user may press it).
- **Teaching (Training Edition).** Classroom benches: a bench table, assignment of students to benches, a queue, time limits, and a
  teacher board. A task can require real equipment (`requires: {template, gate, pass}`); with `gate: virtual_pass` a
  student goes to the real bench only after the same program passed on the virtual stand-in. Students without a free
  bench work on the stand-in. Submissions record whether they ran on real or virtual equipment. A wiring check walks
  through the points and reports swapped or dead wires.
- **Diagnosis.** Packet trace per connection (decoded text, CSV and pcap export for S7, Modbus, FINS, SLMP; raw bytes for
  other protocols), connection log, and southbound fault injection (freeze, bad quality, disconnect, stuck, drift,
  dropped writes) in the signal centre.
- **Reports and recordings.** Run reports have an optional **Real vs. virtual** section (devices, deviation statistics
  per point). Recordings include the values of real points, and replay never writes to equipment.
- **API.** `/api/devio/...` (drivers, templates, adapters, connections, test, browse, point tables, trace) and
  `/api/p/<plant>/devio/...` (status, permit, stop, audit, faults, trace, wiring). The licence file has a new feature
  `devio`.
- **Web UI.** New pages **Device access** (site) and **Devices** (per plant), a device tab in the live panel, a device
  badge on flow blocks, the real-time lock and **Stop all writes** in the workbench top bar, the external PLC panel
  with connection picker, monitor switch, deviation table and S7 server card, source and quality columns in the PLC I/O
  table, and (Training Edition) the training-bench board in Teaching.

### Changed

- An external PLC now puts the plant under the real-time lock while it is connected (no speed change, no catching up
  after a pause).
- `PUT /api/p/<plant>/cells/<cell>/plc/external` is limited to teachers, engineers and administrators and checks the
  address allow-list.
- Points from real devices carry their quality into the plant: the OPC UA server reports it as the status code
  (`Good`, `Uncertain`, `Bad`), and MQTT messages carry it in `quality`.
- `GET /api/teach/my` and `/api/teach/my/courses` include each task's `requires`.
- New `VF_BIND`: the address the web server listens on (default `0.0.0.0`; `127.0.0.1` behind a reverse proxy on the
  same host).

### Notes

- New checks: `devio_core`, `devio_drivers`, `devio_safety`, `devio_fault_trace`, `devio_api`, `faces_cross`,
  `adapter_conformance`, `edge_agent`, `plc_s7server`, and the browser walk-through `tests/devio_ui.py`, against the
  device test rig `tests/devrig.py`. The checks of the virtual bench, the hybrid modes with bench physics, classroom
  benches and the end-to-end demo are in the Training Edition.
- Known limitation: in monitor mode, sensors that depend on the part flow (part present, photo-eyes) are not in step
  between the real and the virtual part flow (0.5–1 s); actuator feedback such as cylinder end positions follows within
  100 ms.

## 5.3.0 (2026-12-08)

### Reset and the simulation clock

A plant whose clock runs ahead of the real time (for example at 10× for a week) can now be put back on the current time,
and an MES connected to it can tell the runs apart.

- **Back to now.** Resetting a plant with `start: now` (the showcase, and any plant whose start time is "now") starts
  the clock at the current time. Before, a reset went back to the time of the first start of the server, so a plant
  that had been running for a day restarted a day in the past. The factory list and the workbench show
  "3 days ahead of real time · Back to now" when a `start: now` plant is more than 10 minutes off; the button resets the
  plant and keeps it running. **Reset simulation** in the factory list and **Reset** in the workbench do the same
  (the workbench reset still stops in edit mode).
- **Real time.** A new clock mode follows the real time: 1×, and after a pause the plant catches up with the current
  time. Pick **Real time** in the speed list of the workbench (or in Ctrl+K); picking a speed switches back to the free
  clock. A plant can also start in real time with `clock: realtime` under `plant:` in its YAML; the shipped plants keep
  their speed. Speed and clock mode are kept per plant over resets and server restarts.
- **Runs.** Every start of a plant (server start, reset, rebuild) is a new run with its own number. `run` is in every
  MQTT `_mes` message and in `_status`, and the first `_mes` message of a run is a `sim_reset` event with the reason and
  the previous simulation time. `_mes/part` and `_mes/event` also carry `ts` (the time chosen in the protocol settings),
  and `_status` carries `clock`, `offset_s` (how far ahead of the real time) and `version`; it is now also sent when
  the speed, pause or clock mode changes. See [docs/protocols.md](docs/protocols.md).
- **Serials do not repeat.** Part serials of a `start: now` plant start at run × 100000 (`SH261208300001` is part 1 of
  run 3), so a reset on the same day no longer issues the serials of the previous run again. Plants with a fixed start
  date keep their serials and stay reproducible.
- **No stall during a reset.** A `start: now` plant warms up in a worker thread, so the other plants, the protocol
  servers and the pages keep running during its few seconds of warm-up.
- New `GET /api/p/<plant>/status`: run, clock mode, speed, simulation and real time, offset. `POST /api/p/<plant>/sim`
  takes `{clock: "realtime" | "free"}`; `POST /api/p/<plant>/ctl/reset` takes `{run: true}` to keep running and
  `{reason}`; `POST /api/p/<plant>/restart` takes `{reason}` and returns the new run.
- The teaching MES (desktop client) follows the plant's clock at once after a reset, also backwards.
- New check `tests/reset_check.py` (CI, workbench group).

## 5.2.0 (2026-11-23)

### Renamed: HoneyFactory is now SimFactory (智能仿真工厂)

SimFactory was formerly called **HoneyFactory** (蜂元虚拟工厂). The new name says what the product does: it is a plant
simulator. Chinese: 智能仿真工厂. The copyright holder and licensor are the same: 蜂元科技（郑州）有限责任公司 (HoneyMeta
Technology (Zhengzhou) Co., Ltd.), dev@honeymeta.com.

- Repository: https://github.com/HoneyMeta/SimFactory.
- README (en/zh), docs, NOTICE, COMMERCIAL-LICENSE, CLA, CONTRIBUTING, SECURITY and THIRD-PARTY-NOTICES.
- UI: the page titles, login page, sidebar and the Chinese wordmark images (`web/public/brand/logo-light.png` and
  `logo-dark.png`). Help, tour, course and AI assistant texts, both web catalogues, the backend catalogue, and the
  Chinese source strings that name the product. Generic uses of "virtual factory" (虚拟工厂) are unchanged.
- Docker:
  - The image is `ghcr.io/honeymeta/simfactory` (local build `simfactory:local`).
  - The Compose project is `simfactory`, so containers are named `simfactory-factory-1` and so on.
  - The image variable is `SIMFACTORY_IMAGE` (was `HONEYFACTORY_IMAGE`).
  - The service names `factory` and `factory-test` are unchanged.
- Desktop client: the product name is SimFactory. This covers the window title, tray, Start-menu and desktop
  shortcuts, and the Apps & features entry. The installer is `SimFactory-Setup-<version>.exe` and the portable build is
  `SimFactory-Portable-<version>.zip`.
- OPC UA server application name: `SimFactory OPC UA Server (HoneyMeta)`.
- The operations console TOTP issuer is `SimFactory Ops`. This applies to new enrolments only; existing authenticator
  entries keep working.
- The sister MOM/MES product HoneyMOM is now **SmartMOM** (智能 MOM, https://github.com/HoneyMeta/SmartMOM). This
  changes:
  - links and texts;
  - the IT-layer MES node of the demo plant (`plants/foundry-housing.yaml`, `templates/showcase.yaml`) and its
    translations;
  - the example address in the flow catalogue.

### Kept unchanged for compatibility

These identifiers keep their old names on purpose. Existing installations, scripts, clients and MES integrations need
no change.

| Kept | Why |
|---|---|
| Python package `vfactory`, `python -m vfactory ...` | scripts, services, Docker commands and imports |
| Teaching MES: package `vfmes`, name 蜂元教学 MES / Teaching MES | a separate product inside SimFactory; not part of this rename |
| Environment variables `VF_*` (and `HM_*` set by the teaching MES sidecar) | existing deployments and services |
| Data directories `%LOCALAPPDATA%\HoneyVF`, `%LOCALAPPDATA%\HoneyVF-dev`, `VF_HOME` contents, database file names | the upgraded client and server find their existing data |
| Desktop `appId` `com.honeymeta.vfactory` | same uninstall entry, so upgrades and auto-updates install over the old client. An upgraded client stays in its old install folder; new installs go to `...\Programs\SimFactory` |
| Desktop executable `HoneyVF.exe`, ProgIDs `HoneyVF.Homework` / `HoneyVF.Plant`, package name `honeyvf-desktop` (electron-updater cache folder) | existing file associations, shortcuts and the update cache keep pointing at the right program |
| URL scheme `vfactory://`, file extensions `.vfhw`, `.vfplant`, `.vflic` | files and links already handed out |
| Browser storage keys (`vf_lang`, other `vf_*`) | users keep their settings |
| MQTT topics `vfactory/<plant>/...`, `vfactory/<plant>/_mes/part|event`, `vda5050/...`, and the VDA 5050 `manufacturer` value `VirtualFactory` | MES integrations and recorded datasets subscribe to them |
| OPC UA endpoint path `/vfactory/`, namespace URI `http://honeymeta.cn/vfactory`, root folder `VirtualFactory` and all NodeIds | clients resolve and browse by these |
| Point value `Identification/Manufacturer` = `VirtualFactory` | data value that clients may store or compare |
| PLCopen XML vendor namespace `http://honeymeta.cn/vfactory/ld`; delivery package format name `蜂元交付包 点表格式 v1` | exchanged file formats |
| Teaching-MES data source name `虚拟工厂（示范工厂）` stored in existing databases | still translated; new databases use `智能仿真工厂（示范工厂）` |

Docker volumes of a pre-release Compose test live under the old project name (`honeyfactory_vf-data`). To keep
using them, run `docker compose -p honeyfactory ...`, or copy the volume into `simfactory_vf-data`.

### Docs

- README (en/zh): screenshots of the English UI (workbench 3D, floor plan, soft PLC, signals, teaching, run report).
