"""服务里的进程池（评分、实验对比）：服务进程被强行结束（停服务、升级、测试收尾）后，池里的进程几秒内自己退出，不留孤儿进程占着程序文件。
离线，不起服务器：

    python tests/pool_orphan_check.py
"""
import multiprocessing as mp
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('VF_NO_PLUGINS', '1')
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else f'  {detail}'), flush=True)


def alive(pid):
    if os.name == 'nt':
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000 | 0x00100000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102            # WAIT_TIMEOUT：还在运行
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def worker_pid(i):
    time.sleep(0.3)
    return os.getpid()


def fake_server(q, which):
    """扮演服务进程：建进程池，让池里的进程都起来，然后一直等着被结束。"""
    if which == 'score':
        from vfactory.teach import api
        pool = api.score_pool()
    else:
        from vfactory import experiment
        pool = experiment.pool()
    q.put(sorted(set(pool.map(worker_pid, range(9)))))
    time.sleep(600)


def check(which, label):
    q = mp.Queue()
    srv = mp.Process(target=fake_server, args=(q, which))
    srv.start()
    pids, t0 = None, time.time()
    while pids is None and time.time() - t0 < 180 and srv.is_alive():
        try:
            pids = q.get(timeout=1)
        except Exception:                                            # noqa: BLE001  queue.Empty
            pass
    ok(f'{label}进程池起来了', pids and all(alive(p) for p in pids), pids or f'server exit code {srv.exitcode}')
    pids = pids or []
    srv.kill()
    srv.join(10)
    t0 = time.time()
    while time.time() - t0 < 20 and any(alive(p) for p in pids):
        time.sleep(0.5)
    left = [p for p in pids if alive(p)]
    ok(f'服务进程被结束后{label}进程都退出（{len(pids)} 个，用时 {time.time() - t0:.1f} s）', not left, left)
    for p in left:                                                   # 测试自己收尾
        try:
            os.kill(p, 9)
        except OSError:
            pass


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    check('score', '评分')
    check('experiment', '实验对比')
    n = sum(1 for _, c in res if c)
    print(f'\n{n}/{len(res)} passed')
    sys.exit(0 if n == len(res) else 1)
