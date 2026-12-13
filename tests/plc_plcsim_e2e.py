"""7.0 B1 PLCSIM Advanced 接入测试（先启动 serve，VF_URL 指过去；不要指线上 8800）。

    python tests/plc_plcsim_e2e.py             （VF_PLCSIM_KEEP=1 时不删测试工厂）

总是跑（不需要仿真器）：
  - 用场景（默认 s01_motor_latch，带参考答案）建一个独立工厂；
  - 变量表 tags.xlsx：PLC Tags 页、VF_IO 表、每个 I/O 一行、地址是 %I0.2 这种写法、模拟量原始值是 Int；
  - 连接测试接口：协议不对 / 没填地址 → 400；连一个没人监听的端口 → ok=False，提示里有"实例已上电""TCP/IP"；不改当前控制方式；
  - VF_PLCSIM_OUT=<目录> 时把 SCL 导出包和变量表存过去（给 TIA 建项目、下载到 PLCSIM 用）。
有仿真器时（VF_PLCSIM_IP=<实例 IP>，实例里已经下载了这个场景的参考程序，CPU 在 RUN）：
  - 连接测试：ok、读出订货号和固件、RUN、PDU；
  - 单元切到"外接 PLC / PLCSIM Advanced"，按启动 → 电机和运行灯来自 PLCSIM 的输出、松开后自锁；零件被送到收料器；
    按停止 → 停、松开不自己启动；外接时也能强制输出；驱动没有通讯错误；切回内置 PLC。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import i18n_pin  # noqa: E402,F401
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
if B.rstrip('/').endswith((':8800', ':8900')) and not os.environ.get('CI'):    # CI starts its own throwaway server on 8800
    sys.exit('VF_URL 指向线上服务，测试只能对开发服务跑')
SCENE = os.environ.get('VF_PLCSIM_SCENE', 's01_motor_latch')
IP = os.environ.get('VF_PLCSIM_IP', '').strip()
OUT = os.environ.get('VF_PLCSIM_OUT', '').strip()
PID, DEV = 'plcsim-e2e', 'CELL1'                       # DEV：场景里的设备（按钮、点位在它上面）
P = f'/api/p/{PID}'
TOK = ''
res = []


def raw(method, url, body=None):
    r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + TOK} if TOK else {})})
    try:
        with urllib.request.urlopen(r, timeout=60) as f:
            return f.status, f.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def call(method, url, body=None):
    c, data = raw(method, url, body)
    try:
        return c, json.loads(data or b'{}')
    except ValueError:
        return c, {'_raw': data[:200]}


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300])


def until(f, timeout, step=0.25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = f()
            if v:
                return v
        except Exception:                                  # noqa: BLE001
            pass
        time.sleep(step)
    return f()


# ------------------------------------------------ 工厂：场景的独立工厂（单元 CELL1，带参考答案）
c, j = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})
TOK = j.get('token') or sys.exit(f'login failed {c} {j}')
from vfactory.control import scenes                     # noqa: E402
from vfactory.plc.scltext import tia_addr               # noqa: E402
sm = scenes.scene_plant(scenes.get_scene(SCENE), with_reference=True)
c, j = call('GET', '/api/plants')
if not any(p.get('id') == PID for p in j.get('plants') or []):
    tl = list(j.get('templates') or [])
    c, j = call('POST', '/api/plants', {'name': PID, 'template': tl[0] if tl else None, 'id': PID})
    ok('建工厂', c == 200, (c, j))
cur = call('GET', P + '/model')[1]['model']
cur.update({k: v for k, v in sm.items() if k != 'plant'})
cur['plant'] = {**cur.get('plant', {}), **{k: v for k, v in (sm.get('plant') or {}).items() if not k.endswith('_port')}}
c, j = call('POST', P + '/model/apply', {'model': cur, 'rebuild': True})
ok(f'按场景 {SCENE} 建单元', c == 200, (c, str(j)[:200]))
cl = call('GET', P + '/plc/cells')[1].get('cells') or []
BID = next((c['id'] for c in cl if c.get('kind') == 'plc' and DEV in (c.get('devices') or [])), DEV)   # 界面里选的是控制这台设备的 PLC
C = f'{P}/cells/{BID}'
print('PLC', BID, [(c['id'], c.get('kind'), c.get('devices')) for c in cl])
io_rows = call('GET', C + '/program')[1]['io']
byname = {e['name']: e for e in io_rows}

# ------------------------------------------------ 变量表
c, data = raw('GET', C + '/plc/external/tags.xlsx?protocol=plcsim')
ok('变量表 tags.xlsx 能下载', c == 200 and data[:2] == b'PK', (c, data[:60]))
rows = []
if c == 200:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    ws = wb['PLC Tags']
    hdr = [x.value for x in ws[1]]
    rows = [dict(zip(hdr, [x.value for x in r])) for r in ws.iter_rows(min_row=2)]
    ok('变量表：PLC Tags 页、表头和导入格式一致', hdr[:4] == ['Name', 'Path', 'Data Type', 'Logical Address'] and 'User Constants' in wb.sheetnames, hdr)
    ok('变量表：每个 I/O 一行、都在 VF_IO 表', {r['Name'] for r in rows} == set(byname) and all(r['Path'] == 'VF_IO' for r in rows),
       sorted(r['Name'] for r in rows))
    tagrow = {r['Name']: r for r in rows}
    sample = next(iter(byname))
    ok('变量表：地址写成 %I0.0 / %Q0.0 这种', all(str(r['Logical Address']).startswith('%') for r in rows),
       {k: tagrow[k]['Logical Address'] for k in list(tagrow)[:4]})
    ok('变量表：地址和单元的 I/O 表一致', all(str(tagrow[n]['Logical Address']) == tia_addr(e['addr']) for n, e in byname.items()),
       [(n, e['addr'], tagrow[n]['Logical Address']) for n, e in byname.items()][:4])
    ok('变量表：BOOL → Bool', all(r['Data Type'] == 'Bool' for r in rows if byname[r['Name']]['type'] == 'BOOL'), sample)
c, j = call('GET', C + '/plc/external/tags.xlsx?protocol=modbus')
ok('变量表：Modbus 协议不给生成（400）', c == 400, (c, j))

# ------------------------------------------------ 连接测试接口
st0 = call('GET', C + '/plc/external')[1]
c, j = call('POST', C + '/plc/external/test', {'protocol': 'modbus', 'endpoint': '127.0.0.1'})
ok('连接测试：只支持 S7 / PLCSIM（400）', c == 400 and 'S7' in str(j), (c, j))
c, j = call('POST', C + '/plc/external/test', {'protocol': 'plcsim', 'endpoint': ''})
ok('连接测试：没填 IP（400）', c == 400 and 'IP' in str(j), (c, j))
t0 = time.time()
c, j = call('POST', C + '/plc/external/test', {'protocol': 'plcsim', 'endpoint': '127.0.0.1:1', 'timeout_s': 2})
ok('连接测试：连不上 → ok=False，不抛 500', c == 200 and j.get('ok') is False, (c, j))
ok('连接测试：PLCSIM 的提示（实例上电、TCP/IP 网卡）', '实例已上电' in str(j.get('error')) and 'TCP/IP' in str(j.get('error')), j.get('error'))
ok('连接测试：几秒内返回', time.time() - t0 < 8, round(time.time() - t0, 1))
c, j = call('POST', C + '/plc/external/test', {'protocol': 's7', 'endpoint': '127.0.0.1:1', 'timeout_s': 1})
ok('连接测试：真 PLC 的提示（网线 / IP）', c == 200 and j.get('ok') is False and '网线' in str(j.get('error')), j.get('error'))
st1 = call('GET', C + '/plc/external')[1]
ok('连接测试不改当前控制方式', st1.get('mode') == st0.get('mode') and st1.get('protocol') == st0.get('protocol'), (st0.get('mode'), st1.get('mode')))

# ------------------------------------------------ 导出包（给 TIA 建项目用）
c, data = raw('GET', C + '/project/export.zip')
ok('SCL 导出包能下载', c == 200 and data[:2] == b'PK', (c, data[:60]))
if c == 200:
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    ok('导出包里有 OB 源文件和变量表', any(n.startswith('Sources/4_OB/') for n in names) and 'PLC_Tags.xlsx' in names, names)
    if OUT:
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, f'{SCENE}_scl.zip'), 'wb') as f:
            f.write(data)
        c2, x = raw('GET', C + '/plc/external/tags.xlsx?protocol=plcsim')
        with open(os.path.join(OUT, f'{SCENE}_PLC_Tags.xlsx'), 'wb') as f:
            f.write(x)
        print('saved to', OUT, names)

# ------------------------------------------------ 有仿真器：真连 + 跑场景
if IP:
    c, j = call('POST', C + '/plc/external/test', {'protocol': 'plcsim', 'endpoint': IP, 'rack': 0, 'slot': 1, 'timeout_s': 5})
    ok('PLCSIM：连接测试通过', c == 200 and j.get('ok') is True and not j.get('problems'), j)
    ok('PLCSIM：读出 CPU 订货号和固件', str(j.get('order') or '').startswith('6ES7') and str(j.get('firmware') or '').startswith('V'), (j.get('order'), j.get('firmware')))
    ok('PLCSIM：CPU 在 RUN', j.get('state') == 'RUN', j.get('state'))
    ok('PLCSIM：协商出 PDU', int(j.get('pdu') or 0) >= 240, j.get('pdu'))

    call('POST', P + '/ctl', {'action': 'play'})
    call('POST', P + '/sim', {'speed': 4})
    c, r = call('PUT', C + '/plc/external', {'mode': 'external', 'protocol': 'plcsim', 'endpoint': IP, 'rack': 0, 'slot': 1, 'realtime': True})
    ok('切到外接 PLC / PLCSIM Advanced', c == 200 and r.get('mode') == 'external' and (r.get('status') or {}).get('protocol') == 'plcsim', (c, str(r)[:300]))
    mp = {m['name']: m['addr'] for m in r.get('mapping') or []}
    ok('映射：传感器 / 按钮 → I，执行器 / 灯 → Q（和单元 I/O 表同一个地址）',
       all(tia_addr('%' + mp.get(n, '').lstrip('%')) == tia_addr(e['addr']) for n, e in byname.items()), mp)
    on = until(lambda: (lambda o: o if (o.get('external') or {}).get('connected') else None)(call('GET', C + '/online')[1]), 10)
    ok('在线：已连上 PLCSIM', bool(on) and on.get('state') == 'EXTERNAL' and on['external'].get('connected'), (on or {}).get('external'))
    spd = next(p['speed'] for p in call('GET', '/api/plants')[1]['plants'] if p['id'] == PID)
    ok('连上外部 PLC → 实时（速度 1×）', abs(spd - 1.0) < 1e-6, spd)

    tags = call('GET', P + f'/station/{DEV}')[1]['tags']
    btn = {n: next((k for k in tags if k.startswith('Panel/') and k.split('/')[-1] == n), 'Panel/' + n) for n in ('START', 'STOP')}

    def outs():
        o = call('GET', C + '/online')[1]
        return {x['name']: x['value'] for x in o.get('io') or []}

    def press(n, hold=0.4):
        call('POST', P + f'/station/{DEV}/write', {'tag': btn[n], 'value': True})
        time.sleep(hold)
        call('POST', P + f'/station/{DEV}/write', {'tag': btn[n], 'value': False})

    time.sleep(1.0)
    v = outs()
    ok('初始：电机停、灯灭', v.get('M1_RUN') is False and v.get('LAMP_RUN') is False, v)
    removed0 = tags.get('Cell/Removed', {}).get('v', 0)
    press('START')
    v = until(lambda: (lambda x: x if x.get('M1_RUN') else None)(outs()), 3) or outs()
    ok('按启动 → PLCSIM 输出电机接触器', v.get('M1_RUN') is True, v)
    ok('运行灯亮', v.get('LAMP_RUN') is True, v)
    time.sleep(3.0)
    v = outs()
    ok('松开启动后自锁（3 秒还在转）', v.get('M1_RUN') is True, v)
    ok('电机运行反馈回到 PLC 输入', v.get('M1_RUNNING') is True, v)
    s2 = until(lambda: (lambda t: t if t.get('Cell/Removed', {}).get('v', 0) > removed0 else None)(call('GET', P + f'/station/{DEV}')[1]['tags']), 45, 1.0)
    ok('PLCSIM 控制下零件被送到收料器', bool(s2), (removed0, (s2 or {}).get('Cell/Removed')))
    press('STOP')
    v = until(lambda: (lambda x: x if x.get('M1_RUN') is False else None)(outs()), 3) or outs()
    ok('按停止 → 电机停、灯灭', v.get('M1_RUN') is False and v.get('LAMP_RUN') is False, v)
    time.sleep(1.5)
    ok('松开停止后不自己启动', outs().get('M1_RUN') is False, outs())
    press('START')
    until(lambda: outs().get('M1_RUN'), 3)
    c, j = call('POST', C + '/plc', {'action': 'force', 'name': 'M1_RUN', 'value': False})
    time.sleep(1.6)
    ok('外接 PLCSIM 时也能强制输出', call('GET', P + f'/station/{DEV}')[1]['tags'].get('IO/M1_RUN', {}).get('v') is False, (c, j))
    call('POST', C + '/plc', {'action': 'unforce_all'})
    press('STOP')
    st = call('GET', C + '/plc/external')[1]
    ok('驱动没有报通讯错误', not (st.get('status') or {}).get('error'), st.get('status'))
    c, r = call('PUT', C + '/plc/external', {'mode': 'internal', 'protocol': 'plcsim', 'endpoint': IP})
    ok('切回内置 PLC', c == 200 and r.get('mode') == 'internal', (c, str(r)[:200]))
else:
    print('(没设 VF_PLCSIM_IP，跳过真连 PLCSIM 的部分)')

if not os.environ.get('VF_PLCSIM_KEEP'):                # 共用的演示服务上跑（CI）：用完删掉测试工厂
    c, j = call('DELETE', f'/api/plants/{PID}')
    ok('删掉测试工厂', c == 200, (c, j))

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
