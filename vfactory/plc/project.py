"""PLC project (7.0): several blocks (OB / FB / FC), data blocks, UDTs, a PLC tag table and the device configuration.

    {"format": "vf-plc-project", "version": 1, "dialect": "iec" | "siemens",
     "device": {"cpu": "c14-dc", "ip": "192.168.0.1", "board": null, "modules": [{"slot": 2, "type": "ai4aq2"}],
                "sysmem": {"enable": true, "byte": 1}, "clockmem": {"enable": true, "byte": 0}, "retain_mb": 0, "on_error": "diag"},
     "tags": [{"table", "name", "type", "addr", "comment", "retain"}],
     "udts": [{"name", "comment", "members": [{"name", "type", "init", "comment"}]}],
     "blocks": [{"name", "kind": "OB"|"FB"|"FC", "number", "lang": "LAD"|"SCL", "title", "comment", "vars": [...], "source",
                 "ret" (FC), "cycle_ms" (OB30…38)}],
     "dbs": [{"name", "number", "kind": "global"|"instance", "of" (instance), "optimized", "vars"}],
     "watch": [...], "force": [...]}

The 6.0 program {id, name, lang: LD|ST, vars, source} is a project with only OB1 (from_program / to_program, lossless both ways).
project_hash() of such a project equals the 6.0 program_hash(), so saved hashes, safety permits and "online = offline" checks
keep matching. The project format and API are described in docs/plc-projects.md.
"""
import copy
import hashlib
import json

from ..i18n import _tr

FORMAT = 'vf-plc-project'
VERSION = 1
LANGS = {'LD': 'LAD', 'LAD': 'LAD', 'ST': 'SCL', 'SCL': 'SCL'}
INTERNAL = {'LAD': 'LD', 'SCL': 'ST'}
KINDS = ('OB', 'FB', 'FC')
SECTIONS = ('VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR', 'VAR_TEMP', 'VAR_CONSTANT')
CYCLIC_OBS = range(30, 39)


def is_project(x):
    return isinstance(x, dict) and (x.get('format') == FORMAT or isinstance(x.get('blocks'), list))


def program_hash(program):
    """6.0 hash of a single program {lang, vars, source}."""
    p = {k: program.get(k) for k in ('lang', 'vars', 'source')}
    return hashlib.sha1(json.dumps(p, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def _h(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def internal_lang(lang):
    """LAD / LD → 'LD'，SCL / ST → 'ST'（编译器内部的名字），其它原样大写。"""
    s = str(lang or '').upper()
    return INTERNAL.get(LANGS.get(s, s), s)


def blank_project(dialect='siemens', lang='LAD', cpu=None):
    p = {'format': FORMAT, 'version': VERSION, 'dialect': dialect, 'device': None, 'tags': [], 'udts': [], 'dbs': [], 'watch': [], 'force': [],
         'blocks': [{'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': LANGS.get(lang.upper(), 'LAD'), 'title': '', 'comment': '', 'vars': [],
                     'source': {'rungs': [{'title': '', 'comment': '', 'elements': []}]} if LANGS.get(lang.upper()) == 'LAD' else ''}]}
    if cpu:
        p['device'] = {'cpu': cpu, 'ip': '192.168.0.1', 'board': None, 'modules': [], 'sysmem': {'enable': False, 'byte': 1},
                       'clockmem': {'enable': False, 'byte': 0}, 'retain_mb': 0, 'on_error': 'diag' if dialect == 'siemens' else 'stop'}
    return p


def from_program(program):
    """6.0 program → project with only OB1 (dialect iec). Unknown keys are kept in project['legacy'] so to_program() gives them back."""
    program = copy.deepcopy(program or {})
    lang = str(program.get('lang') or 'ST').upper()
    blk = {'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': LANGS.get(lang, lang), 'title': program.get('name') or '', 'comment': '',
           'vars': program.get('vars') if program.get('vars') is not None else [], 'source': program.get('source')}
    rest = {k: v for k, v in program.items() if k not in ('lang', 'vars', 'source')}
    return {'format': FORMAT, 'version': VERSION, 'dialect': 'iec', 'device': None, 'tags': [], 'udts': [], 'blocks': [blk], 'dbs': [],
            'watch': [], 'force': [], 'legacy': rest}


def ob1(project):
    """The main cycle block (OB1) of a project, None if missing."""
    for b in (project or {}).get('blocks') or []:
        if isinstance(b, dict) and str(b.get('kind') or '').upper() == 'OB' and _num(b.get('number'), 1) == 1:
            return b
    return None


def _num(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def to_program(project):
    """Project → 6.0 program (the OB1 view: lang LD|ST, OB1 vars and source). Old clients edit this."""
    b = ob1(project) or {'lang': 'LAD', 'vars': [], 'source': {'rungs': []}}
    leg = dict((project or {}).get('legacy') or {})
    out = {'id': leg.pop('id', 'main'), 'name': leg.pop('name', None) or b.get('title') or project.get('name') or _tr('主程序'),
           'lang': internal_lang(b.get('lang') or 'LAD'), 'vars': copy.deepcopy(b.get('vars') or []), 'source': copy.deepcopy(b.get('source'))}
    out.update(copy.deepcopy(leg))
    return out


def is_legacy(project):
    """Only OB1, iec dialect, no hardware, tags, UDTs or DBs: exactly what a 6.0 program can express."""
    p = project or {}
    blocks = [b for b in p.get('blocks') or [] if isinstance(b, dict)]
    return (str(p.get('dialect') or 'iec') == 'iec' and not p.get('device') and not p.get('tags') and not p.get('udts') and not p.get('dbs')
            and len(blocks) == 1 and ob1(p) is blocks[0] and not blocks[0].get('ret'))


def replace_ob1(project, program):
    """Project with OB1 replaced by a 6.0 program (the /program routes act on OB1 only)."""
    p = copy.deepcopy(project) if project else from_program(program)
    b = ob1(p)
    if b is None:
        b = {'name': 'Main', 'kind': 'OB', 'number': 1}
        p.setdefault('blocks', []).insert(0, b)
    lang = str(program.get('lang') or 'LD').upper()
    b['lang'] = LANGS.get(lang, lang)
    b['vars'] = copy.deepcopy(program.get('vars') if program.get('vars') is not None else [])
    b['source'] = copy.deepcopy(program.get('source'))
    leg = {k: v for k, v in program.items() if k not in ('lang', 'vars', 'source')}
    if leg:
        p['legacy'] = dict(p.get('legacy') or {}, **copy.deepcopy(leg))
    return p


def block_hash(b):
    """Hash of one block (online/offline compare per block)."""
    b = b or {}
    return _h({'kind': str(b.get('kind') or '').upper(), 'number': _num(b.get('number')), 'lang': LANGS.get(str(b.get('lang') or '').upper(), b.get('lang')),
               'vars': b.get('vars') or [], 'source': b.get('source'), 'ret': b.get('ret') or None, 'cycle_ms': b.get('cycle_ms')})


def db_hash(d):
    return _h({k: d.get(k) for k in ('kind', 'number', 'of', 'optimized', 'vars')})


def project_hash(project):
    """Hash of everything that changes the program (not the watch/force tables). OB1-only 6.0-style project → 6.0 program_hash."""
    if not is_project(project):
        return program_hash(project or {})
    if is_legacy(project):
        b = ob1(project)
        return program_hash({'lang': internal_lang(b.get('lang') or 'LAD'), 'vars': b.get('vars') if b.get('vars') is not None else [],
                             'source': b.get('source')})
    p = project
    return _h({'dialect': p.get('dialect') or 'iec', 'device': p.get('device') or None, 'tags': p.get('tags') or [], 'udts': p.get('udts') or [],
               'blocks': sorted(((str(b.get('kind') or '').upper(), _num(b.get('number')), str(b.get('name') or ''), block_hash(b))
                                 for b in p.get('blocks') or [] if isinstance(b, dict))),
               'dbs': sorted(((str(d.get('name') or ''), db_hash(d)) for d in p.get('dbs') or [] if isinstance(d, dict)))})


def any_hash(x):
    """program_hash for a 6.0 program, project_hash for a project."""
    return project_hash(x) if is_project(x) else program_hash(x or {})


def normalize(project):
    """Deep copy with defaults filled in; canonical lang names (LAD / SCL). Does not validate (the compiler reports problems)."""
    p = copy.deepcopy(project or {})
    p['format'], p['version'] = FORMAT, _num(p.get('version'), VERSION) or VERSION
    p['dialect'] = 'siemens' if str(p.get('dialect') or '').lower() == 'siemens' else 'iec'
    for k in ('tags', 'udts', 'blocks', 'dbs', 'watch', 'force'):
        if not isinstance(p.get(k), list):
            p[k] = []
    if not isinstance(p.get('device'), dict):
        p['device'] = None
    for b in p['blocks']:
        if not isinstance(b, dict):
            continue
        b['kind'] = str(b.get('kind') or 'FC').upper()
        lang = str(b.get('lang') or 'SCL').upper()
        b['lang'] = LANGS.get(lang, lang)
        if b.get('vars') is None:
            b['vars'] = []
        if b['kind'] == 'OB' and b.get('number') in (None, ''):
            b['number'] = 1
    return p


def blocks_of(project, kind=None):
    return [b for b in (project or {}).get('blocks') or [] if isinstance(b, dict) and (kind is None or str(b.get('kind') or '').upper() == kind)]


def summary(project):
    """[{name, kind, number, lang, hash}] for lists and online/offline compare."""
    out = []
    for b in blocks_of(project):
        out.append({'name': b.get('name'), 'kind': str(b.get('kind') or '').upper(), 'number': _num(b.get('number')),
                    'lang': LANGS.get(str(b.get('lang') or '').upper(), b.get('lang')), 'hash': block_hash(b)})
    for d in (project or {}).get('dbs') or []:
        if isinstance(d, dict):
            out.append({'name': d.get('name'), 'kind': 'DB', 'number': _num(d.get('number')), 'lang': '', 'hash': db_hash(d)})
    return out


def compare(offline, online):
    """Per-block online/offline compare: [{name, kind, number, offline, online, status}] with status same/different/offline_only/online_only."""
    a = {(x['kind'], str(x['name']).upper()): x for x in summary(offline)} if offline else {}
    b = {(x['kind'], str(x['name']).upper()): x for x in summary(online)} if online else {}
    rows = []
    for k in list(a) + [k for k in b if k not in a]:
        x, y = a.get(k), b.get(k)
        st = 'offline_only' if y is None else 'online_only' if x is None else ('same' if x['hash'] == y['hash'] else 'different')
        r = x or y
        rows.append({'name': r['name'], 'kind': r['kind'], 'number': r['number'], 'offline': x['hash'] if x else None,
                     'online': y['hash'] if y else None, 'status': st})
    hw_same = (offline or {}).get('device') == (online or {}).get('device') and (offline or {}).get('tags') == (online or {}).get('tags')
    return rows, hw_same


def _sync(d, pk, jk):
    prog, proj = d.get(pk), d.get(jk)
    if is_project(prog):                          # a project stored under the 6.0 key: move it
        d[jk] = proj = prog
        d[pk] = prog = to_program(prog)
    if isinstance(prog, dict):
        if not is_project(proj):
            d[jk] = from_program(prog)
        elif program_hash(to_program(proj)) != program_hash(prog):
            d[jk] = from_program(prog)            # a 6.0 writer replaced the program after the project was saved: it wins
    else:
        d.pop(jk, None)                           # the 6.0 key was removed (reset): the project goes with it


def migrate_record(d):
    """data/plc/<plant>/cells/<plc>.json → 7.0 record: 'project' next to 'program' and 'downloaded_project' next to 'downloaded'.
    The 6.0 keys stay (OB1 view) so older readers and writers keep working. 7.0 writers set both keys (record_fields); when only
    the 6.0 key changed (a 6.0 writer such as a course package or the scene loader), the 6.0 program replaces the whole project.
    Runs on every load and save of a 'cells' record; cheap and idempotent."""
    if not isinstance(d, dict):
        return d
    _sync(d, 'program', 'project')
    _sync(d, 'downloaded', 'downloaded_project')
    if 'program' in d or 'downloaded' in d or 'project' in d:
        d['format'] = 2
    return d


def record_fields(x, downloaded=False):
    """Fields to store for a program or project (both keys, kept in step): {program, project} or {downloaded, downloaded_project}."""
    proj = copy.deepcopy(x) if is_project(x) else from_program(x)
    prog = to_program(proj) if is_project(x) else copy.deepcopy(x)
    return {'downloaded': prog, 'downloaded_project': proj} if downloaded else {'program': prog, 'project': proj}


PAIRS = {'program': 'project', 'downloaded': 'downloaded_project'}


def record_get(rec, key='downloaded'):
    """One slot of a saved record ('program' = saved / edited, 'downloaded'): the 6.0 program when the project is 6.0-shaped
    (is_legacy), else the project; None when empty."""
    rec = rec or {}
    proj, prog = rec.get(PAIRS[key]), rec.get(key)
    if is_project(proj) and not is_legacy(proj) and (not isinstance(prog, dict) or program_hash(to_program(proj)) == program_hash(prog)):
        return copy.deepcopy(proj)
    if is_project(prog):
        return copy.deepcopy(prog) if not is_legacy(prog) else to_program(prog)
    return copy.deepcopy(prog) if isinstance(prog, dict) else None


def record_program(rec, downloaded=True):
    """What a saved record holds, for code that copies programs around (record_get). downloaded=True prefers what was downloaded,
    then the saved (edited) one."""
    for k in (('downloaded', 'program') if downloaded else ('program',)):
        x = record_get(rec, k)
        if x is not None:
            return x
    return None


def has_code(x):
    """A 6.0 program or a project with something written in it (6.0 tests: source not empty)."""
    if is_project(x):
        return any(b.get('source') not in (None, '', {}) for b in blocks_of(x))
    return isinstance(x, dict) and x.get('source') not in (None, '', {})


def ob1_view(x):
    """6.0 program view of a program or project (OB1 of a project)."""
    return to_program(x) if is_project(x) else x
