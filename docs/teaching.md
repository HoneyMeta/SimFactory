# Teaching

SimFactory can be used as a training system for vocational schools, universities and in-company training: PLC
programming on simulated machines, troubleshooting, production-line operation and optimisation, and MES basics.
Teachers and students use the same web UI (or the desktop client); students see a reduced interface with the
teaching workspace and the panels their lesson needs.

See also: classroom benches with real equipment (Training Edition) in
[device-access.md](device-access.md#classroom-benches-training-edition).

## Roles and pages

| Role | Page | Content |
|---|---|---|
| Student | **Courses** (`/courses`) | course cards, course details, the current lesson (brief, answer, result), school assignments |
| Teacher, administrator | **Courses** (`/courses`) | my courses, course library, course editor, preview as a student, publish to a class |
| Teacher, administrator | **Teaching** (`/teach`) | teaching console (submissions, review, AI suggestions), classes and rosters, assignments |
| Teacher | **Class progress** (`/progress`) | who is online, stuck, working, not started or done; current lesson and step of every student |

Demo data: start the server with `VF_DEMO=1`, or click **Create demo class** in the teaching console. The demo
teacher is `demo_teacher` / `teach123`, the students `demo_s01` … `demo_s06` / `123456`. Students and teachers who log
in with an initial password must change it.

## Built-in courses

| Course | Level | Lessons |
|---|---|---|
| Factory and Equipment Basics | 1 | 5 (production-line tasks, one diagnosis) |
| Sensors and Actuators (PLC prerequisite) | 1 | 5 |
| PLC Control Basics | 1 | 15 PLC exercises, from a motor latch to a full line |
| Production Operations Basics | 2 | 5 |
| Production Line Simulation and Optimization (Machining) | 2 | 8 |
| MES Basics | 2 | 4 MES tasks (teaching MES) |
| Foundry Operations (Comprehensive) | 3 | 6 (production-line tasks, one diagnosis) |

Courses live in `vfactory/courses/*.json`, the plants they use in `vfactory/courses/plants/`, the PLC training scenes
in `vfactory/control/scenes/*.json`. English texts are kept in `i18n/*.en.json` next to each file
(see `docs/translating-content.md`). Lessons unlock in order; a teacher can open all of them for a class.

Besides the 24 PLC training scenes (s01 motor latch … s16 food packaging line, s17 constant-pressure water supply with
a drive, PID_Compact, HMI and alarms, s18 robot handshake, s19 servo axis with an MC_-style FB library, s20 the
packaging line as five FBs with a case packer, s21–s24 sensor bench), PLC exercises can use generated task scenes: six drive tasks `drive_*` (keypad,
command source, multi-speed, ramp times, analog reference, fault diagnosis; the student's work is the drive
parameters, see [drives.md](drives.md)) and four HMI tasks `hmi_*` (screens, alarms, operation, trend; the student's
work is the HMI document, see [hmi-scada.md](hmi-scada.md#hmi-tasks)).

## Lesson types

| Type | `kind` | The teacher sets | Grading |
|---|---|---|---|
| PLC exercise | `cell` | scene, lock the model, which rubric items of the scene count, extra checks ("press START at t, output Y within s seconds") | automatic test sequence of the scene (`vfactory/control/scoring.py`); the live checklist uses the same conditions |
| Production-line task | `plant` | plant template, preset parameters, which parameters students may change, whether devices may be added or removed, simulated hours, seed, warm-up | `kpi`, `budget` and `limit` rules, evaluated on a run with a fixed seed |
| Fault diagnosis | `diagnose` | plant and the parameters to break at the start (`faults`) | the student points at the device and the fault type on the diagram, then fixes it |
| Quiz | `quiz` | single and multiple choice, true/false, numeric with tolerance and unit | `answer` rules, no sandbox |
| Point at the device | `point` | plant template, questions whose answers are device ids | `answer` + `pick` |
| MES task | `mes` | declarative checks on the teaching MES (`query`, `op`, `value`) | queries registered by the teaching MES (`vfactory/mes/teach_rules.py`) |

Unlocking per lesson (`unlock`): `{min: 60}` pass mark, `{after: [lesson ids]}` prerequisites, `{free: true}` always
open. Without it the next lesson unlocks when the previous one is passed.

Grading cannot be gamed from the browser: the server re-runs the student's model or program, production-line tasks
check that the student stayed within the allowed changes, and answers are sealed in the course package.

## Course editor

Teachers build and change courses in the course editor (outline of chapters and lessons on the left, the selected
item on the right). A **check** runs every lesson's starting model (should score low) and the reference solution
(should score full marks). **Preview as a student** opens the lesson in a sandbox. Publishing freezes a version;
the course package is signed (`vfactory/courses/coursepkg.py`), and the signing key is generated per installation and
stored in its database.

## Classes and assignments

- Classes, roster import (paste from Excel, CSV, with or without a header, preview before import, `.xlsx` upload),
  bulk password reset, moving students between classes.
- Publish a course or single lessons to a class, with start time, deadline, maximum attempts and late submissions.
- One sandbox per student and assignment (`sb-<user>-<assignment>`). Sandboxes sleep after `VF_SANDBOX_IDLE_S`
  seconds without a viewer and at most `VF_SANDBOX_MAX_ACTIVE` run at once. Looking at a student's work does not wake
  the sandbox.
- Submissions keep the program snapshot and a replay of the grading; the teacher can review and change scores per
  rubric item with comments, inject a fault into a student's sandbox for a troubleshooting exercise, watch read-only
  or take over, and export the grade book.
- Homework from desktop clients arrives as `.vfhw` packages (program, model, answers). A self-hosted server grades the
  package again and ignores the score the client reported; see [desktop-client.md](desktop-client.md).

## Troubleshooting work orders

A work order is a repair job on a running line. The trainee accepts a repair request, investigates the line, names the
fault point and the cause, locks out (switch off, tag, test for dead), repairs, test-runs and writes the maintenance
record, then submits. Each trainee and attempt gets one of the work order's fault variants, injected silently; while
the work order is open, fault, checklist, diagnosis and hint entries are left out of the run log. Every step is logged
and scored by a rubric with safety vetoes (★, for example working without switching off). Teachers see the class's
runs in a table and replay any run on a time line next to the standard path.

- Work orders are JSON files. The sample `vfactory/teach/workorders/wo_label_01.json` is a labeler fault on the food
  packaging line (scene s16) with five variants; `wo_water_01.json` is a pressure problem on the water supply (scene
  s17) with six variants: two program defects, two transmitter faults and two wrong drive parameters (fault category
  `vfd`, fixed on the drive keypad; see [drives.md](drives.md#work-order-faults)). Work orders written by teachers are
  kept in `data/teach/workorders` and are visible within the teacher's organisation.
- **Work-order editor** (publish wizard → troubleshooting work order → *New work order*, *Edit* or *Copy and edit*): the
  repair request, the test-run acceptance (good-part statistic, minimum count, statistics that must stay 0) and up to
  12 fault variants, each a part or I/O fault picked on the line or a program defect (a changed piece of the reference
  program). The teacher writes the standard repair record; the standard path is generated from the form. Before a work
  order can be saved, every variant is run headless on the scene's reference program: the fault-free test run passes,
  the fault shows within 55 s, the test run passes after the standard repair, and the standard path gets full marks.
  Variants that students have done cannot be removed (set their weight to 0), and work orders in use cannot be deleted.
- API: `POST /api/teach/workorders/publish` `{class_id, wo, mode: "practice"}`; for the student
  `POST /api/teach/assignments/<id>/wo/accept`, `…/wo/observe`, `…/wo/diagnose`, `…/wo/power`, `…/wo/tag`,
  `…/wo/verify_dead`, `…/wo/fix`, `…/wo/test`, `…/wo/record`, `…/wo/submit`; for the teacher `GET …/wo/runs`.

## Teacher tools

- **Class board** (teacher console → *Class board*): one card per student with the current task, step, minutes on the
  step and in total, score, tasks done, open faults, and circuit power and lockout. A student counts as stuck for an
  alarm or a stopped PLC, a fault from the teacher not cleared after N minutes, a safety veto, two wrong diagnoses or
  three submissions below the pass mark, or N minutes on the same step (N = 5–30). Stuck cards come first, in red. The
  board refreshes every 3 s; a click opens the student's task view. API:
  `GET /api/teach/classes/<id>/board?stuck_min=`.
- **Remote faults:** one fault for one student or the whole class, or one random fault per student (shuffled by
  assignment, round and student, so a regrade reproduces it). Circuits have numbered fault switches, used like the
  switch panel of a wiring test bench. A student who has not opened the sandbox yet gets the fault on opening it.
- **Class control:** pause the class (sandboxes stop, students see a cover and cannot change anything), broadcast the
  teacher's own sandbox read-only to the class, reset the class's sandboxes of a task (PLC programs are kept).
- **Scoring weights and score changes:** the weight of every scoring item can be changed; scored submissions are
  regraded at once and later ones use the new weights. Changing a score away from the automatic score needs a reason.
  Every change is logged and shown on the submission, in the grade book (third sheet) and on the score sheet.
- **Score sheets:** `GET /api/teach/assignments/<id>/scoresheet` (`?username=&sub=` for one submission, `?all=1` for
  one page per student): A4 pages with scoring items, points, scores, deductions, score changes with reasons, comments,
  the veto checklist of a work order and signature lines for student, grader and reviewer.
- **Publishing a course** takes three steps: course package, lessons (by chapter or one by one), class.

## AI tutor and AI grading

- The **AI tutor** (the assistant panel for student accounts) sees the lesson, the student's program or model and the
  live sandbox, gives hints and "look here" pointers to the checklist, log, buttons, ladder elements or devices, and
  never gives the solution. Without a model it falls back to the hints written into the lesson.
- **AI grading** suggests scores and comments for open answers and explains failed rubric items; the teacher accepts
  or changes them.
- Both need a configured model (see the README, *AI configuration*). The teacher decides per assignment whether the
  tutor is available.

## Teaching MES

`vfmes/` is a plain MES for teaching (no AI features): work orders, scheduling (Gantt), dispatch, automatic and manual
production reporting, material issue and return, serial numbers per part, andon; inspection templates, incoming /
in-process / first-article / final inspection, nonconformance handling, SPC (X̄-R, rules, Cpk), 8D; equipment
register, live monitor, OEE with downtime timeline, maintenance; inventory, AGV tasks, shipping; energy; foundry heat
and nodularising records, NC programs and tool life; dashboards for the shop floor and phones.

It runs only on the student's PC, started on demand by the desktop client for one local plant, and receives the plant's
data by the point-table addresses like a real MES would. MES lessons query its state for grading. The intelligent
MOM/MES product is [SmartMOM](https://github.com/HoneyMeta/SmartMOM); the teaching MES does not depend on it. The
module structure of the teaching MES was designed with reference to the open-source ktg-mes (see
[THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md)). Details: [vfmes/README.md](../vfmes/README.md) (Chinese).

## Checks

`tests/teach_check.py`, `teach_audit_check.py`, `course_check.py` (`--offline` without a server),
`courses_check.py`, `motor_course_check.py`, `daq_check.py`, `package_check.py`, `coach_overlay_check.py`, `tutor_point_check.py`, `mes_edu_check.py`,
`wo_check.py`, `wo_author_check.py`, `teach_board_check.py`, `teach_ctl_check.py`, `teach_rubric_check.py`,
`course_pick_check.py`, `drive_check.py`, `drive_api_check.py`, `hmi_check.py` (`--api` with a server),
`VF_WO=wo_water_01 wo_check.py`; browser walk-throughs `teach_ui.js`, `courses_ui.js`, `basic_courses_ui.js`, `mes_edu_ui.js`,
`board_ui.js`, `ctl_ui.js`, `rubric_ui.js`, `course_pick_ui.js`, `wo_editor_ui.js`, `wiring_course_ui.js`, `daq_course_ui.js`.
