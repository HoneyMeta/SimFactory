"""Electron 客户端的图片资源：把 desktop/build/ 里美术给的文件拷到输出目录，缺的用 logo.png 和网页的插画生成。

    python make_placeholders.py <desktop/build> <logo.png> <输出目录> [标题]

标题（7.0.2，换品牌时）：启动画面和安装向导侧边图上的产品名，默认"智能仿真工厂"；侧边图太窄时在"工厂"后面换行。

文件（和美术约定的名字、尺寸）：icon.ico（多尺寸）、icon.png（256）、tray-16/32.png、tray-dark-16/32.png（深色任务栏用的浅色图标）、
splash.png（640×400 启动画面，可以给两倍的 1280×800）、installerSidebar.bmp（164×314，安装/卸载向导左侧）、installerHeader.bmp（150×57，向导右上角）。
打印每个文件是"美术"还是"占位"。
"""
import os
import shutil
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

src_dir, logo_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
TITLE = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4].strip() else '智能仿真工厂'
os.makedirs(out, exist_ok=True)
SUB = '工业数字孪生仿真平台'
INK, INK2 = (20, 34, 56), (92, 108, 134)
ART = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'web', 'public', 'brand')     # 网页的插画，里面没有标志和文字，换品牌也能用


def logo(size):
    im = Image.open(logo_path).convert('RGBA')
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    side = max(im.size)
    sq = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return sq.resize((size, size), Image.LANCZOS)


def font(px, bold=True):
    for f in ((r'C:\Windows\Fonts\msyhbd.ttc',) if bold else ()) + (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\simhei.ttf'):
        if os.path.exists(f):
            return ImageFont.truetype(f, px)
    return ImageFont.load_default()


def light_glyph(size):
    """深色任务栏用：logo 变成浅色剪影。"""
    im = logo(size)
    a = im.split()[3]
    w = Image.new('RGBA', im.size, (240, 240, 240, 255))
    w.putalpha(a)
    return w


def tint(size):
    """底色：左上冷白到右下淡蓝，和网页的桌面底色一致。"""
    w, h = size
    g = Image.linear_gradient('L').rotate(35, resample=Image.BICUBIC).crop((48, 48, 208, 208)).resize(size, Image.BICUBIC)
    return Image.composite(Image.new('RGB', (w, h), (222, 233, 249)), Image.new('RGB', (w, h), (250, 252, 255)), g)


def art(im, name, box, crop=None):
    """把网页里的插画（白底）叠到底色上；没有这张图就不画。box = 放在哪里（左上角和宽度），crop = 只取原图的一块（按比例）。"""
    f = os.path.join(ART, name)
    if not os.path.isfile(f):
        return
    a = Image.open(f).convert('RGBA')
    a = Image.alpha_composite(Image.new('RGBA', a.size, (255, 255, 255, 255)), a).convert('RGB')
    if crop:
        a = a.crop(tuple(int(v * (a.width, a.height)[i % 2]) for i, v in enumerate(crop)))
    x, y, w = box
    a = a.resize((w, round(a.height * w / a.width)), Image.LANCZOS)
    part = im.crop((x, y, x + a.width, y + a.height))
    im.paste(ImageChops.multiply(part, a), (x, y))


def splash(p):
    """两倍尺寸（1280×800），高分屏上不糊；splash.html 按 640×400 画。y≥310 留给状态文字和进度条。"""
    im = tint((1280, 800))
    art(im, 'welcome-hero@2x.webp', (346, 168, 916), (0.36, 0, 1, 1))
    d = ImageDraw.Draw(im)
    lg = logo(112)
    im.paste(lg, (80, 64), lg)
    d.text((216, 58), TITLE, font=font(54 if len(TITLE) <= 9 else 44), fill=INK)
    d.text((218, 134), SUB, font=font(27, bold=False), fill=INK2)
    im.save(p)


def sidebar(p):
    im = tint((656, 1256))                                # 四倍画完再缩小，字和图的边缘更干净
    lg = logo(232)
    im.paste(lg, (212, 90), lg)
    d = ImageDraw.Draw(im)
    lines = [TITLE] if len(TITLE) <= 7 else TITLE.split(' ', 1) if ' ' in TITLE else [TITLE[:6], TITLE[6:]]     # 164 像素宽：一行最多 7 个字
    art(im, 'login-bg.webp', (8, 470 + 70 * (len(lines) - 1), 640), (0, 0.24, 1, 0.93))
    f = font(76 if max(map(len, lines)) <= 7 else 64)
    for i, t in enumerate(lines):
        d.text((328, 390 + 92 * i), t, font=f, fill=INK, anchor='mm')
    im.resize((164, 314), Image.LANCZOS).save(p, format='BMP')


def header(p):
    im = Image.new('RGB', (150, 57), (255, 255, 255))
    lg = logo(44)
    im.paste(lg, (100, 6), lg)
    im.save(p, format='BMP')


def make(name, p):
    if name == 'icon.ico':
        logo(256).save(p, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)])
    elif name == 'icon.png':
        logo(256).save(p)
    elif name.startswith('tray-dark-'):
        light_glyph(int(name[10:12])).save(p)
    elif name.startswith('tray-'):
        logo(int(name[5:7])).save(p)
    elif name == 'splash.png':
        splash(p)
    elif name == 'installerSidebar.bmp':
        sidebar(p)
    elif name == 'installerHeader.bmp':
        header(p)


NAMES = ['icon.ico', 'icon.png', 'tray-16.png', 'tray-32.png', 'tray-dark-16.png', 'tray-dark-32.png', 'splash.png',
         'installerSidebar.bmp', 'installerHeader.bmp']
for n in NAMES:
    s, d = os.path.join(src_dir, n), os.path.join(out, n)
    if os.path.isfile(s):
        shutil.copyfile(s, d)
        print('美术', n)
    else:
        make(n, d)
        print('占位', n)
# 美术目录里的其他文件（以后加的）也一起拷过去
if os.path.isdir(src_dir):
    for n in os.listdir(src_dir):
        if n not in NAMES and os.path.isfile(os.path.join(src_dir, n)):
            shutil.copyfile(os.path.join(src_dir, n), os.path.join(out, n))
