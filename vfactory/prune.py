"""7.0.2 定时清理运行中积累的数据（演示站、共享服务器用，防止数据目录越长越大）。在服务停着的时候跑：

    python -m vfactory prune [--days 7] [--dry-run]

只清"运行中积累的"，工厂本身、账号、课程、作业、成绩、实验、场景都不动：
- 学生沙箱：超过 N 天没进过的（沙箱文件、它的软 PLC 程序、沙箱记录）；
- 文件：录制（data/recordings）、交付包导出（data/delivery）、编辑草稿（data/drafts）里超过 N 天没改过的；预热缓存（data/warm-cache）全部清掉（用到时再生成）；
- 已经没有对应工厂或沙箱的软 PLC 程序（data/plc/<编号>）；
- 数据库里超过 N 天的：操作留痕（audit）、测试运行（test_runs）、没提交成绩的工单运行和它的事件（wo_runs / wo_events）、学习进度流水（progress_log）、
  在线状态（presence）、过期或吊销的登录会话（sessions）；最后压缩数据库（VACUUM）。
--dry-run 只统计不删。退出码 0。
"""
from .i18n import _tr
import argparse
import os
import shutil
import sqlite3
import time
from datetime import datetime, timedelta

from . import paths


def _size(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    n = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return n


def _rm(p, dry):
    """删文件或目录 → 释放的字节数。"""
    n = _size(p)
    if not dry:
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                os.remove(p)
            except OSError:
                return 0
    return n


def _old_files(d, cutoff_ts, dry):
    """d 下修改时间早于 cutoff_ts 的文件删掉，空目录也删 → (个数, 字节)。"""
    cnt = size = 0
    if not os.path.isdir(d):
        return 0, 0
    for root, _, files in os.walk(d, topdown=False):
        for f in files:
            p = os.path.join(root, f)
            try:
                if os.path.getmtime(p) < cutoff_ts:
                    size += _rm(p, dry)
                    cnt += 1
            except OSError:
                pass
        if not dry and root != d:
            try:
                os.rmdir(root)          # 只删空目录
            except OSError:
                pass
    return cnt, size


def _exec(db, sql, args=()):
    try:
        return db.execute(sql, args).rowcount
    except sqlite3.OperationalError:      # 这台服务器没有这张表（没用过那个模块）
        return 0


def _count(db, sql, args=()):
    try:
        return db.execute(sql, args).fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def prune(days=7, dry=False):
    """→ {项目: 个数}，'bytes' = 释放的字节（数据库按压缩前后的差算）。"""
    cut_dt = datetime.now() - timedelta(days=days)
    cut_day = cut_dt.strftime('%Y-%m-%d')            # 文本时间（'YYYY-MM-DD HH:MM:SS' 或 ISO）按日期比
    cut_ts = time.mktime(cut_dt.timetuple())
    out, freed = {}, 0
    dbp = paths.data('vf.db')
    db = sqlite3.connect(dbp) if os.path.isfile(dbp) else None
    sandboxes = paths.data('sandboxes')
    plc = paths.data('plc')

    # 学生沙箱
    n = 0
    if db is not None:
        try:
            rows = db.execute('select pid from sandboxes where coalesce(last_access, created, \'\') < ?', (cut_day,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        for (pid,) in rows:
            pid = str(pid)
            if not pid or os.sep in pid or '/' in pid or pid.startswith('.'):
                continue
            for p in (os.path.join(sandboxes, f'{pid}.yaml'), os.path.join(sandboxes, f'{pid}.yaml.bak'), os.path.join(plc, pid)):
                if os.path.exists(p):
                    freed += _rm(p, dry)
            if not dry:
                db.execute('delete from sandboxes where pid=?', (pid,))
            n += 1
    out['sandboxes'] = n

    # 文件
    for key, sub in (('recordings', 'recordings'), ('delivery', 'delivery'), ('drafts', 'drafts')):
        c, s = _old_files(paths.data(sub), cut_ts, dry)
        out[key] = c
        freed += s
    wc = paths.data('warm-cache')
    out['warm_cache'] = len(os.listdir(wc)) if os.path.isdir(wc) else 0
    if out['warm_cache']:
        freed += _rm(wc, dry)

    # 没有对应工厂/沙箱的软 PLC 程序
    alive = set()
    for d in (paths.PLANTS, sandboxes):
        if os.path.isdir(d):
            alive.update(f[:-5] for f in os.listdir(d) if f.endswith('.yaml'))
    n = 0
    if os.path.isdir(plc):
        for pid in os.listdir(plc):
            p = os.path.join(plc, pid)
            if os.path.isdir(p) and pid not in alive and not pid.startswith('_'):
                freed += _rm(p, dry)
                n += 1
    out['plc_orphans'] = n

    # 数据库
    if db is not None:
        before = _size(dbp)
        sql = [
            ('audit', 'audit where coalesce(t, \'\') < ?', (cut_day,)),
            ('test_runs', 'test_runs where coalesce(finished, created, \'\') < ?', (cut_day,)),
            ('wo_runs', 'wo_runs where submission_id is null and coalesce(finished_ts, started_ts, 0) < ?', (cut_ts,)),
            ('progress_log', 'progress_log where coalesce(received, \'\') < ?', (cut_day,)),
            ('presence', 'presence where coalesce(last_seen, \'\') < ?', (cut_day,)),
            ('sessions', 'sessions where revoked = 1 or coalesce(expires, \'\') < ? or coalesce(last_seen, created, \'\') < ?',
             (datetime.now().strftime('%Y-%m-%d'), cut_day)),
        ]
        for key, where, args in sql:
            out[key] = _count(db, 'select count(*) from ' + where, args) if dry else _exec(db, 'delete from ' + where, args)
        out['wo_events'] = (_count(db, 'select count(*) from wo_events where run_id not in (select id from wo_runs)') if dry
                            else _exec(db, 'delete from wo_events where run_id not in (select id from wo_runs)'))
        if not dry:
            db.commit()
            db.execute('vacuum')
        db.close()
        if not dry:
            freed += max(0, before - _size(dbp))
    out['bytes'] = freed
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='vfactory prune', description=_tr('清理运行中积累的数据（服务停着时跑）'))
    ap.add_argument('--days', type=int, default=7, help=_tr('保留最近几天（默认 7）'))
    ap.add_argument('--dry-run', action='store_true', help=_tr('只统计，不删'))
    a = ap.parse_args(argv)
    r = prune(max(0, a.days), a.dry_run)
    mb = r.pop('bytes') / 1048576
    print(('dry-run ' if a.dry_run else '') + ' '.join(f'{k}={v}' for k, v in r.items()) + f' freed_mb={mb:.1f} home={paths.HOME}')
    return 0
