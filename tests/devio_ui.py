"""设备接入界面验收（6.0 WP16，Playwright，中文界面）。

起一台设备替身 sort-s7（tests/devrig.py，当实体分拣台），建工厂 devio-ui（分拣单元换成 device 块 CELL1，连接 ui-s7 先不存在 → 替身），
再跑 node tests/devio_ui.js：在"设备接入"页新建连接（选模板、驱动参数表单、试连、点表）→ 工作台角标从替身变实体、实时锁、停写按钮 →
实体页签 → 本厂设备接入页发写许可、一键停写、审计 → 报文 → 教学页、PLC 外接面板不报错。
服务装了实训版并激活（GET /api/ext 有 classroom）时再测接线检查（替身上拨一个传感器）和教学实训台看板；开源版测这些入口不出现。

要服务（不连线上 8800）：先 vite build（服务读 web/dist），在临时端口、临时 VF_HOME 上起一个服务，
设 VF_DEVIO_ALLOW=127.0.0.0/8（允许连本机替身），再把 VF_URL 指过去跑本脚本。
截图在 SHOT_DIR（默认系统临时目录 vf-shots/devio）。
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')
import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import DevRig                                             # noqa: E402

API = os.environ.get('VF_URL') or sys.exit('VF_URL is required (temp server)')
if ':8800' in API or ':8900' in API:
    sys.exit('refusing to run against a live port: ' + API)


def call(method, path, body=None, tok=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={'Content-Type': 'application/json', 'X-Lang': 'zh-CN', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {}


def scene_model():
    from vfactory.control import scenes
    m = scenes.scene_plant(scenes.get_scene('s04_sort_color'), with_reference=True)
    for b in m['blocks']:
        if b['id'] == 'CELL1':
            b['type'], b['name'] = 'device', 'Sort bench'
            b['params'] = {'template': 'sort-s7', 'conn': 'ui-s7'}
    m['blocks'] = [b for b in m['blocks'] if b['id'] in ('CELL1', 'PLC1')]
    m['links'] = [l for l in m['links'] if l['kind'] == 'signal']
    return m


def main():
    c, j = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})
    tok = j.get('token') or sys.exit(f'login failed {c} {j}')
    call('DELETE', '/api/devio/sites/default/connections/ui-s7', tok=tok)
    c, j = call('GET', '/api/plants', tok=tok)
    tl = list((j or {}).get('templates') or [])
    pid = 'devio-ui'
    if not any(p.get('id') == pid for p in (j or {}).get('plants') or []):
        c, j = call('POST', '/api/plants', {'name': 'devio-ui', 'template': tl[0] if tl else None, 'id': pid}, tok=tok)
        if c != 200:
            sys.exit(f'create plant failed {c} {j}')
        pid = j.get('id') or pid
    cur = call('GET', f'/api/p/{pid}/model', tok=tok)[1]['model']
    sm = scene_model()
    cur.update({k: v for k, v in sm.items() if k != 'plant'})
    cur['plant'] = {**cur.get('plant', {}), **{k: v for k, v in (sm.get('plant') or {}).items() if not k.endswith('_port')}}
    c, j = call('POST', f'/api/p/{pid}/model/apply', {'model': cur, 'rebuild': True}, tok=tok)
    if c != 200:
        sys.exit(f'model apply failed {c} {j}')
    call('POST', f'/api/p/{pid}/ctl', {'action': 'play'}, tok=tok)
    b = DevRig('sort-s7')
    try:
        env = {**os.environ, 'VF_URL': API, 'PID': pid, 'BENCH_PORT': str(b.ports['main']), 'BENCH_CTRL': str(b.info['control'])}
        rc = subprocess.call(['node', os.path.join(ROOT, 'tests', 'devio_ui.js')], env=env, cwd=ROOT)
    finally:
        b.stop()
        call('DELETE', '/api/devio/sites/default/connections/ui-s7', tok=tok)
    sys.exit(rc)


if __name__ == '__main__':
    main()
