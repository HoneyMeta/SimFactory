"""进程池子进程的守护：主进程没了，子进程自己退出。

Windows 上结束服务进程（停服务、升级、测试收尾）不会带走进程池（ProcessPoolExecutor）的子进程，
留下来的进程占内存，还占着程序文件，升级时换不了文件。服务里的进程池都把 watch_parent 当 initializer。
"""
import os
import threading
import time


def pool_context():
    """进程池的启动方式：各系统都新起一个 Python 进程（spawn）。
    Linux 默认是 fork：把正在跑很多线程的服务进程原样复制一份，复制那一刻别的线程拿着的锁在子进程里永远不会放开，
    子进程一碰到这把锁就卡死。表现是很多学生同时提交时，个别提交一直没有结果。"""
    import multiprocessing
    return multiprocessing.get_context('spawn')


def watch_parent():
    """在子进程里起一个守护线程，每 3 s 看一次父进程，父进程没了就退出。
    用父进程句柄判断（multiprocessing.parent_process）；os.kill(pid, 0) 在 Windows 上会结束进程，不能用。"""
    import multiprocessing
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def run():
        while parent.is_alive():
            time.sleep(3)
        os._exit(0)
    threading.Thread(target=run, name='vf-parent-watch', daemon=True).start()
