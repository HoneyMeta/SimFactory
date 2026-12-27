"""Worker processes start as fresh Python processes on every system (offline):

    python tests/pool_start_check.py

The server runs many threads. A worker made with fork (the default on Linux up to Python 3.13) copies a lock that another
thread holds at that moment, and nobody releases the copy: the worker hangs, and with it one student's submission. The
check holds the database locks in a thread while the pools start their first worker, and the worker must still answer.
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def touch_locks():
    from vfactory import store
    from vfactory.teach import db
    return [k.acquire(timeout=5) for k in (store._lock, db._lock)]


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    from vfactory import experiment, store
    from vfactory.teach import api, db
    res = []

    def ok(name, cond, detail=''):
        res.append(bool(cond))
        print(('PASS ' if cond else 'FAIL ') + name, '' if cond else detail)
    for name, pool in (('scoring', api.score_pool), ('experiments', experiment.pool)):
        held, free = threading.Event(), threading.Event()

        def hold():
            with store._lock, db._lock:
                held.set()
                free.wait(60)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(10)
        fut = pool().submit(touch_locks)                     # the first job starts the workers
        try:
            got = fut.result(timeout=50)
        except Exception as e:                               # noqa: BLE001
            got = repr(e)
        free.set()
        t.join()
        ok(f'{name} pool: a worker started while another thread holds the locks gets its own', got == [True, True], got)
        pool().shutdown(wait=False, cancel_futures=True)
    print(f'\n{sum(res)}/{len(res)} passed')
    sys.stdout.flush()
    os._exit(0 if all(res) else 1)


if __name__ == '__main__':
    main()
