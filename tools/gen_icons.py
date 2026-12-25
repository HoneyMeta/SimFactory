"""Build web/src/icons/index.ts: the icon set of the user interface (7.1).

    python tools/gen_icons.py <folder of @phosphor-icons/core>     # npm pack @phosphor-icons/core, unpacked

Pages use the icon names of @element-plus/icons-vue (`<Search />`, `icon: 'Cpu'`); vite resolves that package to the generated
module, so Element Plus itself draws the same set. Objects are duotone (outline + soft fill), arrows and marks are plain lines.
To add an icon: add its Element Plus name to ICONS below, run this script, commit both files. tests/icons_check.py finds names
that are used but not in the set.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'web', 'src', 'icons', 'index.ts')
D, R, B, F = 'duotone', 'regular', 'bold', 'fill'
ICONS = {
    # arrows and marks: plain lines
    'ArrowDown': ('caret-down', B), 'ArrowUp': ('caret-up', B), 'ArrowLeft': ('caret-left', B), 'ArrowRight': ('caret-right', B),
    'DArrowLeft': ('caret-double-left', B), 'DArrowRight': ('caret-double-right', B), 'DCaret': ('caret-up-down', B),
    'CaretRight': ('caret-right', F), 'CaretBottom': ('caret-down', F), 'CaretTop': ('caret-up', F), 'CaretLeft': ('caret-left', F),
    'Back': ('arrow-left', B), 'Right': ('arrow-right', B), 'Top': ('arrow-up', B), 'Bottom': ('arrow-down', B), 'TopRight': ('arrow-up-right', B),
    'Plus': ('plus', B), 'Minus': ('minus', B), 'Close': ('x', B), 'Check': ('check', B), 'Select': ('check', B), 'Finished': ('checks', B),
    'More': ('dots-three-vertical', B), 'MoreFilled': ('dots-three', B), 'Search': ('magnifying-glass', B), 'Loading': ('circle-notch', B),
    'Refresh': ('arrows-clockwise', R), 'RefreshLeft': ('arrow-counter-clockwise', B), 'RefreshRight': ('arrow-clockwise', B), 'Sort': ('arrows-down-up', B),
    'SortUp': ('sort-ascending', R), 'SortDown': ('sort-descending', R), 'Switch': ('swap', R), 'FullScreen': ('corners-out', B), 'Rank': ('arrows-out-cardinal', B),
    'ScaleToOriginal': ('frame-corners', R), 'Fold': ('sidebar-simple', D), 'Expand': ('sidebar-simple', D), 'ZoomIn': ('magnifying-glass-plus', R), 'ZoomOut': ('magnifying-glass-minus', R),
    'Download': ('download-simple', B), 'Upload': ('upload-simple', B), 'Link': ('link-simple', B), 'Paperclip': ('paperclip', R), 'SwitchButton': ('power', B),
    'Aim': ('crosshair-simple', R), 'Crop': ('selection', R), 'Scissor': ('scissors', R), 'Male': ('gender-male', R), 'Female': ('gender-female', R),
    # states: solid
    'CircleCheckFilled': ('check-circle', F), 'SuccessFilled': ('check-circle', F), 'CircleCloseFilled': ('x-circle', F), 'WarningFilled': ('warning-circle', F),
    'InfoFilled': ('info', F), 'QuestionFilled': ('question', D), 'StarFilled': ('star', F), 'Avatar': ('user', F), 'HomeFilled': ('house', D), 'PictureFilled': ('image', D),
    # objects: duotone
    'CircleCheck': ('check-circle', D), 'CircleClose': ('x-circle', D), 'CirclePlus': ('plus-circle', D), 'Warning': ('warning', D), 'Failed': ('warning-octagon', D), 'Star': ('star', D),
    'Delete': ('trash', D), 'Edit': ('note-pencil', D), 'EditPen': ('pencil-simple', D), 'CopyDocument': ('copy', D), 'View': ('eye', D), 'Hide': ('eye-slash', D),
    'Lock': ('lock-simple', D), 'Key': ('key', D), 'Bell': ('bell', D), 'Clock': ('clock', D), 'Timer': ('timer', D), 'Calendar': ('calendar-blank', D), 'Filter': ('funnel', D),
    'User': ('user', D), 'School': ('graduation-cap', D), 'Reading': ('book-open', D), 'Collection': ('books', D), 'Notebook': ('notebook', D), 'Document': ('file-text', D),
    'DocumentChecked': ('clipboard-text', D), 'Files': ('files', D), 'FolderOpened': ('folder-open', D), 'Tickets': ('list-checks', D), 'Ticket': ('ticket', D), 'Memo': ('note', D),
    'List': ('list-bullets', D), 'Postcard': ('identification-card', D), 'Medal': ('medal', D), 'Briefcase': ('briefcase', D), 'Flag': ('flag', D),
    'OfficeBuilding': ('factory', D), 'House': ('warehouse', D), 'Grid': ('squares-four', D), 'Box': ('package', D), 'Goods': ('bag', D), 'Van': ('truck', D),
    'Cpu': ('cpu', D), 'Monitor': ('monitor', D), 'Connection': ('plugs-connected', D), 'Share': ('share-network', D), 'Operation': ('sliders-horizontal', D), 'SetUp': ('sliders', D),
    'Setting': ('gear-six', D), 'Tools': ('wrench', D), 'Lightning': ('lightning', D), 'Odometer': ('gauge', D), 'HotWater': ('fire', D), 'Pouring': ('drop-half-bottom', D), 'Sunny': ('sun-dim', D),
    'MostlyCloudy': ('cloud', D), 'Coffee': ('coffee', D), 'Guide': ('signpost', D), 'Location': ('map-pin', D), 'Position': ('navigation-arrow', D), 'Pointer': ('cursor-click', D),
    'Promotion': ('paper-plane-tilt', D), 'Present': ('gift', D), 'MagicStick': ('magic-wand', D), 'Opportunity': ('lightbulb', D), 'Help': ('lifebuoy', D), 'Service': ('headset', D),
    'Phone': ('phone', D), 'Message': ('envelope-simple', D), 'Comment': ('chat-text', D), 'ChatDotRound': ('chat-circle-dots', D), 'Picture': ('image', D), 'Camera': ('camera', D),
    'Film': ('film-strip', D), 'Printer': ('printer', D), 'VideoPlay': ('play', D), 'VideoPause': ('pause', D),
    # equipment library (own names, not in Element Plus)
    'Incoming': ('sign-in', D), 'Outgoing': ('sign-out', D), 'Batch': ('hourglass-medium', D), 'Stack': ('stack', D), 'Inspect': ('scan', D), 'Assemble': ('puzzle-piece', D),
    'Split': ('arrows-split', D), 'Crew': ('hard-hat', D), 'Cube': ('cube', D), 'Snowflake': ('snowflake', D), 'Fan': ('fan', D), 'Gateway': ('broadcast', D), 'Network': ('hard-drives', D),
    'Mirror': ('binoculars', D), 'Warehouse': ('warehouse', D), 'Lamp': ('lightbulb-filament', D), 'Forklift': ('truck', D),
    'DataLine': ('presentation-chart', D), 'DataAnalysis': ('chart-line-up', D), 'DataBoard': ('presentation', D), 'Histogram': ('chart-bar', D), 'TrendCharts': ('trend-up', D),
}


# Own drawings on the same 256 grid: 16-unit round strokes + soft fill
OWN = {
    'Robot': ('M48 216h72M84 216v-40M84 176a20 20 0 1 1 0-40 20 20 0 0 1 0 40M94 139l38-59M150 72a16 16 0 1 1-32 0 16 16 0 0 1 32 0M148 80l44 28M192 108v28M168 160v-24h48v24', 'M84 136a20 20 0 1 1 0 40 20 20 0 0 1 0-40M134 56a16 16 0 1 1 0 32 16 16 0 0 1 0-32M52 184h64v32H52z'),
    'Conveyor': ('M52 136h152a28 28 0 0 1 0 56H52a28 28 0 0 1 0-56M92 136V72h72v64M116 72v20h24V72M56 164h.1M104 164h.1M152 164h.1M200 164h.1', 'M92 72h72v64H92zM52 136h152a28 28 0 0 1 0 56H52a28 28 0 0 1 0-56'),
    'Machine': ('M40 48h176a8 8 0 0 1 8 8v136H32V56a8 8 0 0 1 8-8M56 80h84v80H56zM168 80h32v32h-32zM168 136h32M168 160h32M98 80v28M84 140h28M56 192v16M200 192v16', 'M56 80h84v80H56zM168 80h32v32h-32z'),
    'Agv': ('M40 120h160l24 24v40H32v-56a8 8 0 0 1 8-8M72 120V72h88v48M108 72v20M84 184a16 16 0 1 1-32 0 16 16 0 0 1 32 0M204 184a16 16 0 1 1-32 0 16 16 0 0 1 32 0M200 144h16', 'M72 72h88v48H72zM40 120h160l24 24v40H32v-64z'),
    'Furnace': ('M40 72h176M56 72l12 128a12 12 0 0 0 12 11h96a12 12 0 0 0 12-11l12-128M108 176c0-26 28-30 20-68 26 14 32 36 32 52a26 26 0 0 1-52 16M96 40v8M128 32v16M160 40v8', 'M56 72h144l-12 128a12 12 0 0 1-12 11H80a12 12 0 0 1-12-11z'),
    'Ladle': ('M64 112h120l-12 88a12 12 0 0 1-12 10H88a12 12 0 0 1-12-10zM184 112l24-12M80 112V88a44 44 0 0 1 88 0v24M124 44V24M72 152h104', 'M64 112h120l-12 88a12 12 0 0 1-12 10H88a12 12 0 0 1-12-10z'),
    'Sand': ('M40 48h176l-64 80v40h-48v-40zM128 192h.1M108 216h.1M148 216h.1', 'M40 48h176l-64 80v40h-48v-40z'),
    'Mold': ('M40 56h64v144H40zM152 56h64v144h-64zM104 104a24 24 0 0 0 0 48M152 104a24 24 0 0 1 0 48M116 40h24', 'M40 56h64v144H40zM152 56h64v144h-64z'),
    'Rack': ('M40 32v192M216 32v192M40 88h176M40 144h176M40 200h176M64 56h40v32H64zM136 56h40v32h-40zM96 112h40v32H96zM152 168h40v32h-40zM64 168h40v32H64z', 'M64 56h40v32H64zM136 56h40v32h-40zM96 112h40v32H96zM152 168h40v32h-40zM64 168h40v32H64z'),
    'PlcRack': ('M32 56h192v144H32zM104 56v144M164 56v144M56 88h24M56 112h24M128 88h.1M140 88h.1M128 112h.1M140 112h.1M188 88h.1M200 88h.1M188 112h.1M200 112h.1M128 160h12M188 160h12M56 160h24M24 224h208', 'M32 56h72v144H32z'),
    'Deburr': ('M128 88a40 40 0 1 1 0 80 40 40 0 0 1 0-80M128 56v32M128 168v32M56 128h32M168 128h32M77 77l23 23M156 156l23 23M179 77l-23 23M100 156l-23 23', 'M128 88a40 40 0 1 1 0 80 40 40 0 0 1 0-80'),
}


def body(src, name, weight):
    f = name if weight == R else f'{name}-{weight}'
    p = os.path.join(src, 'assets', weight, f + '.svg')
    t = open(p, encoding='utf-8').read()
    m = re.fullmatch(r'<svg [^>]*>(.*)</svg>\s*', t, re.S)
    if not m:
        sys.exit('unexpected SVG: ' + p)
    paths = re.findall(r'<path d="([^"]+)"( opacity="0\.2")?/>', m.group(1))
    if ''.join(f'<path d="{d}"{o}/>' for d, o in paths) != m.group(1):
        sys.exit(f'unexpected SVG content: {p}: {m.group(1)[:200]}')
    soft = [d for d, o in paths if o]
    line = [d for d, o in paths if not o]
    return ' '.join(line), ' '.join(soft)


def main(src):
    out = ['// Generated by tools/gen_icons.py from Phosphor Icons (MIT, see THIRD-PARTY-NOTICES.md). Do not edit.',
           '// Same names as @element-plus/icons-vue; vite.config.ts resolves that package to this file.',
           "import { h, type FunctionalComponent } from 'vue';",
           "/** d = outline, s = soft fill of the duotone icons */",
           'const i = (name: string, d: string, s = \'\'): FunctionalComponent => Object.assign(',
           "  () => h('svg', { viewBox: '0 0 256 256', xmlns: 'http://www.w3.org/2000/svg', fill: 'currentColor' }, s ? [h('path', { d: s, opacity: .2 }), h('path', { d })] : [h('path', { d })]), { displayName: name, props: [] as string[] });", '']
    for n, (p, w) in sorted(ICONS.items()):
        d, s = body(src, p, w)
        out.append(f"export const {n} = /*#__PURE__*/ i('{n}', '{d}'" + (f", '{s}'" if s else '') + ');')
    out.append("const o = (name: string, d: string, s: string): FunctionalComponent => Object.assign(")
    out.append("  () => h('svg', { viewBox: '0 0 256 256', xmlns: 'http://www.w3.org/2000/svg' }, [h('path', { d: s, fill: 'currentColor', opacity: .2 }), h('path', { d, fill: 'none', stroke: 'currentColor', 'stroke-width': 16, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })]), { displayName: name, props: [] as string[] });")
    for n, (d, s) in sorted(OWN.items()):
        out.append(f"export const {n} = /*#__PURE__*/ o('{n}', '{d}', '{s}');")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(out) + '\n')
    print(len(ICONS) + len(OWN), 'icons,', os.path.getsize(OUT), 'bytes ->', OUT)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
