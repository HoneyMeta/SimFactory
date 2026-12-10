"""设备接入的 REST 接口（6.0）。在 server.build_app 里 register(app, mgr)。

现场（站点）级：驱动清单、设备模板、适配器（在线会话 + 主程序拉起的 stdio 适配器）、连接的增删改查、试连、点表 Excel 导入导出、
报文记录开关和导出（JSON / CSV / pcap）、浏览。
工厂级（/api/p/<厂>/devio/…）：本厂用到的连接和点值、实时锁、故障注入规则、报文、写许可、一键停写、写入审计。

权限：
  - 看（GET）：登录用户；连接配置里的密码一律打码。
  - 改连接、开报文：admin / engineer / teacher（teach 守卫给老师放行了这些路径）；学生、访客、单位管理员 403。
  - stdio 适配器（会在服务器上运行命令）：只有 admin。
  - 写许可：admin / engineer / teacher。
  - 一键停写：任何登录用户（teach 守卫对它放行，授权功能关了也能按）。
授权文件 features.devio = false 时，除一键停写外全部 403。
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import time

from fastapi import Body, HTTPException, Request
from fastapi.responses import Response

from ..i18n import _tr
from . import hub, registry
from . import model as M

log = logging.getLogger('vfactory.devio')
MANAGE = ('admin', 'engineer', 'teacher')
PERMIT = ('admin', 'engineer', 'teacher')

# Excel 点表的列（导出再导入不变）：前 6 列是给人填的，后面是高级项
COLS = [('name', '点名'), ('address', '地址'), ('dtype', '类型'), ('access', '读写'), ('label', '说明'), ('unit', '单位'),
        ('scale_raw_lo', '缩放-原始下限'), ('scale_raw_hi', '缩放-原始上限'), ('scale_eng_lo', '缩放-工程下限'), ('scale_eng_hi', '缩放-工程上限'),
        ('scale_clamp', '缩放-限幅'), ('invert', '取反'), ('safe', '安全值'), ('risk', '风险'), ('role', '角色'), ('scan_ms', '扫描周期 ms'),
        ('deadband', '死区'), ('stretch_ms', '最短保持 ms'), ('io', '替身 I/O'), ('internal', '内部点'), ('channel', '通道'),
        ('limits', '限值（JSON）'), ('extra', '其它（JSON）')]


# ---------------------------------------------------------------- 权限
def _user(request: Request) -> dict:
    u = getattr(request.state, 'user', None)
    if not u:
        raise HTTPException(401, _tr('请先登录'))
    return u


def _licensed(u):
    try:
        from ..tenancy import seats
        return seats.feature(u.get('org'), 'devio') is not False
    except Exception:                                # noqa: BLE001 没有多租户模块的版本：不限
        return True


def _need(request: Request, roles=None) -> dict:
    u = _user(request)
    if not _licensed(u):
        raise HTTPException(403, _tr('授权文件没有开通"设备接入"功能'))
    if roles and u.get('role') not in roles:
        raise HTTPException(403, _tr('当前账号没有这个权限（需要：{r}）', r=_tr('、').join(_role_cn(r) for r in roles)))
    return u


def _role_cn(r):
    try:
        from .. import store
        return store.ROLES.get(r, r)
    except Exception:                                # noqa: BLE001
        return r


def _site(name):
    from . import site
    s = site()
    if name not in (s.name, 'default', '-'):
        raise HTTPException(404, _tr('没有现场 {s}（本服务器的现场是 {n}）', s=name, n=s.name))
    s.ensure()
    return s


def _conn(s, cid):
    c = s.get(cid)
    if c is None:
        raise HTTPException(404, _tr('没有连接 {c}', c=cid))
    return c


def _err(e):
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, PermissionError):
        return HTTPException(403, str(e))
    return HTTPException(400, str(e) or type(e).__name__)


# ---------------------------------------------------------------- Excel 点表
def tags_to_rows(tags) -> list:
    rows = []
    for t in tags:
        d = t.to_dict() if hasattr(t, 'to_dict') else dict(t)
        sc = d.get('scale') or {}
        r = {k: '' for k, _ in COLS}
        for k in ('name', 'address', 'dtype', 'access', 'label', 'unit', 'risk', 'role', 'io', 'channel'):
            r[k] = d.get(k, '') or ''
        for k in ('scan_ms', 'deadband', 'stretch_ms'):
            r[k] = d.get(k) or ''
        r['invert'] = 1 if d.get('invert') else ''
        r['internal'] = 1 if d.get('internal') else ''
        r['safe'] = '' if d.get('safe') is None else json.dumps(d['safe'], ensure_ascii=False)
        if sc:
            r['scale_raw_lo'], r['scale_raw_hi'] = sc['raw'][0], sc['raw'][1]
            r['scale_eng_lo'], r['scale_eng_hi'] = sc['eng'][0], sc['eng'][1]
            r['scale_clamp'] = '' if 'clamp' not in sc else (1 if sc['clamp'] else 0)
        r['limits'] = json.dumps(d['limits'], ensure_ascii=False) if d.get('limits') else ''
        extra = {k: v for k, v in d.items() if k not in M.TagDef.KNOWN}
        r['extra'] = json.dumps(extra, ensure_ascii=False) if extra else ''
        rows.append(r)
    return rows


def export_xlsx(tags, title='点表') -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = str(title)[:31] or _tr('点表')
    ws.append([cn for _, cn in COLS])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in tags_to_rows(tags):
        ws.append([r[k] for k, _ in COLS])
    for i, (k, cn) in enumerate(COLS):
        ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = 14 if k not in ('label', 'address', 'extra', 'limits') else 22
    ws.freeze_panes = 'A2'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _num(v):
    if v in (None, ''):
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        return float(s)


def _flag(v):
    return str(v).strip().lower() in ('1', 'true', 'yes', 'y', '是', '√', 'x') if v not in (None, '') else False


def import_xlsx(data: bytes) -> dict:
    """→ {'tags': [点 dict], 'errors': [(行号, 原因)]}。表头按中文列名或英文键名认，列的顺序随意。"""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.active
    rows = ws.iter_rows(values_only=True)
    head = next(rows, None) or ()
    by_cn = {cn: k for k, cn in COLS}
    by_k = {k: k for k, _ in COLS}
    idx = {}
    for i, h in enumerate(head):
        h = str(h or '').strip()
        k = by_cn.get(h) or by_k.get(h) or {'名称': 'name', '变量名': 'name', 'type': 'dtype', '数据类型': 'dtype', '注释': 'label', '描述': 'label'}.get(h)
        if k and k not in idx:
            idx[k] = i
    if 'name' not in idx or 'address' not in idx:
        raise ValueError(_tr('点表第一行要有"点名"和"地址"两列'))
    tags, errors, seen = [], [], set()
    for n, row in enumerate(rows, start=2):
        g = {k: (row[i] if i < len(row) else None) for k, i in idx.items()}
        if all(v in (None, '') for v in g.values()):
            continue
        try:
            d = {'name': str(g.get('name') or '').strip(), 'address': str(g.get('address') or '').strip(),
                 'dtype': str(g.get('dtype') or 'BOOL').strip().upper(), 'access': str(g.get('access') or 'r').strip().lower()}
            for k in ('label', 'unit', 'risk', 'role', 'io', 'channel'):
                if g.get(k) not in (None, ''):
                    d[k] = str(g[k]).strip()
            for k in ('scan_ms', 'stretch_ms'):
                if g.get(k) not in (None, ''):
                    d[k] = int(_num(g[k]))
            if g.get('deadband') not in (None, ''):
                d['deadband'] = float(_num(g['deadband']))
            if _flag(g.get('invert')):
                d['invert'] = True
            if _flag(g.get('internal')):
                d['internal'] = True
            if g.get('safe') not in (None, ''):
                sv = g['safe']
                try:
                    d['safe'] = json.loads(sv) if isinstance(sv, str) else sv
                except ValueError:
                    d['safe'] = sv
            lims = [g.get(k) for k in ('scale_raw_lo', 'scale_raw_hi', 'scale_eng_lo', 'scale_eng_hi')]
            if any(v not in (None, '') for v in lims):
                if any(v in (None, '') for v in lims):
                    raise ValueError(_tr('缩放的四个数要填全'))
                d['scale'] = {'raw': [_num(lims[0]), _num(lims[1])], 'eng': [_num(lims[2]), _num(lims[3])]}
                if g.get('scale_clamp') not in (None, ''):
                    d['scale']['clamp'] = _flag(g['scale_clamp'])
            if g.get('limits') not in (None, ''):
                d['limits'] = json.loads(g['limits']) if isinstance(g['limits'], str) else g['limits']
            if g.get('extra') not in (None, ''):
                ex = json.loads(g['extra']) if isinstance(g['extra'], str) else g['extra']
                if not isinstance(ex, dict):
                    raise ValueError(_tr('"其它"列要是 JSON 对象'))
                d.update({k: v for k, v in ex.items() if k not in M.TagDef.KNOWN})
            t = M.TagDef.from_dict(d)
            if t.name in seen:
                raise ValueError(_tr('点名 {n} 重复', n=t.name))
            seen.add(t.name)
            tags.append(t.to_dict())
        except (ValueError, TypeError) as e:
            errors.append([n, str(e)])
    return {'tags': tags, 'errors': errors}


def _point_brief(t) -> dict:
    """模板点 → 界面要的几项（点表预览、点名提示）。"""
    d = t.to_dict() if hasattr(t, 'to_dict') else dict(t)
    return {k: d[k] for k in ('name', 'address', 'dtype', 'access', 'label', 'unit', 'risk', 'role', 'internal') if d.get(k) not in (None, '')}


# ---------------------------------------------------------------- 审计
def read_audit(pid=None, limit=500, days=7):
    from .safety import audit_dir
    d = audit_dir()
    out = []
    try:
        files = sorted(f for f in os.listdir(d) if f.startswith('audit-') and f.endswith('.jsonl'))[-max(1, int(days)):]
    except OSError:
        files = []
    for f in reversed(files):
        try:
            with open(os.path.join(d, f), encoding='utf-8') as fh:
                lines = fh.readlines()
        except OSError:
            continue
        for ln in reversed(lines):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if pid and r.get('pid') != pid:
                continue
            out.append(r)
            if len(out) >= limit:
                return out
    return out


def _trace_out(c, fmt, since, limit):
    tb = c.trace_buf
    if fmt == 'csv':
        return Response(('﻿' + tb.csv()).encode('utf-8'), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="{c.id}-trace.csv"'})
    if fmt == 'pcap':
        return Response(tb.pcap(), media_type='application/vnd.tcpdump.pcap', headers={'Content-Disposition': f'attachment; filename="{c.id}.pcap"'})
    return {'conn': c.id, 'proto': c.driver, 'on': tb.on, 'until': round(tb.on_until, 1) if tb.on else None,
            'items': tb.items(since=int(since or 0), limit=max(1, min(2000, int(limit or 500))))}


# ---------------------------------------------------------------- 路由
def register(app, mgr):
    from . import adapter, site

    S = '/api/devio/sites/{sname}/connections'

    @app.get('/api/devio/drivers')
    async def drivers(request: Request):
        _need(request)
        registry.ensure()
        return {'drivers': registry.catalog()}

    @app.get('/api/devio/templates')
    async def templates(request: Request):
        _need(request)
        out = []
        for tid, t in sorted(M.templates().items()):
            out.append({'id': tid, 'label': t.get('label') or tid, 'error': t.get('error'),
                        'channels': [{'id': ch.get('id'), 'driver': ch.get('driver'), 'tags': len(ch.get('tags') or []), 'defaults': ch.get('defaults') or {},
                                      'points': [_point_brief(x) for x in ch.get('tags') or []]} for ch in t.get('channels') or []]})
        return {'templates': out}

    # ---- 适配器
    @app.get('/api/devio/adapters')
    async def adapters(request: Request):
        _need(request)
        s = site()
        s.ensure()
        procs = []
        for a in s.adapters:
            p = adapter.PROCS.get(a.get('id'))
            procs.append({'id': a.get('id'), 'cmd': a.get('cmd'), 'cwd': a.get('cwd') or '', 'enabled': a.get('enabled', True) is not False,
                          'env': {k: hub.MASK for k in (a.get('env') or {})},
                          'running': bool(p and p.proc and p.proc.returncode is None), 'error': p.error if p else '',
                          'restarts': p.restarts if p else 0, 'stderr': list(p.stderr)[-20:] if p else []})
        return {'sessions': adapter.sessions(), 'procs': procs}

    @app.put('/api/devio/adapters/{aid}')
    async def put_adapter(aid: str, request: Request, body: dict = Body(...)):
        _need(request, ('admin',))
        if not aid or not all(ch.isalnum() or ch in '-_.' for ch in aid) or len(aid) > 64:
            raise HTTPException(400, _tr('适配器编号只能用字母、数字和 - _ .'))
        cmd = body.get('cmd')
        if not cmd or not adapter.split_cmd(cmd):
            raise HTTPException(400, _tr('要填启动命令'))
        s = site()
        s.ensure()
        old = next((a for a in s.adapters if a.get('id') == aid), {})
        env = {str(k): (old.get('env') or {}).get(k, '') if v == hub.MASK else str(v) for k, v in (body.get('env') or {}).items()}
        a = {'id': aid, 'cmd': cmd, 'cwd': str(body.get('cwd') or ''), 'env': env, 'enabled': body.get('enabled', True) is not False}
        s.adapters = [x for x in s.adapters if x.get('id') != aid] + [a]
        s.save()
        p = adapter.PROCS.pop(aid, None)
        if p is not None:
            await p.stop()
        if a['enabled'] and s.started and os.environ.get('VF_DEVIO_ADAPTERS', '1') != '0':
            await adapter.AdapterProcess(a).start()
        return {'ok': True, 'id': aid}

    @app.delete('/api/devio/adapters/{aid}')
    async def del_adapter(aid: str, request: Request):
        _need(request, ('admin',))
        s = site()
        s.ensure()
        s.adapters = [x for x in s.adapters if x.get('id') != aid]
        s.save()
        p = adapter.PROCS.pop(aid, None)
        if p is not None:
            await p.stop()
        return {'ok': True}

    # ---- 连接
    @app.get(S)
    async def conns(sname: str, request: Request, values: int = 0):
        _need(request)
        s = _site(sname)
        return {'site': s.name, 'connections': s.list(values=bool(values))}

    @app.get(S + '/{cid}')
    async def conn_get(sname: str, cid: str, request: Request):
        _need(request)
        s = _site(sname)
        c = _conn(s, cid)
        return {**c.public(values=True), 'log': [{'t': round(t, 3), 'level': lv, 'msg': m} for t, lv, m in list(c.logbuf)[-200:]]}

    @app.put(S + '/{cid}')
    async def conn_put(sname: str, cid: str, request: Request, body: dict = Body(...)):
        u = _need(request, MANAGE)
        s = _site(sname)
        cfg = dict(body or {})
        cfg['id'] = cid
        old = s.get(cid)
        if old is not None and old.owner and cfg.get('enabled') is False:
            pass                                      # 停用一条正在被工厂用的连接是允许的（工厂那边会切替身）
        try:
            c = await s.put(cfg)
        except Exception as e:                        # noqa: BLE001
            raise _err(e)
        _audit_cfg(u, 'conn_put', cid)
        return c.public()

    @app.delete(S + '/{cid}')
    async def conn_del(sname: str, cid: str, request: Request):
        u = _need(request, MANAGE)
        s = _site(sname)
        _conn(s, cid)
        await s.delete(cid)
        _audit_cfg(u, 'conn_delete', cid)
        return {'ok': True}

    @app.post(S + '/{cid}/test')
    async def conn_test(sname: str, cid: str, request: Request, body: dict = Body(None)):
        _need(request, MANAGE)
        s = _site(sname)
        if body:
            cfg = dict(body, id=cid)
        else:
            cfg = dict(s.cfgs.get(cid) or {})
            if not cfg:
                raise HTTPException(404, _tr('没有连接 {c}', c=cid))
            cfg['config'] = hub.unseal(cfg.get('config') or {})
        try:
            return await s.test(cfg)
        except Exception as e:                        # noqa: BLE001
            raise _err(e)

    @app.post('/api/devio/test')
    async def test_unsaved(request: Request, body: dict = Body(...)):
        _need(request, MANAGE)
        s = site()
        s.ensure()
        cfg = dict(body or {})
        cfg.setdefault('id', 'test')
        try:
            return await s.test(cfg)
        except Exception as e:                        # noqa: BLE001
            raise _err(e)

    @app.post(S + '/{cid}/browse')
    async def conn_browse(sname: str, cid: str, request: Request, body: dict = Body(None)):
        _need(request, MANAGE)
        c = _conn(_site(sname), cid)
        drv = c.drv
        if drv is None or 'browse' not in getattr(drv, 'CAPS', set()) or not hasattr(drv, 'browse'):
            raise HTTPException(400, _tr('这个驱动不支持浏览'))
        try:
            return {'items': await drv.browse((body or {}).get('path') or '')}
        except Exception as e:                        # noqa: BLE001
            raise _err(e)

    # ---- 点表 Excel
    @app.get(S + '/{cid}/points.xlsx')
    async def points_xlsx(sname: str, cid: str, request: Request):
        _need(request)
        c = _conn(_site(sname), cid)
        data = export_xlsx(list(c.tags.values()), title=cid)
        return Response(data, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename="{cid}-points.xlsx"'})

    @app.post('/api/devio/points/import')
    async def points_import(request: Request):
        """请求体：xlsx 文件本身，或 JSON {"xlsx": base64}。只解析不保存（界面拿到点表后再 PUT 连接）。"""
        _need(request, MANAGE)
        raw = await request.body()
        if raw[:1] == b'{':
            try:
                raw = base64.b64decode(json.loads(raw).get('xlsx') or '')
            except (ValueError, TypeError):
                raise HTTPException(400, _tr('JSON 里的 xlsx 不是 base64'))
        if not raw:
            raise HTTPException(400, _tr('没有收到文件'))
        try:
            return import_xlsx(raw)
        except Exception as e:                        # noqa: BLE001
            raise HTTPException(400, _tr('读不了这个 Excel：{e}', e=e))

    @app.post('/api/devio/points/template.xlsx')
    async def points_template(request: Request, body: dict = Body(None)):
        """空点表（或按 body.tags 生成）。"""
        _need(request)
        tags = [M.TagDef.from_dict(t) for t in (body or {}).get('tags') or []]
        return Response(export_xlsx(tags), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': 'attachment; filename="points.xlsx"'})

    # ---- 报文
    @app.post(S + '/{cid}/trace')
    async def trace_on(sname: str, cid: str, request: Request, body: dict = Body(None)):
        _need(request, MANAGE)
        c = _conn(_site(sname), cid)
        b = body or {}
        on = b.get('on', True) is not False
        minutes = max(0.1, min(10.0, float(b.get('minutes') or 10)))
        c.trace_buf.enable(on, minutes * 60)
        if b.get('clear'):
            c.trace_buf.buf.clear()
        return {'on': c.trace_buf.on, 'until': round(c.trace_buf.on_until, 1) if c.trace_buf.on else None}

    @app.get(S + '/{cid}/trace')
    async def trace_get(sname: str, cid: str, request: Request, since: int = 0, limit: int = 500, format: str = 'json'):
        _need(request)
        return _trace_out(_conn(_site(sname), cid), format, since, limit)

    # ---------------------------------------------------------------- 工厂级
    P = '/api/p/{pid}/devio'

    def _pio(pid):
        rt = mgr.get(pid)
        pio = getattr(rt, 'devio', None)
        if pio is None:
            raise HTTPException(409, _tr('工厂 {pid} 没有在运行（设备接入只在运行中的工厂里生效）', pid=pid))
        return rt, pio

    @app.get(P + '/status')
    async def p_status(pid: str, request: Request):
        _need(request)
        rt, pio = _pio(pid)
        out = pio.status()
        out['slip_s'] = round(pio.slip_s, 2)
        out['s7'] = {bid: srv.view() for bid, srv in pio.s7.items()}
        out['blocks'] = [{'id': st.id, 'kind': st.kind, 'mode': getattr(st, 'mode', ''), 'why': getattr(st, 'why', ''),
                          'conns': getattr(st, 'conn_view', {})} for st in rt.plant.stations.values() if hasattr(st, 'conn_view')]
        return out

    @app.get(P + '/trace')
    async def p_trace(pid: str, request: Request, conn: str = '', since: int = 0, limit: int = 500, format: str = 'json'):
        _need(request)
        _rt, pio = _pio(pid)
        mine = set(pio.claimed())
        if not conn:
            return {'conns': sorted(mine)}
        if conn not in mine:
            raise HTTPException(404, _tr('连接 {c} 没有被这个工厂使用', c=conn))
        return _trace_out(_conn(pio.site, conn), format, since, limit)

    @app.post(P + '/trace')
    async def p_trace_on(pid: str, request: Request, body: dict = Body(...)):
        _need(request, MANAGE)
        _rt, pio = _pio(pid)
        cid = str(body.get('conn') or '')
        if cid not in set(pio.claimed()):
            raise HTTPException(404, _tr('连接 {c} 没有被这个工厂使用', c=cid))
        c = _conn(pio.site, cid)
        minutes = max(0.1, min(10.0, float(body.get('minutes') or 10)))
        c.trace_buf.enable(body.get('on', True) is not False, minutes * 60)
        return {'on': c.trace_buf.on}

    @app.post(P + '/permit')
    async def p_permit(pid: str, request: Request, body: dict = Body(...)):
        u = _need(request, PERMIT)
        _rt, pio = _pio(pid)
        cid = str(body.get('conn') or '')
        by = u.get('username') or ''
        if body.get('revoke'):
            pio.gate.revoke(cid or None, by=by, reason=str(body.get('reason') or ''))
            return {'ok': True, 'permits': pio.gate.view()['permits']}
        if cid not in set(pio.claimed()):
            raise HTTPException(404, _tr('连接 {c} 没有被这个工厂使用', c=cid))
        c = _conn(pio.site, cid)
        from .. import plugins
        why = plugins.first('devio.permit_block', pid, default='')     # 实训版：先虚后实
        if why and not (body.get('force') and u.get('role') == 'admin'):
            raise HTTPException(409, why)                # 先虚后实：沙箱里这份程序还没在虚拟替身上过评分
        ph = str(body.get('program_hash') or '') or pio.program_hash(c)      # 许可绑定当前程序：改了程序要重新授权
        try:
            p = pio.gate.grant(c, points=body.get('points') or None, minutes=body.get('minutes') or 20, by=by,
                               user=str(body.get('user') or ''), program_hash=ph, note=str(body.get('note') or ''))
        except Exception as e:                        # noqa: BLE001
            raise _err(e)
        plugins.call('devio.permit_granted', pid)
        return {'ok': True, 'permit': p.view()}

    @app.post(P + '/stop')
    async def p_stop(pid: str, request: Request, body: dict = Body(None)):
        u = _user(request)                            # 一键停写：任何登录用户，授权功能关了也能按
        _rt, pio = _pio(pid)
        pio.gate.stop_all(by=u.get('username') or '', reason=str((body or {}).get('reason') or ''))
        return {'ok': True, 'stopped': sorted(pio.gate.stopped)}

    @app.get(P + '/audit')
    async def p_audit(pid: str, request: Request, limit: int = 500, days: int = 7):
        _need(request)
        mgr.get(pid)
        return {'items': read_audit(pid, max(1, min(5000, limit)), max(1, min(90, days)))}

    @app.get(P + '/faults')
    async def p_faults(pid: str, request: Request):
        _need(request)
        _rt, pio = _pio(pid)
        from .. import comm
        return {'faults': pio.faults(), 'supported': comm.SUPPORTED['devio'], 'help': comm.MODE_HELP}

    return True


def _audit_cfg(u, event, cid):
    try:
        from .safety import write_audit
        write_audit({'t': round(time.time(), 3), 'pid': '', 'event': event, 'conn': cid, 'by': (u or {}).get('username') or ''})
    except Exception:                                # noqa: BLE001
        pass
