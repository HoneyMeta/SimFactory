"""Global CSS that loads later must not hit elements of other components.

editor.css (loaded with the workbench) and the other global style sheets use short class names. A component elsewhere that uses the same name looks right until
that sheet is loaded, and then stays broken until the page is reloaded. Found in 7.0.5: once a student had opened the workbench, ".av { position: absolute }"
stretched the user avatar over the user name on every page, and ".split { position: absolute }" pushed the lesson page under the breadcrumbs.
This check lists each component whose own class also has such a global rule, with the properties the rule adds. Fix: give the component's class a pj- prefix.

    python tests/css_clash_check.py [more folders with .vue files]
"""
import glob
import os
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'web', 'src')
# properties that move, resize or repaint an element (inherited text properties are not worth a rename)
WATCH = re.compile(r'^(position|inset|top|left|right|bottom|display|grid-template.*|flex(-direction|-wrap)?|width|height|(min|max)-(width|height)|padding.*|margin.*|'
                   r'overflow.*|border(-top|-bottom|-left|-right|-radius)?|background(-color)?|transform|z-index|cursor|float|box-shadow|align-items|gap)$')
SHELL = ('style.css', 'design/', 'layout/', 'App.vue', 'components/AssistantDock.vue')        # loaded with the first page: what they do is seen everywhere, always
SHARED = ('vp-', 'hm-', 'pj-', 'plc-', 'el-', 'aid-', 'tour-')                       # prefixes of shared classes: meant to be used by other components
WORKBENCH = ('editor/', 'plc/', 'panels/')                                           # components that are only shown while editor.css is loaded ...
OUTSIDE = ('panels/teach/', 'panels/design/')                                        # ... except these, which pages use too
SHORT = {'padding': r'padding', 'margin': r'margin', 'border': r'border', 'background': r'background', 'overflow': r'overflow', 'flex': r'flex', 'inset': r'inset'}


def strip(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def rules(css):
    for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', strip(css)):
        props = {}
        for d in m.group(2).split(';'):
            if ':' in d:
                k, v = d.split(':', 1)
                props[k.strip()] = v.strip()
        for s in m.group(1).split(','):
            yield s.strip(), props


def styles(vue, scoped):
    return ''.join(b for a, b in re.findall(r'(?:^|\n)<style([^>]*)>(.*?)</style>', vue, flags=re.S) if ('scoped' in a) == scoped)


def template(vue):
    return re.split(r'\n<script', vue)[0]


def used_classes(tpl):
    """class name -> set of tag classes it is combined with (static class="…" only, plus names in :class objects / strings)"""
    out = set()
    for m in re.finditer(r'(?<![:\w-])class="([^"]*)"', tpl):
        out |= set(m.group(1).split())
    for m in re.finditer(r':class="([^"]*)"', tpl):
        out |= set(re.findall(r"[a-zA-Z][\w-]*", m.group(1)))
    return out


def main(extra=()):
    vues = [f for d in (SRC, *extra) for f in glob.glob(os.path.join(d, '**', '*.vue'), recursive=True)]
    text = {f: open(f, encoding='utf-8').read() for f in vues}
    glob_rules = {}                       # class -> [(file, props)]
    for f in glob.glob(os.path.join(SRC, '**', '*.css'), recursive=True):
        for s, p in rules(open(f, encoding='utf-8').read()):
            if re.fullmatch(r'\.[\w-]+', s):
                glob_rules.setdefault(s[1:], []).append((f, p))
    for f in vues:
        for s, p in rules(styles(text[f], False)):
            if re.fullmatch(r'\.[\w-]+', s):
                glob_rules.setdefault(s[1:], []).append((f, p))
    bad = []
    for c, rs in sorted(glob_rules.items()):                      # one name styled by two global sheets: the later one to load wins
        if c.startswith(SHARED):
            continue
        fs = sorted({os.path.relpath(f, SRC).replace('\\', '/') for f, p in rs if any(WATCH.match(k) for k in p)})
        if len({f.split('/')[0] if f.startswith('design/') else f for f in fs}) > 1 and not (fs[0].startswith('design/') and 'style.css' in fs):
            bad.append((' + '.join(fs), c, {'styled in': (f'{len(fs)} global sheets', fs[0])}))
    for f in vues:
        rel = os.path.relpath(f, SRC).replace('\\', '/')
        sc = styles(text[f], True)
        own = {}
        for s, p in rules(sc):
            for c in re.findall(r'\.([a-zA-Z][\w-]*)', s):
                own.setdefault(c, {})
            for c in re.findall(r'\.([a-zA-Z][\w-]*)(?=[^.\w-]*$|:{1,2}[\w-]+$)', s):      # the element the selector ends on
                own[c].update(p)
        used = used_classes(template(text[f]))
        for c in sorted(set(own) & used & set(glob_rules)):
            add = {}
            for src, p in glob_rules[c]:
                sr = os.path.relpath(src, SRC).replace('\\', '/')
                if src == f or sr.startswith(SHELL) or c.startswith(SHARED) or os.path.dirname(sr) == os.path.dirname(rel) != 'pages':
                    continue
                if sr.startswith('editor/') and rel.startswith(WORKBENCH) and not rel.startswith(OUTSIDE):
                    continue
                for k, v in p.items():
                    if WATCH.match(k) and k not in own[c] and not any(k.startswith(x) and x in own[c] for x in SHORT):
                        add[k] = (v, sr)
            if add:
                bad.append((rel, c, add))
    return bad


if __name__ == '__main__':
    bad = main(sys.argv[1:])
    for f, c, add in bad:
        print(f'{f}  .{c}  ' + '; '.join(f'{k}: {v}' for k, (v, _s) in add.items()) + '   <- ' + ', '.join(sorted({s for _v, s in add.values()})))
    print(f'{len(bad)} clashes')
    sys.exit(1 if bad else 0)
