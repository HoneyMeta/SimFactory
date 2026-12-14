"""7.0 S9 sensor bench: the four sensor scenes s21-s24 (selection, wiring, distance, commissioning), defined into build.py.

    python -m vfactory.control.scenes.build              all scenes (these four included)
    python -m vfactory.control.scenes.build_sensors      only these four, plus their English maps (i18n/<id>.en.json)

build.py calls define(globals()) after its own scenes and build() are defined. Every scene here has a sensor bench in its cell (see
vfactory/sensors/bench.py): stations the student sets in the sensor bench panel. The scene's cell is written in the reference
state (its I/O table and task text describe the correct installation); the starting state the student gets (wrong part numbers,
settings off, wires missing) is put on afterwards (wrapped build()). The reference answer is the start program plus the reference
settings under 'sensor_cell' (and, for the wiring task, the complete wiring), which the grading run puts back into the cell.

The test steps are made from a reference run: the PLC inputs of the graded sensors are sampled in the middle of every steady
stretch, and at the moment each part passes a sensor (so a sensor that sees what it must not is caught exactly then). For the
selection and distance tasks the reference run is checked against the job first (every target part seen, nothing else).
"""
from __future__ import annotations

import copy

from ...sensors import bench as SB
from ...sensors import models as SM

SCENE_IDS = ('s21_sensor_select', 's22_sensor_wiring', 's23_sensor_distance', 's24_sensor_commission')


# ---------------------------------------------------------------- parts on the conveyors
def _p(kind, color, material, h, w, **a):
    return dict(kind=kind, color=color, material=material, h=h, w=w, **a)


def STEEL(**k):
    return _p('part', 'grey', 'metal', k.pop('h', 0.08), k.pop('w', 0.1), alloy='steel', **k)


def SST(**k):
    return _p('part', 'grey', 'metal', k.pop('h', 0.08), k.pop('w', 0.1), alloy='stainless', **k)


def ALU(**k):
    return _p('part', 'white', 'metal', k.pop('h', 0.08), k.pop('w', 0.1), alloy='aluminium', **k)


def PL(color, **k):
    return _p('part', color, 'plastic', k.pop('h', 0.08), k.pop('w', 0.1), **k)


def CARTON(color):
    return _p('box', color, 'paper', 0.25, 0.2)


BOTTLE = _p('bottle', 'white', 'plastic', 0.22, 0.08, clear=True)
CAN = _p('part', 'grey', 'metal', 0.12, 0.07, alloy='aluminium', finish='shiny')

ALL_MODELS = list(SM.MODELS)


def station(comp, job, fields, start, answer, **geo):
    d = {'comp': comp, 'job': job, 'fields': list(fields), 'start': dict(start)}
    d.update(geo)
    return d, dict(answer)


def _run_st(lines):
    return """PROGRAM SensorBench
""" + lines + """END_PROGRAM
"""


# ---------------------------------------------------------------- English texts (source text -> English)
EN = {}


def T(zh, en):
    EN[zh] = en
    return zh


def define(G):
    """Add the four scenes to build.py's SCENES (G = build.py's globals)."""
    C, belt, prog, V, F, scene, HOW = G['C'], G['belt'], G['prog'], G['V'], G['F'], G['scene'], G['HOW']
    BEAM, EMIT = G['BEAM'], G['EMIT']
    specs = []

    def bench_scene(sid, stations, ref_extra=None, **kw):
        cell = kw['cell']
        cell['sensor_bench'] = {'stations': [s for s, _r in stations]}
        ref = {s['comp']: r for s, r in stations}
        for s, r in stations:                                 # the cell in the reference state (I/O table, task text)
            c = next(x for x in cell['components'] if x['id'] == s['comp'])
            SB.apply_one(c, s, r)
        sc = {'v': 1, 'set': {k: SB.effective(next(s for s, _ in stations if s['comp'] == k), v) for k, v in ref.items()}, 'edits': {}}
        if kw.get('circuit_layer'):
            from ...circuit.iodiagram import COMP_ID
            sc['edits'][COMP_ID] = {}
        src = kw.pop('st')
        p0 = prog(T('传感器台', 'Sensor bench'), src, kw.pop('vars', []))
        kw['start_project'] = copy.deepcopy(p0)
        kw['ref_project'] = dict(copy.deepcopy(p0), sensor_cell=sc, name=T('参考答案', 'Reference answer'))
        kw['post'] = _post
        sp = dict(id=sid, **kw)
        scene(**sp)
        specs.append(sp)

    # ============================================================ s21 selection
    L1 = [STEEL(), PL('white'), ALU(), PL('black'), SST(), PL('blue'), ALU(), STEEL()]
    L2 = [CARTON(c) for c in ('black', 'white', 'grey', 'black', 'white', 'black', 'grey', 'white')]
    L3 = [dict(BOTTLE) for _ in range(8)]
    L4 = [dict(CAN) for _ in range(8)]
    sel = ['model']
    st21 = [
        station('B1', T('金属件检测：钢件、不锈钢件、铝件都要检测，塑料件不能检测。传感器装在输送线边上，感应面离零件 2 mm。',
                        'Metal parts: steel, stainless steel and aluminium parts must all be detected, plastic parts must not. The sensor sits at the '
                        'side of the conveyor, its sensing face 2 mm from the parts.'),
                sel, {'model': 'CAP-M18-8'}, {'model': 'IND-M18-8'},
                models=ALL_MODELS, pos=[0.0, 2.232, 0.29], rot=0, ref=[0.0, 2.18], gap=0.002, gap_max=0.01, beam_len=0.5, range=0.15),
        station('B2', T('纸箱检测：黑色、白色、灰色纸箱都要检测。1 m 宽的输送线，传感器只能装在输送线外侧，离纸箱约 0.5 m；对面可以装反射板或接收器。',
                        'Cartons: black, white and grey cartons must all be detected. The conveyor is 1 m wide; the sensor can only be mounted outside '
                        'it, about 0.5 m from the cartons; a reflector or a receiver can go on the far side.'),
                sel, {'model': 'PD-300'}, {'model': 'PR-3M'},
                models=ALL_MODELS, pos=[0.0, 1.35, BEAM], rot=0, ref=[0.0, 0.85], gap=0.5, gap_max=0.6, beam_len=1.2, range=0.6),
        station('B3', T('透明瓶检测：透明 PET 瓶都要检测。传感器装在护栏外，离瓶子约 0.36 m；对面可以装反射板或接收器。',
                        'Clear bottles: every clear PET bottle must be detected. The sensor sits outside the guard, about 0.36 m from the bottles; a '
                        'reflector or a receiver can go on the far side.'),
                sel, {'model': 'PR-3M'}, {'model': 'PR-2M-C'},
                models=ALL_MODELS, pos=[0.0, -0.15, BEAM], rot=0, ref=[0.0, -0.51], gap=0.36, gap_max=0.5, beam_len=0.8, range=0.6),
        station('B4', T('铝罐检测：镜面铝罐都要检测。传感器离铝罐约 0.36 m；对面可以装反射板或接收器；铝罐后面约 0.9 m 处是不锈钢机架。',
                        'Cans: every mirror-finish aluminium can must be detected. The sensor is about 0.36 m from the cans; a reflector or a receiver '
                        'can go on the far side; about 0.9 m behind the cans stands a stainless steel frame.'),
                sel, {'model': 'PR-3M'}, {'model': 'PR-3M-P'},
                models=ALL_MODELS, pos=[0.0, -1.5, 0.31], rot=0, ref=[0.0, -1.865], gap=0.365, gap_max=0.5, beam_len=0.8, range=0.6, bg=0.9,
                bg_refl=0.8),
    ]
    rules21 = [
        {'key': 'b1_ok', 'label': T('工位 B1：金属件检测正确', 'Station B1: metal parts detected correctly'), 'op': '==', 'value': 1, 'weight': 25,
         'mention': ['金属件']},
        {'key': 'b2_ok', 'label': T('工位 B2：纸箱检测正确', 'Station B2: cartons detected correctly'), 'op': '==', 'value': 1, 'weight': 25, 'mention': ['纸箱']},
        {'key': 'b3_ok', 'label': T('工位 B3：透明瓶检测正确', 'Station B3: clear bottles detected correctly'), 'op': '==', 'value': 1, 'weight': 25,
         'mention': ['透明瓶']},
        {'key': 'b4_ok', 'label': T('工位 B4：铝罐检测正确', 'Station B4: cans detected correctly'), 'op': '==', 'value': 1, 'weight': 25, 'mention': ['铝罐']}]
    HOW['s21_sensor_select'] = {
        'b1_ok': T('看传感器台上 B1 的输出灯：钢件、不锈钢件、铝件经过时亮，塑料件经过时不亮', 'Watch the output lamp of B1 on the sensor bench: on for steel, '
                   'stainless and aluminium parts, off for plastic parts'),
        'b2_ok': T('看 B2 的输出灯：每个纸箱（包括黑色的）经过时都亮，纸箱之间灭', 'Watch the output lamp of B2: on for every carton (black ones too), off '
                   'between cartons'),
        'b3_ok': T('看 B3 的输出灯：每个透明瓶经过时都亮，瓶子之间灭', 'Watch the output lamp of B3: on for every clear bottle, off between bottles'),
        'b4_ok': T('看 B4 的输出灯：每个铝罐经过时都亮，铝罐之间灭', 'Watch the output lamp of B4: on for every can, off between cans')}
    bench_scene(
        's21_sensor_select', st21, level=21,
        name=T('传感器选型（电感、电容、漫反射、反射板、对射）', 'Sensor Selection (Inductive, Capacitive, Diffuse, Retro-Reflective, Through-Beam)'),
        desc=T('四条输送线各有一个检测任务：金属件、纸箱、透明瓶、镜面铝罐。在传感器台上给每个工位选型号，零件经过时检测结果要对。',
               'Four conveyors, four detection jobs: metal parts, cartons, clear bottles and mirror-finish cans. Pick a part number for every '
               'station on the sensor bench so that each one sees exactly what it must.'),
        cell={'size': [8, 5.6], 'components': [
            C('E1', 'emitter', (-3.0, 2.13, EMIT), interval='3', start_delay=1.0, sequence=L1),
            belt('C1', 0.0, 2.0, 6.4, W=0.4, label=T('金属件输送线', 'Metal parts conveyor')),
            C('R1', 'remover', (3.35, 2.0, 0), size=(0.3, 0.6), label=T('收料', 'Collect')),
            C('B1', 'capacitive', (0.0, 2.232, 0.29), label=T('金属件检测', 'Metal part detection')),
            C('E2', 'emitter', (-3.0, 0.75, EMIT), interval='3', start_delay=1.75, sequence=L2),
            belt('C2', 0.0, 0.75, 6.4, W=1.0, label=T('纸箱输送线', 'Carton conveyor')),
            C('R2', 'remover', (3.35, 0.75, 0), size=(0.3, 1.1), label=T('收料', 'Collect')),
            C('B2', 'diffuse_sensor', (0.0, 1.35, BEAM), label=T('纸箱检测', 'Carton detection')),
            C('E3', 'emitter', (-3.0, -0.55, EMIT), interval='3', start_delay=2.5, sequence=L3),
            belt('C3', 0.0, -0.55, 6.4, W=0.6, label=T('瓶子输送线', 'Bottle conveyor')),
            C('R3', 'remover', (3.35, -0.55, 0), size=(0.3, 0.7), label=T('收料', 'Collect')),
            C('B3', 'retro_sensor', (0.0, -0.15, BEAM), label=T('透明瓶检测', 'Clear bottle detection')),
            C('E4', 'emitter', (-3.0, -1.9, EMIT), interval='3', start_delay=3.25, sequence=L4),
            belt('C4', 0.0, -1.9, 6.4, W=0.6, label=T('铝罐输送线', 'Can conveyor')),
            C('R4', 'remover', (3.35, -1.9, 0), size=(0.3, 0.7), label=T('收料', 'Collect')),
            C('B4', 'retro_sensor', (0.0, -1.5, 0.31), label=T('铝罐检测', 'Can detection'))]},
        st=_run_st("""    (* 四条输送线一直运行：这一课只选传感器，不用改程序 *)
    C1_FWD := TRUE;
    C2_FWD := TRUE;
    C3_FWD := TRUE;
    C4_FWD := TRUE;
"""),
        task=T("""## 任务：传感器选型

四条输送线由 PLC 程序一直运行，零件按固定的顺序经过各自的传感器工位。打开**传感器台**面板，给每个工位从型号表里选一个传感器（这一课只能改型号），让它只在要检测的零件经过时输出 1，没有零件或者零件不是检测对象时输出 0。

| 工位 | 检测任务和安装条件 |
|---|---|
| `B1` | 金属件检测：钢件、不锈钢件、铝件都要检测，塑料件不能检测。传感器装在输送线边上，感应面离零件 2 mm |
| `B2` | 纸箱检测：黑色、白色、灰色纸箱都要检测。输送线 1 m 宽，传感器只能装在外侧，离纸箱约 0.5 m；对面可以装反射板或接收器 |
| `B3` | 透明瓶检测：透明 PET 瓶都要检测。传感器装在护栏外，离瓶子约 0.36 m；对面可以装反射板或接收器 |
| `B4` | 铝罐检测：镜面铝罐都要检测。传感器离铝罐约 0.36 m；对面可以装反射板或接收器；铝罐后面约 0.9 m 处是不锈钢机架 |

选型要点：

- 电感式接近开关只检测金属。实际能检测的距离 = 额定距离 Sn × 材质系数 × 0.81（0.81 Sn 是保证动作距离）；材质系数：钢 1、不锈钢 0.7、黄铜 0.45、铝 0.4、铜 0.3。
- 电容式接近开关什么材质都能检测（塑料、纸、水），距离同样按材质打折，只有几毫米到二十几毫米。
- 漫反射光电靠物体反射回来的光：设定距离按白纸标定，深色物体要打折（白 1、灰 0.5、黑 0.25、透明塑料 0.1）；镜面物体把光反射到别处，接收到的光很少。
- 反射板式光电：物体挡住光束就动作。镜面物体会像反射板一样把光反射回去，要用带**偏振滤镜**的型号；透明瓶挡不住光，要用**透明体检测**型。
- 对射式光电：发射器和接收器分开装，镜面物体也能检测；透明瓶同样挡不住光。

评分时零件从头再走一遍：每个工位在检测对象经过时为 1，其余时间为 0。
""", """## Task: Sensor Selection

The PLC program keeps all four conveyors running; parts pass their sensor stations in a fixed order. Open the **Sensor bench** panel and pick a sensor for every station from the part number list (in this lesson only the part number can be changed), so that it outputs 1 only while a part it has to detect passes, and 0 when there is no part or the part is not one it has to detect.

| Station | Detection job and mounting |
|---|---|
| `B1` | Metal parts: steel, stainless steel and aluminium parts must all be detected, plastic parts must not. The sensor sits at the side of the conveyor, its sensing face 2 mm from the parts |
| `B2` | Cartons: black, white and grey cartons must all be detected. The conveyor is 1 m wide; the sensor can only be mounted outside it, about 0.5 m from the cartons; a reflector or a receiver can go on the far side |
| `B3` | Clear bottles: every clear PET bottle must be detected. The sensor sits outside the guard, about 0.36 m from the bottles; a reflector or a receiver can go on the far side |
| `B4` | Cans: every mirror-finish aluminium can must be detected. The sensor is about 0.36 m from the cans; a reflector or a receiver can go on the far side; about 0.9 m behind the cans stands a stainless steel frame |

What to consider:

- An inductive proximity switch detects metal only. The distance it really detects = rated distance Sn × material factor × 0.81 (0.81 Sn is the assured operating distance); material factors: steel 1, stainless steel 0.7, brass 0.45, aluminium 0.4, copper 0.3.
- A capacitive proximity switch detects any material (plastic, paper, water); its distance is reduced by the material as well and is only a few millimetres to a little over twenty.
- A diffuse photoelectric sensor works with the light the object reflects back: the set distance is calibrated on white paper, darker objects reduce it (white 1, grey 0.5, black 0.25, clear plastic 0.1); a mirror-like surface sends the light elsewhere and little comes back.
- A retro-reflective photoelectric sensor switches when an object breaks the beam. A mirror-like object sends the light back just like the reflector: use a type with a **polarising filter**. A clear bottle does not break the beam: use a **clear-object** type.
- A through-beam photoelectric sensor has a separate emitter and receiver and detects mirror-like objects as well; a clear bottle does not break its beam either.

For grading the parts run again from the start: every station is 1 while a part it has to detect passes and 0 at all other times.
"""),
        hints=[T('先排除：B1 只要金属，别选电容式和光电；B2–B4 离零件几十厘米，接近开关够不着。',
                 'Rule out first: B1 wants metal only, so no capacitive or photoelectric sensor; B2–B4 are tens of centimetres from the parts, '
                 'out of reach of any proximity switch.'),
               T('铝的材质系数只有 0.4：Sn = 4 mm 的 M12 实际只有 4 × 0.4 × 0.81 ≈ 1.3 mm，不够 2 mm。',
                 'Aluminium has a material factor of only 0.4: the M12 with Sn = 4 mm really reaches only 4 × 0.4 × 0.81 ≈ 1.3 mm, less than 2 mm.'),
               T('黑纸箱用漫反射：即使是 1000 mm 的型号，对黑色也只剩四分之一，够不着 0.5 m 外的纸箱。',
                 'A diffuse sensor on black cartons: even the 1000 mm type keeps only a quarter of its distance on black, not enough for cartons '
                 '0.5 m away.')],
        test={'duration': 36, 'steps': []}, rules=rules21,
        faults=[F('B1', 'sensor_stuck_on', T('B1 一直为 1', 'B1 is always 1')), F('B2', 'wire_break', T('B2 没有信号', 'No signal from B2')),
                F('B3', 'sensor_flicker', T('B3 信号抖动', 'B3 flickers'))],
        targets={'B1': lambda a: a['material'] == 'metal', 'B2': lambda a: a['kind'] == 'box', 'B3': lambda a: a['kind'] == 'bottle',
                 'B4': lambda a: a['kind'] == 'part'},
        graded={'B1': 'b1_ok', 'B2': 'b2_ok', 'B3': 'b3_ok', 'B4': 'b4_ok'},
        descs={'b1_ok': T('B1 应该只在金属件经过时为 1（塑料件经过、没有零件时为 0）', 'B1 must be 1 only while a metal part passes (0 for plastic parts and '
                          'when there is no part)'),
               'b2_ok': T('B2 应该在每个纸箱经过时为 1、纸箱之间为 0', 'B2 must be 1 while any carton passes and 0 between cartons'),
               'b3_ok': T('B3 应该在每个透明瓶经过时为 1、瓶子之间为 0', 'B3 must be 1 while any clear bottle passes and 0 between bottles'),
               'b4_ok': T('B4 应该在每个铝罐经过时为 1、铝罐之间为 0', 'B4 must be 1 while any can passes and 0 between cans')})

    # ============================================================ s22 wiring
    W12 = dict(h=0.1, w=0.12)
    S22 = [STEEL(**W12), PL('white', **W12), PL('blue', **W12), ALU(**W12), PL('white', **W12), STEEL(**W12), PL('blue', **W12), STEEL(**W12)]
    st22 = [
        station('IND1', T('电感接近开关 M18（PNP 常开，三线制）：检测金属件', 'Inductive proximity switch M18 (PNP, NO, 3-wire): detects metal parts'),
                [], {'model': 'IND-M18-8'}, {'model': 'IND-M18-8'}, models=['IND-M18-8'], pos=[0.2, 0.262, 0.3], rot=0, ref=[0.2, 0.21], gap=0.002,
                gap_max=0.01),
        station('S1', T('推杆前光电（反射板式，PNP 暗通，三线制）：零件挡住光束时输出 1', 'Photoelectric sensor at the pusher (retro-reflective, PNP, '
                        'dark-on, 3-wire): 1 while a part breaks the beam'),
                [], {'model': 'PR-3M'}, {'model': 'PR-3M'}, models=['PR-3M'], pos=[1.0, 0.35, 0.3], rot=0, beam_len=0.7),
    ]
    rules22 = [
        {'key': 's1_ok', 'label': T('光电开关 S1 接线正确（零件挡住光束时 PLC 输入为 1）', 'Photoelectric sensor S1 wired correctly (PLC input 1 while a '
                                    'part breaks the beam)'), 'op': '==', 'value': 1, 'weight': 25, 'mention': ['`S1`']},
        {'key': 'ind_ok', 'label': T('电感开关 IND1 接线正确（金属件经过时 PLC 输入为 1）', 'Inductive switch IND1 wired correctly (PLC input 1 while a metal '
                                    'part passes)'), 'op': '==', 'value': 1, 'weight': 25, 'mention': ['`IND1`']},
        {'key': 'p1_ok', 'label': T('磁性开关 P1_FRONT、P1_BACK 接线正确', 'Magnetic switches P1_FRONT and P1_BACK wired correctly'), 'op': '==', 'value': 1,
         'weight': 25, 'mention': ['磁性开关']},
        {'key': 'sort_accuracy', 'label': T('分拣正确率', 'Sorting accuracy'), 'op': '>=', 'value': 0.98, 'weight': 25}]
    HOW['s22_sensor_wiring'] = {
        's1_ok': T('零件挡住 S1 的光束时，传感器台上 S1 的输出灯和 PLC 输入都要亮', 'When a part breaks the beam of S1, both its output lamp and the PLC '
                   'input must be on in the sensor bench'),
        'ind_ok': T('金属件经过 IND1 时，IND1 的输出灯和 PLC 输入都要亮；塑料件经过时都不亮', 'When a metal part passes IND1, its output lamp and the PLC input '
                   'must both be on; for plastic parts both stay off'),
        'p1_ok': T('推杆缩回时 P1_BACK = 1，推出到位时 P1_FRONT = 1（I/O 表里看）', 'P1_BACK = 1 while the pusher is retracted, P1_FRONT = 1 when it is '
                   'fully out (see the I/O table)'),
        'sort_accuracy': T('输入都对了以后让它连续跑：金属件推进金属料箱，塑料件到线尾', 'Once the inputs are right, let it run: metal parts into the metal '
                           'bin, plastic parts to the end of the line')}
    bench_scene(
        's22_sensor_wiring', st22, level=22,
        name=T('传感器接线（三线制 PNP、两线制磁性开关）', 'Sensor Wiring (3-Wire PNP, 2-Wire Magnetic Switches)'),
        desc=T('PLC 输入端子上的传感器线都拆了：按 PNP 接法接好三线制传感器（棕、蓝、黑）、两线制磁性开关和输入公共端 1M，让分拣线重新动起来。',
               'The sensor wires on the PLC inputs have been removed: wire the 3-wire sensors (brown, blue, black), the 2-wire magnetic switches '
               'and the input common 1M for PNP inputs, and get the sorting line going again.'),
        circuit_layer={'style': 'pnp', 'strip': ['S1', 'IND1', 'P1', '1M']},
        cell={'size': [6, 3], 'components': [
            C('E1', 'emitter', (-2.3, 0.15, EMIT), interval='5', start_delay=1.0, sequence=S22, max=8),
            belt('C1', 0.0, 0.0, 5.0, W=0.6, label=T('输送带', 'Conveyor')),
            C('IND1', 'inductive', (0.2, 0.262, 0.3), label=T('电感接近开关', 'Inductive proximity switch')),
            C('S1', 'retro_sensor', (1.0, 0.35, 0.3), label=T('推杆前光电', 'Photoelectric sensor at the pusher')),
            C('P1', 'pusher', (1.0, 0.42, 0.3), label=T('推杆', 'Pusher'), stroke=0.8, speed=1.0),
            C('R_METAL', 'remover', (1.0, -0.76, 0), size=(0.9, 0.9), label=T('金属料箱', 'Metal bin'), accept={'material': 'metal'}),
            C('R_PLASTIC', 'remover', (2.65, 0.0, 0), size=(0.3, 0.9), label=T('塑料出口', 'Plastic outlet'), accept={'material': 'plastic'})]},
        st=_run_st("""    (* 分拣：IND1 看到金属件记下来，零件挡住推杆前光电 S1 时推出；推杆伸出到位（或 1.5 s 到）就缩回 *)
    C1_FWD := TRUE;
    IF IND1 THEN
        METAL := TRUE;
    END_IF;
    TRIG(CLK := S1);
    IF TRIG.Q THEN
        IF METAL THEN
            PUSH := TRUE;
        END_IF;
        METAL := FALSE;
    END_IF;
    T_PUSH(IN := PUSH, PT := T#1500MS);
    IF P1_FRONT OR T_PUSH.Q THEN
        PUSH := FALSE;
    END_IF;
    P1_EXTEND := PUSH;
"""),
        vars=[V('METAL', comment=T('金属件经过了电感开关', 'A metal part has passed the inductive switch')), V('PUSH', comment=T('推杆动作', 'Pusher out')),
              V('TRIG', 'R_TRIG'), V('T_PUSH', 'TON', comment=T('推杆伸出最长时间', 'Longest time the pusher stays out'))],
        task=T("""## 任务：传感器接线

分拣线的 PLC 程序已经写好：电感接近开关 `IND1` 看到金属件，零件挡住推杆前光电开关 `S1` 时，推杆 `P1` 把金属件推进金属料箱，塑料件放行到线尾。推杆两端各有一个两线制磁性开关（伸出到位 `P1_FRONT`、缩回到位 `P1_BACK`）。

传感器换新以后，**PLC 输入端子上的传感器线和输入公共端 1M 的线都还没接**。打开电路面板里的 PLC I/O 接线图，把线接上（PLC 的输入是 PNP 接法，也叫源型输入）：

1. 三线制 PNP 传感器 `S1`、`IND1`：棕线（BN）接 24 V 正（L+），蓝线（BU）接 0 V（M），黑线（BK）接各自的输入端子；
2. 两线制磁性开关 `P1_FRONT`、`P1_BACK`：棕线（BN）接 L+，蓝线（BU）接输入端子；
3. 输入公共端 1M 接 0 V（M）：PNP 传感器动作时黑线输出 +24 V，电流从输入端子流进 PLC，从 1M 回到 0 V。

接好以后在传感器台上对照：零件经过时传感器的输出灯亮，PLC 输入也要变成 1。评分时检查每个输入在零件经过时为 1、离开后为 0，推杆缩回时 `P1_BACK` 为 1、伸出到位时 `P1_FRONT` 为 1，金属件和塑料件分拣正确率 ≥ 98%。
""", """## Task: Sensor Wiring

The PLC program of the sorting line is ready: when the inductive proximity switch `IND1` sees a metal part and the part then breaks the beam of the photoelectric sensor `S1` at the pusher, pusher `P1` pushes it into the metal bin; plastic parts go on to the end of the line. Each end of the pusher has a 2-wire magnetic switch (fully out `P1_FRONT`, retracted `P1_BACK`).

The sensors have been replaced, and **the sensor wires on the PLC input terminals and the wire of the input common 1M are not connected yet**. Open the PLC I/O wiring diagram in the circuit panel and wire them (the PLC inputs are wired PNP, also called sourcing inputs):

1. 3-wire PNP sensors `S1` and `IND1`: brown (BN) to +24 V (L+), blue (BU) to 0 V (M), black (BK) to its input terminal;
2. 2-wire magnetic switches `P1_FRONT` and `P1_BACK`: brown (BN) to L+, blue (BU) to the input terminal;
3. Input common 1M to 0 V (M): a switched PNP sensor puts +24 V on its black wire; the current flows into the PLC at the input terminal and back to 0 V through 1M.

Then compare in the sensor bench: when a part passes, the sensor's output lamp lights and the PLC input must become 1 as well. Grading checks that every input is 1 while a part passes and 0 after it has gone, that `P1_BACK` is 1 while the pusher is retracted and `P1_FRONT` is 1 when it is fully out, and that the sorting accuracy of metal and plastic parts is ≥ 98%.
"""),
        hints=[T('1M 是所有输入的公共端：它没接，哪个输入都不会变 1。', '1M is the common of all inputs: while it is not connected, no input can become 1.'),
               T('PNP 传感器动作时黑线输出 +24 V，所以 1M 要接 0 V；1M 接到 L+ 的话输入两端都是 24 V，电压差为 0。',
                 'A switched PNP sensor puts +24 V on its black wire, so 1M goes to 0 V; with 1M on L+ both ends of the input are at 24 V and '
                 'the difference is 0.'),
               T('棕、蓝接反时传感器没有电，输出灯不亮；用万用表量 BN–BU 之间应该是 24 V。',
                 'With brown and blue swapped the sensor gets no supply and its lamp stays off; measure BN–BU with the multimeter: it should be '
                 '24 V.')],
        test={'duration': 50, 'steps': []}, rules=rules22,
        faults=[F('S1', 'wire_break', T('推杆前光电没有信号，金属件不被推出', 'No signal from the pusher sensor: metal parts are not pushed out')),
                F('IND1', 'sensor_stuck_off', T('电感开关一直为 0，金属件不被推出', 'The inductive switch stays 0: metal parts are not pushed out'))],
        targets=None, graded={'S1': 's1_ok', 'IND1': 'ind_ok', 'P1_FRONT': 'p1_ok', 'P1_BACK': 'p1_ok'},
        descs={'s1_ok': T('S1：零件挡住光束时 PLC 输入应该为 1，光束空着时为 0', 'S1: the PLC input must be 1 while a part breaks the beam and 0 while the '
                          'beam is clear'),
               'ind_ok': T('IND1：金属件经过时 PLC 输入应该为 1，塑料件经过、没有零件时为 0', 'IND1: the PLC input must be 1 while a metal part passes and 0 for '
                          'plastic parts and when there is no part'),
               'p1_ok': T('推杆缩回时 P1_BACK 应该为 1，推出到位时 P1_FRONT 应该为 1', 'P1_BACK must be 1 while the pusher is retracted and P1_FRONT 1 when it '
                          'is fully out')})

    # ============================================================ s23 distance
    G1 = [CARTON(c) for c in ('grey', 'white', 'grey', 'grey', 'white', 'grey', 'white', 'grey')]
    G2 = [CARTON('grey') for _ in range(8)]
    G3 = [CARTON('white') for _ in range(8)]
    G4 = [STEEL(), ALU(dy=-0.0008), STEEL(dy=0.0008), ALU(dy=0.0004), ALU(dy=-0.0006), STEEL(dy=-0.0008), ALU(dy=0.0008), STEEL(dy=0.0002)]
    st23 = [
        station('B1', T('漫反射光电 0–1000 mm，离纸箱 200 mm：灰色、白色纸箱都要检测；纸箱后面 550 mm 处是白色导轨（反射率约 0.9），不能看到导轨。',
                        'Diffuse sensor 0–1000 mm, 200 mm from the cartons: grey and white cartons must both be detected; 550 mm behind them runs a '
                        'white guide rail (reflectance about 0.9) that must not be seen.'),
                ['range'], {'model': 'PD-1000', 'range': 0.3}, {'model': 'PD-1000', 'range': 0.5},
                models=['PD-1000'], pos=[0.0, 2.35, BEAM], rot=0, bg=0.55, bg_refl=0.9),
        station('B2', T('漫反射光电 0–1000 mm，离本线纸箱 300 mm：本线的灰色纸箱要检测；旁边一条线的白色纸箱离传感器约 1 m，不能检测到。',
                        'Diffuse sensor 0–1000 mm, 300 mm from the cartons on its own line: the grey cartons of its line must be detected; the white '
                        'cartons on the next line, about 1 m away, must not.'),
                ['range'], {'model': 'PD-1000', 'range': 1.0}, {'model': 'PD-1000', 'range': 0.78},
                models=['PD-1000'], pos=[0.0, 1.1, BEAM], rot=0),
        station('B3', T('电感接近开关 M18（Sn = 8 mm）：钢件和铝件都要检测；零件在输送线上有 ±0.8 mm 的横向晃动，间隙太小会被擦到。',
                        'Inductive proximity switch M18 (Sn = 8 mm): steel and aluminium parts must both be detected; the parts move ±0.8 mm sideways '
                        'on the conveyor, so too small a gap gets the face rubbed.'),
                ['gap'], {'model': 'IND-M18-8', 'gap': 0.005}, {'model': 'IND-M18-8', 'gap': 0.0013},
                models=['IND-M18-8'], pos=[0.0, -1.368, 0.29], rot=0, ref=[0.0, -1.42], gap_max=0.01),
    ]
    rules23 = [
        {'key': 'b1_ok', 'label': T('B1：灰色、白色纸箱都检测到，看不到导轨', 'B1: grey and white cartons detected, the guide rail not seen'), 'op': '==',
         'value': 1, 'weight': 25, 'mention': ['导轨']},
        {'key': 'b2_ok', 'label': T('B2：只检测本线纸箱', 'B2: only the cartons of its own line detected'), 'op': '==', 'value': 1, 'weight': 25,
         'mention': ['旁边一条线']},
        {'key': 'b3_ok', 'label': T('B3：钢件、铝件都检测到', 'B3: steel and aluminium parts detected'), 'op': '==', 'value': 1, 'weight': 30,
         'mention': ['铝件']},
        {'key': 'sensors.B3.hits', 'label': T('B3 被零件擦到的次数', 'Times parts rubbed the face of B3'), 'op': '==', 'value': 0, 'weight': 20,
         'mention': ['擦到']}]
    HOW['s23_sensor_distance'] = {
        'b1_ok': T('调 B1 的检测距离：灰色纸箱经过时输出灯亮且稳定灯亮，纸箱之间（只对着导轨）输出灯灭', 'Set the distance of B1: with a grey carton in front '
                   'the output lamp and the stability lamp are on; between cartons (facing the rail only) the output lamp is off'),
        'b2_ok': T('调 B2 的检测距离：本线纸箱经过时亮，旁边一条线的纸箱经过时不亮也不闪', 'Set the distance of B2: on for the cartons of its own line, '
                   'neither on nor flickering for the cartons of the next line'),
        'b3_ok': T('调 B3 的安装间隙：每个铝件经过时 B3 都亮（看传感器台上的距离）', 'Set the gap of B3: B3 lights for every aluminium part (see the '
                   'distance in the sensor bench)'),
        'sensors.B3.hits': T('间隙要大于零件的横向晃动（这里显示被擦到的次数）', 'The gap must be larger than the sideways play of the parts (this shows '
                             'how often the face was rubbed)')}
    bench_scene(
        's23_sensor_distance', st23, level=23,
        name=T('传感器调距离（灵敏度、安装间隙）', 'Sensor Distance Setting (Sensitivity, Mounting Gap)'),
        desc=T('三个工位的型号已经选好：调漫反射光电的检测距离（看到纸箱、看不到导轨和旁边一条线）和电感开关的安装间隙（铝件也要检测、又不能被擦到）。',
               'The part numbers are chosen: set the distance of the diffuse sensors (see the cartons, not the rail or the next line) and the gap of '
               'the inductive switch (aluminium detected too, face never rubbed).'),
        cell={'size': [8, 5.6], 'components': [
            C('E1', 'emitter', (-3.0, 2.05, EMIT), interval='3', start_delay=1.0, sequence=G1),
            belt('C1', 0.0, 2.0, 6.4, W=0.6, label=T('纸箱输送线（带导轨）', 'Carton conveyor (with guide rail)')),
            C('R1', 'remover', (3.35, 2.0, 0), size=(0.3, 0.7), label=T('收料', 'Collect')),
            C('B1', 'diffuse_sensor', (0.0, 2.35, BEAM), label=T('纸箱检测', 'Carton detection')),
            C('E2', 'emitter', (-3.0, 0.7, EMIT), interval='3', start_delay=1.0, sequence=G2),
            belt('C2', 0.0, 0.65, 6.4, W=0.5, label=T('本线', 'Own line')),
            C('R2', 'remover', (3.35, 0.65, 0), size=(0.3, 0.6), label=T('收料', 'Collect')),
            C('B2', 'diffuse_sensor', (0.0, 1.1, BEAM), label=T('本线纸箱检测', 'Own-line carton detection')),
            C('E3', 'emitter', (-3.0, 0.0, EMIT), interval='3', start_delay=2.5, sequence=G3),
            belt('C3', 0.0, 0.0, 6.4, W=0.5, label=T('旁边一条线', 'Next line')),
            C('R3', 'remover', (3.35, 0.0, 0), size=(0.3, 0.6), label=T('收料', 'Collect')),
            C('E4', 'emitter', (-3.0, -1.47, EMIT), interval='3', start_delay=1.0, sequence=G4),
            belt('C4', 0.0, -1.6, 6.4, W=0.4, label=T('金属件输送线', 'Metal parts conveyor')),
            C('R4', 'remover', (3.35, -1.6, 0), size=(0.3, 0.6), label=T('收料', 'Collect')),
            C('B3', 'inductive', (0.0, -1.368, 0.29), label=T('金属件检测', 'Metal part detection'))]},
        st=_run_st("""    (* 四条输送线一直运行：这一课只调传感器，不用改程序 *)
    C1_FWD := TRUE;
    C2_FWD := TRUE;
    C3_FWD := TRUE;
    C4_FWD := TRUE;
"""),
        task=T("""## 任务：调检测距离和安装间隙

三个工位的型号已经选好，要调的是检测距离（漫反射光电的灵敏度）和安装间隙（接近开关的感应面离零件多远）。打开**传感器台**面板调整：

| 工位 | 传感器 | 要求 |
|---|---|---|
| `B1` | 漫反射光电 0–1000 mm，离纸箱 200 mm | 灰色、白色纸箱都要检测；纸箱后面 550 mm 处是白色导轨（反射率约 0.9），不能看到导轨 |
| `B2` | 漫反射光电 0–1000 mm，离本线纸箱 300 mm | 本线的灰色纸箱要检测；旁边一条线的白色纸箱离传感器约 1 m，不能检测到旁边一条线 |
| `B3` | 电感接近开关 M18，Sn = 8 mm | 钢件和铝件都要检测；零件在输送线上有 ±0.8 mm 的横向晃动，感应面离零件太近会被擦到 |

调整方法：

- 漫反射光电的设定距离按白纸标定，灰色、深色物体要打折：能检测到的距离 = 设定距离 × 反射率（白 1、灰 0.5）。背景（导轨、旁边一条线的纸箱）也按同样的算法：设定距离 × 背景反射率 ≥ 背景距离时，没有零件也会输出 1。
- 设在临界附近（差 10% 以内）时输出不稳定、会抖动，传感器台上的稳定灯不亮：目标和背景两头都要留出余量。
- 电感接近开关实际能检测的距离 = Sn × 材质系数 × 0.81（铝 0.4、钢 1）。间隙要同时满足：离得最远的铝件也能检测到，离得最近的零件也碰不到感应面。

评分时零件从头再走一遍：B1、B2、B3 在检测对象经过时为 1、其余时间为 0；零件不能擦到 B3。
""", """## Task: Set the Sensing Distance and the Mounting Gap

The part numbers of the three stations are chosen; what has to be set is the sensing distance (sensitivity of the diffuse sensors) and the mounting gap (how far the sensing face of the proximity switch is from the parts). Open the **Sensor bench** panel and adjust:

| Station | Sensor | Requirement |
|---|---|---|
| `B1` | Diffuse sensor 0–1000 mm, 200 mm from the cartons | Grey and white cartons must both be detected; 550 mm behind the cartons runs a white guide rail (reflectance about 0.9) that must not be seen |
| `B2` | Diffuse sensor 0–1000 mm, 300 mm from the cartons on its line | The grey cartons of its own line must be detected; the white cartons on the next line are about 1 m from the sensor and must not be detected |
| `B3` | Inductive proximity switch M18, Sn = 8 mm | Steel and aluminium parts must both be detected; the parts move ±0.8 mm sideways on the conveyor, so a face set too close gets rubbed |

How to set them:

- The set distance of a diffuse sensor is calibrated on white paper; grey and dark objects reduce it: distance really detected = set distance × reflectance (white 1, grey 0.5). The background (guide rail, cartons on the next line) works the same way: when set distance × background reflectance ≥ background distance, the sensor outputs 1 with no part in front.
- Close to the threshold (within 10 %) the output is unstable and flickers, and the stability lamp in the sensor bench is off: leave a margin on both sides, to the target and to the background.
- The distance an inductive proximity switch really detects = Sn × material factor × 0.81 (aluminium 0.4, steel 1). The gap must do both: reach the aluminium part that runs farthest away, and stay clear of the part that runs closest.

For grading the parts run again from the start: B1, B2 and B3 are 1 while a part they have to detect passes and 0 at all other times; no part may rub B3.
"""),
        hints=[T('B1：灰色纸箱在 200 mm，至少要 200 ÷ 0.5 = 400 mm 再加 10% 余量；导轨在 550 mm、反射率 0.9，设定不能超过 550 ÷ 0.9 再减 10%。',
                 'B1: the grey cartons are at 200 mm, so at least 200 ÷ 0.5 = 400 mm plus a 10 % margin; the rail is at 550 mm with reflectance 0.9, '
                 'so no more than 550 ÷ 0.9 minus 10 %.'),
               T('B2：旁边一条线的纸箱是白色的（反射率 1），在 1 m 处；设定距离要明显小于 1 m。',
                 'B2: the cartons on the next line are white (reflectance 1) at 1 m; the set distance must stay clearly below 1 m.'),
               T('B3：铝件最远的那一个在间隙 + 0.8 mm 处，要 ≤ 8 × 0.4 × 0.81 ≈ 2.6 mm；最近的那一个在间隙 − 0.8 mm 处，要 > 0。',
                 'B3: the farthest aluminium part runs at gap + 0.8 mm, which must be ≤ 8 × 0.4 × 0.81 ≈ 2.6 mm; the closest one at gap − 0.8 mm, '
                 'which must stay > 0.')],
        test={'duration': 36, 'steps': []}, rules=rules23,
        faults=[F('B1', 'sensor_stuck_on', T('B1 一直为 1（像是看到了导轨）', 'B1 is always 1 (as if it saw the rail)')),
                F('B3', 'sensor_flicker', T('B3 信号抖动', 'B3 flickers'))],
        targets={'B1': lambda a: a['belt'] == 'C1', 'B2': lambda a: a['belt'] == 'C2', 'B3': lambda a: a['material'] == 'metal'},
        graded={'B1': 'b1_ok', 'B2': 'b2_ok', 'B3': 'b3_ok'},
        descs={'b1_ok': T('B1 应该在每个纸箱经过时为 1、纸箱之间（只对着导轨）为 0', 'B1 must be 1 while any carton passes and 0 between cartons (facing the '
                          'rail only)'),
               'b2_ok': T('B2 应该只在本线纸箱经过时为 1，旁边一条线的纸箱经过时为 0', 'B2 must be 1 only while a carton of its own line passes and 0 for the '
                          'cartons of the next line'),
               'b3_ok': T('B3 应该在每个钢件、铝件经过时为 1、零件之间为 0', 'B3 must be 1 while any steel or aluminium part passes and 0 between parts')})

    # ============================================================ s24 commissioning / troubleshooting
    W12 = dict(h=0.1, w=0.12)
    S24 = [STEEL(**W12), PL('white', **W12), ALU(**W12), PL('blue', **W12), PL('white', **W12), STEEL(**W12), PL('blue', **W12), ALU(**W12),
           PL('white', **W12), STEEL(**W12), PL('blue', **W12), ALU(**W12)]
    st24 = [
        station('S0', T('入口计数光电：漫反射 0–1000 mm，离零件 140 mm，后面 700 mm 处是灰色导轨（反射率约 0.5）；每个零件计一次',
                        'Infeed counting sensor: diffuse 0–1000 mm, 140 mm from the parts, a grey guide rail (reflectance about 0.5) 700 mm behind '
                        'them; counts every part once'),
                ['range', 'mode', 'out'], {'model': 'PD-1000', 'range': 0.28}, {'model': 'PD-1000', 'range': 0.6},
                models=['PD-1000'], pos=[-2.5, 0.35, 0.3], rot=0, bg=0.7, bg_refl=0.5),
        station('IND1', T('电感接近开关 M18（Sn = 8 mm），感应面离零件 2 mm：金属件经过时输出 1', 'Inductive proximity switch M18 (Sn = 8 mm), 2 mm from '
                          'the parts: 1 while a metal part passes'),
                ['gap', 'nc', 'out'], {'model': 'IND-M18-8', 'out': 'npn'}, {'model': 'IND-M18-8', 'out': 'pnp'},
                models=['IND-M18-8'], pos=[0.2, 0.262, 0.3], rot=0, ref=[0.2, 0.21], gap=0.002, gap_max=0.01),
        station('S1', T('推杆前光电：反射板式，零件挡住光束时输出 1', 'Photoelectric sensor at the pusher: retro-reflective, 1 while a part breaks the beam'),
                ['mode', 'out'], {'model': 'PR-3M', 'mode': 'L'}, {'model': 'PR-3M', 'mode': 'D'},
                models=['PR-3M'], pos=[1.0, 0.35, 0.3], rot=0, beam_len=0.7),
        station('S2', T('出口计数光电：漫反射 0–1000 mm，离零件 140 mm，后面 670 mm 处是白色导轨（反射率约 0.9）；每个塑料件计一次',
                        'Outfeed counting sensor: diffuse 0–1000 mm, 140 mm from the parts, a white guide rail (reflectance about 0.9) 670 mm behind '
                        'them; counts every plastic part once'),
                ['range', 'mode', 'out'], {'model': 'PD-1000', 'range': 1.0}, {'model': 'PD-1000', 'range': 0.5},
                models=['PD-1000'], pos=[3.0, 0.35, 0.3], rot=0, bg=0.67, bg_refl=0.9),
    ]
    rules24 = [
        {'key': 's0_ok', 'label': T('投料计数 D_IN 正确', 'Infeed count D_IN correct'), 'op': '==', 'value': 1, 'weight': 20, 'mention': ['投料计数']},
        {'key': 'ind_ok', 'label': T('电感开关 IND1 的 PLC 输入正确', 'PLC input of the inductive switch IND1 correct'), 'op': '==', 'value': 1, 'weight': 20,
         'mention': ['`IND1`']},
        {'key': 's1_ok', 'label': T('推杆前光电 S1 的 PLC 输入正确', 'PLC input of the pusher sensor S1 correct'), 'op': '==', 'value': 1, 'weight': 20,
         'mention': ['`S1`']},
        {'key': 's2_ok', 'label': T('出口计数 D_OUT 正确', 'Outfeed count D_OUT correct'), 'op': '==', 'value': 1, 'weight': 20, 'mention': ['出口计数']},
        {'key': 'sort_accuracy', 'label': T('分拣正确率', 'Sorting accuracy'), 'op': '>=', 'value': 0.98, 'weight': 20}]
    HOW['s24_sensor_commission'] = {
        's0_ok': T('每个零件经过 S0 时 D_IN 只加 1（看 S0 的稳定灯）', 'D_IN goes up by exactly 1 for every part passing S0 (watch the stability lamp of S0)'),
        'ind_ok': T('金属件经过 IND1 时，传感器台上 IND1 的输出灯和 PLC 输入都要亮', 'When a metal part passes IND1, its output lamp and the PLC input must '
                    'both be on in the sensor bench'),
        's1_ok': T('零件挡住 S1 的光束时 PLC 输入为 1，光束空着时为 0', 'The PLC input of S1 is 1 while a part breaks the beam and 0 while the beam is clear'),
        's2_ok': T('每个塑料件到线尾时 D_OUT 加 1，没有零件时 S2 为 0', 'D_OUT goes up by 1 for every plastic part reaching the end; S2 is 0 with no part in '
                   'front'),
        'sort_accuracy': T('修好以后让它连续跑：金属件推进金属料箱，塑料件到线尾', 'After the repair let it run: metal parts into the metal bin, plastic '
                           'parts to the end of the line')}
    bench_scene(
        's24_sensor_commission', st24, level=24,
        name=T('传感器调试排故（亮通 / 暗通、抖动、常亮、PNP / NPN）', 'Sensor Commissioning and Troubleshooting (Light-On / Dark-On, Flicker, '
                                                         'Stuck On, PNP / NPN)'),
        desc=T('分拣计数线换了几个传感器以后不正常：投料计数多、金属件不推、推杆推空、出口计数不动。在传感器台和 PLC I/O 接线图上查原因，改设置修好。',
               'After some sensors were replaced the sorting and counting line misbehaves: the infeed count runs ahead, metal parts are not '
               'pushed, the pusher hits nothing, the outfeed count is stuck. Find the causes in the sensor bench and the PLC I/O wiring diagram '
               'and fix the settings.'),
        circuit_layer={'style': 'pnp'},
        cell={'size': [8, 3], 'components': [
            C('E1', 'emitter', (-3.3, 0.15, EMIT), interval='5', start_delay=1.0, sequence=S24, max=12),
            belt('C1', 0.0, 0.0, 7.0, W=0.6, label=T('输送带', 'Conveyor')),
            C('S0', 'diffuse_sensor', (-2.5, 0.35, 0.3), label=T('入口计数光电', 'Infeed counting sensor')),
            C('IND1', 'inductive', (0.2, 0.262, 0.3), label=T('电感接近开关', 'Inductive proximity switch')),
            C('S1', 'retro_sensor', (1.0, 0.35, 0.3), label=T('推杆前光电', 'Photoelectric sensor at the pusher')),
            C('P1', 'pusher', (1.0, 0.42, 0.3), label=T('推杆', 'Pusher'), stroke=0.8, speed=1.0),
            C('R_METAL', 'remover', (1.0, -0.76, 0), size=(0.9, 0.9), label=T('金属料箱', 'Metal bin'), accept={'material': 'metal'}),
            C('S2', 'diffuse_sensor', (3.0, 0.35, 0.3), label=T('出口计数光电', 'Outfeed counting sensor')),
            C('R_PLASTIC', 'remover', (3.65, 0.0, 0), size=(0.3, 0.9), label=T('塑料出口', 'Plastic outlet'), accept={'material': 'plastic'}),
            C('D_IN', 'display', (-3.2, 1.2, 0.95), label=T('投料计数', 'Infeed count')),
            C('D_OUT', 'display', (-2.8, 1.2, 0.95), label=T('出口计数', 'Outfeed count'))]},
        st=_run_st("""    (* 分拣计数：程序是对的，不用改 *)
    C1_FWD := TRUE;
    IF IND1 THEN
        METAL := TRUE;
    END_IF;
    T1(CLK := S1);
    IF T1.Q THEN
        IF METAL THEN
            PUSH := TRUE;
        END_IF;
        METAL := FALSE;
    END_IF;
    T_PUSH(IN := PUSH, PT := T#1500MS);
    IF P1_FRONT OR T_PUSH.Q THEN
        PUSH := FALSE;
    END_IF;
    P1_EXTEND := PUSH;
    T0(CLK := S0);
    IF T0.Q THEN
        N_IN := N_IN + 1;
    END_IF;
    T2(CLK := S2);
    IF T2.Q THEN
        N_OUT := N_OUT + 1;
    END_IF;
    D_IN := N_IN;
    D_OUT := N_OUT;
"""),
        vars=[V('METAL', comment=T('金属件经过了电感开关', 'A metal part has passed the inductive switch')), V('PUSH', comment=T('推杆动作', 'Pusher out')),
              V('T0', 'R_TRIG'), V('T1', 'R_TRIG'), V('T2', 'R_TRIG'), V('T_PUSH', 'TON', comment=T('推杆伸出最长时间', 'Longest time the pusher stays out')),
              V('N_IN', 'INT', 0, T('投料件数', 'Parts fed in')), V('N_OUT', 'INT', 0, T('出口件数', 'Parts out'))],
        task=T("""## 任务：传感器调试与排故

这条分拣计数线的 PLC 程序是对的（不用改）。设备检修时换了几个传感器，开机以后出了这些问题：

- 投料计数 `D_IN` 比实际投放的零件多，灰色的钢件经过入口光电 `S0` 时数字会跳好几下；
- 金属件经过电感开关 `IND1` 时传感器上的灯亮，可是 PLC 输入一直是 0，金属件没有被推出去；
- 推杆 `P1` 总在零件刚离开推杆前光电 `S1` 的时候才推，推了个空；
- 出口计数 `D_OUT` 开机就停在 1，后面再也不变。

在**传感器台**上对照每个传感器的输出灯、稳定灯和 PLC 输入，需要时打开电路面板里的 PLC I/O 接线图量一量。找出原因以后改传感器的设置（检测距离、亮通 / 暗通、常开 / 常闭、PNP / NPN 型），要求：

1. 投料计数 `D_IN` 等于投放的零件数；
2. 电感开关 `IND1` 在金属件经过时 PLC 输入为 1，塑料件经过时为 0；
3. 推杆前光电 `S1` 在零件挡住光束时 PLC 输入为 1，光束空着时为 0；
4. 出口计数 `D_OUT` 等于到达线尾的塑料件数；
5. 金属件推进金属料箱、塑料件到线尾，分拣正确率 ≥ 98%。

说明：亮通（L.ON）= 接收到光时输出，暗通（D.ON）= 接收不到光时输出。漫反射光电看到零件时收到光；反射板式光电被零件挡住时收不到光。PLC 的输入是 PNP（源型）接法。
""", """## Task: Sensor Commissioning and Troubleshooting

The PLC program of this sorting and counting line is right (do not change it). Some sensors were replaced during maintenance, and since then the line shows these problems:

- The infeed count `D_IN` is higher than the number of parts fed in; when a grey steel part passes the infeed sensor `S0` the number jumps several times;
- When a metal part passes the inductive switch `IND1` the lamp on the sensor lights, but the PLC input stays 0 and the metal part is not pushed out;
- Pusher `P1` always pushes just after the part has left the photoelectric sensor `S1` at the pusher, and hits nothing;
- The outfeed count `D_OUT` sits at 1 from start-up and never changes.

In the **Sensor bench** compare each sensor's output lamp, stability lamp and PLC input; where needed, open the PLC I/O wiring diagram in the circuit panel and measure. Once you know the causes, change the sensor settings (sensing distance, light-on / dark-on, NO / NC, PNP / NPN type). Requirements:

1. The infeed count `D_IN` equals the number of parts fed in;
2. The PLC input of the inductive switch `IND1` is 1 while a metal part passes and 0 for plastic parts;
3. The PLC input of the pusher sensor `S1` is 1 while a part breaks the beam and 0 while the beam is clear;
4. The outfeed count `D_OUT` equals the number of plastic parts reaching the end of the line;
5. Metal parts into the metal bin, plastic parts to the end of the line, sorting accuracy ≥ 98%.

Notes: light-on (L.ON) = output while light is received, dark-on (D.ON) = output while no light is received. A diffuse sensor receives light when it sees a part; a retro-reflective sensor receives none while a part breaks its beam. The PLC inputs are wired PNP (sourcing).
"""),
        hints=[T('输出灯亮、PLC 输入不亮：先看传感器的输出类型和输入模块的接法是不是一致（PNP 卡配 PNP 传感器）。',
                 'Output lamp on, PLC input off: first check that the sensor output type matches the input wiring (a PNP card wants a PNP sensor).'),
               T('计数多跳几下：看稳定灯——设在临界附近时输出会抖动，要留出余量。',
                 'Counting several times per part: watch the stability lamp; close to the threshold the output chatters, leave a margin.'),
               T('没有零件也一直为 1：漫反射光电看到了后面的导轨，检测距离调小一些（但灰色、蓝色零件还要检测到）。',
                 'Always 1 with no part: the diffuse sensor sees the rail behind; reduce the distance (grey and blue parts must still be seen).')],
        test={'duration': 86, 'steps': [
            {'t': 85.0, 'key': 's0_ok', 'check': {'out': 'D_IN', 'eq_stat': 'emitted'},
             'desc': T('投料计数 D_IN 和投放的零件数不一样', 'The infeed count D_IN differs from the number of parts fed in')},
            {'t': 85.0, 'key': 's2_ok', 'check': {'out': 'D_OUT', 'eq_stat': 'bins.R_PLASTIC.n'},
             'desc': T('出口计数 D_OUT 和到达线尾的塑料件数不一样', 'The outfeed count D_OUT differs from the number of plastic parts at the end of the line')}]},
        rules=rules24,
        faults=[F('S1', 'wire_break', T('推杆前光电没有信号，金属件不被推出', 'No signal from the pusher sensor: metal parts are not pushed out')),
                F('S0', 'sensor_flicker', T('入口计数跳数', 'The infeed count jumps'))],
        targets=None, graded={'IND1': 'ind_ok', 'S1': 's1_ok'},
        descs={'ind_ok': T('IND1：金属件经过时 PLC 输入应该为 1，塑料件经过、没有零件时为 0', 'IND1: the PLC input must be 1 while a metal part passes and 0 '
                           'for plastic parts and when there is no part'),
               's1_ok': T('S1：零件挡住光束时 PLC 输入应该为 1，光束空着时为 0', 'S1: the PLC input must be 1 while a part breaks the beam and 0 while the '
                          'beam is clear')})

    G['_sensor_specs'] = specs
    for sp in specs:                                           # build.py's per-scene fixes ran before these scenes were added
        G['_fix_45'](sp)
    _wrap_build(G)
    for sp in specs:
        _make_steps(G, sp)


# ---------------------------------------------------------------- build: starting state, test steps from a reference run
def _post(out):
    """Built scene (reference state) -> the state the student starts from (the I/O table and task text stay as built)."""
    cell = out['cell']
    for st in SB.stations(cell):
        c = next(x for x in cell['components'] if x['id'] == st['comp'])
        SB.apply_one(c, st, {})
    out['scoring'] = {'rules': [{k: v for k, v in r.items() if k != 'mention'} for r in out['scoring']['rules']]}
    return out


def _wrap_build(G):
    """build.py's build() with the starting state of these scenes put on afterwards (s['post'])."""
    if G.get('_sensor_wrapped'):
        return
    orig = G['build']

    def build(s):
        out = orig({k: v for k, v in s.items() if k not in ('post', 'targets', 'graded', 'descs')})
        return s['post'](out) if s.get('post') else out
    G['build'] = build
    G['_sensor_wrapped'] = True


def _with_layer(sc):
    sc = copy.deepcopy(sc)
    if sc.get('circuit_layer'):
        from ...circuit import iodiagram
        iodiagram.add_layer(sc['cell'], sc['circuit_layer'])
    return sc


def reference_run(sc, names, comps, dur, program=None):
    """Run a built scene with the reference answer (or program): {io name: [(t, value)]} after every step, and the parts passing
    each sensor in comps: {comp: [(t, part attributes)]} (the moment the part's centre crosses the sensor axis)."""
    from ..scoring import Run
    from ..sim import DT
    sc = _with_layer(sc)
    r = Run(sc, program=program if program is not None else sc['reference']['st'])
    assert not r.error, (sc['id'], r.error)
    sim, plc = r.sim, r.plc
    belts = [c for c in sim.comps.values() if c.type == 'belt_conveyor']
    tr = {n: [] for n in names}
    cross = {c: [] for c in comps}
    last = {}
    for _ in range(int(round(dur / DT))):
        sim.apply_outputs(plc.scan(sim.inputs(), DT))
        sim.step(DT)
        ins = sim.inputs()
        t = round(sim.t, 3)
        for n in names:
            tr[n].append((t, bool(ins[n])))
        for cid in comps:
            c = sim.comps[cid]
            for p in sim.live:
                lx, ly = c.loc(p.x, p.y)
                if not (-2.5 < ly < 0.05 and p.z - 0.05 <= c.z <= p.z + p.h + 0.05):
                    continue
                k = (cid, p.id)
                if k in last and last[k] < 0 <= lx:
                    b = next((x.id for x in belts if x.top_at(p.x, p.y, p.z + 0.01) is not None), '')
                    cross[cid].append((t, {'kind': p.kind, 'color': p.color, 'material': p.material, 'belt': b, **p.attrs}))
                last[k] = lx
    return tr, cross


def _runs(seq):
    out = []
    t0, v0 = seq[0]
    for t, v in seq[1:]:
        if v != v0:
            out.append((t0, t, v0))
            t0, v0 = t, v
    out.append((t0, seq[-1][0], v0))
    return out


def _at(runs, t):
    return next((r for r in runs if r[0] <= t <= r[1]), None)


def _make_steps(G, sp):
    """Test steps of one scene from its reference run (see the module text)."""
    sc = G['build'](dict(sp, post=None))                     # reference state: the reference answer applies anyway
    graded = sp['graded']
    names = list(graded)
    io_of = {e['comp']: e['name'] for e in sc['io'] if e.get('signal') == 'detect'}
    comps = [c for c in names if c in io_of]
    dur = float(sp['test']['duration'])
    tr, cross = reference_run(sc, names, comps, dur)
    steps = list(sp['test']['steps'])
    for n in names:
        key, desc = graded[n], sp['descs'][graded[n]]
        runs = _runs(tr[n])
        assert any(v for _a, _b, v in runs), (sp['id'], n, 'never on in the reference run')
        for a, b, v in runs:
            if b < 1.0:
                continue
            a = max(a, 1.0)
            if b - a >= 0.3:
                steps.append({'t': round((a + b) / 2, 2), 'key': key, 'check': {'in': n, 'eq': v}, 'desc': desc})
            elif v:                                      # short pulse (an end switch): it has to come within the window
                steps.append({'t': round(a - 0.4, 2), 'key': key, 'check': {'in': n, 'eq': True}, 'within': round(b - a + 0.8, 2), 'desc': desc})
        tg = (sp.get('targets') or {}).get(n)
        hits = [t for t, a in cross.get(n, []) if tg is not None and tg(a)]
        for t, a in cross.get(n, []):
            r = _at(runs, t)
            if tg is not None and (tg(a) or not any(abs(t - x) < 0.5 for x in hits)):   # the reference must do the job (a part
                assert r is not None and r[2] == bool(tg(a)), (sp['id'], n, t, a, r)        # behind a target is hidden by it)
            if r is not None and r[0] + 0.12 <= t <= r[1] - 0.12 and not r[2]:
                steps.append({'t': round(t, 2), 'key': key, 'check': {'in': n, 'eq': False}, 'desc': desc})
        if tg is not None:
            n_t = sum(1 for _t, a in cross.get(n, []) if tg(a))
            n_on = sum(1 for _a, _b, v in runs if v)
            assert n_t == n_on, (sp['id'], n, 'targets', n_t, 'on stretches', n_on)
    steps.sort(key=lambda s: (float(s['t']), s.get('key') or ''))
    sp['test']['steps'] = steps


# ---------------------------------------------------------------- English maps (i18n/<id>.en.json)
def _en(s):
    from ...i18n import use, _tr
    if s in EN:
        return EN[s]
    with use('en'):
        v = _tr(s)
    return v if v != s else None


def _io_comment_en(cell, e):
    from ...i18n import use, _tr
    from .. import catalog as K
    c = next((x for x in cell['components'] if x['id'] == e['comp']), None)
    if c is None:
        return None
    lab = c.get('label') or K.COMP_TYPES.get(c['type'], {}).get('label', c['type'])
    desc = e['comment'][len(f"{lab} {c['id']} "):]
    with use('en'):
        d = _tr(desc)
        lab_en = EN.get(lab) or _tr(lab)
    return f"{lab_en} {c['id']} {d}"


def _task_en(sp, out):
    from ..scoring import OP_CN
    io = out['io']
    nc = [e['name'] for e in io if e.get('dir') == 'in' and e.get('contact') == 'NC']
    if not nc:
        note = ('> Contact notes: the buttons and sensors of this cell are all **NO contacts**: 0 when not operated / nothing detected, 1 when '
                'operated / detected.')
    else:
        home = [e['name'] for e in io if e.get('dir') == 'in' and e.get('contact') == 'NO' and e.get('idle')]
        tail = (' Exception: ' + ', '.join(f'`{n}`' for n in home) + ' are "at home / in position" signals and are 1 while the equipment is in its '
                'initial position.') if home else ''
        note = (f"> Contact notes: {', '.join(f'`{n}`' for n in nc)} are **NC contacts**: **1** when not operated, 0 when operated. In Ladder "
                'Diagram use **NO contacts** in series with them (in ST, AND them directly); do not invert them. All other buttons and sensors are '
                'NO contacts and are 0 when not operated.' + tail)
    rows = ['| Name | Direction | Type | Address | Contact | When inactive | Description |', '|---|---|---|---|---|---|---|']
    for e in io:
        ct = {'NO': 'NO', 'NC': '**NC**'}.get(e.get('contact'), '—')
        idle = e.get('idle', 0)
        idle = ('1' if idle else '0') if (e.get('type') or 'BOOL') == 'BOOL' else str(idle)
        rows.append(f"| `{e['name']}` | {'Input' if e['dir'] == 'in' else 'Output'} | {e['type']} | {e['addr']} | {ct} | {idle} | "
                    f"{_io_comment_en(out['cell'], e)} |")

    def cond(r):
        op, v = r['op'], r['value']
        if op == '==' and (v is True or v == 1) and not isinstance(v, float):
            return ' (achieved)'
        if op == '==' and v == 0 and not isinstance(v, bool):
            return ': must be 0 (none allowed)'
        if isinstance(v, float) and 0 < v < 1:
            return f' {OP_CN.get(op, op)} {v * 100:g}%'
        return f' {OP_CN.get(op, op)} {v}'
    lines = [f"- {EN[r['label']]}{cond(r)}: **{r['weight']:g} points**" + (f"\n  - How to test: {EN[r['how']]}" if r.get('how') else '')
             for r in out['scoring']['rules']]
    total = sum(r['weight'] for r in out['scoring']['rules'])
    return (EN[sp['task']].rstrip() + '\n\n' + note + '\n\n### I/O Assignment Table\n\n' + '\n'.join(rows) + f'\n\n### Scoring Criteria ({total:g} '
            'Points Total)\n\n' + '\n'.join(lines) + '\n\n> After entering the Sandbox, the "Scoring Criteria (Checklist)" tab checks off items as '
            'you work. It uses the same evaluation method as the final submission.\n')


def english_map(sp, out):
    """{source text: English} of a built scene; raises when a text has no English."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'tools'))
    from i18n_maps import texts
    io_c = {e['comment']: e for e in out['io']}
    m, missing = {}, []
    for t in texts(out):
        if t == out['task_md']:
            m[t] = _task_en(sp, out)
        elif t in io_c:
            m[t] = _io_comment_en(out['cell'], io_c[t])
        else:
            v = _en(t)
            if v is None and t.endswith(tuple(f' {k}' for k in ('传感器常通（一直为 1）', '断线（信号恒为 0）', '传感器常断（一直为 0）', '传感器信号抖动'))):
                comp, _, kind = t.partition(' ')
                v = f'{comp} {_en(kind)}'
            if v is None:
                missing.append(t)
            else:
                m[t] = v
    assert not missing, missing
    return m


def main():
    import json
    import os
    from . import build as B
    here = os.path.dirname(os.path.abspath(__file__))
    for sp in B._sensor_specs:
        out = B.build(sp)
        with open(os.path.join(here, out['id'] + '.json'), 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        m = english_map(sp, out)
        with open(os.path.join(here, 'i18n', out['id'] + '.en.json'), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        print(out['id'], len(out['test']['steps']), 'steps', len(m), 'texts')


if __name__ == '__main__':                     # run as -m: use the module instance build.py imported (its EN is filled)
    from vfactory.control.scenes import build_sensors as _self
    _self.main()
