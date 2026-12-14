"""Add-ons: the extension point for features that are not part of the open-source core.

The commercial edition (智能仿真工厂 实训版) ships its extra features (virtual training bench, classroom bench
management, wiring check) as the add-on package ``simfactory_pro``; the core never imports it directly.

How an add-on is found (all three, first wins per module name):
  - entry points in the group ``simfactory.plugins`` (a pip-installed package);
  - the environment variable ``VF_PLUGINS`` (comma-separated module names);
  - the module ``simfactory_pro`` if it can be imported.

An add-on module provides ``setup(reg)``, where ``reg`` is this module:

    reg.cli('bench', main, 'virtual training bench')      # python -m vfactory bench ...
    reg.routes(lambda app, mgr: ...)                       # extra HTTP routes (registered after the core routes)
    reg.hook('devio.permit_block', fn)                     # see HOOKS below
    reg.features(lambda: ['bench'])                        # active features, for the web UI (GET /api/ext)
    reg.open_path('/api/pro/renew')                        # a route of the add-on that needs no login (it checks its own credentials)
    reg.open_prefix('/api/pro/public/')                    # the same for every path under a prefix (public pages: trial lessons, verification)
    reg.role_path('/api/pro/')                             # routes that check roles themselves (teachers and org admins may POST there)
    reg.student_path('/api/pro/exam/')                     # the same for student accounts (exam room, question practice)

Hooks the core calls (every handler is called; exceptions are logged and ignored):
  devio.slot_for(pid) -> str             bench slot of a plant (device block parameter slot = auto)
  devio.tick(pio, now)                   every plant watchdog tick (about 4 times a second)
  devio.permit_block(pid) -> str         a non-empty reason refuses a write permit (409)
  devio.permit_granted(pid)              after a write permit was granted
  teach.env_of(rt) -> dict | None        real / virtual environment of a student's sandbox (stored with submissions)
  circuit.paths() -> str | [str]         extra folders of circuit netlists (machine circuits; vfactory/circuit/netlist.py)
  teach.guard(u, method, path, pid) -> str   a non-empty reason refuses a student's request (exam lockdown; vfactory/teach/__init__.py)
  teach.card(a, username) -> dict | None     a student's list entry for a container assignment (spec.container, e.g. an exam):
                                             {route, kind_label, action_label, state, best, ...} (vfactory/teach/api.py GET /api/teach/my)
  teach.blind(a, username) -> bool           True hides the scores of a grouped item (spec.parent) from the student until the
                                             group is collected (exam practical items)
  auth.request(u, method, path, ip)          every authenticated API request, after the access checks (keep it cheap: count, don't query)
  auth.login_block(u, ip, body) -> str       a non-empty reason refuses a login (403), after the password check (e.g. seat limits)
  auth.login(u, ip, body)                    after a successful login (e.g. login history)
  teach.purge(aids)                          just before the submissions and score records of these assignments are deleted
                                             (assignment deleted, course unpublished, organisation data deleted)
  users.default_role(u, roles) -> str        the role preselected for a new account in the admin's user form (one of `roles`;
                                             core default: engineer, else teacher)
Grouped assignments: spec.container marks a container (no scene, no sandbox; the add-on owns it); spec.parent = <container id>
marks one of its items. Items are left out of every list (student lists, teacher lists, gradebook, class board); the board shows
the container instead (teach/board.py register_kind).
"""
from __future__ import annotations

import importlib
import logging
import os

log = logging.getLogger('vfactory.plugins')

HOOKS: dict = {}
CLI: dict = {}
_ROUTES: list = []
_FEATURES: list = []
OPEN: set = set()                 # paths that skip the login check (the add-on authenticates them itself)
OPEN_PREFIXES: list = []          # the same for path prefixes
ROLE_PATHS: list = []             # path prefixes that skip the teaching-role write guard (the add-on checks roles itself)
STUDENT_PATHS: list = []          # the same for student accounts (narrower: only routes written for students)
LOADED: list = []                 # [{name, version}]
_done = False


def cli(name, fn, help=''):
    CLI[name] = (fn, help)


def routes(fn):
    _ROUTES.append(fn)


def open_path(path):
    OPEN.add(path)


def open_prefix(prefix):
    if prefix not in OPEN_PREFIXES:
        OPEN_PREFIXES.append(prefix)


def is_open(path) -> bool:
    return path in OPEN or any(path.startswith(p) for p in OPEN_PREFIXES)


def role_path(prefix):
    if prefix not in ROLE_PATHS:
        ROLE_PATHS.append(prefix)


def student_path(prefix):
    if prefix not in STUDENT_PATHS:
        STUDENT_PATHS.append(prefix)


def hook(name, fn):
    HOOKS.setdefault(name, []).append(fn)


def features(fn):
    _FEATURES.append(fn)


def call(name, *a, **kw) -> list:
    """Call every handler of a hook → list of results (handlers that raise are skipped)."""
    out = []
    for fn in HOOKS.get(name, ()):
        try:
            out.append(fn(*a, **kw))
        except Exception:                                     # noqa: BLE001 an add-on must not break the core
            log.exception('plugin hook %s', name)
    return out


def first(name, *a, default=None, **kw):
    """First non-empty result of a hook."""
    for r in call(name, *a, **kw):
        if r:
            return r
    return default


def active_features() -> list:
    out = []
    for fn in _FEATURES:
        try:
            out.extend(fn() or [])
        except Exception:                                     # noqa: BLE001
            log.exception('plugin features')
    return sorted(set(out))


def _names():
    names = []
    try:
        from importlib.metadata import entry_points
        for ep in entry_points(group='simfactory.plugins'):
            names.append(ep.value.split(':')[0])
    except Exception:                                         # noqa: BLE001
        pass
    names += [n.strip() for n in (os.environ.get('VF_PLUGINS') or '').split(',') if n.strip()]
    if os.environ.get('VF_NO_PLUGINS') != '1':
        names.append('simfactory_pro')
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def load():
    """Import the add-ons once and call their setup(reg). Safe to call more than once."""
    global _done
    if _done:
        return LOADED
    _done = True
    if os.environ.get('VF_NO_PLUGINS') == '1':
        return LOADED
    import sys
    reg = sys.modules[__name__]
    for name in _names():
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:
                log.exception('plugin %s', name)
            continue
        except Exception:                                     # noqa: BLE001
            log.exception('plugin %s', name)
            continue
        try:
            mod.setup(reg)
            LOADED.append({'name': name, 'version': getattr(mod, '__version__', '')})
        except Exception:                                     # noqa: BLE001
            log.exception('plugin %s setup', name)
    return LOADED


def register(app, mgr):
    """Mount the add-ons' routes and GET /api/ext (installed add-ons and their active features, for the web UI)."""
    load()
    for fn in _ROUTES:
        try:
            fn(app, mgr)
        except Exception:                                     # noqa: BLE001
            log.exception('plugin routes')

    @app.get('/api/ext')
    async def ext_info():
        return {'plugins': LOADED, 'features': active_features()}
