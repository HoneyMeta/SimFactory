"""7.0.2 常见的 SCL 错误（离线）：python tests/student_errors_check.py [-v]

36 个学员常犯的错误，每个一个西门子 SCL 源文件包（sclio.import_files 导入并编译），检查报的是错误、警告还是没问题，
以及报在哪一行：语法错误按文件行号，编译错误按块里 BEGIN 后的行号（BEGIN 后第一行 = 1）。
标 @@ 的行是应该报的那一行（@@ 会去掉）；line=None 的错误（递归、重复声明）不查行号。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import sclio  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, '' if cond else str(detail)[:400])


TAGS = [('I1', 'Bool', '%I0.0', 'in'), ('I2', 'Bool', '%I0.1', 'in'), ('Q1', 'Bool', '%Q0.0', 'out'), ('Q2', 'Bool', '%Q0.1', 'out'),
        ('AI', 'Int', '%IW64', 'in'), ('AQ', 'Int', '%QW64', 'out')]
IO = [{'name': n, 'dir': d, 'addr': a, **({'type': t.upper()} if t != 'Bool' else {})} for n, t, a, d in TAGS]
TAGS_CSV = ''.join(f'{n};{t};{a}\n' for n, t, a, _d in TAGS)
HDR = "{ S7_Optimized_Access := 'TRUE' }\nVERSION : 0.1\n"


def ob(body, temp):
    return f'ORGANIZATION_BLOCK "Main"\n{HDR}// OB1\n   VAR_TEMP\n{temp}   END_VAR\n\nBEGIN\n{body}END_ORGANIZATION_BLOCK\n'


def fb(name, decl, body):
    return f'FUNCTION_BLOCK "{name}"\n{HDR}{decl}\nBEGIN\n{body}END_FUNCTION_BLOCK\n'


def fc(name, decl, body, ret='Void'):
    return f'FUNCTION "{name}" : {ret}\n{HDR}{decl}\nBEGIN\n{body}END_FUNCTION\n'


def idb(name, of):
    return f'DATA_BLOCK "{name}"\n{HDR}"{of}"\n\nBEGIN\n\nEND_DATA_BLOCK\n'


def tdb(name, kind='IEC_TIMER'):
    return f'DATA_BLOCK "{name}"\n{HDR}{kind}\n\nBEGIN\n\nEND_DATA_BLOCK\n'


MOTOR = fb('Motor', '   VAR_INPUT\n      Start : Bool;\n      Stop : Bool;\n   END_VAR\n   VAR_OUTPUT\n      Run : Bool;\n   END_VAR\n'
           '   VAR_IN_OUT\n      Count : Int;\n   END_VAR\n',
           '    #Run := (#Start OR #Run) AND NOT #Stop;\n    IF #Run THEN\n        #Count := #Count + 1;\n    END_IF;\n')
SCALE = fc('Scale', '   VAR_INPUT\n      x : Int;\n      k : Int;\n   END_VAR\n', '    #Scale := #x * #k;\n', ret='Int')
REC = fc('Rec', '   VAR_INPUT\n      x : Int;\n   END_VAR\n', '    IF #x > 0 THEN\n        #Rec := "Rec"(x := #x - 1);\n    ELSE\n        #Rec := 0;\n'
         '    END_IF;\n', ret='Int')
T_I = '      i : Int;\n      j : Int;\n      r : Real;\n      b : Bool;\n'
DATA = (f'DATA_BLOCK "Data"\n{HDR}NON_RETAIN\n   VAR\n      a : Array[0..9] of Int;\n      n : Int;\n      t : Time;\n      s : String[10];\n'
        '   END_VAR\n\nBEGIN\n\nEND_DATA_BLOCK\n')
M_FILES = {'Sources/2_FB_FC/01_Motor.scl': MOTOR, 'Sources/3_DB/Motor_DB.db': idb('Motor_DB', 'Motor')}
D_FILES = {'Sources/3_DB/Data.db': DATA}
T_FILES = {'Sources/3_DB/T1.db': tdb('T1'), 'Sources/3_DB/C1.db': tdb('C1', 'IEC_COUNTER')}
S_FILES = {'Sources/2_FB_FC/01_Scale.scl': SCALE}

# (编号, 说明, 期望：'err' 错误 / 'warn' 警告 / 'ok' 不报, OB1 程序, 其它文件, 临时变量, 报错的关键词)
CASES = [
    ('s01', '赋值后漏了分号', 'err', '    "Q1" := "I1"@@\n    "Q2" := "I2";\n', None, T_I, '分号'),
    ('s02', 'IF 条件后面没写 THEN（报在 IF 那一行）', 'err', '    IF "I1" @@\n        "Q1" := TRUE;\n    END_IF;\n', None, T_I, 'THEN'),
    ('s03', 'IF 没有 END_IF（报在 IF 那一行）', 'err', '    IF "I1" THEN@@\n        "Q1" := TRUE;\n    "Q2" := "I2";\n', None, T_I, 'END_IF'),
    ('s04', '赋值写成 =', 'err', '    "Q1" = "I1";@@\n', None, T_I, ':='),
    ('s05', '括号不配对', 'err', '    "Q1" := ("I1" AND "I2";@@\n', None, T_I, ')'),
    ('s06', 'ELSIF 写成 ELSEIF', 'err', '    IF "I1" THEN\n        "Q1" := TRUE;\n    ELSEIF "I2" THEN@@\n        "Q2" := TRUE;\n    END_IF;\n', None, T_I, ''),
    ('s07', '时间常量写错（提示里不带换行）', 'err', '    "T1".TON(IN := "I1", PT := T#1x);@@\n    "Q1" := "T1".Q;\n', T_FILES, T_I, 'T#1x'),
    ('s08', '字符串当赋值目标', 'err', "    'Q1' := TRUE;@@\n", None, T_I, ''),
    ('n01', '变量表里没有的变量', 'err', '    "Q9" := "I1";@@\n', None, T_I, 'Q9'),
    ('n02', '没声明的局部变量', 'err', '    #k := 1;@@\n', None, T_I, '#k'),
    ('n03', '调用不存在的块', 'err', '    #i := "Missing"(x := 1);@@\n', None, T_I, 'Missing'),
    ('n04', '背景数据块不存在', 'err', '    "Motor_DB2"(Start := "I1", Stop := "I2", Run => "Q1", Count := #i);@@\n',
     {'Sources/2_FB_FC/01_Motor.scl': MOTOR}, T_I, 'Motor_DB2'),
    ('n05', 'TON 没有背景就调用', 'err', '    TON(IN := "I1", PT := T#1s);@@\n', None, T_I, '实例'),
    ('n06', '计数器的 .QU（IEC 计数器有这个成员）', 'ok', '    "C1".CTU(CU := "I1", R := "I2", PV := 5);\n    "Q1" := "C1".QU;\n', T_FILES, T_I, ''),
    ('n07', '功能块没有的参数名', 'err', '    "Motor_DB"(Start := "I1", Halt := "I2", Run => "Q1", Count := #i);@@\n', M_FILES, T_I, 'HALT'),
    ('n08', '变量重复声明', 'err', '    #i := 1;\n', None, T_I + '      i : Int;\n', '重复'),
    ('t01', 'REAL 赋给 INT', 'err', '    #r := 1.5;\n    #i := #r;@@\n', None, T_I, 'REAL_TO_INT'),
    ('t02', '整数赋给 BOOL', 'err', '    "Q1" := 5;@@\n', None, T_I, 'BOOL'),
    ('t03', 'TIME 和整数比较', 'err', '    "T1".TON(IN := "I1", PT := T#1s);\n    "Q1" := "T1".ET > 5;@@\n', T_FILES, T_I, 'TIME'),
    ('t04', '布尔量做加法', 'err', '    #i := "I1" + 1;@@\n', None, T_I, '算术'),
    ('t05', 'INT 当 IF 条件', 'err', '    IF #i THEN@@\n        "Q1" := TRUE;\n    END_IF;\n', None, T_I, 'IF'),
    ('t06', '字符串赋给 INT', 'err', "    #i := '12';@@\n", None, T_I, 'STRING'),
    ('t07', 'FOR 的循环变量是 REAL', 'err', '    FOR #r := 1 TO 10 DO@@\n        #i := #i + 1;\n    END_FOR;\n', None, T_I, 'FOR'),
    ('t08', 'TIME 赋给 INT 变量', 'err', '    "AQ" := T#2s;@@\n', None, T_I, 'TIME'),
    ('a01', '给输入赋值（只警告）', 'warn', '    "I1" := TRUE;@@\n    "Q1" := "I1";\n', None, T_I, 'I1'),
    ('a02', '在外面写功能块的输出（允许）', 'ok', '    "Motor_DB"(Start := "I1", Stop := "I2", Count := #i);\n    "Motor_DB".Run := TRUE;\n', M_FILES, T_I, ''),
    ('a03', '给常量赋值', 'err', '    #i := #c;\n    #c := 6;@@\n', None, T_I + '   END_VAR\n   VAR CONSTANT\n      c : Int := 5;\n', '常量'),
    ('c01', '功能块的基本类型 IN_OUT 参数不接（允许，用背景里的值）', 'ok', '    "Motor_DB"(Start := "I1", Stop := "I2", Run => "Q1");\n', M_FILES, T_I, ''),
    ('c02', '函数少给一个输入', 'err', '    #i := "Scale"(x := 3);@@\n', S_FILES, T_I, 'k'),
    ('c03', '有返回值的函数当语句调用', 'err', '    "Scale"(x := 3, k := 2);@@\n', S_FILES, T_I, '返回值'),
    ('c04', '函数递归调用自己', 'err', '    #i := 1;\n', {'Sources/2_FB_FC/01_Rec.scl': REC}, T_I, '递归'),
    ('r01', '常量下标超出数组范围', 'err', '    "Data".a[10] := 1;@@\n', D_FILES, T_I, '0..9'),
    ('r02', '除以常量 0', 'err', '    #i := #j / 0;@@\n', None, T_I, '0'),
    ('r03', '常量超出 INT 的范围（只警告）', 'warn', '    #i := 40000;@@\n', None, T_I, '40000'),
    ('f01', 'EXIT 不在循环里', 'err', '    IF "I1" THEN\n        EXIT;@@\n    END_IF;\n', None, T_I, 'EXIT'),
    ('f02', 'CASE 的选择量是 REAL', 'err', '    CASE #r OF@@\n        1: "Q1" := TRUE;\n    END_CASE;\n', None, T_I, 'CASE'),
]

for cid, what, want, main, extra, temp, kw in CASES:
    src = ob(main, temp)
    lines = src.split('\n')
    mark = next((i + 1 for i, s in enumerate(lines) if '@@' in s), None)
    begin = next(i + 1 for i, s in enumerate(lines) if s == 'BEGIN')
    files = {'tags.csv': TAGS_CSV, 'Sources/4_OB/Main.scl': src.replace('@@', '')}
    files.update(extra or {})
    r = sclio.import_files({p: t.encode('utf-8-sig') for p, t in files.items()}, IO)
    errs, warns = r['errors'], r['warnings']
    name = f'{cid} {what}'
    if want == 'ok':
        ok(name + '：不报错也不警告', not errs and not warns, (errs, warns))
        continue
    if want == 'warn':
        hit = [w for w in warns if kw in w.get('msg', '')]
        ok(name + '：不报错，有一条警告', not errs and len(hit) == 1, (errs, warns))
        got = hit[0] if hit else {}
    else:
        ok(name + '：只报一个错误', len(errs) == 1, errs)
        got = errs[0] if errs else {}
        ok(name + f'：提示里有“{kw}”', kw in got.get('msg', ''), got)
        ok(name + '：提示是一行', '\n' not in got.get('msg', '') and '\r' not in got.get('msg', ''), got)
    if mark is not None:
        want_line = mark if 'file' in got and not got.get('compile') else mark - begin
        ok(name + f'：报在第 {want_line} 行', got.get('line') == want_line, got)

passed = sum(1 for _, c in res if c)
print(f'{passed}/{len(res)} 通过')
sys.exit(0 if passed == len(res) else 1)
