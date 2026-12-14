"""进程池子进程的守护：主进程没了，子进程自己退出。

Windows 上结束服务进程（停服务、升级、测试收尾）不会带走进程池（ProcessPoolExecutor）的子进程，
留下来的进程占内存，还占着程序文件，升级时换不了文件。服务里的进程池都把 watch_parent 当 initializer。
"""
import os
import threading
import time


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
