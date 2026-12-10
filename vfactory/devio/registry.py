"""驱动注册表：内置驱动 + 插件 + 在线适配器带来的驱动。

插件发现（加载失败只记下原因，不影响启动）：
  - entry points：group = simfactory.drivers，值指向 Driver 子类或一个模块（模块里自己调用 register）
  - 目录：<VF_HOME>/drivers/*.py（文件里调用 vfactory.devio.registry.register(驱动类)）
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import os

from ..i18n import _tr

log = logging.getLogger('vfactory.devio')
REGISTRY: dict = {}            # type → (Driver 子类, 来源 builtin / plugin:<名>)
REMOTE: dict = {}              # type → {'adapter': 会话, 'info': hello 里的驱动描述}
PROBLEMS: list = []            # [{'source', 'error'}]
BUILTIN = ('mem', 's7', 'modbus_tcp', 'modbus_rtu', 'opcua', 'mqtt', 'slmp', 'fins', 'http', 'serial_text')
_loaded = {'builtin': False, 'plugins': False}


def register(cls, source='plugin'):
    t = getattr(cls, 'type', '')
    if not t:
        raise ValueError(_tr('驱动类 {c} 没有 type', c=cls.__name__))
    REGISTRY[t] = (cls, source)
    return cls


def unregister(t):
    REGISTRY.pop(t, None)


def load_builtin():
    if _loaded['builtin']:
        return
    _loaded['builtin'] = True
    for name in BUILTIN:
        try:
            importlib.import_module(f'.builtin.{name}', __package__)
        except Exception as e:                       # noqa: BLE001 缺依赖（例如 pyserial）时这个驱动不可用，其余照常
            PROBLEMS.append({'source': f'builtin:{name}', 'error': f'{type(e).__name__}: {e}'})
            log.warning('devio builtin driver %s unavailable: %s', name, e)


def load_plugins(force=False):
    if _loaded['plugins'] and not force:
        return
    _loaded['plugins'] = True
    try:
        from importlib.metadata import entry_points
        for ep in entry_points(group='simfactory.drivers'):
            try:
                obj = ep.load()
                if isinstance(obj, type):
                    register(obj, f'plugin:{ep.name}')
            except Exception as e:                   # noqa: BLE001
                PROBLEMS.append({'source': f'entry_point:{ep.name}', 'error': f'{type(e).__name__}: {e}'})
    except Exception as e:                           # noqa: BLE001
        PROBLEMS.append({'source': 'entry_points', 'error': str(e)})
    from .. import paths
    d = paths.home('drivers')
    if os.environ.get('VF_DEVIO_PLUGINS', '1') == '0' or not os.path.isdir(d):
        return
    for f in sorted(os.listdir(d)):
        if not f.endswith('.py') or f.startswith('_'):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f'vf_driver_{f[:-3]}', os.path.join(d, f))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for v in vars(mod).values():         # 文件里没自己 register 的 Driver 子类也收进来
                if isinstance(v, type) and getattr(v, 'type', '') and getattr(v, '__module__', '') == mod.__name__ and v.type not in REGISTRY:
                    from .driver import Driver
                    if issubclass(v, Driver):
                        register(v, f'plugin:{f}')
        except Exception as e:                       # noqa: BLE001
            PROBLEMS.append({'source': f'drivers/{f}', 'error': f'{type(e).__name__}: {e}'})


def ensure():
    load_builtin()
    load_plugins()


def inproc() -> bool:
    """这台服务器允许在进程里连设备吗（VF_DEVIO_INPROC，默认允许）。不允许时设备只能经适配器 / 边缘代理接入。"""
    return os.environ.get('VF_DEVIO_INPROC', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def get(t):
    """驱动类型 → 可实例化的工厂 f(conn_id, config, sink) 或 None。禁用进程内驱动时，同名的适配器驱动优先。"""
    ensure()
    if not inproc() and t in REMOTE:
        from .adapter import remote_driver
        return remote_driver(t)
    e = REGISTRY.get(t)
    if e is not None:
        return e[0]
    r = REMOTE.get(t)
    if r is not None:
        from .adapter import remote_driver
        return remote_driver(t)
    return None


def catalog() -> list:
    ensure()
    out = []
    local = inproc()
    for t, (cls, src) in sorted(REGISTRY.items()):
        if not local and t in REMOTE:
            continue                                 # 禁用进程内驱动：用适配器（边缘代理）带来的同名驱动
        if t == 'mem' and os.environ.get('VF_DEVIO_MEM') != '1' and src == 'builtin':
            hidden = True
        else:
            hidden = False
        out.append({'type': t, 'label': _tr(cls.label) if cls.label else t, 'schema': cls.schema(), 'address_help': _tr(cls.ADDRESS_HELP) if cls.ADDRESS_HELP else '',
                    'caps': sorted(cls.CAPS), 'source': src, 'available': local, 'hidden': hidden,
                    **({} if local else {'note': _tr('这台服务器禁用了进程内驱动（VF_DEVIO_INPROC=0），要经边缘代理或适配器接入')})})
    for t, r in sorted(REMOTE.items()):
        info = r.get('info') or {}
        sess = r.get('adapter')
        out.append({'type': t, 'label': info.get('label') or t, 'schema': info.get('config_schema') or {'type': 'object', 'properties': {}},
                    'address_help': info.get('address_help') or '', 'caps': sorted(info.get('caps') or ['read']),
                    'source': 'adapter:' + str(getattr(sess, 'adapter_id', '') or ''), 'available': bool(sess is not None and getattr(sess, 'alive', False)),
                    'tag_templates': info.get('tag_templates') or [], 'hidden': False})
    return out
