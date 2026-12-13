"""7.0 纸质评分表：每张工单、每份作业 / 试卷都能打印带签字栏的评分表（A4，黑白，浏览器里直接打印）。

GET /api/teach/assignments/{aid}/scoresheet              空白评分表：评分项、配分印好，得分、扣分原因由老师现场填
    ?username=xx                                          这个学员的：取最好的一次提交（&sub= 指定哪一次），得分、扣分原因、改分和原因都印上
    ?all=1                                                全班每人一页（没交的印空白表，写上姓名学号）
评分项和配分用任务当前的权重（老师调过的就是调过的，rubric.py）。工单另印 ★ 否决项勾选栏；最后是学员、评分人、复核人签字栏。
"""
import html

from . import db
from .. import store
from ..i18n import _tr

def wo_req():
    """工单每一项怎么评（和 workorder.score_run 一致）。"""
    return {
        'diagnose': _tr('判断出故障点和原因：第一次就判对得满分，每多判错一次扣 1/5（最少留 1/5）'),
        'fix': _tr('用合适的方法排除故障：每做一次无效处理扣 2 分；没判断清楚就动手减半'),
        'safety': _tr('断电、挂牌、验电后再动手，试车前摘牌送电：每次违规扣一半；交单时没摘牌送电扣 1/4'),
        'test': _tr('故障排除以后试车一次合格'),
        'record': _tr('维修记录四栏（现象、原因、处理、预防）都写清楚占一半；原因、处理写到点子上各占 1/4'),
        'time': _tr('限时内满分，超时按比例扣，到 2 倍限时为 0'),
    }


CSS = """
@page { size: A4 portrait; margin: 14mm 14mm 12mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #000; background: #fff; font: 10.5pt/1.5 "SimSun", "Songti SC", "Noto Serif CJK SC", serif; }
.bar { position: sticky; top: 0; padding: 8px 14mm; background: #f3f4f6; border-bottom: 1px solid #d1d5db; font: 13px/1.4 sans-serif; }
.bar button { font-size: 14px; padding: 4px 16px; margin-right: 10px; }
.sheet { width: 182mm; margin: 6mm auto; }
.sheet + .sheet { page-break-before: always; break-before: page; }
h1 { font: bold 16pt/1.3 "SimHei", "Heiti SC", "Noto Sans CJK SC", sans-serif; text-align: center; margin: 0 0 3mm; }
.sub { text-align: center; margin-bottom: 3mm; }
table { width: 100%; border-collapse: collapse; }
td, th { border: 1px solid #000; padding: 1.6mm 2mm; vertical-align: top; }
th { font: bold 10.5pt/1.4 "SimHei", "Heiti SC", sans-serif; text-align: center; }
.meta td { height: 8mm; vertical-align: middle; }
.meta .k { width: 17mm; text-align: center; font-family: "SimHei", "Heiti SC", sans-serif; }
.items { margin-top: 3mm; }
.items td { height: 9mm; }
.c { text-align: center; }
.n { width: 9mm; }
.w { width: 14mm; }
.g { width: 16mm; }
.req { color: #000; font-size: 9.5pt; }
.tot td { font-family: "SimHei", "Heiti SC", sans-serif; }
.box { margin-top: 3mm; }
.box td { height: 9mm; vertical-align: middle; }
.veto { margin-top: 3mm; }
.veto td { vertical-align: middle; }
.cmt td { height: 20mm; }
.sign { margin-top: 5mm; }
.sign td { border: none; padding: 3mm 0 0; width: 33.3%; }
.line { display: inline-block; min-width: 30mm; border-bottom: 1px solid #000; }
.foot { margin-top: 4mm; font-size: 8.5pt; text-align: right; }
@media print { .bar { display: none; } .sheet { margin: 0 auto; } }
"""


def esc(v):
    return html.escape('' if v is None else str(v))


def num(v):
    if v is None:
        return ''
    f = float(v)
    return str(int(f)) if f.is_integer() else f'{f:g}'


def page(a, t, cls, rules, stu=None, sub=None, audit=None, wo=None):
    """一页评分表的 HTML。stu = {username, name}；sub = 提交记录（db 行）。"""
    pub = {}
    try:
        pub = t.public(True)
    except Exception:                                    # noqa: BLE001
        pass
    det = (db.jl(sub['details'], {}) or {}) if sub else {}
    rows = {d.get('key'): d for d in det.get('details') or [] if isinstance(d, dict)}
    rc = (db.jl(sub.get('rule_comments'), {}) or {}) if sub else {}
    kind = pub.get('kind_cn') or ''
    course = pub.get('course_name') or a.get('course') or ''
    out = [f'<section class="sheet"><h1>{esc(_tr("{t} 评分表", t=a["title"]))}</h1>']
    if wo:
        exam = wo.get('mode') == 'exam'
        out.append('<div class="sub">' + esc(_tr('工单：{t}；{m}；限时 {n} 分钟', t=wo.get('title') or '', m=_tr('考核') if exam else _tr('练习'),
                                                 n=wo.get('minutes') or 30)) + '</div>')
    sub_no = ''
    if sub:
        n = db.q('select count(*) n from submissions where assignment_id=? and username=? and id<=?', (a['id'], sub['username'], sub['id']), one=True)['n']
        sub_no = _tr('第 {n} 次', n=n)
    out.append('<table class="meta"><tr>'
               f'<td class="k">{esc(_tr("班级"))}</td><td>{esc(cls.get("name") if cls else "")}</td>'
               f'<td class="k">{esc(_tr("课程") if course else _tr("类型"))}</td><td>{esc(course or kind)}</td>'
               f'<td class="k">{esc(_tr("满分"))}</td><td class="c">100</td></tr><tr>'
               f'<td class="k">{esc(_tr("姓名"))}</td><td>{esc((stu or {}).get("name"))}</td>'
               f'<td class="k">{esc(_tr("学号"))}</td><td>{esc((stu or {}).get("username"))}</td>'
               f'<td class="k">{esc(_tr("提交"))}</td><td>{esc((sub["created"][:16] + "  " + sub_no) if sub else "")}</td></tr></table>')
    has_req = any(r.get('req') for r in rules)
    out.append('<table class="items"><tr>'
               f'<th class="n">{esc(_tr("序号"))}</th><th>{esc(_tr("评分项"))}</th>'
               + (f'<th>{esc(_tr("评分要求"))}</th>' if has_req else '')
               + f'<th class="w">{esc(_tr("配分"))}</th><th class="g">{esc(_tr("得分"))}</th><th>{esc(_tr("扣分原因 / 评语"))}</th></tr>')
    sw = sg = 0.0
    for i, r in enumerate(rules, 1):
        d = rows.get(r['key']) or {}
        w = float(d.get('weight', r['weight'])) if d else float(r['weight'])
        g = None
        if d:
            for k in ('score', 'points', 'pts'):
                if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool):
                    g = float(d[k])
                    break
            if g is None and d.get('kind') == 'wo':
                g = float(d.get('got') or 0)
        why = []
        if d and (d.get('ok') is False or (g is not None and g < w - 1e-6)) and d.get('text'):
            why.append(str(d['text']))
        if rc.get(r['key']):
            why.append(str(rc[r['key']]))
        sw += w
        sg += g or 0.0
        out.append(f'<tr><td class="c">{i}</td><td>{esc(r["label"])}</td>'
                   + (f'<td class="req">{esc(r.get("req"))}</td>' if has_req else '')
                   + f'<td class="c">{num(w)}</td><td class="c">{num(g) if sub else ""}</td><td class="req">{esc(_tr("；").join(why))}</td></tr>')
    out.append(f'<tr class="tot"><td></td><td>{esc(_tr("合计"))}</td>' + ('<td></td>' if has_req else '')
               + f'<td class="c">{num(sw)}</td><td class="c">{num(sg) if sub else ""}</td><td></td></tr></table>')
    if wo:
        from .workorder import VETO
        got = set(det.get('vetoes') or [])
        boxes = '&emsp;'.join(('☑ ' if v in got else '☐ ') + esc(v) for v in VETO.values())
        note = _tr('考核中出现任一项，整单 0 分') if wo.get('mode') == 'exam' else _tr('出现一次扣一半安全分')
        out.append(f'<table class="veto"><tr><td class="k" style="width:28mm">{esc(_tr("否决项（★）"))}</td><td>{boxes}<br>{esc(note)}</td></tr></table>')
    ov = sub.get('override_score') if sub else None
    why = ''
    if ov is not None:
        why = next((e['reason'] for e in audit or [] if e['kind'] in ('override', 'grade') and e.get('reason')), '')
    auto = sub.get('auto_score') if sub else None
    fin = (ov if ov is not None else auto) if sub else None
    out.append('<table class="box"><tr>'
               f'<td class="k" style="width:30mm">{esc(_tr("自动评分（百分制）"))}</td><td class="c" style="width:18mm">{num(auto)}</td>'
               f'<td class="k" style="width:20mm">{esc(_tr("老师改分"))}</td><td class="c" style="width:18mm">{num(ov)}</td>'
               f'<td class="k" style="width:20mm">{esc(_tr("最终成绩"))}</td><td class="c"><b>{num(fin)}</b></td></tr>'
               f'<tr><td class="k">{esc(_tr("改分原因"))}</td><td colspan="5">{esc(why)}</td></tr></table>')
    out.append(f'<table class="cmt box"><tr><td class="k" style="width:30mm;vertical-align:middle">{esc(_tr("总评"))}</td>'
               f'<td>{esc(sub.get("comment") if sub else "")}</td></tr></table>')
    day = esc(_tr('日期：'))
    sign = ''.join(f'<td>{esc(k)}<span class="line"></span>&emsp;{day}<span class="line" style="min-width:20mm"></span></td>'
                   for k in (_tr('学员签字：'), _tr('评分人签字：'), _tr('复核人签字：')))
    out.append(f'<table class="sign"><tr>{sign}</tr></table>')
    out.append(f'<div class="foot">{esc(_tr("打印于 {now}", now=store.now()[:16]))}</div></section>')
    return ''.join(out)


def document(title, pages):
    bar = (f'<div class="bar"><button onclick="window.print()">{esc(_tr("打印"))}</button>'
           f'{esc(_tr("共 {n} 页；打印时选 A4、纵向，不要页眉页脚", n=len(pages)))}</div>')
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{esc(title)}</title><style>{CSS}</style></head>'
            f'<body>{bar}{"".join(pages)}</body></html>')


def register(app, mgr):
    from fastapi import HTTPException, Request
    from fastapi.responses import HTMLResponse
    from .api import best_scores, need_assignment, need_task, need_teacher
    from .rubric import audit_rows, rules_of

    @app.get('/api/teach/assignments/{aid}/scoresheet')
    async def scoresheet(aid: int, request: Request, username: str = '', sub: int = 0, all: int = 0):  # noqa: A002
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        t = need_task(a)
        rules = rules_of(a)
        w = db.jl(a.get('rubric'), None) if isinstance(a.get('rubric'), str) else a.get('rubric')
        wo = None
        if getattr(t, 'kind', '') == 'workorder':
            wo = {'title': t.wo.get('title'), 'minutes': t.wo.get('minutes', 30), 'mode': getattr(t, 'mode', None)}
        req = wo_req() if wo else {}
        for r in rules:
            r['weight'] = float((w or {}).get(r['key'], r['weight0']))
            if r['key'] in req:
                r['req'] = req[r['key']]
        cls = db.q('select * from classes where id=?', (a['class_id'],), one=True)
        names = {r['username']: r['name'] for r in store.q('select username, name from users')}

        def one(un, sid=0):
            row = None
            if sid:
                row = db.q('select * from submissions where id=? and assignment_id=?', (sid, aid), one=True)
                if not row or row['username'] != un:
                    raise HTTPException(404, _tr('这个学员没有这次提交'))
            else:
                b = best_scores(aid).get(un)
                if b:
                    row = db.q('select * from submissions where id=?', (b['id'],), one=True)
                else:
                    row = db.q("select * from submissions where assignment_id=? and username=? and status!='error' order by id desc limit 1", (aid, un), one=True)
            aud = audit_rows(sid=row['id']) if row else []
            return page(a, t, cls, rules, {'username': un, 'name': names.get(un) or un}, row, aud, wo)

        if all:
            pages = [one(m) for m in db.members(a['class_id'])] or [page(a, t, cls, rules, wo=wo)]
        elif username:
            if username not in db.members(a['class_id']) and not db.q('select 1 from submissions where assignment_id=? and username=? limit 1', (aid, username), one=True):
                raise HTTPException(404, _tr('这个班没有这个学员'))
            pages = [one(username, sub)]
        else:
            pages = [page(a, t, cls, rules, wo=wo)]
        return HTMLResponse(document(_tr('{t} 评分表', t=a['title']), pages))
