"""PLC 层 REST 接口。在 server.py 里 `plc_api.register(app, mgr)`。

4.3 起 PLC 是工厂里独立的 `plc` 块（vfactory/plc/station.py 的 PlcStation），信号线把它和设备连起来。
编程对象（下面的 bid）是 PLC 块编号；传控制单元/设备编号时自动转到控制它的 PLC 块；旧的"单元内置 PLC"（没迁移的）也还能用。
PLC 对象约定：station.plc（PlcRuntime 或 ExternalPlc，都有 scan(inputs, dt) -> outputs）；I/O 表：station.cell_def['io']。
本模块负责：程序的保存（data/plc/<工厂>/cells/<PLC 块>.json；迁移来的 PLC 第一次找不到时读原控制单元的文件）、编译、下载、
工厂重置/重建后把已下载的程序装回去、外接 PLC 驱动的启停。没有 PLC 时可以用 bid = "_sandbox"：一个独立的练习 PLC。

接口（都在 /api/p/{pid}/cells/{bid} 下，bid = PLC 块编号）：
  GET  /program                      {program, io, online_hash, project_hash, same, plc}
  PUT  /program                      保存工程程序（不下载）
  POST /program/compile              {program?} → {ok, errors:[{line|rung, msg}], warnings, symbols, lines}
  POST /program/download             {program?, cold?, run?} → 编译 + 下载（运行中下载保留变量值，cold=true 冷启动）
  GET  /online                       在线值：状态、变量、强制、I/O、LD 元件通断、梯级能流、扫描时间
  POST /plc                          {action: run|stop|step|breakpoint|clear_breakpoints|force|unforce_all|write|reset, …}
  POST /program/import               {xml, save?} PLCopen XML → 程序
  GET  /program/export.xml           PLCopen XML 文件
  7.0 多块项目（说明见 docs/plc-projects.md；上面的 /program 接口都还能用，作用在项目的 OB1 上）：
  GET  /project                      {project, io, project_hash, online_hash, same, legacy, hw, plc, …}
  PUT  /project                      保存项目（不下载）
  POST /project/compile              {project?} → 编译结果 + 每块信息 + 硬件检查
  POST /project/preview              {project?} → 下载预览：编译、硬件检查、和 PLC 里的逐块比较
  POST /project/download             {project?, cold?, run?} → 编译 + 硬件检查 + 下载
  GET  /project/compare              离线 / 在线逐块比较
  POST /project/lint                 {project?, rules?} → 规范检查 {ok, errors, findings, counts, rules, config_source}（学生沙箱用作业的规则设置）
  GET  /api/plc/lint/rules           规范检查的规则目录
  POST /project/sfc                  {sfc, project?, mode?: fb|ob1, save?} → 顺控转梯形图 {ok, errors, warnings, project, block, instance, map, compile,
                                     mode, project_hash, saved}（save 且 ok 时保存，不下载）
  POST /api/plc/sfc/check            {sfc} → 顺控模型检查 {ok, errors, sfc（规整后）, rank}
  GET  /project/export.zip           SCL 导出包（保存的项目）：TIA 外部源文件 + 变量表 xlsx + I/O 对照表 + README + 清单（没有在 TIA 里验证）
  POST /project/export.zip           {project?} → 同上（编辑器里没保存的项目）
  POST /project/import[?save=1]      zip（application/zip）或 {files: {文件名: 文本}, zip_b64?, save?} → {ok, errors, warnings, project,
                                     project_hash, files, exact, mode, compile, saved}；没改过的文件原样还原，改过的按 SCL 子集解析
  GET  /diag?since=                  诊断缓冲区
  GET  /online?block=&instance=&watch=   另外给某个块（某个调用环境）的在线值、监控表
  GET  /api/plc/hw                   硬件目录（CPU、信号板、信号模块）；POST /api/plc/hw/layout {device} → 自动分配的地址
  GET  /plc/external                 外接配置 + 默认映射 + 状态
  PUT  /plc/external                 {mode: internal|external, protocol, endpoint, port, unit, rack, slot, mapping, realtime}
  POST /plc/external/test            7.0：{protocol: s7|plcsim, endpoint, rack, slot, mapping?} → 连接测试（只读）：{ok, connect_ms, pdu, order,
                                     firmware, state, problems, error, peer, ms}；PLCSIM 向导用
  GET  /plc/external/tags.xlsx?protocol=   本单元 I/O 按外接映射生成的 PLC 变量表（xlsx，导入西门子编程软件用；表名 VF_IO）
  GET  /api/p/{pid}/plc/cells        本工厂所有 PLC 块（含状态、接的设备）和 HMI 块
  GET  /api/p/{pid}/plc/status       每台 PLC 的 {bid, name, state, label, halt, bps, devices}（断点面板、暂停提示条用）
  GET  /api/p/{pid}/plc/{bid}/io     PLC 通道表 [{ch, dir, point, device, device_name, value, forced, name, type, addr, link}]
  GET  /api/p/{pid}/hmi              画面列表
  GET/PUT/DELETE /api/p/{pid}/hmi/{id}       7.0：格式 2（多画面 screens + 起始画面 start + 报警表 alarms，见 plc/hmi.py）；
                                     6.x 单画面文档读的时候自动迁移；GET 另带 widgets = 起始画面的控件（老客户端用）
  GET  /api/p/{pid}/hmi/{id}/alarms?cell=&hist=   报警视图 {active, history, unacked}（画面打开期间每 0.1 s 在服务器上评估）
  POST /api/p/{pid}/hmi/{id}/alarms/ack {ids?}    确认（不给 ids = 全部确认）
"""
from ..i18n import _tr
import asyncio
import copy
import logging
import time

from fastapi import Body, HTTPException, Request
from fastapi.responses import Response

from . import hmi as H
from . import hw as HW
from . import project as P
from . import store
from .external import PROTOCOLS, ExternalPlc, merged_mapping
from .plcopen import ImportError_, export_xml, import_xml
from .program import blank_program, compile_program, program_hash
from .runtime import PlcRuntime
from .demo import SANDBOX_DEMO_HMI, SANDBOX_DEMO_PROGRAM, auto_screen, cell_screens, seed_screens

log = logging.getLogger('vfactory.plc')
STATE_CN_PLC = {'RUN': '运行', 'STOP': '停止', 'HALT': '暂停', 'ERROR': '错误'}
SANDBOX = '_sandbox'
SANDBOX_IO = [
    {'name': 'Start', 'dir': 'in', 'type': 'BOOL', 'addr': '%I0.0', 'comment': '启动按钮（常开）'},
    {'name': 'Stop', 'dir': 'in', 'type': 'BOOL', 'addr': '%I0.1', 'comment': '停止按钮（按下为 1）'},
    {'name': 'Sensor1', 'dir': 'in', 'type': 'BOOL', 'addr': '%I0.2', 'comment': '光电传感器'},
    {'name': 'Sensor2', 'dir': 'in', 'type': 'BOOL', 'addr': '%I0.3', 'comment': '光电传感器'},
    {'name': 'Level', 'dir': 'in', 'type': 'INT', 'addr': '%IW2', 'comment': '模拟量输入'},
    {'name': 'Motor', 'dir': 'out', 'type': 'BOOL', 'addr': '%Q0.0', 'comment': '电机接触器'},
    {'name': 'Lamp_Run', 'dir': 'out', 'type': 'BOOL', 'addr': '%Q0.1', 'comment': '运行指示灯（绿）'},
    {'name': 'Lamp_Fault', 'dir': 'out', 'type': 'BOOL', 'addr': '%Q0.2', 'comment': '故障指示灯（红）'},
    {'name': 'Valve', 'dir': 'out', 'type': 'BOOL', 'addr': '%Q0.3', 'comment': '电磁阀'},
    {'name': 'Display', 'dir': 'out', 'type': 'INT', 'addr': '%QW2', 'comment': '数码管显示'},
]


def is_cell(st):
    return getattr(st, 'kind', '') == 'cell' or (getattr(st, 'cfg', None) or {}).get('type') == 'cell' or hasattr(st, 'sim')


def is_plc(st):
    return getattr(st, 'kind', '') == 'plc'


def is_target(st):
    """能编程的对象：PLC 块；还没迁移的"自带 PLC 的控制单元"。"""
    if is_plc(st):
        return True
    return is_cell(st) and (getattr(st, 'plc', None) is not None or 'plc' in cell_def_of(st))


def targets(plant):
    return [st for st in plant.all_stations() if is_target(st)]


def target_of(plant, bid):
    """bid 是 PLC 块 → 它；是被 PLC 控制的设备（控制单元）→ 控制它的第一台 PLC；否则 None。"""
    st = plant.find(bid)
    if st is None:
        return None
    if is_target(st):
        return st
    from .station import controllers
    c = controllers(st)
    if not c:
        from .migrate import plc_of_cell
        p = plc_of_cell(plant, bid)
        c = [p] if p is not None else []
    return c[0] if c else None


def device_cells(plant, st):
    """PLC 块接的控制单元（HMI 面板按钮、场景、部件信息用）。"""
    if not is_plc(st):
        return [st] if is_cell(st) else []
    out = []
    for d in getattr(st, 'devices', None) or []:
        x = plant.find(d)
        if x is not None and is_cell(x):
            out.append(x)
    return out


def saved_of(pid, st):
    """PLC 的保存记录（程序、下载、运行状态、外接配置）。迁移来的 PLC 块还没有自己的记录时读原控制单元的。"""
    d = store.load(pid, 'cells', st.id, None)
    if d is None:
        mf = (getattr(st, 'cfg', None) or {}).get('migrated_from') if is_plc(st) else None
        if mf:
            d = store.load(pid, 'cells', mf, None)
    return d or {}


def upd(pid, st, **kv):
    if store.load(pid, 'cells', st.id, None) is None:
        old = saved_of(pid, st)
        if old:
            store.save(pid, 'cells', st.id, old)
    return store.update(pid, 'cells', st.id, **kv)


def downloaded_of(saved):
    """记录里已下载的东西：多块项目给项目，6.0 形状的给 6.0 程序；没下载过 None。"""
    return P.record_program(saved, downloaded=True) if (saved or {}).get('downloaded') or (saved or {}).get('downloaded_project') else None


_NC_TYPES = {'estop'}


def io_rows(cd):
    """I/O 表加两列：触点 contact（NO 常开 / NC 常闭）和 idle（没人操作、没有零件时的值 0/1）。
    控制层在 I/O 条目里写了 contact / idle 就用它的；没写时按部件推断：急停、勾了"常闭"的按钮和传感器是常闭，静止为 1。"""
    comps = {c.get('id'): c for c in cd.get('components') or []}
    out = []
    for e in cd.get('io') or []:
        e = dict(e)
        if e.get('dir') == 'in' and (e.get('type') or 'BOOL').upper() == 'BOOL':
            c = comps.get(e.get('comp')) or comps.get(e.get('point')) or {}
            nc = c.get('type') in _NC_TYPES or bool((c.get('params') or {}).get('nc'))
            e.setdefault('contact', 'NC' if nc else 'NO')
            e.setdefault('idle', 1 if e['contact'] == 'NC' else 0)
        out.append(e)
    return out


def cell_def_of(st):
    d = getattr(st, 'cell_def', None)
    if isinstance(d, dict):
        return d
    cfg = getattr(st, 'cfg', None) or {}
    return cfg.get('cell') or (cfg.get('params') or {}).get('cell') or {}


class _Sandbox:
    """没有控制单元时的练习 PLC。"""
    kind = 'sandbox'

    def __init__(self, io):
        self.id = SANDBOX
        self.name = _tr('练习 PLC')
        self.cell_def = {'io': io, 'plc': {'mode': 'internal', 'scan_ms': 20}}
        self.plc = PlcRuntime(None, scan_ms=20, io=io)
        # 现场值：没有设备，输入默认都是 0；“写入”输入等于拨动现场开关，强制取消后回到现场值
        from .compiler import zero
        self.field = {e['name']: zero((e.get('type') or 'BOOL').upper()) for e in io if e.get('dir') == 'in'}


class PlcService:
    def __init__(self, mgr):
        self.mgr = mgr
        self.seen = {}               # pid → id(plant)：工厂重建后要把程序装回去
        self.sandboxes = {}          # pid → _Sandbox
        self.task = None
        self.ext_running = {}        # (pid, bid) → ExternalPlc（驱动在跑的）
        self.plc_seen = {}           # (pid, bid) → id(station.plc)：控制单元换了 PLC 对象就重新装程序
        self.hmi_alarms = {}         # (pid, HMI 编号) → {eng, cell, seen}：打开着的画面的报警（每 0.1 s 评估，10 分钟没人看就停）

    # ------------------------------------------------ 查找
    def rt(self, pid):
        return self.mgr.get(pid)

    def cell(self, pid, bid):
        """→ (station, cell_def)。"""
        self.ensure_task()
        if bid == SANDBOX:
            sb = self.sandbox(pid)
            return sb, sb.cell_def
        rt = self.rt(pid)
        self.reconcile(pid, rt)
        st = target_of(rt.plant, bid)
        if st is None:
            raise HTTPException(404, _tr('没有 PLC {bid}', bid=bid) if rt.plant.find(bid) is None else _tr('{bid} 没有接 PLC', bid=bid))
        return st, cell_def_of(st)

    def sandbox(self, pid):
        self.rt(pid)
        sb = self.sandboxes.get(pid)
        if sb is None:
            saved = store.load(pid, 'cells', SANDBOX, {}) or {}
            sb = _Sandbox(saved.get('sandbox_io') or SANDBOX_IO)
            # 没下载过就装示范程序并运行（新装的系统打开就有东西可看）
            r = sb.plc.load(downloaded_of(saved) or SANDBOX_DEMO_PROGRAM, cold=True)
            if r['ok'] and saved.get('run', True):
                sb.plc.state = 'RUN'
            self.sandboxes[pid] = sb
        return sb

    def plc_of(self, pid, st, cd):
        p = getattr(st, 'plc', None)
        if p is None:
            p = self._make(pid, st, cd)
            st.plc = p
        return p

    def _make(self, pid, st, cd):
        saved = saved_of(pid, st)
        io = cd.get('io') or []
        scan_ms = float((cd.get('plc') or {}).get('scan_ms') or 20)
        mode = saved.get('mode') or (cd.get('plc') or {}).get('mode') or 'internal'
        if mode == 'external':
            cfg = saved.get('external') or (cd.get('plc') or {}).get('external') or {}
            return ExternalPlc(cfg, io, scan_ms=scan_ms)
        prog = downloaded_of(saved)
        if prog is None:
            cp = (cd.get('plc') or {}).get('program')
            prog = cp if isinstance(cp, dict) else None
        p = PlcRuntime(prog, scan_ms=scan_ms, io=io, autorun=saved.get('run', True))
        return p

    # ------------------------------------------------ 工厂重建后恢复
    def reconcile(self, pid, rt=None):
        """工厂重建、控制单元重建（换了 station.plc 对象）之后，把已下载的程序、运行状态、外接配置装回去。"""
        rt = rt or self.mgr.rts.get(pid)
        if rt is None:
            return
        plant_changed = self.seen.get(pid) != id(rt.plant)
        self.seen[pid] = id(rt.plant)
        for st in targets(rt.plant):
            k = (pid, st.id)
            cur = getattr(st, 'plc', None)
            if not plant_changed and cur is not None and self.plc_seen.get(k) == id(cur):
                continue
            cd = cell_def_of(st)
            saved = saved_of(pid, st)
            mode = saved.get('mode') or (cd.get('plc') or {}).get('mode') or 'internal'
            if mode == 'external':
                if not isinstance(cur, ExternalPlc):
                    cur = self._make(pid, st, cd)
                    st.plc = cur
                self._start_ext(pid, st.id, cur, rt)
            else:
                dl = downloaded_of(saved)
                if cur is None or (dl is not None and not isinstance(cur, PlcRuntime)):
                    st.plc = cur = self._make(pid, st, cd)
                elif dl is not None:
                    if cur.prog is None or cur.prog.hash != P.any_hash(dl):
                        r = cur.load(dl, cold=True, io=cd.get('io') or [])
                        if r['ok'] and saved.get('run', True):
                            cur.run()
                    elif saved.get('run', True) and cur.state == 'STOP':
                        cur.run()                    # 单元重建后（例如改了单元定义）恢复运行
                elif isinstance(cur, PlcRuntime) and cur.prog is not None and cur.state == 'STOP' and saved.get('run', True)                         and isinstance((cd.get('plc') or {}).get('program'), dict):
                    cur.run()                        # 单元定义自带的程序：新装系统打开就在运行
            self.plc_seen[k] = id(st.plc) if getattr(st, 'plc', None) is not None else None
        # 旧对象上的外接驱动停掉
        for (p, b), ext in list(self.ext_running.items()):
            if p == pid and ext is not getattr(rt.plant.find(b), 'plc', None):
                asyncio.ensure_future(ext.stop())
                self.ext_running.pop((p, b), None)

    def _start_ext(self, pid, bid, ext, rt):
        if self.ext_running.get((pid, bid)) is ext:
            return
        old = self.ext_running.pop((pid, bid), None)

        async def go():
            if old is not None:
                await old.stop()
            try:
                await ext.start({'mgr': self.mgr, 'rt': rt, 'pid': pid, 'bid': bid})
            except Exception as e:
                ext.status.update(connected=False, error=str(e))
                log.warning(_tr('外接 PLC %s/%s 启动失败：%s'), pid, bid, e)
        self.ext_running[(pid, bid)] = ext
        try:
            asyncio.get_running_loop()
            asyncio.ensure_future(go())
        except RuntimeError:
            pass

    # ------------------------------------------------ 后台：练习 PLC 实时扫描、工厂重建检测
    def ensure_task(self):
        if self.task is None or self.task.done():
            try:
                self.task = asyncio.get_running_loop().create_task(self._loop())
            except RuntimeError:
                pass

    async def _loop(self):
        last = time.perf_counter()
        n = 0
        while True:
            await asyncio.sleep(0.02)
            now = time.perf_counter()
            dt, last = now - last, now
            for sb in list(self.sandboxes.values()):
                try:
                    sb.plc.cycle(sb.field, min(dt, 0.5))
                except Exception:
                    log.exception(_tr('练习 PLC 扫描出错'))
            n += 1
            if n % 5 == 0 and self.hmi_alarms:
                try:
                    self.eval_alarms()
                except Exception:
                    log.exception(_tr('HMI 报警评估出错'))
            if n % 25 == 0:
                for pid in list(self.mgr.rts):
                    try:
                        self.reconcile(pid)
                    except Exception:
                        log.exception(_tr('PLC 恢复程序失败'))


ALARM_IDLE_S = 600


def _alarm_plc(svc, pid, cell):
    """The soft PLC an HMI document is bound to (None when it is not running in this server)."""
    if not cell or cell == SANDBOX:
        sb = svc.sandboxes.get(pid)
        return sb.plc if sb is not None else None
    rt = svc.mgr.rts.get(pid)
    st = target_of(rt.plant, cell) if rt is not None else None
    return getattr(st, 'plc', None) if st is not None else None


def _plc_time(plc):
    mem = getattr(plc, 'mem', None)
    return (mem.now / 1e6) if mem is not None else 0.0


def _eval_alarms(svc, only=None):
    now = time.time()
    for key, a in list(svc.hmi_alarms.items()):
        if only is not None and key != only:
            continue
        if now - a['seen'] > ALARM_IDLE_S:
            svc.hmi_alarms.pop(key, None)
            continue
        plc = _alarm_plc(svc, key[0], a['cell'])
        if plc is not None and hasattr(plc, 'value'):
            a['eng'].update(H.plc_reader(plc), _plc_time(plc))


PlcService.eval_alarms = _eval_alarms


def _scene_of(svc, pid, cd, st=None):
    """PLC 对应的实训场景：单元定义里的 scene（PLC 块看它接的控制单元），或者场景生成的工厂（学生沙箱）模型顶层的 scene。"""
    sid = cd.get('scene')
    if not sid and st is not None and is_plc(st):
        for c in device_cells(st.plant, st):
            sid = cell_def_of(c).get('scene')
            if sid:
                break
    if not sid:
        rt = svc.mgr.rts.get(pid)
        sid = (getattr(rt, 'cfg', None) or {}).get('scene') if rt is not None else None
    if not sid:
        return None
    try:
        from ..control import scenes
        return scenes.get_scene(sid)
    except Exception:                         # noqa: BLE001
        return None


def _program_of(svc, pid, st, cd):
    saved = saved_of(pid, st)
    prog = saved.get('program')
    if prog is None:
        p = getattr(st, 'plc', None)
        if isinstance(p, PlcRuntime) and p.prog is not None:
            prog = p.prog.program
        else:
            cp = (cd.get('plc') or {}).get('program')
            prog = copy.deepcopy(cp) if isinstance(cp, dict) else blank_program('LD')
    return P.ob1_view(prog)


def _project_of(svc, pid, st, cd):
    """保存的项目（7.0）；只有 6.0 程序时把它当成只有 OB1 的项目。"""
    saved = saved_of(pid, st)
    pj = saved.get('project')
    if P.is_project(pj):
        return pj
    if saved.get('program') is None:
        p = getattr(st, 'plc', None)
        if isinstance(p, PlcRuntime) and p.prog is not None and not getattr(p.prog, 'legacy', True):
            return p.project
        for k in ('project', 'program'):                # 单元定义 / PLC 块里自带的项目
            cp = (cd.get('plc') or {}).get(k)
            if P.is_project(cp):
                return copy.deepcopy(cp)
    return P.from_program(_program_of(svc, pid, st, cd))


LIMITS = {'blocks': 256, 'dbs': 256, 'udts': 256, 'tags': 4000}


def _norm_project(body):
    """请求体 → 规整后的项目。请求体可以是 {project: …}、项目本身，或者一个 6.0 程序（当成只有 OB1 的项目）。"""
    if not isinstance(body, dict):
        raise HTTPException(400, _tr('项目格式不对'))
    x = body.get('project') if isinstance(body.get('project'), dict) else body
    if not P.is_project(x):
        if 'lang' in x or 'source' in x:
            x = P.from_program(_norm_program(x))
        else:
            raise HTTPException(400, _tr('项目格式不对：要有 blocks（程序块列表）'))
    for k, n in LIMITS.items():
        if isinstance(x.get(k), list) and len(x[k]) > n:
            raise HTTPException(400, _tr('项目太大：{k} 最多 {n} 个', k=k, n=n))
    return P.normalize(x)


def _norm_program(body):
    if not isinstance(body, dict):
        raise HTTPException(400, _tr('程序格式不对'))
    p = dict(body)
    p['lang'] = str(p.get('lang') or 'LD').upper()
    p.setdefault('id', 'main')
    p.setdefault('name', _tr('主程序'))
    p.setdefault('vars', [])
    if p['lang'] == 'LD' and not isinstance(p.get('source'), (dict, str)):
        p['source'] = {'rungs': []}
    if p['lang'] == 'ST' and not isinstance(p.get('source'), str):
        p['source'] = ''
    return p


def _ob1_target(project, prog):
    """/program 接口编译下载的对象：项目还是 6.0 形状时就是这个 6.0 程序（结果和 6.0 完全一样），否则是换了 OB1 的整个项目。"""
    full = P.replace_ob1(project, prog)
    return (prog if P.is_legacy(full) else full), full


def _hw_errors(c, io):
    """编译通过后做硬件检查 → (全部检查结果, 有没有挡住下载的错误)。"""
    if not c.ok or not c.device:
        return [], False
    chk = HW.check(c, c.device, io)
    return chk, any(x['level'] == 'error' for x in chk)


def _download(mgr, pid, st, cd, p, target, body, project_route=False):
    """编译 + 硬件检查 + 下载 + 保存（/program/download 和 /project/download 共用）。"""
    if isinstance(p, ExternalPlc):
        raise HTTPException(400, _tr('这台 PLC 现在是外接 PLC，先在“外接 PLC”里切回内置 PLC'))
    io = cd.get('io') or []
    c = compile_program(target, io)
    chk, blocked = _hw_errors(c, io)
    if blocked:
        r = c.result()
        r['ok'] = False
        r['hw'] = chk
        r['errors'] = list(r['errors']) + [{'msg': x['msg'], 'hw': True, 'code': x['code']} for x in chk if x['level'] == 'error']
        return r
    was, had_prog = p.state, p.prog is not None
    r = p.load(target, cold=bool(body.get('cold')), io=io, compiled=c)
    if not r['ok']:
        _coach(mgr, pid, 'download', result=r, program=P.to_program(target) if P.is_project(target) else target)
        return r
    run = body.get('run')
    if run is None:                          # 运行中下载继续运行；第一次下载自动运行；停止状态下载保持停止
        run = was in ('RUN', 'HALT') or not had_prog
    if run:
        p.run()
    what = p.prog.program if getattr(p.prog, 'legacy', True) else p.prog.project
    upd(pid, st, **P.record_fields(what), **P.record_fields(what, downloaded=True), run=p.state == 'RUN',
        downloaded_at=time.strftime('%Y-%m-%d %H:%M:%S'), mode='internal')
    r['state'] = p.state
    if chk:
        r['hw'] = chk
    if p.prog.lang == 'LD':
        r['source'] = p.prog.program.get('source')
    if project_route:
        r['project'] = p.project
    _coach(mgr, pid, 'download', result=r, program=p.prog.program)
    return r


def _bp_label(lang, source, ln, block=None):
    pre = _tr('{b}：', b=block) if block else ''
    if lang == 'LD':
        rungs = (source or {}).get('rungs') or [] if isinstance(source, dict) else []
        cm = (rungs[ln - 1].get('comment') or '') if 0 < ln <= len(rungs) and isinstance(rungs[ln - 1], dict) else ''
        return {'rung': ln - 1, 'label': pre + _tr('梯级 {ln}', ln=ln) + (_tr('：{cm}', cm=cm) if cm else '')}
    lines = source.split('\n') if isinstance(source, str) else []
    txt = lines[ln - 1].strip() if 0 < ln <= len(lines) else ''
    return {'line': ln, 'label': pre + _tr('第 {ln} 行', ln=ln) + (_tr('：{v}', v=txt[:40]) if txt else '')}


def lint_comps(st, cd):
    """规范检查认按钮、急停用的部件：单元自己的，PLC 块再加它接的控制单元的。"""
    comps = {c.get('id'): c for c in cd.get('components') or [] if isinstance(c, dict)}
    if is_plc(st) and getattr(st, 'plant', None) is not None:
        for x in device_cells(st.plant, st):
            for c in cell_def_of(x).get('components') or []:
                if isinstance(c, dict):
                    comps.setdefault(c.get('id'), c)
    return comps


def assignment_lint(pid):
    """学生沙箱（sb-<账号>-<作业号>）→ 老师给这个作业配的规范检查设置；不是沙箱或没配置 → None。"""
    if not str(pid).startswith('sb-'):
        return None
    try:
        from ..teach import db as tdb
        r = tdb.q('select a.lint from sandboxes s join assignments a on a.id = s.assignment_id where s.pid=?', (pid,), one=True)
    except Exception:                       # noqa: BLE001
        return None
    return tdb.jl(r['lint'], None) if r and r.get('lint') else None


def _coach(mgr, pid, what, **kw):
    """4.5 运行日志（vfactory/teach/coach.py）：下载、运行/停止记一笔（没人看日志时什么都不做）。"""
    try:
        from ..teach import coach
    except Exception:                       # noqa: BLE001
        return
    coach.hook(mgr, pid, what, **kw)


def ext_address_problem(cfg) -> str:
    """外接 PLC 的地址检查（6.0）：软件主动去连的协议，地址要在白名单（VF_DEVIO_ALLOW，默认只许内网）里；
    禁用进程内驱动（VF_DEVIO_INPROC=0）时老的客户端驱动也不能用（devio 协议在驱动里另查，可以走适配器）。"""
    from ..devio import hub
    from .external import CLIENT_PROTOCOLS
    proto = cfg.get('protocol') or 'modbus_server'
    if proto not in CLIENT_PROTOCOLS or proto == 'devio':
        return ''
    if not hub.inproc_allowed():
        return _tr('这台服务器禁用了进程内驱动（VF_DEVIO_INPROC=0），外接 PLC 请改用设备接入（devio）经适配器接入')
    host = str(cfg.get('host') or '')
    ep = str(cfg.get('endpoint') or '')
    if not host and ep:
        from urllib.parse import urlparse
        host = urlparse(ep if '://' in ep else 'tcp://' + ep).hostname or ''
    return hub.host_allowed(host) if host else ''


def register(app, mgr):
    svc = PlcService(mgr)
    app.state.plc = svc
    C = '/api/p/{pid}/cells/{bid}'

    @app.get('/api/p/{pid}/plc/cells')
    async def cells(pid: str):
        rt = svc.rt(pid)
        svc.ensure_task()
        svc.reconcile(pid, rt)
        out = []
        for st in targets(rt.plant):
            cd = cell_def_of(st)
            p = getattr(st, 'plc', None)
            devs = list(getattr(st, 'devices', None) or []) if is_plc(st) else [st.id]
            out.append({'id': st.id, 'name': st.name, 'kind': 'plc' if is_plc(st) else 'cell', 'io': len(cd.get('io') or []),
                        'plc': p.info() if p is not None else None, 'devices': devs,
                        'device_names': {d: getattr(rt.plant.find(d), 'name', d) for d in devs},
                        'cells': [c.id for c in device_cells(rt.plant, st)], 'migrated_from': cd.get('migrated_from')})
        hmis = []
        for st in rt.plant.all_stations():
            if getattr(st, 'kind', '') == 'hmi':
                hmis.append({'id': st.id, 'name': st.name, 'plc': st.plc_id() if hasattr(st, 'plc_id') else '', 'screen': (st.cfg or {}).get('screen') or ''})
        sb = svc.sandboxes.get(pid)
        return {'cells': out, 'plcs': out, 'hmis': hmis, 'sandbox': {'id': SANDBOX, 'name': _tr('练习 PLC（不接设备）'), 'plc': sb.plc.info() if sb else None}}

    @app.get(C + '/program')
    async def get_program(pid: str, bid: str):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        prog = _program_of(svc, pid, st, cd)
        proj = _project_of(svc, pid, st, cd)
        online_hash = p.prog.hash if isinstance(p, PlcRuntime) and p.prog else None
        ph = P.project_hash(proj)                 # 6.0 形状的项目 = 6.0 的 program_hash
        saved = saved_of(pid, st)
        return {'program': prog, 'io': io_rows(cd), 'project_hash': ph, 'online_hash': online_hash, 'same': online_hash == ph,
                'plc': p.info(), 'scan_ms': getattr(p, 'scan_ms', 20), 'mode': 'external' if isinstance(p, ExternalPlc) else 'internal',
                'saved_at': saved.get('saved_at'), 'cell': {'id': st.id, 'name': getattr(st, 'name', st.id)},
                'legacy': P.is_legacy(proj), 'dialect': proj.get('dialect') or 'iec'}

    @app.put(C + '/program')
    async def put_program(pid: str, bid: str, body: dict = Body(...)):
        st, cd = svc.cell(pid, bid)
        prog = _norm_program(body.get('program', body) if isinstance(body.get('program'), dict) else body)
        proj = P.replace_ob1(_project_of(svc, pid, st, cd), prog)
        upd(pid, st, program=prog, project=proj, saved_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        return {'ok': True, 'project_hash': P.project_hash(proj)}

    @app.post(C + '/program/compile')
    async def compile_(pid: str, bid: str, body: dict = Body(default={})):
        st, cd = svc.cell(pid, bid)
        prog = _norm_program(body['program']) if isinstance(body.get('program'), dict) else _program_of(svc, pid, st, cd)
        target, _full = _ob1_target(_project_of(svc, pid, st, cd), prog)
        c = compile_program(target, cd.get('io') or [])
        r = c.result()
        if c.lang == 'LD' and c.program:
            r['source'] = c.program.get('source')        # 补齐了元素 id
        return r

    @app.post(C + '/program/download')
    async def download(pid: str, bid: str, body: dict = Body(default={})):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        if isinstance(p, ExternalPlc):
            raise HTTPException(400, _tr('这台 PLC 现在是外接 PLC，先在“外接 PLC”里切回内置 PLC'))
        prog = _norm_program(body['program']) if isinstance(body.get('program'), dict) else _program_of(svc, pid, st, cd)
        target, _full = _ob1_target(_project_of(svc, pid, st, cd), prog)
        return _download(mgr, pid, st, cd, p, target, body)

    # ------------------------------------------------ 7.0 多块项目
    @app.get(C + '/project')
    async def get_project(pid: str, bid: str):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        proj = P.normalize(_project_of(svc, pid, st, cd))
        online_hash = p.prog.hash if isinstance(p, PlcRuntime) and p.prog else None
        ph = P.project_hash(proj)
        saved = saved_of(pid, st)
        return {'project': proj, 'io': io_rows(cd), 'project_hash': ph, 'online_hash': online_hash, 'same': online_hash == ph,
                'legacy': P.is_legacy(proj), 'hw': HW.layout(proj['device']) if proj.get('device') else None,
                'plc': p.info(), 'scan_ms': getattr(p, 'scan_ms', 20), 'mode': 'external' if isinstance(p, ExternalPlc) else 'internal',
                'saved_at': saved.get('saved_at'), 'downloaded_at': saved.get('downloaded_at'),
                'cell': {'id': st.id, 'name': getattr(st, 'name', st.id)}}

    @app.put(C + '/project')
    async def put_project(pid: str, bid: str, body: dict = Body(...)):
        st, cd = svc.cell(pid, bid)
        proj = _norm_project(body)
        upd(pid, st, **P.record_fields(proj), saved_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        return {'ok': True, 'project_hash': P.project_hash(proj)}

    def _body_project(pid, st, cd, body):
        if isinstance(body.get('project'), dict) or isinstance(body.get('blocks'), list):
            return _norm_project(body)
        return P.normalize(_project_of(svc, pid, st, cd))

    @app.post(C + '/project/compile')
    async def compile_project(pid: str, bid: str, body: dict = Body(default={})):
        st, cd = svc.cell(pid, bid)
        proj = _body_project(pid, st, cd, body)
        io = cd.get('io') or []
        c = compile_program(proj, io)
        r = c.result()
        r['project'] = c.project if c.project is not None else proj      # LD 元素补齐了 id
        r['hw'] = _hw_errors(c, io)[0]
        return r

    @app.post(C + '/project/preview')
    async def preview_project(pid: str, bid: str, body: dict = Body(default={})):
        """下载预览：编译、硬件检查、和 PLC 里正在运行的项目逐块比较（不改 PLC）。"""
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        proj = _body_project(pid, st, cd, body)
        io = cd.get('io') or []
        c = compile_program(proj, io)
        chk, blocked = _hw_errors(c, io)
        online_proj = p.project if isinstance(p, PlcRuntime) and p.prog is not None else None
        rows, hw_same = P.compare(c.project if c.project is not None else proj, online_proj)
        online_hash = p.prog.hash if isinstance(p, PlcRuntime) and p.prog else None
        ph = P.project_hash(proj)
        return {'ok': c.ok and not blocked, 'errors': c.errors, 'warnings': c.warnings, 'hw': chk, 'compare': rows, 'hw_same': hw_same,
                'project_hash': ph, 'online_hash': online_hash, 'same': ph == online_hash, 'state': p.info().get('state'),
                'external': isinstance(p, ExternalPlc), 'dialect': proj.get('dialect')}

    @app.post(C + '/project/download')
    async def download_project(pid: str, bid: str, body: dict = Body(default={})):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        proj = _body_project(pid, st, cd, body)
        return _download(mgr, pid, st, cd, p, proj, body, project_route=True)

    @app.get(C + '/project/compare')
    async def compare_project(pid: str, bid: str):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        off = P.normalize(_project_of(svc, pid, st, cd))
        on = p.project if isinstance(p, PlcRuntime) and p.prog is not None else None
        rows, hw_same = P.compare(off, on)
        online_hash = p.prog.hash if isinstance(p, PlcRuntime) and p.prog else None
        ph = P.project_hash(off)
        return {'rows': rows, 'hw_same': hw_same, 'project_hash': ph, 'online_hash': online_hash, 'same': ph == online_hash}

    @app.post(C + '/project/lint')
    async def lint_project(pid: str, bid: str, body: dict = Body(default={})):
        """规范检查。规则设置：请求里的 rules > 作业的设置（学生沙箱）> 默认。"""
        from . import lint as LT
        st, cd = svc.cell(pid, bid)
        proj = _body_project(pid, st, cd, body)
        if body.get('rules') is not None:
            try:
                rules, src = LT.clean_config(body['rules']), 'request'
            except ValueError as e:
                raise HTTPException(400, str(e))
        else:
            rules = assignment_lint(pid)
            src = 'assignment' if rules else 'default'
        r = LT.lint(proj, io_rows(cd), lint_comps(st, cd), rules)
        r['config_source'] = src
        return r

    @app.get('/api/plc/lint/rules')
    async def lint_rules():
        from . import lint as LT
        return {'rules': LT.catalogue(), 'severities': list(LT.SEVERITIES)}

    @app.post(C + '/project/sfc')
    async def sfc_project(pid: str, bid: str, body: dict = Body(...)):
        """顺控 → 梯形图（置位 / 复位法）。project 不给就用保存的项目；save = true 且生成成功时保存（不下载）。"""
        from . import sfc as SFC
        st, cd = svc.cell(pid, bid)
        if not isinstance(body.get('sfc'), dict):
            raise HTTPException(400, _tr('缺少顺控模型 sfc'))
        proj = _body_project(pid, st, cd, body)
        r = SFC.convert(body['sfc'], proj, io_rows(cd), body.get('mode') or 'fb')
        r['project_hash'] = P.project_hash(r['project'])
        r['saved'] = False
        if body.get('save') and r['ok']:
            upd(pid, st, **P.record_fields(r['project']), saved_at=time.strftime('%Y-%m-%d %H:%M:%S'))
            r['saved'] = True
        return r

    @app.post('/api/plc/sfc/check')
    async def sfc_check(body: dict = Body(...)):
        from . import sfc as SFC
        m, errs, rank = SFC.check(body.get('sfc') if isinstance(body.get('sfc'), dict) else body)
        return {'ok': not errs, 'errors': errs, 'sfc': m, 'rank': rank}

    def _scl_zip(proj, st, cd, lad=False):
        """SCL 导出包；lad = 梯形图版（能转的梯形图块写成西门子块文件 .xml，7.1）。"""
        import re
        from . import ladxml, sclio
        name = getattr(st, 'name', None) or st.id
        data = ladxml.export_zip(proj, io_rows(cd), name=name) if lad else sclio.export_zip(proj, io_rows(cd), name=name)
        fn = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(st.id)) + ('_lad.zip' if lad else '_scl.zip')
        return Response(data, media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="{fn}"'})

    @app.get(C + '/project/export.zip')
    async def export_scl(pid: str, bid: str, lad: int = 0):
        st, cd = svc.cell(pid, bid)
        return _scl_zip(P.normalize(_project_of(svc, pid, st, cd)), st, cd, bool(lad))

    @app.post(C + '/project/export.zip')
    async def export_scl_body(pid: str, bid: str, body: dict = Body(default={})):
        st, cd = svc.cell(pid, bid)
        return _scl_zip(_body_project(pid, st, cd, body), st, cd, bool(body.get('lad')))

    @app.post(C + '/project/import')
    async def import_scl(pid: str, bid: str, request: Request, save: int = 0):
        """导入 SCL 导出包（zip）或几个 SCL 源文件。有清单（vfproject.json）时按导出包重建项目，没有时并进保存的项目。"""
        import base64
        import json
        from . import sclio
        st, cd = svc.cell(pid, bid)
        raw = await request.body()
        if len(raw) > sclio.MAX_BYTES * 2:
            raise HTTPException(413, _tr('文件太大'))
        try:
            if 'json' in (request.headers.get('content-type') or ''):
                body = json.loads(raw or b'{}')
                if not isinstance(body, dict):
                    raise ValueError(_tr('请求格式不对'))
                save = save or bool(body.get('save'))
                if body.get('zip_b64'):
                    files = sclio.read_zip(base64.b64decode(str(body['zip_b64'])))
                elif isinstance(body.get('files'), dict):
                    files = {str(k): v for k, v in body['files'].items() if isinstance(v, str)}
                else:
                    raise ValueError(_tr('要上传 zip 文件，或者 {"files": {文件名: 内容}}'))
            else:
                files = sclio.read_zip(raw)
        except ValueError as e:
            raise HTTPException(400, str(e))
        r = sclio.import_files(files, io_rows(cd), _project_of(svc, pid, st, cd))
        r['saved'] = False
        if save and r['ok']:
            upd(pid, st, **P.record_fields(r['project']), saved_at=time.strftime('%Y-%m-%d %H:%M:%S'))
            r['saved'] = True
        return r

    @app.get(C + '/diag')
    async def diag(pid: str, bid: str, since: int = 0):
        """诊断缓冲区（最近 50 条，新的在后）：since = 上次拿到的最大 id。"""
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        if not isinstance(p, PlcRuntime):
            return {'events': [], 'seq': 0}
        return {'events': p.diag_events(since), 'seq': p.diag_seq}

    @app.get('/api/plc/hw')
    async def hw_catalog():
        return HW.catalog()

    @app.post('/api/plc/hw/layout')
    async def hw_layout(body: dict = Body(...)):
        dev = body.get('device') if isinstance(body.get('device'), dict) else body
        lay = HW.layout(dev)
        return {'rows': lay['rows'], 'errors': lay['errors'], 'checks': HW.check(None, dev)}

    @app.get(C + '/online')
    async def online(pid: str, bid: str, ld: int = 1, block: str = '', instance: str = '', watch: str = ''):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        if isinstance(p, PlcRuntime):
            o = p.online(ld=bool(ld), block=block or None, instance=instance or None, watch=watch or None)
        else:
            o = p.online(ld=bool(ld))
        extra = {e['name']: e for e in io_rows(cd)}
        for r in o.get('io') or []:
            x = extra.get(r.get('name')) or {}
            if 'contact' in x:
                r['contact'], r['idle'] = x['contact'], x['idle']
        o['label'] = p.label() if hasattr(p, 'label') else ''
        return o

    @app.get(C + '/trace')
    async def trace(pid: str, bid: str, seconds: float = 30):
        """I/O 时序（逻辑分析仪）：最近 seconds 秒（最多 120）里每个 I/O 的变化，时间是 PLC 时钟（毫秒，跟仿真时间走）。"""
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        tr = getattr(p, 'tracer', None)
        rows = {e['name']: e for e in io_rows(cd)}
        if tr is None:
            return {'names': [], 'signals': [], 'now_ms': 0, 'start_ms': 0, 'events': []}
        w = tr.window(max(1.0, min(120.0, seconds)))
        w['signals'] = [{'name': n, 'dir': rows.get(n, {}).get('dir'), 'type': rows.get(n, {}).get('type') or 'BOOL', 'addr': rows.get(n, {}).get('addr'),
                         'comment': rows.get(n, {}).get('comment') or '', 'contact': rows.get(n, {}).get('contact')} for n in w['names']]
        return w

    @app.get(C + '/timing_spec')
    async def timing_spec(pid: str, bid: str):
        """期望时序：控制单元来自实训场景时，从场景的自动测试步骤生成（按钮什么时候按、输出什么时候应该是多少）。"""
        st, cd = svc.cell(pid, bid)
        sc = _scene_of(svc, pid, cd, st)
        if not sc:
            return {'scene': None}
        t = sc.get('test') or {}
        presses, checks = [], []
        for x in t.get('steps') or []:
            if x.get('press'):
                presses.append({'sig': x['press'], 't': float(x.get('t', 0)), 'hold': float(x.get('hold', 0.3) or 0.3)})
            elif isinstance(x.get('check'), dict) and x['check'].get('out'):
                c = x['check']
                checks.append({'sig': c['out'], 't': float(x.get('t', 0)), 'hold': float(x.get('hold', 0) or 0), 'eq': c.get('eq'),
                               'desc': x.get('desc') or '', 'key': x.get('key')})
        return {'scene': sc.get('id'), 'name': sc.get('name'), 'duration': t.get('duration'), 'presses': presses, 'checks': checks}

    @app.get(C + '/reference')
    async def reference(pid: str, bid: str, request: Request):
        """参考答案（只读对比用）：只给老师、管理员、工程师。"""
        u = getattr(request.state, 'user', None) or {}
        if u.get('role') not in ('admin', 'engineer', 'teacher'):
            raise HTTPException(403, _tr('参考答案只对老师开放'))
        st, cd = svc.cell(pid, bid)
        sc = _scene_of(svc, pid, cd, st)
        if not sc or not sc.get('reference'):
            raise HTTPException(404, _tr('这台 PLC 不是从实训场景来的，没有参考答案'))
        ref = sc['reference']
        progs = [dict(ref[k], lang=ref[k].get('lang') or ('LD' if k == 'ld' else 'ST')) for k in ('ld', 'st') if isinstance(ref.get(k), dict)]
        return {'scene': sc.get('id'), 'name': sc.get('name'), 'programs': progs}

    @app.get('/api/p/{pid}/plc/status')
    async def plc_status(pid: str):
        """本工厂所有 PLC 的状态和断点（外壳的"断点"面板、断点暂停提示条用）。"""
        rt = svc.rt(pid)
        svc.ensure_task()
        svc.reconcile(pid, rt)
        out = []
        items = [(st, cell_def_of(st)) for st in targets(rt.plant)]
        sb = svc.sandboxes.get(pid)
        if sb is not None:
            items.append((sb, sb.cell_def))
        for st, cd in items:
            p = getattr(st, 'plc', None)
            if p is None:
                continue
            info = p.info()
            prog = getattr(p, 'prog', None)
            bps = []
            for ln in info.get('bps') or []:            # OB1（6.0 一样）
                bps.append(_bp_label(prog.lang if prog is not None else 'ST', (prog.program or {}).get('source') if prog is not None else '', ln))
            if isinstance(p, PlcRuntime) and prog is not None and not getattr(prog, 'legacy', True):
                defs = {str(b.get('name') or '').upper(): b for b in P.blocks_of(prog.project)}
                for x in p.breakpoints():
                    blk = prog.block(x['block'])
                    if blk is None or blk is prog.main:
                        continue
                    d = defs.get(blk.name.upper()) or {}
                    bps.append(dict(_bp_label(blk.lang, d.get('source'), x['line'], blk.name), block=blk.name))
            devs = list(getattr(st, 'devices', None) or []) if is_plc(st) else ([] if st.id == SANDBOX else [st.id])
            out.append({'bid': st.id, 'name': getattr(st, 'name', st.id) if st.id != SANDBOX else _tr('练习 PLC（不接设备）'), 'state': info.get('state'),
                        'label': info.get('label') or '', 'halt': info.get('halt'), 'lang': info.get('lang'), 'bps': bps, 'error': info.get('error'),
                        'devices': devs})
        return {'plcs': out, 'cells': out, 'halted': [c for c in out if c['state'] == 'HALT']}

    @app.get('/api/p/{pid}/plc/{bid}/io')
    async def plc_io(pid: str, bid: str):
        """PLC 通道表：每一路接到哪台设备的哪个点、现在的值、是否强制（对象面板、跳转用）。"""
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        from .migrate import ch_of
        on = {r.get('name'): r for r in (p.online(ld=False).get('io') or [])}
        plant = svc.rt(pid).plant if st.id != SANDBOX else None
        rows = []
        for e in cd.get('io') or []:
            r = on.get(e.get('name')) or {}
            dev = e.get('device') or (st.id if is_cell(st) else None)
            d = plant.find(dev) if plant is not None and dev else None
            rows.append({'ch': e.get('ch') or ch_of(e.get('addr')) or '', 'dir': e.get('dir'), 'point': e.get('point') or e.get('name'),
                         'device': dev, 'device_name': getattr(d, 'name', dev) if dev else '', 'value': r.get('value'),
                         'forced': bool(r.get('forced')), 'name': e.get('name'), 'type': (e.get('type') or 'BOOL').upper(),
                         'addr': e.get('addr'), 'link': e.get('link'), 'comment': e.get('comment') or ''})
        return rows

    @app.post(C + '/plc')
    async def plc_action(pid: str, bid: str, body: dict = Body(...)):
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        a = str(body.get('action') or '')
        err = ''
        extra = {}
        if isinstance(p, ExternalPlc):
            if a == 'force':
                err = p.force(body.get('name'), body.get('value'))
            elif a == 'unforce_all':
                p.unforce_all()
            else:
                raise HTTPException(400, _tr('外接 PLC 只能强制 I/O；运行/停止请在外部 PLC 上操作'))
        elif a == 'run':
            err = p.run()
        elif a == 'stop':
            err = p.stop()
        elif a == 'step':
            err = p.step(body.get('kind') or 'scan')
        elif a == 'breakpoint':
            if body.get('clear'):
                p.clear_breakpoints()
            else:
                ln = body.get('line')
                if ln is None and body.get('rung') is not None:
                    ln = int(body['rung']) + 1
                if ln is None:
                    raise HTTPException(400, _tr('断点要给 line（ST 行号）或 rung（梯级序号，从 0 开始）'))
                on = body.get('on', True)
                blk_name = str(body.get('block') or '').strip() or None
                blk = p.prog.block(blk_name) if p.prog is not None and blk_name else None
                if blk_name and p.prog is not None and blk is None:
                    raise HTTPException(400, _tr('PLC 里没有块 {b}', b=blk_name))
                if on == 'toggle':
                    cur = p.bps if blk is None or blk is p.prog.main else p.bpx.get(blk.name, set())
                    on = int(ln) not in cur
                got = p.set_breakpoint(ln, bool(on), block=blk.name if blk is not None and blk is not p.prog.main else None)
                if got is None and on:
                    err = _tr('这一行后面没有可以停的语句')
                extra['line'] = got
                if blk is not None:
                    extra['block'] = blk.name
        elif a == 'clear_breakpoints':
            p.clear_breakpoints()
        elif a == 'force':
            err = p.force(body.get('name'), body.get('value'))
        elif a == 'unforce_all':
            p.unforce_all()
        elif a == 'write':
            sb = svc.sandboxes.get(pid) if bid == SANDBOX else None
            nm = next((k for k in (sb.field if sb else {}) if k.upper() == str(body.get('name') or '').upper()), None)
            if nm is not None:
                from .runtime import _coerce
                try:
                    sb.field[nm] = _coerce('BOOL' if isinstance(sb.field[nm], bool) else 'INT', body.get('value'))
                except (TypeError, ValueError):
                    raise HTTPException(400, _tr('值 {get} 格式不对', get=body.get("value")))
            else:
                err = p.write(body.get('name'), body.get('value'))
        elif a == 'reset':
            p.reset(cold=body.get('cold', True) is not False)
        elif a == 'reset_stats':
            p.reset_stats()
        elif a == 'mres':
            err = p.mres()
        elif a == 'reset_program':
            # 恢复初始程序：丢掉保存/下载的程序，回到单元定义自带的（练习 PLC 回到示范程序），冷启动并运行
            from ..teach import workorder as _wo
            if _wo.active_run_for_pid(pid):              # 7.0 排故工单进行中不能一键恢复（程序缺陷要自己找出来改）
                raise HTTPException(403, _tr('排故工单进行中：不能恢复初始程序'))
            cur = saved_of(pid, st)
            for k in ('program', 'downloaded', 'project', 'downloaded_project', 'run', 'saved_at', 'downloaded_at'):
                cur.pop(k, None)
            store.save(pid, 'cells', st.id, cur)
            cp = (cd.get('plc') or {}).get('program')
            init = SANDBOX_DEMO_PROGRAM if bid == SANDBOX else cp if isinstance(cp, dict) else blank_program('LD')
            r = p.load(init, cold=True, io=cd.get('io') or [])
            if not r['ok']:
                raise HTTPException(400, _tr('初始程序编译不通过：') + _tr('；').join(e['msg'] for e in r['errors'][:3]))
            p.run() if isinstance(cp, dict) or bid == SANDBOX else p.stop()
        else:
            raise HTTPException(400, _tr('不认识的操作 {a}（run / stop / step / breakpoint / force / write / reset / mres）', a=a))
        if err:
            raise HTTPException(400, err)
        if a in ('run', 'stop', 'mres') and isinstance(p, PlcRuntime):
            upd(pid, st, run=p.state == 'RUN')
        if bid != SANDBOX:
            _coach(mgr, pid, 'plc', action=a, body=body)
        if a == 'run':                                  # 7.0 S11: PLC to RUN during a safety work order (the I/O checkout done first?)
            try:
                from ..teach.workorder import device_event
                device_event(pid, 'plc_run', target=bid)
            except Exception:                           # noqa: BLE001
                pass
        return {'ok': True, **extra, **p.online(ld=False)}

    @app.get(C + '/explain')
    async def explain_(pid: str, bid: str, rung: int = -1, line: int = 0):
        """4.5"解释这个梯级"：梯级 rung（从 0 起）或 ST 第 line 行现在的能流/条件值（用 PLC 里正在运行的程序和实时值）。"""
        from . import explain as X
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        if not isinstance(p, PlcRuntime) or p.prog is None:
            return {'lines': [_tr('PLC 里还没有程序：下载以后才能看实时能流。')], 'summary': _tr('还没下载'), 'hash': None}
        snap = X.snapshot(p)
        io = io_rows(cd)
        r = X.explain_rung(p.prog.program, snap, io, rung) if rung >= 0 else X.explain_line(p.prog.program, snap, io, line)
        r['hash'] = p.prog.hash
        r['state'] = p.state
        if p.state != 'RUN':
            r['lines'] = [_tr('注意：PLC 现在是 {get}，下面是停下来那一刻的值。', get=STATE_CN_PLC.get(p.state, p.state))] + list(r.get('lines') or [])
        return r

    @app.post(C + '/program/import')
    async def import_(pid: str, bid: str, request: Request):
        st, cd = svc.cell(pid, bid)
        raw = await request.body()
        save = False
        text = raw.decode('utf-8', 'replace')
        if (request.headers.get('content-type') or '').startswith('application/json'):
            import json
            try:
                j = json.loads(text)
            except ValueError:
                raise HTTPException(400, _tr('请求不是合法的 JSON'))
            text = j.get('xml') or ''
            save = bool(j.get('save'))
        try:
            prog, globals_, warns = import_xml(text)
        except ImportError_ as e:
            raise HTTPException(400, str(e))
        except Exception as e:                    # noqa: BLE001  任何文件都不该让接口 500
            log.exception(_tr('PLCopen 导入失败'))
            raise HTTPException(400, _tr('这个文件没能导入（{v}），请确认是 PLCopen XML（TC6）格式', v=type(e).__name__))
        io_names = {e.get('name', '').upper() for e in cd.get('io') or []}
        extra = [g for g in globals_ if (g.get('name') or '').upper() not in io_names]
        if extra:
            for g in extra:
                g.pop('section', None)
            prog['vars'] = list(prog.get('vars') or []) + extra
            warns.append(_tr('文件里的全局变量 {join} 不在这台 PLC 的 I/O 表里，已加到程序变量表', join=_tr('、').join(g["name"] for g in extra)))
        c = compile_program(prog, cd.get('io') or [])
        got = c.program if c.program is not None else prog
        if save:                                  # 导入的程序放进 OB1（项目里别的块不动）
            proj = P.replace_ob1(_project_of(svc, pid, st, cd), got)
            upd(pid, st, program=got, project=proj, saved_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        return {'program': got, 'warnings': warns, 'compile': c.result()}

    @app.get(C + '/program/export.xml')
    async def export_(pid: str, bid: str):
        st, cd = svc.cell(pid, bid)
        prog = _program_of(svc, pid, st, cd)
        p = getattr(st, 'plc', None)
        prog = dict(prog, scan_ms=getattr(p, 'scan_ms', 20))
        xml = export_xml(prog, cd.get('io') or [], name=f'{pid}-{st.id}')
        fn = f'{pid}-{st.id}-plc.xml'
        return Response(xml, media_type='application/xml', headers={'Content-Disposition': f'attachment; filename="{fn}"'})

    # ------------------------------------------------ S7 服务端（6.0 模式 E：组态软件连软 PLC）
    @app.get(C + '/plc/s7server')
    async def s7server_(pid: str, bid: str):
        from . import s7server
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        prog = getattr(p, 'prog', None) if isinstance(p, PlcRuntime) else None
        cfg = s7server.config_of(st) if hasattr(st, 'cfg') else None
        srv = s7server.of(st) if hasattr(st, 'plant') else None
        return {'config': dict(zip(('port', 'rack', 'slot', 'host'), cfg)) if cfg else None, 'internal': isinstance(p, PlcRuntime),
                'status': srv.view() if srv is not None else None,
                'layout': [e.row() for e in s7server.layout(prog)] if prog is not None else []}

    @app.get(C + '/plc/s7server/layout.csv')
    async def s7server_csv(pid: str, bid: str):
        from . import s7server
        st, cd = svc.cell(pid, bid)
        p = svc.plc_of(pid, st, cd)
        prog = getattr(p, 'prog', None) if isinstance(p, PlcRuntime) else None
        if prog is None:
            raise HTTPException(409, _tr('这台 PLC 还没有下载程序（或是外接 PLC），没有变量可排'))
        fn = f'{pid}-{st.id}-s7.csv'
        return Response(s7server.layout_csv(prog).encode('utf-8'), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="{fn}"'})

    # ------------------------------------------------ 外接 PLC
    @app.get(C + '/plc/external')
    async def get_ext(pid: str, bid: str, protocol: str = ''):
        st, cd = svc.cell(pid, bid)
        saved = saved_of(pid, st)
        p = svc.plc_of(pid, st, cd)
        cfg = saved.get('external') or (cd.get('plc') or {}).get('external') or {'protocol': 'modbus_server', 'port': 1502, 'unit': 1, 'realtime': True}
        io = cd.get('io') or []
        proto = protocol if protocol in PROTOCOLS else (cfg.get('protocol') or 'modbus_server')
        return {'mode': 'external' if isinstance(p, ExternalPlc) else 'internal', 'config': cfg, 'protocols': PROTOCOLS,
                'mapping': merged_mapping(io, proto, cfg if proto == cfg.get('protocol') else {}),
                'status': p.online()['external'] if isinstance(p, ExternalPlc) else None}

    @app.put(C + '/plc/external')
    async def put_ext(pid: str, bid: str, request: Request, body: dict = Body(...)):
        # 6.0：外接配置能让服务器去连任意地址、在任意端口上监听——只给老师、工程师、管理员（学生沙箱里也一样）
        u = getattr(request.state, 'user', None) or {}
        if u and u.get('role') not in ('admin', 'engineer', 'teacher'):
            raise HTTPException(403, _tr('外接 PLC 的配置只有老师和管理员能改'))
        st, cd = svc.cell(pid, bid)
        if bid == SANDBOX:
            raise HTTPException(400, _tr('练习 PLC 不能接外部 PLC'))
        mode = body.get('mode') or 'external'
        cfg = {k: v for k, v in body.items() if k != 'mode'}
        if cfg.get('protocol') and cfg['protocol'] not in PROTOCOLS:
            raise HTTPException(400, _tr('不支持的协议 {protocol}', protocol=cfg["protocol"]))
        if mode == 'external' and cfg.get('protocol') == 'devio' and u:
            from ..devio.api import _licensed                 # 经设备接入层的外接 PLC：和"设备接入"同一个授权功能
            if not _licensed(u):
                raise HTTPException(403, _tr('授权文件没有开通"设备接入"功能'))
        if mode == 'external':
            why = ext_address_problem(cfg)
            if why:
                raise HTTPException(400, why)
        rt = svc.rt(pid)
        old = getattr(st, 'plc', None)
        if isinstance(old, ExternalPlc):
            await old.stop()
            svc.ext_running.pop((pid, st.id), None)
        if mode == 'external':
            from .drivers import make_driver
            ext = ExternalPlc(cfg, cd.get('io') or [], scan_ms=float((cd.get('plc') or {}).get('scan_ms') or 20))
            try:
                make_driver(ext, {'mgr': mgr, 'rt': rt, 'pid': pid, 'bid': st.id})      # 先校验地址
            except Exception as e:
                raise HTTPException(400, str(e))
            upd(pid, st, mode='external', external=cfg)
            st.plc = ext
            try:
                await ext.start({'mgr': mgr, 'rt': rt, 'pid': pid, 'bid': st.id})
            except Exception as e:
                ext.status.update(connected=False, error=str(e))
            svc.ext_running[(pid, st.id)] = ext
            return {'ok': True, 'mode': 'external', 'status': ext.online()['external'], 'mapping': ext.mapping}
        upd(pid, st, mode='internal', external=cfg)
        st.plc = None
        p = svc.plc_of(pid, st, cd)
        return {'ok': True, 'mode': 'internal', 'plc': p.info()}

    def _ext_editor(request):
        u = getattr(request.state, 'user', None) or {}
        if u and u.get('role') not in ('admin', 'engineer', 'teacher'):
            raise HTTPException(403, _tr('外接 PLC 的配置只有老师和管理员能改'))

    @app.post(C + '/plc/external/test')
    async def test_ext(pid: str, bid: str, request: Request, body: dict = Body(...)):
        """7.0 B1：连接测试。只连、读 CPU 信息、把映射里的地址读一遍，不写任何东西；不改当前的控制方式。"""
        _ext_editor(request)
        st, cd = svc.cell(pid, bid)
        from .external import S7_PROTOCOLS
        cfg = {k: v for k, v in body.items() if k != 'mode'}
        if cfg.get('protocol') not in S7_PROTOCOLS:
            raise HTTPException(400, _tr('连接测试只支持西门子 S7 和 PLCSIM Advanced'))
        if not str(cfg.get('endpoint') or cfg.get('host') or '').strip():
            raise HTTPException(400, _tr('先填 PLC 的 IP 地址'))
        why = ext_address_problem(cfg)
        if why:
            raise HTTPException(400, why)
        from .drivers.s7 import S7Driver
        ext = ExternalPlc(cfg, cd.get('io') or [])
        try:
            drv = S7Driver(ext, {})
        except Exception as e:                          # noqa: BLE001  映射写错了
            raise HTTPException(400, str(e))
        try:
            to = min(10.0, max(1.0, float(cfg.get('timeout_s') or 3)))
        except (TypeError, ValueError):
            to = 3.0
        return await drv.probe(timeout=to)

    @app.get(C + '/plc/external/tags.xlsx')
    async def ext_tags(pid: str, bid: str, protocol: str = ''):
        """外接映射 → PLC 变量表（PLC Tags 页，表 VF_IO），在西门子编程软件里"导入"就有和本单元一致的 I/O 符号。"""
        st, cd = svc.cell(pid, bid)
        from .external import S7_PROTOCOLS
        saved = saved_of(pid, st)
        cfg = saved.get('external') or (cd.get('plc') or {}).get('external') or {}
        proto = protocol or cfg.get('protocol') or 'plcsim'
        if proto not in S7_PROTOCOLS:
            raise HTTPException(400, _tr('变量表只给西门子 S7 和 PLCSIM Advanced 生成'))
        rows = merged_mapping(cd.get('io') or [], proto, cfg if cfg.get('protocol') == proto else {})
        comments = {r.get('name'): r.get('comment') or '' for r in cd.get('io') or [] if isinstance(r, dict)}
        from .scltext import tia_addr
        from .sclio import IO_TABLE, TAG_COLS, TAG_SHEET
        from openpyxl import Workbook
        import io as _bio
        typ = {'BOOL': 'Bool', 'INT': 'Int', 'DINT': 'DInt', 'REAL': 'Real', 'WORD': 'Word', 'DWORD': 'DWord', 'UDINT': 'UDInt', 'UINT': 'UInt'}
        wb = Workbook()
        ws = wb.active
        ws.title = TAG_SHEET
        ws.append(list(TAG_COLS))
        for m in rows:
            a = str(m.get('addr') or '')
            t = str(m.get('type') or 'BOOL').upper()
            if t == 'REAL' and a and a.upper().lstrip('%')[1:2] == 'W':
                t = 'INT'                                # 模拟量原始值（0~27648），在 PLC 里用 NORM_X / SCALE_X 换算
            ws.append([m['name'], IO_TABLE, typ.get(t, 'Bool'), tia_addr('%' + a.lstrip('%')) if a else '', comments.get(m['name'], ''), 'True', 'True', 'True', '', ''])
        uc = wb.create_sheet('User Constants')
        uc.append(['Name', 'Path', 'Data Type', 'Value', 'Comment'])
        buf = _bio.BytesIO()
        wb.save(buf)
        fn = f'{pid}-{st.id}-PLC_Tags.xlsx'
        return Response(buf.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename="{fn}"'})

    # ------------------------------------------------ HMI
    def shipped(pid):
        """随模型/软件分发的画面（不含用户保存的）：控制单元定义里的 hmi、seeds、自动生成、练习 PLC 示范画面。"""
        rt = svc.rt(pid)
        out, seen = [], set()

        def add(s):
            if s['id'] not in seen:
                seen.add(s['id'])
                out.append(s)
        cells = targets(rt.plant)
        for st in cells:
            for s in cell_screens(st.id, cell_def_of(st)):
                add(s)
        ids = {st.id for st in cells}
        for s in seed_screens(pid):
            c = s.get('cell')
            if c not in ids and c != SANDBOX:                          # 画面绑定的是控制单元：改绑到控制它的 PLC
                t = target_of(rt.plant, c) if c else None
                if t is None:
                    continue                                           # 种子画面只在工厂里真有这个单元/PLC 时出现
                s['cell'] = t.id
            add(s)
        for st in cells:
            if not any(s.get('cell') == st.id for s in out):
                cd = cell_def_of(st)
                comps = list(cd.get('components') or [])
                for c in device_cells(rt.plant, st):
                    if c is not st:
                        comps += cell_def_of(c).get('components') or []
                add(auto_screen(st.id, getattr(st, 'name', st.id), cd.get('io') or [], comps))
        add(copy.deepcopy(SANDBOX_DEMO_HMI))
        return out

    @app.get('/api/p/{pid}/hmi')
    async def hmi_list(pid: str):
        sh = {s['id']: s for s in shipped(pid)}
        out, seen = [], set()
        for h in store.listing(pid, 'hmi'):
            d = store.load(pid, 'hmi', h, {}) or {}
            if d.get('deleted'):
                seen.add(h)
                continue
            src = 'user' if h not in sh else 'user+' + sh[h]['source']
            out.append({'id': h, 'name': d.get('name') or h, 'cell': d.get('cell'), 'widgets': H.widget_count(d),
                        'screens': len(H.migrate(d).get('screens') or []), 'source': src})
            seen.add(h)
        for s in sh.values():
            if s['id'] not in seen:
                out.append({'id': s['id'], 'name': s['name'], 'cell': s.get('cell'), 'widgets': H.widget_count(s),
                            'screens': len(H.migrate(s).get('screens') or []), 'source': s['source']})
        order = {'user': 0, 'model': 1, 'seed': 1, 'auto': 2, 'demo': 3}
        out.sort(key=lambda x: order.get(str(x['source']).split('+')[-1], 0))
        return {'items': out}

    def hmi_out(d):
        """Format 2 for the client, plus widgets = the start screen's widgets (6.x clients and tests read that)."""
        d = H.migrate(d)
        d['widgets'] = (H.screen(d, d.get('start')) or {}).get('widgets') or []
        return d

    def hmi_doc(pid, hid):
        d = store.load(pid, 'hmi', hid)
        if d is not None and not d.get('deleted'):
            return d
        return next((s for s in shipped(pid) if s['id'] == hid), None)

    @app.get('/api/p/{pid}/hmi/{hid}')
    async def hmi_get(pid: str, hid: str):
        if not store.safe_id(hid):
            raise HTTPException(400, _tr('画面编号只能包含字母、数字、下划线和短横线'))
        d = store.load(pid, 'hmi', hid)
        sh = next((s for s in shipped(pid) if s['id'] == hid), None)
        if d is not None and not d.get('deleted'):
            if sh:
                d['source'] = 'user+' + sh['source']
            return hmi_out(d)
        if sh:
            return hmi_out(sh)
        return hmi_out({'id': hid, 'name': _tr('新画面'), 'cell': None, 'size': [960, 560], 'start': 'main',
                        'screens': [{'id': 'main', 'name': _tr('主画面'), 'widgets': []}], 'alarms': [], 'new': True})

    @app.put('/api/p/{pid}/hmi/{hid}')
    async def hmi_put(pid: str, hid: str, body: dict = Body(...)):
        svc.rt(pid)
        if not store.safe_id(hid):
            raise HTTPException(400, _tr('画面编号只能包含字母、数字、下划线和短横线'))
        try:
            d = H.normalize(body, hid)
        except H.HmiError as e:
            raise HTTPException(400, str(e)) from None
        store.save(pid, 'hmi', hid, d)
        a = svc.hmi_alarms.get((pid, hid))
        if a is not None:                                   # 报警表改了：正在看的报警视图马上按新表评估
            a['eng'].sync(d['alarms'])
            a['cell'] = d.get('cell') or a['cell']
        return hmi_out(d)

    @app.get('/api/p/{pid}/hmi/{hid}/alarms')
    async def hmi_alarms(pid: str, hid: str, cell: str = '', hist: int = 100):
        """报警视图：当前报警（未确认 / 已确认 / 已消失未确认）和历史，带出现、消失、确认的时间。第一次调用时开始评估这个画面的报警表。"""
        if not store.safe_id(hid):
            raise HTTPException(400, _tr('画面编号不对'))
        svc.rt(pid)
        key = (pid, hid)
        a = svc.hmi_alarms.get(key)
        if a is None:
            d = H.migrate(hmi_doc(pid, hid) or {})
            a = svc.hmi_alarms[key] = {'eng': H.AlarmEngine(d.get('alarms') or []), 'cell': d.get('cell') or cell or SANDBOX, 'seen': 0}
        elif cell and not a['cell']:
            a['cell'] = cell
        a['seen'] = time.time()
        svc.eval_alarms(only=key)
        return a['eng'].view(max(0, min(int(hist), H.HIST_MAX)))

    @app.post('/api/p/{pid}/hmi/{hid}/alarms/ack')
    async def hmi_alarms_ack(pid: str, hid: str, body: dict = Body(None)):
        """确认报警：{ids: [...]} 确认这几条，不给 = 全部确认（警告不用确认）。"""
        if not store.safe_id(hid):
            raise HTTPException(400, _tr('画面编号不对'))
        a = svc.hmi_alarms.get((pid, hid))
        if a is None:
            return {'acked': 0, 'active': [], 'history': [], 'unacked': 0}
        ids = (body or {}).get('ids')
        ids = [str(x) for x in ids] if isinstance(ids, list) and ids else None
        plc = _alarm_plc(svc, pid, a['cell'])
        n = a['eng'].ack(ids, _plc_time(plc) if plc is not None else 0.0)
        a['seen'] = time.time()
        return dict(a['eng'].view(), acked=n)

    @app.post('/api/p/{pid}/hmi/_restore')
    async def hmi_restore(pid: str):
        """把隐藏掉的自带画面（单元自带、随软件、自动生成、示范）都显示回来。"""
        svc.rt(pid)
        n = 0
        for h in store.listing(pid, 'hmi'):
            if (store.load(pid, 'hmi', h, {}) or {}).get('deleted'):
                store.remove(pid, 'hmi', h)
                n += 1
        return {'ok': True, 'restored': n}

    @app.delete('/api/p/{pid}/hmi/{hid}')
    async def hmi_del(pid: str, hid: str):
        """删除用户保存的画面；随模型分发的画面删除后恢复成模型里的样子，再删一次才隐藏。"""
        if not store.safe_id(hid):
            raise HTTPException(400, _tr('画面编号不对'))
        d = store.load(pid, 'hmi', hid)
        sh = any(s['id'] == hid for s in shipped(pid))
        if d is not None and not d.get('deleted'):
            store.remove(pid, 'hmi', hid)
            return {'ok': True, 'restored': sh}
        if sh:
            store.save(pid, 'hmi', hid, {'id': hid, 'deleted': True})
            return {'ok': True, 'hidden': True}
        return {'ok': False}

    # 工厂启动后把已下载的程序装回控制单元（register 在 mgr.start() 之前调用）
    orig_launch = mgr.launch

    async def launch(pid):
        rt = await orig_launch(pid)
        svc.ensure_task()
        if rt is not None:
            try:
                svc.reconcile(pid, rt)
            except Exception:
                log.exception(_tr('PLC 恢复程序失败'))
        return rt
    mgr.launch = launch
    return svc
