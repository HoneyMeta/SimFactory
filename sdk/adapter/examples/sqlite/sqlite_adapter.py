# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
"""SQLite 适配器示例：把本地 SQLite 文件里的单元格当成点，地址写成 表.列@rowid（例如 bench.speed@1）。

适合"设备数据先落在数据库里"的场景（采集程序写的库、MES 中间表等），也用来演示 Python SDK 的非 PLC 用法。
config：path（SQLite 文件，默认 bench.db；相对路径按本脚本所在目录算），poll_ms（轮询周期，默认 200）。
文件里没有 bench 表时会建一张，带三行演示数据。

    python sqlite_adapter.py                                   # stdio（SimFactory 拉起）
    python -m vfactory devio conformance --cmd "python sdk/adapter/examples/sqlite/sqlite_adapter.py"
"""
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'python'))
from simfactory_adapter import Adapter, Driver  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ADDR = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)@(\d+)$')
INTS = {'SINT', 'INT', 'DINT', 'LINT', 'USINT', 'UINT', 'UDINT', 'ULINT', 'BYTE', 'WORD', 'DWORD'}
DEMO = [  # id(rowid), running, speed, count, recipe
    (1, 0, 0.0, 0, 'A-100'),
    (2, 1, 12.5, 340, 'B-200'),
    (3, 0, 0.0, 0, ''),
]


def parse(address):
    """'表.列@rowid' → (表, 列, rowid)；格式不对返回 None。表名、列名只允许字母数字下划线（拼 SQL 前的防注入）。"""
    m = ADDR.match(address.strip())
    return (m.group(1), m.group(2), int(m.group(3))) if m else None


def ident(name):
    return '"' + name + '"'


def from_db(dtype, v):
    if v is None:
        return None
    if dtype == 'BOOL':
        return bool(v)
    if dtype in INTS:
        return int(v)
    if dtype in ('REAL', 'LREAL'):
        return float(v)
    if dtype == 'STRING':
        return str(v)
    return v


def to_db(dtype, v):
    if dtype == 'BOOL':
        return int(bool(v))
    if dtype in INTS:
        return int(v)
    if dtype in ('REAL', 'LREAL'):
        return float(v)
    if dtype == 'STRING':
        return '' if v is None else str(v)
    return v


class SqliteDriver(Driver):
    type = 'sqlite'
    label = 'SQLite 数据表（示例）'
    caps = ['read', 'write', 'browse']
    config_schema = {'type': 'object', 'properties': {
        'path': {'type': 'string', 'title': 'SQLite 文件', 'default': 'bench.db'},
        'poll_ms': {'type': 'integer', 'title': '轮询周期 (ms)', 'default': 200, 'minimum': 20}}}
    address_help = '表.列@rowid，例如 bench.speed@1'
    tag_templates = [
        {'address': 'bench.running@1', 'dtype': 'BOOL', 'access': 'rw', 'label': '1 号线运行'},
        {'address': 'bench.speed@1', 'dtype': 'REAL', 'access': 'rw', 'label': '1 号线速度'},
        {'address': 'bench.count@1', 'dtype': 'DINT', 'access': 'r', 'label': '1 号线计数'},
        {'address': 'bench.recipe@1', 'dtype': 'STRING', 'access': 'rw', 'label': '1 号线配方'},
        {'address': 'bench.running@2', 'dtype': 'BOOL', 'access': 'r', 'label': '2 号线运行'},
        {'address': 'bench.count@2', 'dtype': 'DINT', 'access': 'r', 'label': '2 号线计数'},
    ]

    async def open(self, config):
        path = str(config.get('path') or 'bench.db')
        if not os.path.isabs(path):
            path = os.path.join(HERE, path)
        # isolation_level=None：每条 UPDATE 自动提交，别的程序马上能看到
        self.db = sqlite3.connect(path, timeout=2.0, isolation_level=None, check_same_thread=False)
        self.db.execute('create table if not exists bench (id integer primary key, running integer, speed real, count integer, recipe text)')
        if not self.db.execute('select count(*) from bench').fetchone()[0]:
            self.db.executemany('insert into bench (id, running, speed, count, recipe) values (?, ?, ?, ?, ?)', DEMO)
        self.cols = {}

    def columns(self, table):
        if table not in self.cols:
            self.cols[table] = {r[1].lower(): r[2].upper() for r in self.db.execute(f'pragma table_info({ident(table)})')}
        return self.cols[table]

    def check_address(self, tag):
        p = parse(tag.address)
        if p is None:
            return f'bad address {tag.address} (use table.column@rowid, e.g. bench.speed@1)'
        table, col, _ = p
        cols = self.columns(table)
        if not cols:
            return f'no table {table}'
        if col.lower() not in cols:
            return f'no column {col} in {table} (has {", ".join(cols)})'
        return ''

    async def read(self, tags):
        groups = {}                                  # (表, rowid) → {列: [点名]}，一行只查一次
        for n, t in tags.items():
            table, col, rowid = parse(t.address)
            groups.setdefault((table, rowid), {}).setdefault(col, []).append(n)
        out = {}
        for (table, rowid), cols in groups.items():
            names = list(cols)
            row = self.db.execute(f'select {", ".join(ident(c) for c in names)} from {ident(table)} where rowid = ?', (rowid,)).fetchone()
            for i, c in enumerate(names):
                for n in cols[c]:
                    out[n] = (None, 'bad') if row is None else from_db(tags[n].dtype, row[i])
        return out                                   # 数据库出错直接抛：SDK 报 offline 并重连

    async def write(self, items):
        out = {}
        for n, v in items:
            t = self.tags[n]
            table, col, rowid = parse(t.address)
            try:
                cur = self.db.execute(f'update {ident(table)} set {ident(col)} = ? where rowid = ?', (to_db(t.dtype, v), rowid))
                out[n] = '' if cur.rowcount else f'no row {rowid} in {table}'
            except (ValueError, TypeError, sqlite3.Error) as e:
                out[n] = f'{type(e).__name__}: {e}'
        return out

    async def browse(self, path):
        """path 为空：列出所有表；path = 表名：列出前 20 行的每个单元格（可直接建点）。"""
        if not path:
            rows = self.db.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%' order by name")
            return [{'name': name, 'path': name, 'kind': 'folder'} for (name,) in rows]
        if not ADDR.match(path + '.x@1'):
            raise ValueError(f'bad table name {path}')
        cols = self.columns(path)
        items = []
        for (rowid,) in self.db.execute(f'select rowid from {ident(path)} order by rowid limit 20'):
            for col, decl in cols.items():
                dtype = 'REAL' if 'REAL' in decl or 'FLOA' in decl or 'DOUB' in decl else 'DINT' if 'INT' in decl else 'STRING'
                items.append({'address': f'{path}.{col}@{rowid}', 'dtype': dtype, 'access': 'rw', 'label': f'{path} 第 {rowid} 行 {col}',
                              'kind': 'variable'})
        return items

    async def close(self):
        db = getattr(self, 'db', None)
        if db is not None:
            db.close()
            self.db = None


if __name__ == '__main__':
    Adapter('sqlite-example', 'SQLite 示例适配器', '1.0.0', vendor='SimFactory').add(SqliteDriver).run()
