"""所有随软件发的参考程序（场景参考答案、样例、模板、工厂里的 PLC 程序）：[(出处, 程序或项目, I/O 表)]。
scl_io_check 和 tia_roundtrip_check 共用。工厂模板（templates、plants）里程序在 PLC 块上，I/O 在单元块上：取整个工厂的单元 I/O。"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def shipped():
    import plc_golden as G
    import yaml
    from vfactory.plc import project as P
    out = [(w, p, i) for w, p, i in G._find_programs()]

    def walk(x, where, io_=None):
        if isinstance(x, dict):
            cell = x.get('cell') if isinstance(x.get('cell'), dict) else None
            io2 = (cell or {}).get('io') if isinstance((cell or {}).get('io'), list) else x.get('io') if isinstance(x.get('io'), list) else io_
            if isinstance(x.get('blocks'), list) and 'plant' in x:
                pio = [s for b in x['blocks'] if isinstance(b, dict) for s in (((b.get('params') or {}).get('cell') or {}).get('io') or [])]
                io2 = pio or io2
            plc = P.is_project(x) and any(isinstance(b, dict) and str(b.get('kind') or '').upper() in ('OB', 'FB', 'FC') for b in x['blocks'])
            if ('lang' in x and 'source' in x and str(x.get('lang')).upper() in ('ST', 'LD')) or plc:
                out.append((where, x, io2 or []))
                return
            for v in x.values():
                walk(v, where, io2)
        elif isinstance(x, list):
            for v in x:
                walk(v, where, io_)
    for d in ('templates', 'plants'):
        for dp, _dn, fn in os.walk(os.path.join(ROOT, d)):
            for f in sorted(fn):
                p = os.path.join(dp, f)
                try:
                    if f.endswith(('.yaml', '.yml')):
                        with open(p, encoding='utf-8') as fh:
                            walk(yaml.safe_load(fh), os.path.relpath(p, ROOT).replace('\\', '/'))
                    elif f.endswith('.json'):
                        with open(p, encoding='utf-8') as fh:
                            walk(json.load(fh), os.path.relpath(p, ROOT).replace('\\', '/'))
                except Exception:                                   # noqa: BLE001
                    continue
    return out
