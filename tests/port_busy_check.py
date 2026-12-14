"""Web 端口被占用时服务要退出（非 0），不能挂着不提供网页：开机自启的计划任务靠进程退出来“失败后重试”。离线，临时目录：

    python tests/port_busy_check.py
"""
import os
import socket
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else f'  {detail}'), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    busy = socket.socket()
    busy.bind(('0.0.0.0', 0))
    busy.listen(1)
    port = busy.getsockname()[1]
    home = tempfile.mkdtemp(prefix='vf_portbusy_')
    log = os.path.join(home, 'server.log')
    env = dict(os.environ, VF_HOME=home, VF_NO_PLUGINS='1', PYTHONIOENCODING='utf-8', VF_LANG='zh-CN')
    with open(log, 'w', encoding='utf-8') as fh:
        p = subprocess.Popen([sys.executable, '-m', 'vfactory', 'serve', '--http', str(port), '--opcua', str(free_port()),
                              '--modbus', str(free_port()), '--mqtt', str(free_port())], cwd=ROOT, env=env, stdout=fh, stderr=subprocess.STDOUT)
        try:
            code = p.wait(120)
        except subprocess.TimeoutExpired:
            code = None
            p.kill()
            p.wait(20)
    busy.close()
    text = open(log, encoding='utf-8', errors='replace').read()
    ok('端口被占用时服务进程在 120 s 内退出', code is not None, 'still running after 120 s')
    ok('退出码非 0', code not in (None, 0), code)
    ok('日志里写明 Web 端口用不了', 'Web 端口' in text and str(port) in text, text[-400:])
    n = sum(1 for _, c in res if c)
    print(f'\n{n}/{len(res)} passed')
    sys.exit(0 if n == len(res) else 1)
