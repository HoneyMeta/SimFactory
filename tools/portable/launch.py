"""SimFactory portable launcher (tools/build_portable.ps1 copies it into the app folder; start.cmd runs it with the bundled Python).

Data stays in the data folder next to start.cmd, the web UI listens on this PC only, the demo accounts are on, the plant
language follows Windows, and the browser opens once the server answers. Every default can be overridden with the
usual environment variable (VF_HOME, VF_BIND, VF_DEMO, VF_LANG); VF_HTTP picks the web port, VF_NO_BROWSER=1 skips the
browser. Extra arguments go to "vfactory serve" (for example --opcua 4841 --modbus 1502 --mqtt 1884).
"""
import ctypes
import os
import runpy
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # the unzipped folder: start.cmd, runtime\, app\, data\
APP = os.path.join(ROOT, 'app')


def windows_lang():
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return 'en'
    return 'zh-CN' if (lid & 0x3ff) == 0x04 else 'en'                    # primary language Chinese


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def open_when_ready(url):
    for _ in range(480):
        try:
            urllib.request.urlopen(url + 'api/health', timeout=2).read()
            break
        except Exception:                                               # noqa: BLE001 (not up yet)
            time.sleep(0.5)
    else:
        return
    print(f'\n  SimFactory is ready: {url}\n', flush=True)
    if os.environ.get('VF_NO_BROWSER') != '1':
        webbrowser.open(url)


def main():
    os.environ.setdefault('VF_HOME', os.path.join(ROOT, 'data'))
    os.environ.setdefault('VF_BIND', '127.0.0.1')
    os.environ.setdefault('VF_DEMO', '1')
    os.environ.setdefault('VF_LANG', windows_lang())
    os.makedirs(os.environ['VF_HOME'], exist_ok=True)
    port = int(os.environ.get('VF_HTTP') or 8800)
    first = port
    while not port_free(port) and port < first + 50:                     # 8800 taken (another copy, another program): use the next one
        port += 1
    from vfactory import __version__
    url = f'http://localhost:{port}/'
    print(f'SimFactory {__version__} (portable)')
    print(f'  Open {url} in the browser' + ('  (admin / honey123)' if os.environ['VF_DEMO'] == '1' else ''))
    print(f'  Data folder: {os.environ["VF_HOME"]}')
    print('  Close this window to stop SimFactory.\n', flush=True)
    threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    os.chdir(APP)
    sys.argv = ['vfactory', 'serve', '--http', str(port)] + sys.argv[1:]
    runpy.run_module('vfactory', run_name='__main__', alter_sys=True)


if __name__ == '__main__':
    main()
