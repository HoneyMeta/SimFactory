"""7.1 梯形图答案导出成西门子块文件（vfactory/plc/ladxml.py，离线）：python tests/ladxml_check.py [-v]

覆盖：所有核心场景的梯形图参考答案都能导出，导出的 XML 结构自洽（能解析、ID / UId 不重、连线两头都在、功能块输出都接了线、
组织块带启动信息成员、有 Namespace）；块文件的写法规则：
沿触点的能流输入叫 pre、沿存储位接 bit；NORM_X / SCALE_X 在 XML 里叫 Normalize / Scale_X，SrcType / DestType，引脚小写，
SCALE_X 的 MIN / MAX 和输出同类型；MOVE / 比较 / 算术不写版本号，定时器计数器写 1.0；串起来的盒子不关 ENO；转不了的块留 SCL 并写原因。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
from vfactory.plc import fb as FB  # noqa: E402
from vfactory.plc import ladxml  # noqa: E402
from vfactory.plc import project as P  # noqa: E402
import plc_golden as G  # noqa: E402

VERBOSE = '-v' in sys.argv
res = []
FLG = '{http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5}'


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    if VERBOSE or not cond:
        print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:400])


def has_ld(o):
    return any(P.internal_lang(b.get('lang') or '') == 'LD' for b in P.blocks_of(o))


def check_doc(xml):
    """一个块文件的结构问题列表（空 = 没问题）。"""
    bad = []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        return [f'parse: {e}']
    if root.find('Engineering') is None or root.find('Engineering').get('version') != 'V21':
        bad.append('Engineering version')
    blk = root[1] if len(root) > 1 else None
    al = blk.find('AttributeList') if blk is not None else None
    if al is None or al.find('Namespace') is None:
        bad.append('no Namespace')
    ids = [e.get('ID') for e in root.iter() if e.get('ID') is not None]
    if len(ids) != len(set(ids)):
        bad.append('duplicate ID')
    if blk is not None and blk.tag == 'SW.Blocks.OB':
        st_ = al.findtext('SecondaryType')
        need = {n for n, _ in ladxml.OB_INPUTS.get(st_, ())}
        got = {m.get('Name') for m in al.iter('{http://www.siemens.com/automation/Openness/SW/Interface/v5}Member')
               if m.get('Informative') == 'true'}
        if need - got:
            bad.append(f'OB {st_} missing {sorted(need - got)}')
    for net in root.iter(FLG + 'FlgNet'):
        parts = net.find(FLG + 'Parts')
        uids = [e.get('UId') for e in net.iter() if e.get('UId') is not None and e.tag not in (FLG + 'NameCon', FLG + 'IdentCon')]
        if len(uids) != len(set(uids)):
            bad.append('duplicate UId')
        owners = {e.get('UId'): e for e in parts}
        srcs = {(list(w)[0].get('UId'), list(w)[0].get('Name')) for w in net.iter(FLG + 'Wire') if list(w)[0].tag == FLG + 'NameCon'}
        for p in parts:                     # 汇合点 O 的每个输入都得有能流，O 的输出得有人接（梯级末尾的并联线圈不汇合）
            if p.get('Name') == 'O' and (p.get('UId'), 'out') not in srcs:
                bad.append('O join with nothing after it')
        wired = set()
        for w in net.iter(FLG + 'Wire'):
            for c in w:
                if c.tag in (FLG + 'NameCon', FLG + 'IdentCon') and c.get('UId') not in owners:
                    bad.append(f'wire to missing UId {c.get("UId")}')
                if c.tag == FLG + 'NameCon':
                    wired.add((c.get('UId'), c.get('Name')))
        for u, p in owners.items():
            nm = p.get('Name')
            if nm in ('PContact', 'NContact'):
                if (u, 'in') in wired or (u, 'pre') not in wired or (u, 'bit') not in wired:
                    bad.append(f'{nm} pins')
            if nm == 'Convert' and {t.text for t in p.iter(FLG + 'TemplateValue')} & {'Time', 'LTime', 'Byte', 'Word', 'DWord', 'LWord'}:
                bad.append('Convert with Time or a bit string (needs T_CONV / MOVE)')
            if nm in ('NORM_X', 'SCALE_X'):
                bad.append(f'Part {nm} (must be Normalize / Scale_X)')
            if nm in ('Normalize', 'Scale_X') and not {(u, x) for x in ('min', 'value', 'max', 'out')} <= wired:
                bad.append(f'{nm} pins')
            if nm in ladxml.FB_BOX:
                if p.get('Version') != '1.0':
                    bad.append(f'{nm} version')
                d = FB.FB_DEFS_S7.get(nm, {})
                for x in d.get('out', {}):          # 盒子的输出都要有连线（不用的接 OpenCon）；能流输出在梯级末尾可以空着
                    if (u, x) not in wired and x != d.get('pout') and (u, x) not in srcs:
                        bad.append(f'{nm} output {x} not wired')
            if nm in ('Move', 'Add', 'Sub', 'Mul', 'Div', 'Convert', 'Eq', 'Ne', 'Gt', 'Ge', 'Lt', 'Le', 'Normalize', 'Scale_X') and p.get('Version'):
                bad.append(f'{nm} has a version')
            if p.get('DisabledENO') == 'true' and (u, 'eno') in {(s.get('UId'), s.get('Name')) for w in net.iter(FLG + 'Wire')
                                                                for s in list(w)[:1] if s.tag == FLG + 'NameCon'}:
                bad.append(f'{nm} ENO disabled but used')
    return bad


# ============================================================ 所有核心梯形图参考答案
n_prog = n_xml = 0
problems = []
notes_all = []
seen = set()
for where, prog, pio in G._find_programs():
    o = P.normalize(prog if P.is_project(prog) else P.from_program(prog))
    if not has_ld(o):
        continue
    h = P.project_hash(o)
    if h in seen:
        continue
    seen.add(h)
    n_prog += 1
    try:
        files, notes = ladxml.export_files(prog, pio)
    except Exception as e:  # noqa: BLE001
        problems.append(f'{where}: {type(e).__name__}: {e}')
        continue
    notes_all += [f'{where}: {x}' for x in notes]
    for name, b in files.items():
        if name.endswith('.xml') and name.startswith('Sources/'):
            n_xml += 1
            for x in check_doc(b.decode('utf-8')):
                problems.append(f'{where} {name}: {x}')
ok(f'核心梯形图参考答案都能导出（{n_prog} 个程序，{n_xml} 个梯形图块文件）', n_prog >= 10 and n_xml >= n_prog and not any(': ' in p and 'Error' in p for p in problems),
   problems[:3])
ok('导出的块文件结构自洽（ID / UId 不重、连线两头都在、沿触点 pre / bit、Normalize / Scale_X、功能块输出接线、组织块启动信息）', not problems, problems[:5])
if VERBOSE or problems:
    print('\n'.join(problems))
if VERBOSE:
    for x in notes_all:
        print('  note', x)


# ============================================================ 单项
IO = [{'name': 'A', 'dir': 'in', 'addr': '%I0.0'}, {'name': 'B', 'dir': 'in', 'addr': '%I0.1'},
      {'name': 'Q1', 'dir': 'out', 'addr': '%Q0.0'}, {'name': 'AI', 'dir': 'in', 'type': 'INT', 'addr': '%IW64'},
      {'name': 'AQ', 'dir': 'out', 'type': 'INT', 'addr': '%QW64'}]


def lad(rungs, vars_=()):
    return {'format': 'vf-plc-project', 'version': 1, 'dialect': 'siemens', 'tags': [], 'udts': [], 'dbs': [],
            'blocks': [{'name': 'Main', 'kind': 'OB', 'number': 1, 'lang': 'LAD', 'vars': list(vars_), 'source': {'rungs': rungs}}]}


def main_xml(rungs, vars_=()):
    files, notes = ladxml.export_files(lad(rungs, vars_), IO)
    x = files.get('Sources/4_OB/Main.xml')
    return (x.decode('utf-8') if x else None), notes


x, _ = main_xml([{'elements': [{'t': 'P', 'var': '"A"'}, {'t': 'COIL', 'var': '"Q1"'}]}])
ok('上升沿触点：PContact，能流进 pre，沿存储位接 bit', x and '<Part Name="PContact"' in x and 'Name="pre"' in x and 'Name="bit"' in x
   and not check_doc(x), (x or '')[-1500:])
REAL = [{'name': 'n', 'type': 'Real', 'section': 'VAR_TEMP'}, {'name': 'r', 'type': 'Real', 'section': 'VAR_TEMP'}]
x, _ = main_xml([{'elements': [{'t': 'NORM_X', 'min': '0', 'value': '"AI"', 'max': '27648', 'out': '#n'},
                               {'t': 'SCALE_X', 'min': '0', 'value': '#n', 'max': '27648', 'out': '"AQ"'}]}], REAL)
ok('NORM_X / SCALE_X → Normalize / Scale_X，SrcType 是 VALUE 的类型、DestType 是输出的类型，引脚小写',
   x and re.search(r'Name="Normalize"[^>]*>\s*<TemplateValue Name="SrcType" Type="Type">Int</TemplateValue>\s*<TemplateValue Name="DestType" Type="Type">Real', x)
   and re.search(r'Name="Scale_X"[^>]*>\s*<TemplateValue Name="SrcType" Type="Type">Real</TemplateValue>\s*<TemplateValue Name="DestType" Type="Type">Int', x)
   and 'Name="MIN"' not in x and not check_doc(x), (x or '')[-2500:])
ok('NORM_X 接 SCALE_X：前一个盒子的 ENO 往后接，不能关 ENO', x and x.count('DisabledENO="true"') == 1, x and x.count('DisabledENO'))
x, _ = main_xml([{'elements': [{'t': 'NO', 'var': '"A"'}, {'par': [[{'t': 'COIL', 'var': '"Q1"'}], [{'t': 'SET', 'var': '"Q1"'}]]}]}])
ok('梯级末尾的并联线圈：不加汇合点 O（编程软件：不符合 LAD 规则），两个线圈接同一根能流线', x and 'Name="O"' not in x
   and re.search(r'<Wire UId="\d+"><NameCon UId="(\d+)" Name="out" /><NameCon UId="\d+" Name="in" /><NameCon UId="\d+" Name="in" /></Wire>', x)
   and not check_doc(x), (x or '')[-1500:])
x, _ = main_xml([{'elements': [{'par': [[{'t': 'NO', 'var': '"A"'}], [{'t': 'NO', 'var': '"B"'}]]}, {'t': 'COIL', 'var': '"Q1"'}]}])
ok('并联触点后面接线圈：建汇合点 O（Card 2）', x and '<Part Name="O"' in x and 'Name="in2"' in x and not check_doc(x), (x or '')[-1500:])
CV = [{'name': 'tm', 'type': 'Time', 'section': 'VAR_TEMP'}, {'name': 'di', 'type': 'DInt', 'section': 'VAR_TEMP'},
      {'name': 'w', 'type': 'Word', 'section': 'VAR_TEMP'}, {'name': 'by', 'type': 'Byte', 'section': 'VAR_TEMP'}]
x, _ = main_xml([{'elements': [{'t': 'CONV', 'in': '#tm', 'out': '#di', 'from': 'TIME', 'to': 'DINT'}, {'t': 'COIL', 'var': '"Q1"'}]}], CV)
ok('转换 Time → DInt：T_CONV（版本 1.2，引脚 IN / OUT，不关 ENO），ENO 往后接线圈；不用 CONVERT（编程软件不接受 Time）',
   x and '<Part Name="T_CONV" Version="1.2"' in x and 'Name="IN"' in x and 'Name="OUT"' in x and 'Name="Convert"' not in x
   and re.search(r'<NameCon UId="\d+" Name="eno" /><NameCon UId="\d+" Name="in" />', x) and not check_doc(x), (x or '')[-1500:])
x, _ = main_xml([{'elements': [{'t': 'CONV', 'in': '"AI"', 'out': '#w', 'from': 'INT', 'to': 'WORD'}]}], CV)
ok('转换 Int → Word：MOVE（同宽度，位模式不变；CONVERT 不接受 Word）', x and '<Part Name="Move"' in x and 'Name="Convert"' not in x
   and 'Name="out1"' in x and not check_doc(x), (x or '')[-1500:])
x, notes = main_xml([{'elements': [{'t': 'CONV', 'in': '"AI"', 'out': '#by', 'from': 'INT', 'to': 'BYTE'}]}], CV)
ok('转换 Int → Byte（宽度不同）：没有对应的梯形图指令，这个块留 SCL 并写原因', x is None and any('Byte' in n for n in notes), notes)
x, notes = main_xml([{'elements': [{'t': 'NO', 'var': '"A"'}, {'t': 'JMP', 'label': 'L1'}]}, {'label': 'L1', 'elements': [{'t': 'NO', 'var': '"B"'}, {'t': 'COIL', 'var': '"Q1"'}]}])
ok('转不了的块（跳转）留 SCL，并写原因', x is None and notes, notes)

# 7.1：PID_Compact 盒子留 SCL（块文件的写法还没确认）；循环中断 OB 的周期
PIDDB = [{'name': 'PID1', 'number': 1, 'kind': 'instance', 'of': 'PID_Compact'}]
RV = [{'name': 'y', 'type': 'Real', 'section': 'VAR_TEMP'}]


def ob_files(el, number=1, cycle=None):
    b = {'name': 'Cyc' if number != 1 else 'Main', 'kind': 'OB', 'number': number, 'lang': 'LAD', 'vars': RV, 'source': {'rungs': [{'elements': el}]}}
    if cycle:
        b['cycle_ms'] = cycle
    p = {'format': 'vf-plc-project', 'version': 1, 'dialect': 'siemens', 'tags': [{'name': 'SP', 'type': 'Real', 'addr': '%MD10'}], 'udts': [],
         'dbs': PIDDB, 'blocks': [b]}
    return ladxml.export_files(p, IO)


PIDEL = {'t': 'FB', 'fb': 'PID_Compact', 'inst': '"PID1"', 'in': {'Setpoint': '"SP"', 'Input': '#y'}, 'out': {'Output': '#y'}}
fs, notes = ob_files([{'t': 'NO', 'var': '"A"'}, PIDEL, {'t': 'COIL', 'var': '"Q1"'}])
ok('PID_Compact 盒子：这个块留 SCL 并写原因', 'Sources/4_OB/Main.xml' not in fs and any('PID_Compact' in n for n in notes)
   and any(k.endswith('Main.scl') for k in fs), (notes, sorted(fs)))
fs, notes = ob_files([{'t': 'NO', 'var': '"A"'}, {'t': 'MOVE', 'in': '"SP"', 'out': '#y'}], number=30, cycle=250)
x = (fs.get('Sources/4_OB/Cyc.xml') or b'').decode('utf-8')
ok('循环中断 OB30：SecondaryType CyclicInterrupt、编号不自动分配、CyclicTime = 周期 × 1000（微秒）',
   '<SecondaryType>CyclicInterrupt</SecondaryType>' in x and '<AutoNumber>false</AutoNumber>' in x and '<CyclicTime>250000</CyclicTime>' in x
   and '<Number>30</Number>' in x and not check_doc(x), (notes, x[:900]))
rd = fs['README.txt'].decode('utf-8-sig')
ok('梯形图版 README：块文件里的循环中断 OB 不列进“先手动建”那一步（同名 OB 已经有了，导入会冲突），写明自带编号和周期',
   'Cyc：OB30' not in rd and '先做这一步' not in rd and '不用先手动建：Cyc' in rd, rd[:1500])

# 7.1：梯形图版导出包（网页“导出梯形图版”、接口 export.zip?lad=1）
import io as _io  # noqa: E402
import json  # noqa: E402
import zipfile  # noqa: E402
from vfactory.plc import sclio  # noqa: E402
lp = None
for where, prog, pio in G._find_programs():
    if where.endswith('s20_food_pack.ld'):
        lp, lio = P.normalize(prog if P.is_project(prog) else P.from_program(prog)), pio
ok('找到 s20 食品线的梯形图答案（多个功能块、块里有定时器）', lp is not None)
if lp is not None:
    fs, notes = ladxml.export_files(lp, lio, 'S20')
    xs = sorted(k for k in fs if k.endswith('.xml'))
    man = json.loads(fs[sclio.MANIFEST].decode('utf-8'))
    ents = {e['path']: e for e in man['files']}
    ok('清单里块文件的路径是 .xml、哈希是 XML 的、标 simaticml；没有指向已经不在包里的 .scl',
       xs and all(x in ents and ents[x]['sha'] == sclio.text_sha(fs[x].decode('utf-8')) and ents[x].get('format') == 'simaticml' for x in xs)
       and all(e['path'] in fs for e in man['files']), (xs, sorted(ents)))
    rd = fs['README.txt'].decode('utf-8-sig')
    ok('README 开头说明梯形图版、列出块文件、写了“版本控制接口”导入；SCL 包里“梯形图块导出成 SCL”那句改掉了',
       fs['README.txt'][:3] == b'\xef\xbb\xbf' and rd.startswith('梯形图版') and all(x in rd for x in xs) and '版本控制接口' in rd
       and '西门子编程软件不能从文本导入梯形图' not in rd and '不能写成块文件的梯形图块导出成 SCL' in rd, rd[:900])
    z = zipfile.ZipFile(_io.BytesIO(ladxml.export_zip(lp, lio, 'S20')))
    ok('export_zip：zip 里的文件和 export_files 一样', sorted(z.namelist()) == sorted(fs), sorted(z.namelist()))
    r = sclio.import_files(fs, lio)
    ok('梯形图版导出包原样导回本软件：每个文件都按清单还原，项目哈希不变，没有关于块文件的警告',
       r['ok'] and r['exact'] and P.project_hash(r['project']) == P.project_hash(lp) and not any('.xml' in str(w.get('file')) for w in r['warnings']),
       (r.get('errors'), r.get('warnings'), [x for x in r['files'] if x['how'] != 'exact']))
    f2 = dict(fs)
    f2[xs[0]] = fs[xs[0]].replace(b'</Document>', b'<!-- edited --></Document>')
    r = sclio.import_files(f2, lio)
    ok('改过的块文件：跳过并提示在本软件里照着改（梯形图块生成不了 SCL 源文件），别的文件照常还原',
       any(w.get('file') == xs[0] and 'SCL' in w['msg'] for w in r['warnings']) and any(x['file'] == xs[0] and x['how'] == 'skipped' for x in r['files'])
       and sum(1 for x in r['files'] if x['how'] == 'exact') == len([k for k in fs if k.endswith(('.scl', '.db', '.udt', '.xml'))]) - 1,
       (r['warnings'], r['files']))
    other = dict(fs)
    other['Sources/plcopen.xml'] = b'<?xml version="1.0"?><project xmlns="http://www.plcopen.org/xml/tc6_0201"/>'
    r = sclio.import_files(other, lio)
    ok('包里别的 XML（不是块文件、清单里没有）：跳过，不提示', not any('plcopen' in str(w.get('file')) for w in r['warnings']), r['warnings'])

passed = sum(1 for _, c in res if c)
print(f'{passed}/{len(res)} 通过')
sys.exit(0 if passed == len(res) else 1)
