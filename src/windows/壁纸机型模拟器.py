# -*- coding: utf-8 -*-
"""壁纸机型模拟器 —— 把 402×874 的 iOS 锁屏预览图（或 .tendies / .tendiex 包渲染出的帧）
按各 iPhone 机型画布等比铺满(裁切)并叠加模拟锁屏界面，看看在不同机型上的显示效果。
"""
import io
import math
import os
import re
import sys
import time
import hmac
import struct
import hashlib
import zlib
import ctypes
import xml.etree.ElementTree as ET
import zipfile
import glob
import datetime
import queue
import threading

_FAES = _FAESCounter = _FPBKDF2 = _FHMAC = _FSHA1 = None
_HAVE_FAES = None


def _ensure_faes():
    """只在真正打开 .tendiex 时才加载 PyCryptodome，避免拖慢程序启动。"""
    global _FAES, _FAESCounter, _FPBKDF2, _FHMAC, _FSHA1, _HAVE_FAES
    if _HAVE_FAES is not None:
        return _HAVE_FAES
    try:
        from Crypto.Cipher import AES as _AES
        from Crypto.Util import Counter as _Counter
        from Crypto.Protocol.KDF import PBKDF2 as _PBKDF2
        from Crypto.Hash import HMAC as _HMAC, SHA1 as _SHA1
        _FAES, _FAESCounter, _FPBKDF2, _FHMAC, _FSHA1 = _AES, _Counter, _PBKDF2, _HMAC, _SHA1
        _HAVE_FAES = True
    except Exception:
        _HAVE_FAES = False
    return _HAVE_FAES

from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter


APP_TITLE = '壁纸机型模拟器'

# ---------------------------------------------------------------- 运行日志（排查闪退用）
_APP_LOG_LOCK = threading.Lock()
_APP_LOG_FH = None
APP_LOG_PATH = ''


def _resolve_app_log_path():
    try:
        if sys.platform.startswith('win'):
            base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
            d = os.path.join(base, '壁纸机型模拟器', 'logs')
        elif sys.platform == 'darwin':
            d = os.path.join(os.path.expanduser('~/Library/Logs'), '壁纸机型模拟器')
        else:
            d = os.path.join(os.path.expanduser('~'), '.local', 'state', '壁纸机型模拟器')
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, 'app.log')
        try:
            if os.path.exists(p) and os.path.getsize(p) > 2 * 1024 * 1024:
                old = p + '.1'
                try:
                    os.remove(old)
                except OSError:
                    pass
                os.replace(p, old)
        except Exception:
            pass
        return p
    except Exception:
        try:
            return os.path.join(os.path.expanduser('~'), '壁纸机型模拟器_app.log')
        except Exception:
            return ''


def _log(msg):
    """把运行信息追加写入日志文件；任何日志异常都不能影响程序本身。"""
    global _APP_LOG_FH
    try:
        line = '%s [%s] %s\n' % (
            datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
            threading.current_thread().name, msg)
        with _APP_LOG_LOCK:
            if _APP_LOG_FH is not None:
                try:
                    _APP_LOG_FH.write(line)
                    _APP_LOG_FH.flush()
                    return
                except Exception:
                    pass
            if APP_LOG_PATH:
                with open(APP_LOG_PATH, 'a', encoding='utf-8') as f:
                    f.write(line)
    except Exception:
        pass


def _init_app_log():
    global _APP_LOG_FH, APP_LOG_PATH
    APP_LOG_PATH = _resolve_app_log_path()
    if not APP_LOG_PATH:
        return
    try:
        _APP_LOG_FH = open(APP_LOG_PATH, 'a', encoding='utf-8', buffering=1)
    except Exception:
        _APP_LOG_FH = None
    try:
        import faulthandler as _fault
        _fault.enable(file=_APP_LOG_FH if _APP_LOG_FH is not None else open(APP_LOG_PATH, 'a', encoding='utf-8'), all_threads=True)
    except Exception:
        pass

    def _excepthook(et, ev, tb):
        try:
            import traceback as _tb
            _log('未捕获异常:\n' + ''.join(_tb.format_exception(et, ev, tb)))
        except Exception:
            pass

    def _thread_excepthook(args):
        try:
            import traceback as _tb
            _log('线程 %s 未捕获异常:\n%s' % (
                getattr(args.thread, 'name', '?'),
                ''.join(_tb.format_exception(args.exc_type, args.exc_value, args.exc_traceback))))
        except Exception:
            pass

    sys.excepthook = _excepthook
    try:
        threading.excepthook = _thread_excepthook
    except Exception:
        pass
    _log('===== 启动 %s | frozen=%s | py=%s | exe=%s | log=%s =====' % (
        APP_TITLE, getattr(sys, 'frozen', False), sys.version.split()[0],
        sys.executable, APP_LOG_PATH))


def _tk_exc_hook(exc, val, tb):
    try:
        import traceback as _tb
        _log('Tk 回调异常:\n' + ''.join(_tb.format_exception(exc, val, tb)))
    except Exception:
        pass


_init_app_log()

F_BOLD = r'C:\Windows\Fonts\seguisb.ttf'
F_CN = r'C:\Windows\Fonts\msyh.ttc'
F_CNB = r'C:\Windows\Fonts\msyhbd.ttc'

# (名称, 宽pt, 高pt, @x, 顶部形态)
IPHONE_DEVICES = [
    ('iPhone 18 Pro Max (6.9″)', 440, 956, 3, 'island_small'),
    ('iPhone 18 Pro (6.3″)', 402, 874, 3, 'island_small'),
    ('iPhone Duo 外屏 (5.4″)', 466, 678, 3, 'duo_outer'),
    ('iPhone Duo 内屏 (7.6″)', 669, 951, 3, 'duo_inner'),
    ('iPhone 17 Pro Max (6.9″)', 440, 956, 3, 'island'),
    ('iPhone 17 Pro (6.3″)', 402, 874, 3, 'island'),
    ('iPhone 17 (6.3″)', 402, 874, 3, 'island'),
    ('iPhone Air (6.5″)', 420, 912, 3, 'island'),
    ('iPhone 17e (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 16 Pro Max (6.9″)', 440, 956, 3, 'island'),
    ('iPhone 16 Pro (6.3″)', 402, 874, 3, 'island'),
    ('iPhone 16 Plus (6.7″)', 430, 932, 3, 'island'),
    ('iPhone 16 (6.1″)', 393, 852, 3, 'island'),
    ('iPhone 16e (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 15 Pro Max (6.7″)', 430, 932, 3, 'island'),
    ('iPhone 15 Plus (6.7″)', 430, 932, 3, 'island'),
    ('iPhone 15 Pro (6.1″)', 393, 852, 3, 'island'),
    ('iPhone 15 (6.1″)', 393, 852, 3, 'island'),
    ('iPhone 14 Pro Max (6.7″)', 430, 932, 3, 'island'),
    ('iPhone 14 Pro (6.1″)', 393, 852, 3, 'island'),
    ('iPhone 14 Plus (6.7″)', 428, 926, 3, 'notch'),
    ('iPhone 14 (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 13 Pro Max (6.7″)', 428, 926, 3, 'notch'),
    ('iPhone 13 Pro (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 13 (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 13 mini (5.4″)', 375, 812, 3, 'notch'),
    ('iPhone 12 Pro Max (6.7″)', 428, 926, 3, 'notch'),
    ('iPhone 12 Pro (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 12 (6.1″)', 390, 844, 3, 'notch'),
    ('iPhone 12 mini (5.4″)', 375, 812, 3, 'notch'),
    ('iPhone 11 Pro Max (6.5″)', 414, 896, 3, 'notch'),
    ('iPhone 11 Pro (5.8″)', 375, 812, 3, 'notch'),
    ('iPhone 11 (6.1″)', 414, 896, 2, 'notch'),
    ('iPhone XS Max (6.5″)', 414, 896, 3, 'notch'),
    ('iPhone XS (5.8″)', 375, 812, 3, 'notch'),
    ('iPhone XR (6.1″)', 414, 896, 2, 'notch'),
    ('iPhone SE (第 2 代, 4.7″)', 375, 667, 2, 'se'),
    ('iPhone SE (第 3 代, 4.7″)', 375, 667, 2, 'se'),
]

IPAD_DEVICES = [
    ('iPad Pro 13″ (M5)', 1032, 1376, 2, 'ipad'),
    ('iPad Pro 11″ (M5)', 834, 1210, 2, 'ipad'),
    ('iPad Pro 13″ (M4)', 1032, 1376, 2, 'ipad'),
    ('iPad Pro 11″ (M4)', 834, 1210, 2, 'ipad'),
    ('iPad Pro 12.9″ (M2)', 1024, 1366, 2, 'ipad'),
    ('iPad Pro 11″ (M2)', 834, 1194, 2, 'ipad'),
    ('iPad Pro 12.9″ (M1)', 1024, 1366, 2, 'ipad'),
    ('iPad Pro 11″ (M1)', 834, 1194, 2, 'ipad'),
    ('iPad Pro 12.9″ (第 4 代)', 1024, 1366, 2, 'ipad'),
    ('iPad Pro 11″ (第 2 代)', 834, 1194, 2, 'ipad'),
    ('iPad Pro 12.9″ (第 3 代)', 1024, 1366, 2, 'ipad'),
    ('iPad Pro 11″ (第 1 代)', 834, 1194, 2, 'ipad'),
    ('iPad Air 13″ (M4)', 1024, 1366, 2, 'ipad'),
    ('iPad Air 11″ (M4)', 820, 1180, 2, 'ipad'),
    ('iPad Air 13″ (M3)', 1024, 1366, 2, 'ipad'),
    ('iPad Air 11″ (M3)', 820, 1180, 2, 'ipad'),
    ('iPad Air 13″ (M2)', 1024, 1366, 2, 'ipad'),
    ('iPad Air 11″ (M2)', 820, 1180, 2, 'ipad'),
    ('iPad Air (第 5 代)', 820, 1180, 2, 'ipad'),
    ('iPad Air (第 4 代)', 820, 1180, 2, 'ipad'),
    ('iPad Air (第 3 代)', 834, 1112, 2, 'ipad'),
    ('iPad (A16)', 820, 1180, 2, 'ipad'),
    ('iPad (第 10 代)', 820, 1180, 2, 'ipad'),
    ('iPad (第 9 代)', 810, 1080, 2, 'ipad'),
    ('iPad (第 8 代)', 810, 1080, 2, 'ipad'),
    ('iPad (第 7 代)', 810, 1080, 2, 'ipad'),
    ('iPad mini (A20 Pro)', 756, 1158, 2, 'ipad'),
    ('iPad mini (A17 Pro)', 744, 1133, 2, 'ipad'),
    ('iPad mini (第 6 代)', 744, 1133, 2, 'ipad'),
    ('iPad mini (第 5 代)', 768, 1024, 2, 'ipad'),
]

DEVICES = IPHONE_DEVICES + IPAD_DEVICES


def corner_radius(W, top, H=None):
    """按设备类型返回屏幕圆角半径（pt）。iPad 圆角比 iPhone 小很多。"""
    u = min(W, H) if H else W
    if top == 'ipad':
        return max(6, round(u * 0.022))
    if top == 'se':
        return round(u * 0.02)
    if top == 'duo_outer':
        # 外屏是 D 型屏：铰链侧直角，外侧大圆角
        return max(10, round(u * 0.095))
    if top == 'duo_inner':
        return max(10, round(u * 0.060))
    return round(u * 0.135)


def device_mask(size, top, radius):
    """按机型生成屏幕 alpha 遮罩（4× 超采样抗锯齿，圆角边缘不再有锯齿）。duo_outer 左边缘直角、右边缘圆角。"""
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    ss = 4
    W2, H2 = w * ss, h * ss
    mask2 = Image.new('L', (W2, H2), 0)
    d = ImageDraw.Draw(mask2)
    r = max(0, int(round(radius))) * ss
    r = min(r, W2 // 2, H2 // 2)
    if top == 'duo_outer':
        # 左侧圆角放到画布外，形成左边直角、右边圆角的 D 型外屏
        d.rounded_rectangle([-r * 2 - 2 * ss, 0, W2 - 1, H2 - 1], radius=max(1, r), fill=255)
    elif r > 0:
        d.rounded_rectangle([0, 0, W2 - 1, H2 - 1], radius=max(1, r), fill=255)
    else:
        d.rectangle([0, 0, W2 - 1, H2 - 1], fill=255)
    if ss == 1:
        return mask2
    return mask2.resize((w, h), Image.LANCZOS)


def effective_device(dev, orient='portrait'):
    """把 iPad / iPhone Duo 内屏按当前横竖屏选择换算为实际渲染设备。"""
    name, W, H, sc, top = dev
    if orient == 'landscape' and top in ('ipad', 'duo_inner'):
        return (name + ' · 横屏', H, W, sc, top)
    return dev



# ---------------- 锁屏 UI 字体（Windows：优先本机安装的苹方，找不到用 Noto Sans SC / 微软雅黑）
_UI_FONT_CACHE = {}
_UI_FONT_DIRS = None
_UI_FONT_FILES = None
_PINGFANG_PATH = None


def _win_font_scan():
    """扫描 Windows 系统字体目录，返回 {小写文件名: 绝对路径}。"""
    global _UI_FONT_DIRS, _UI_FONT_FILES, _PINGFANG_PATH
    if _UI_FONT_FILES is not None:
        return _UI_FONT_FILES
    dirs = [r'C:\Windows\Fonts']
    try:
        lad = os.environ.get('LOCALAPPDATA', '')
        if lad:
            dirs.append(os.path.join(lad, 'Microsoft', 'Windows', 'Fonts'))
    except Exception:
        pass
    files = {}
    for d in dirs:
        try:
            for fn in os.listdir(d):
                fp = os.path.join(d, fn)
                if os.path.isfile(fp) and fn.lower().endswith(('.ttf', '.ttc', '.otf')):
                    files.setdefault(fn.lower(), fp)
        except Exception:
            pass
    _UI_FONT_DIRS = dirs
    _UI_FONT_FILES = files
    for low, fp in files.items():
        if low.startswith('pingfang') and low.endswith(('.ttf', '.ttc', '.otf')):
            _PINGFANG_PATH = fp
            break
    return files


def _win_font_pick(weight):
    """按字重挑字体文件：Bold/Medium/Regular 的 Noto Sans SC 优先，然后微软雅黑粗体/常规。"""
    files = _win_font_scan()
    groups = {
        'semibold': ['noto sans sc medium (truetype).otf', 'notosanssc-medium.otf', 'notosanssc-medium.ttf',
                     'noto sans sc bold (truetype).otf', 'notosanssc-bold.otf', 'notosanssc-bold.ttf',
                     'sourcehansanssc-bold.otf', 'sourcehansanscn-bold.otf'],
        'medium': ['noto sans sc medium (truetype).otf', 'notosanssc-medium.otf', 'notosanssc-medium.ttf',
                   'noto sans sc bold (truetype).otf', 'notosanssc-bold.otf'],
        'regular': ['noto sans sc (truetype).otf', 'notosanssc-regular.otf', 'notosanssc-regular.ttf',
                    'noto sans sc medium (truetype).otf', 'notosanssc-vf.ttf'],
    }
    for name in groups.get(weight, groups['semibold']):
        fp = files.get(name.lower())
        if fp:
            return fp
    # 模糊匹配 Noto 简体
    for low, fp in files.items():
        if 'noto' in low and 'sc' in low and low.endswith(('.otf', '.ttf', '.ttc')):
            if weight in ('semibold', 'medium') and ('bold' in low or 'medium' in low or 'vf' in low):
                return fp
            if weight == 'regular' and ('regular' in low or 'medium' in low or '(truetype)' in low or 'vf' in low):
                return fp
    if weight in ('semibold', 'medium'):
        return files.get('msyhbd.ttc') or files.get('msyh.ttc') or F_CNB
    return files.get('msyh.ttc') or F_CN


def _truetype_ui(path, size, weight='semibold'):
    """加载 UI 字体：支持 TTC 索引、OTF/TTF；失败回退微软雅黑 / PIL 默认字体。"""
    if path:
        low = path.lower()
        if low.endswith('.ttc') and 'pingfang' in low:
            idx = {'regular': 3, 'medium': 7, 'semibold': 11}.get(weight, 11)
            for ix in (idx, 0):
                try:
                    return ImageFont.truetype(path, size, index=ix)
                except Exception:
                    pass
        for kw in ({}, {'index': 0}):
            try:
                return ImageFont.truetype(path, size, **kw)
            except Exception:
                pass
    for fb in ((F_CNB, F_CN) if weight in ('semibold', 'medium') else (F_CN, F_CNB)):
        try:
            return ImageFont.truetype(fb, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _ui_font(weight, size):
    """锁屏 / 状态栏 UI 专用字体：Windows 优先本机苹方（若安装），否则 Noto Sans SC / 微软雅黑。"""
    size = int(max(8, round(size)))
    key = (weight, size)
    f = _UI_FONT_CACHE.get(key)
    if f is not None:
        return f
    _win_font_scan()
    path = _PINGFANG_PATH or _win_font_pick(weight)
    f = _truetype_ui(path, size, weight)
    _UI_FONT_CACHE[key] = f
    return f


# ---------------------------------------------------------------- 真机截图抠图资源（状态栏 / 锁屏按钮）
# 来自用户提供的 iOS 18 真机截图（1206×2622，绿色纯底），已反合成为透明底 RGBA：
# lock_cluster = 锁屏右上角 信号+Wi-Fi+电池(11%充电)+下方淡色充电条；home_cluster = 桌面右上角 电池14%；
# carrier = “中国联通”；torch/camera = 锁屏底部手电筒/相机按钮里的白色图标。
_UI_CUT_B64 = {  # v8: 电池保留真机绿色
    'lock_cluster': (
        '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'
        'jDDQ8QAAAABJRU5ErkJggg=='
    ),
    'home_cluster': (
        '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'
    ),
    'carrier': (
        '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'
    ),
    'lock_time': (
        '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'
        'TkSuQmCC'
    ),
    'home_time': (
        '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'
    ),
    'torch': (
        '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'
    ),
    'camera': (
        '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'
    ),
}
_UI_CLOCK_REF_H = 74.0     # 参考图（402pt @3x）锁屏大时钟字形高度（pt）
_UI_CLOCK_REF_SIZE = 102.0  # 参考图渲染大时钟时用的字号（pt）

_UI_CUT_CACHE = {}


def _ui_cutout(name):
    """懒加载内嵌的透明底真机图标（PIL.Image RGBA）。"""
    im = _UI_CUT_CACHE.get(name)
    if im is None:
        import base64 as _b64
        im = Image.open(io.BytesIO(_b64.b64decode(_UI_CUT_B64[name]))).convert('RGBA')
        _UI_CUT_CACHE[name] = im
    return im


def _paste_ui_cutout(layer, name, x, y, scale):
    """把内嵌真机图标按 reference_px/3 × scale 缩放到 pt 画布上。返回贴图尺寸。"""
    im = _ui_cutout(name)
    w = max(1, int(round(im.width * scale / 3.0)))
    h = max(1, int(round(im.height * scale / 3.0)))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    layer.alpha_composite(im, (int(round(x)), int(round(y))))
    return w, h


def _paste_ui_clock(layer, cx, cy, size):
    """锁屏大时钟：在真机截图抠出的字形基础上，补上接近 iOS 26 真机系统时钟的
    字重和柔和暗影（亮色漫画背景上也看得清），再贴到图层。"""
    im = _ui_cutout('lock_time')
    h = max(8, int(round(size * (_UI_CLOCK_REF_H / _UI_CLOCK_REF_SIZE))))
    w = max(8, int(round(im.width * h / float(im.height))))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    # 1) 轻微加粗：在 3x 超采样的透明度上做形态学外扩，再缩回原尺寸。
    #    只把笔画外沿加宽不到 1px，字芯保持纯白，边缘抗锯齿不变糊
    im = im.copy()
    im_a = im.getchannel('A')
    _a_big = im_a.resize((w * 3, h * 3), Image.LANCZOS)
    _k = max(3, int(round((h * 0.0135 - 1.0) / 2.0)) * 2 + 1)
    _a_big = _a_big.filter(ImageFilter.MaxFilter(_k))
    im_a = _a_big.resize((w, h), Image.LANCZOS)
    im.putalpha(im_a)
    # 2) 两层柔和暗影：宽而淡的环境影 + 贴近笔画的窄影；近真机强度，不做粗黑描边
    pad = max(4, int(round(h * 0.16)))
    big = Image.new('L', (w + pad * 2, h + pad * 2), 0)
    big.paste(im_a, (pad, pad))
    x0 = int(round(cx - w / 2.0))
    y0 = int(round(cy - h / 2.0))
    for blur_r, op, dy_f in ((max(1.2, h * 0.045), 0.44, 0.036),
                             (max(0.5, h * 0.014), 0.30, 0.012)):
        lut = [int(v * op) for v in range(256)]
        sa = big.filter(ImageFilter.GaussianBlur(blur_r)).point(lut)
        sh = Image.new('RGBA', big.size, (0, 0, 0, 0))
        sh.putalpha(sa)
        dy = max(1, int(round(h * dy_f)))
        layer.alpha_composite(sh, (x0 - pad, y0 - pad + dy))
    layer.alpha_composite(im, (x0, y0))


def _status_cutout_layer(W, H, cy, scale, side_r, which='lock'):
    """右侧状态栏（信号 + Wi-Fi + 电池）图层：直接使用真机截图抠出的图标，不再矢量描画。
    - which='lock'：锁屏，电池 11% + 充电闪电（含下方淡色充电条）；
    - which='home'：桌面，电池 14% + 充电闪电。"""
    im = _ui_cutout('home_cluster' if which == 'home' else 'lock_cluster')
    w = max(1, int(round(im.width * scale / 3.0)))
    h = max(1, int(round(im.height * scale / 3.0)))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    # 参考图（402pt @3x）里信号/电池图标中心在 y=97.5px=32.5pt，抠图顶边在 y=76px
    x = (W - side_r) - w
    y = cy - (21.5 / 3.0) * scale
    x = max(0, min(W - w, int(round(x))))
    y = max(0, min(H - h, int(round(y))))
    layer.alpha_composite(im, (x, y))
    return layer


def _draw_apple_battery(layer, x_edge, cy, scale, alpha=242, level=0.11):
    """按 iOS 18 真机截图画电池：半透明圆角胶囊 + 左侧红色低电量 + 白色“11”与充电闪电 + 右侧小帽。
    layer 为 RGBA 图层；x_edge 为含右侧小帽的最右边界；坐标/scale 使用调用方当前分辨率。"""
    cap_gap = 1.35 * scale
    cap_w = 1.35 * scale
    bw = 24.8 * scale
    bh = 13.7 * scale
    rad = 4.4 * scale
    x2 = x_edge - cap_gap - cap_w
    x1 = x2 - bw
    pad = max(2, int(round(1.2 * scale)))
    iw = max(8, int(round(bw + cap_gap + cap_w)) + pad * 2)
    ih = max(6, int(round(bh)) + pad * 2)
    patch = Image.new('RGBA', (iw, ih), (0, 0, 0, 0))
    pd = ImageDraw.Draw(patch)
    cy_l = ih / 2.0
    # 右侧小帽（略透明）
    nx = pad + bw + cap_gap
    nh = 3.8 * scale
    pd.rounded_rectangle([nx, cy_l - nh / 2.0, nx + cap_w, cy_l + nh / 2.0],
                         radius=max(0.5, cap_w * 0.5), fill=(255, 255, 255, 68))
    # 半透明胶囊底色
    pd.rounded_rectangle([pad, pad, pad + bw, pad + bh], radius=rad,
                         fill=(255, 255, 255, 76))
    # 左侧红色低电量（用胶囊圆角遮罩裁剪，右侧保持垂直切边）
    rw = max(3.4 * scale, bw * max(0.12, min(1.0, level)))
    pill_mask = Image.new('L', patch.size, 0)
    ImageDraw.Draw(pill_mask).rounded_rectangle([pad, pad, pad + bw, pad + bh],
                                                radius=rad, fill=255)
    cut = Image.new('L', patch.size, 0)
    ImageDraw.Draw(cut).rectangle([pad + rw, 0, patch.width, patch.height], fill=255)
    keep = ImageChops.subtract(pill_mask, cut)
    red = Image.new('RGBA', patch.size, (251, 59, 46, 248))
    red.putalpha(ImageChops.multiply(red.getchannel('A'), keep))
    patch.alpha_composite(red)
    # 白色数字“11” + 充电闪电：按参考图 3× 像素描成矢量多边形（任何平台字体都一致）
    fg = Image.new('RGBA', patch.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    white = (255, 255, 255, alpha)
    u = scale / 3.0                      # 参考图为 402pt @3x，此处把参考像素换算为当前像素
    pill_top = cy_l - bh / 2.0
    digit = [(4.8, 0.0), (11.0, 0.0), (11.0, 24.0), (7.2, 24.0), (6.5, 23.3),
             (6.5, 5.0), (2.6, 5.0), (0.0, 7.0), (0.0, 3.2)]
    for _dx in (0.0, 17.0):
        _ox = pad + (15.0 + _dx) * u
        _oy = pill_top + 9.0 * u
        fd.polygon([(_ox + _px * u, _oy + _py * u) for _px, _py in digit], fill=white)
    bolt = [(11.6, 0.0), (11.9, 0.6), (10.0, 4.0), (8.4, 9.8), (15.8, 9.9),
            (16.0, 11.2), (15.0, 12.4), (12.6, 14.8), (11.6, 16.2), (10.6, 17.8),
            (9.6, 19.2), (8.3, 21.0), (7.2, 22.6), (6.2, 23.6), (5.2, 24.2),
            (4.2, 24.2), (3.2, 23.4), (3.2, 22.0), (3.9, 20.0), (4.9, 17.8),
            (5.9, 16.2), (6.5, 15.0), (0.0, 15.0), (0.0, 12.0), (2.0, 10.0),
            (3.2, 9.5), (4.8, 7.5), (6.2, 5.6), (7.8, 3.8), (9.6, 1.8)]
    _ox = pad + 49.0 * u
    _oy = pill_top + 9.0 * u
    fd.polygon([(_ox + _px * u, _oy + _py * u) for _px, _py in bolt], fill=white)
    patch.alpha_composite(fg)
    layer.alpha_composite(patch, (int(round(x1 - pad)), int(round(cy - ih / 2.0))))
    return x1


def _draw_apple_wifi(d, cx, cy, scale, alpha=242):
    """iOS 18 Wi-Fi：两道圆弧 + 底部圆角楔形点（按参考图描画），cy 为弧圆心/底点中心。"""
    col = (255, 255, 255, alpha)
    wd = max(1, int(round(2.25 * scale)))
    for rr in (10.5 * scale, 6.1 * scale):
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], start=218, end=322, fill=col, width=wd)
        # 圆弧两端加圆头
        r_mid = rr - wd / 2.0
        cr = wd / 2.0
        for ang in (218.0, 322.0):
            ex = cx + r_mid * math.cos(math.radians(ang))
            ey = cy + r_mid * math.sin(math.radians(ang))
            d.ellipse([ex - cr, ey - cr, ex + cr, ey + cr], fill=col)
    # 底部圆角楔形点
    pts = [(cx - 2.3 * scale, cy - 1.35 * scale), (cx + 2.3 * scale, cy - 1.35 * scale),
           (cx + 0.82 * scale, cy + 1.85 * scale), (cx - 0.82 * scale, cy + 1.85 * scale)]
    d.polygon(pts, fill=col)
    cr = 0.62 * scale
    d.ellipse([cx - 2.3 * scale - cr * 0.5, cy - 1.35 * scale - cr * 0.5,
               cx - 2.3 * scale + cr * 0.5, cy - 1.35 * scale + cr * 0.5], fill=col)
    d.ellipse([cx + 2.3 * scale - cr * 0.5, cy - 1.35 * scale - cr * 0.5,
               cx + 2.3 * scale + cr * 0.5, cy - 1.35 * scale + cr * 0.5], fill=col)
    d.ellipse([cx - 0.82 * scale - cr * 0.5, cy + 1.85 * scale - cr * 0.5,
               cx - 0.82 * scale + cr * 0.5, cy + 1.85 * scale + cr * 0.5], fill=col)
    d.ellipse([cx + 0.82 * scale - cr * 0.5, cy + 1.85 * scale - cr * 0.5,
               cx + 0.82 * scale + cr * 0.5, cy + 1.85 * scale + cr * 0.5], fill=col)


def _draw_apple_signal(d, x_left, cy, scale, alpha=242):
    """iOS 18 蜂窝信号：4 根等宽圆角柱（按参考图尺寸：4pt 宽、间距 1.33pt、高 5~12.7pt）。"""
    col = (255, 255, 255, alpha)
    bar_w = max(1.5, 4.0 * scale)
    gap = max(1.0, 1.33 * scale)
    bottom = cy + 6.15 * scale
    heights = (5.0, 7.5, 9.8, 12.7)
    for i, hh in enumerate(heights):
        bx = x_left + i * (bar_w + gap)
        d.rounded_rectangle([bx, bottom - hh * scale, bx + bar_w, bottom],
                            radius=max(1.0, 1.55 * scale), fill=col)


def _status_icons_layer_vector(W, H, cy, scale, side_r, is_ipad, alpha=242):
    """（iPad 备用）旧版矢量状态栏图标：4× 超采样后缩小。"""
    ss = 4
    strip_h = int(min(H, max(44, math.ceil(cy + 16.0 * scale + 4))))
    hi = Image.new('RGBA', (W * ss, strip_h * ss), (0, 0, 0, 0))
    cy_s = cy * ss
    sc = scale * ss
    x_edge = (W - side_r) * ss
    pill_left = _draw_apple_battery(hi, x_edge, cy_s, sc, alpha)
    wifi_cx = pill_left - 15.0 * sc
    d_hi = ImageDraw.Draw(hi)
    _draw_apple_wifi(d_hi, wifi_cx, cy_s + 4.4 * sc, sc, alpha)
    if not is_ipad:
        sig_w = (4.0 * 4 + 1.33 * 3) * sc
        sig_left = wifi_cx - 8.53 * sc - 7.0 * sc - sig_w
        _draw_apple_signal(d_hi, sig_left, cy_s, sc, alpha)
    return hi.resize((W, strip_h), Image.LANCZOS)


def _status_icons_layer(W, H, cy, scale, side_r, is_ipad, alpha=242, which='lock'):
    """右侧状态栏图标：iPhone 用真机截图抠图；iPad 保留旧版矢量图标（不含信号条）。"""
    if not is_ipad:
        return _status_cutout_layer(W, H, cy, scale, side_r, which)
    return _status_icons_layer_vector(W, H, cy, scale, side_r, is_ipad, alpha)


def _draw_padlock(d, cx, cy, s, alpha=238):
    """锁屏顶部的小锁图标（矢量绘制，位于灵动岛/刘海下方）。"""
    def _shape(col, ox=0.0, oy=0.0):
        swi = max(1, int(round(max(1.2, 2.15 * s))))
        x, y = cx + ox, cy + oy
        d.arc([x - 5.0 * s, y - 10.5 * s, x + 5.0 * s, y + 1.5 * s], 180, 360, fill=col, width=swi)
        d.line([x - 5.0 * s, y - 4.5 * s, x - 5.0 * s, y - 1.0 * s], fill=col, width=swi)
        d.line([x + 5.0 * s, y - 4.5 * s, x + 5.0 * s, y - 1.0 * s], fill=col, width=swi)
        d.rounded_rectangle([x - 6.5 * s, y - 2.5 * s, x + 6.5 * s, y + 7.6 * s],
                            radius=max(1.5, 3.0 * s), fill=col)
    _shape((0, 0, 0, 95), 0.8, 2.0)     # 柔和投影，亮色壁纸上也能看清
    _shape((255, 255, 255, alpha))
    d.ellipse([cx - 1.35 * s, cy + 1.2 * s, cx + 1.35 * s, cy + 3.9 * s], fill=(8, 10, 16, 185))


def _draw_lock_button(layer, cx, cy, r, kind, alpha=238):
    """iOS 18 锁屏底部手电筒 / 相机快捷按钮：半透明暗圆 + 从真机截图抠出的白色图标。"""
    ImageDraw.Draw(layer).ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 59))
    name = 'torch' if kind == 'flashlight' else 'camera'
    im = _ui_cutout(name)
    sc = (r / 25.0) / 3.0
    w = max(1, int(round(im.width * sc)))
    h = max(1, int(round(im.height * sc)))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    layer.alpha_composite(im, (int(round(cx - w / 2.0)), int(round(cy - h / 2.0))))


def _today_cn():
    now = datetime.datetime.now()
    wd = ('一', '二', '三', '四', '五', '六', '日')[now.weekday()]
    return '%d月%d日 星期%s' % (now.month, now.day, wd)


def _ui_parts(W, H, top):
    """生成透明底的分层模拟 UI 图层，按机型适配 iOS 18 锁屏布局，返回 dict：
      hw   = 灵动岛 / 刘海 / Duo 挖孔（任何状态都保留）
      lock = 锁屏界面（运营商/信号电池、日期、大时钟、小锁、手电/相机按钮、底部横条）
      desk = 解锁后的桌面状态栏（左上角小时间 + 右侧信号电池，无大时钟/日期/锁图标）"""
    hw = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    dh = ImageDraw.Draw(hw)
    lock = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lock)
    desk = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(desk)
    u = min(W, H)
    landscape = W > H
    is_ipad = top == 'ipad'
    is_duo_outer = top == 'duo_outer'
    is_duo_inner = top == 'duo_inner'
    is_island = top in ('island', 'island_small')
    is_notch = top == 'notch'
    is_se = top == 'se'

    # ---------------- 各机型布局参数（pt，基于 402×874 的 iPhone 16/17 Pro 真机比例）
    show_status = not is_duo_outer
    show_carrier = top not in ('ipad', 'duo_inner', 'duo_outer')
    show_padlock = False  # v8: 真机锁屏没有小锁头，按用户要求去掉
    show_buttons = is_island or is_notch or is_se
    carrier_x = time_x = None
    if is_island:
        k = W / 402.0
        sb_cy = 32.5 * k
        side_l = round(45 * k)
        carrier_x = round(43.7 * k)
        time_x = round(52 * k)
        side_r = round(35 * k)
        st_s = max(0.88, min(1.06, W / 402.0))
        lock_cy = round(68 * k)
        lock_s = 1.24 * k
        date_y = round(92 * k)
        clk_y = round(158 * k)
        clk_size = round(102 * k)
        date_size = round(19.5 * k)
    elif is_notch:
        k = W / 390.0
        sb_cy = round(21 * k)
        side_l = round(27 * k)
        side_r = round(25 * k)
        st_s = max(0.88, min(1.06, W / 402.0))
        lock_cy = round(66 * k)
        lock_s = 1.20 * k
        date_y = round(88 * k)
        clk_y = round(152 * k)
        clk_size = round(99 * k)
        date_size = round(18.8 * k)
    elif is_se:
        k = W / 375.0
        sb_cy = round(11 * k)
        side_l = round(14 * k)
        side_r = round(12 * k)
        st_s = max(0.86, min(1.0, W / 402.0))
        lock_cy = 0; lock_s = 1.0
        date_y = round(H * 0.118)
        clk_y = round(H * 0.196)
        clk_size = round(80 * k)
        date_size = round(16 * k)
    elif is_ipad:
        k = u / 834.0
        sb_cy = round(13 * min(1.15, max(0.9, k)))
        side_l = round(20 * min(1.15, max(0.9, k)))
        side_r = side_l
        st_s = 1.02
        lock_cy = 0; lock_s = 1.0
        clk_size = round(150 * k)
        date_size = round(clk_size * 0.155)
        if landscape:
            date_y = round(H * 0.095)
            clk_y = round(H * 0.205)
        else:
            date_y = round(H * 0.115)
            clk_y = round(H * 0.195)
    elif is_duo_outer:
        k = W / 466.0
        sb_cy = 0; side_l = 0; side_r = 0; st_s = 1.0
        lock_cy = 0; lock_s = 1.0
        date_y = round(H * 0.145)
        clk_y = round(H * 0.235)
        clk_size = round(94 * k)
        date_size = round(17 * k)
    elif is_duo_inner:
        k = u / 669.0
        sb_cy = round(15 * min(1.2, max(0.9, k)))
        side_l = round(22 * k)
        side_r = side_l
        st_s = 1.04
        lock_cy = 0; lock_s = 1.0
        clk_size = round(132 * k)
        date_size = round(21 * k)
        if landscape:
            date_y = round(H * 0.095)
            clk_y = round(H * 0.205)
        else:
            date_y = round(H * 0.120)
            clk_y = round(H * 0.195)
    else:
        k = W / 402.0
        sb_cy = round(25 * k); side_l = round(28 * k); side_r = round(27 * k)
        st_s = 1.0; lock_cy = 0; lock_s = 1.0
        date_y = round(H * 0.11); clk_y = round(H * 0.19)
        clk_size = round(100 * k); date_size = round(19 * k)

    if carrier_x is None:
        carrier_x = side_l
    if time_x is None:
        time_x = side_l

    def text_shadow(draw, xy, text, font, anchor, fill=(255, 255, 255, 245), sh=1.0):
        x, y = xy
        o = max(1, int(round(1.1 * sh)))
        draw.text((x, y + o * 2), text, font=font, anchor=anchor, fill=(0, 0, 0, 48))
        draw.text((x, y + o), text, font=font, anchor=anchor, fill=(0, 0, 0, 42))
        draw.text((x, y), text, font=font, anchor=anchor, fill=fill)

    # ---- 状态栏（按 iOS 18 真机参考：锁屏左运营商、解锁左时间；右侧信号 / Wi-Fi / 电池）
    status = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(status)
    if show_status:
        icons_lock = _status_icons_layer(W, H, sb_cy, st_s, side_r, is_ipad, which='lock')
        icons_home = _status_icons_layer(W, H, sb_cy, st_s, side_r, is_ipad, which='home')
        status.alpha_composite(icons_lock)
        desk.alpha_composite(icons_home)
        if show_carrier:
            # 运营商“中国联通”直接使用真机截图抠出的字形（与参考图完全一致）
            _paste_ui_cutout(status, 'carrier', carrier_x + 1.3 * st_s, sb_cy - (18.5 / 3.0) * st_s, st_s)
        # 桌面左上角时间直接用真机截图抠出的“17:46”字形（与参考图一致）
        _paste_ui_cutout(desk, 'home_time', time_x + 0.7 * st_s, sb_cy - (18.5 / 3.0) * st_s, st_s)

    # ---- 顶部形态（硬件层，独立于锁屏界面，解锁时保留）
    if top in ('island', 'island_small'):
        if top == 'island_small':
            iw, ih = min(W - 36, 95), 37
        else:
            iw, ih = min(W - 36, 126), 37
        ix0 = W // 2 - iw // 2
        iy0 = 11
        # v9: 4x 超采样绘制灵动岛（胶囊 + 镜头圆），LANCZOS 缩回后边缘带抗锯齿
        _S = 4
        _it = Image.new('RGBA', (iw * _S, ih * _S), (0, 0, 0, 0))
        _id = ImageDraw.Draw(_it)
        _id.rounded_rectangle([0, 0, iw * _S - 1, ih * _S - 1],
                              radius=(ih * _S) / 2.0, fill=(0, 0, 0, 255))
        _lcx = (iw - max(14, round(iw * 0.175))) * _S
        _lcy = (ih / 2.0) * _S
        _id.ellipse([_lcx - 4.2 * _S, _lcy - 4.2 * _S, _lcx + 4.2 * _S, _lcy + 4.2 * _S],
                    fill=(8, 11, 18, 255))
        _id.ellipse([_lcx - 2.0 * _S, _lcy - 2.0 * _S, _lcx + 2.0 * _S, _lcy + 2.0 * _S],
                    fill=(3, 5, 10, 255))
        hw.alpha_composite(_it.resize((iw, ih), Image.LANCZOS), (ix0, iy0))
    elif top == 'notch':
        nw, nh = min(W - 80, 157), 34
        nx0 = W // 2 - nw // 2
        # v9: 刘海 + 听筒条同样 4x 超采样抗锯齿（只画屏幕内可见的 0..nh 区域）
        _S = 4
        _nt = Image.new('RGBA', (nw * _S, nh * _S), (0, 0, 0, 0))
        _nd = ImageDraw.Draw(_nt)
        _nd.rounded_rectangle([0, -nh * _S, nw * _S - 1, nh * _S - 1],
                              radius=21 * _S, fill=(0, 0, 0, 255))
        _spw, _sph = 44, 5
        _sx0 = (nw // 2 - _spw // 2) * _S
        _nd.rounded_rectangle([_sx0, 9 * _S, _sx0 + _spw * _S - 1, (9 + _sph) * _S - 1],
                              radius=(_sph * _S) / 2.0, fill=(26, 28, 34, 255))
        hw.alpha_composite(_nt.resize((nw, nh), Image.LANCZOS), (nx0, 0))
    elif is_duo_outer:
        ccx, ccy = W - 36, 36
        cr = 13
        dh.ellipse([ccx - cr, ccy - cr, ccx + cr, ccy + cr], fill=(0, 0, 0, 255))
        dh.ellipse([ccx - 5.2, ccy - 5.2, ccx + 5.2, ccy + 5.2], fill=(7, 13, 24, 255))
        dh.ellipse([ccx - 2.0, ccy - 2.0, ccx + 2.0, ccy + 2.0], fill=(2, 4, 9, 255))
    elif is_duo_inner:
        pass

    # ---- 小锁、日期与锁屏大时钟（仅锁屏层）
    if show_padlock:
        _draw_padlock(d, W // 2, lock_cy, lock_s)
    # ---- 日期与大时钟单独成层（真机景深：时间在人物图层下面，会被主体遮挡）
    time_layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    f_date = _ui_font('semibold', max(10, date_size))
    # 日期暗影：先画到透明层上再做高斯模糊，亮底上比 1px 偏移影清楚得多
    dstr = _today_cn()
    sh_date = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_date)
    sd.text((W // 2, date_y + round(2.2 * k)), dstr, font=f_date, anchor='mm', fill=(0, 0, 0, 130))
    sd.text((W // 2, date_y + round(0.9 * k)), dstr, font=f_date, anchor='mm', fill=(0, 0, 0, 85))
    sh_date = sh_date.filter(ImageFilter.GaussianBlur(max(0.8, 1.25 * k)))
    time_layer.alpha_composite(sh_date)
    ImageDraw.Draw(time_layer).text((W // 2, date_y), dstr, font=f_date, anchor='mm',
                                     fill=(255, 255, 255, 255))
    _paste_ui_clock(time_layer, W // 2, clk_y, clk_size)

    # ---- 底部手电筒 / 相机快捷按钮（仅锁屏层；iPad / Duo 不画）
    if show_buttons:
        if is_se:
            rb = round(19 * k)
            by = H - round(50 * k)
            bx = round(34 * k)
        else:
            bk = W / 402.0
            rb = max(18, round(25.0 * bk))
            bx = round(70.8 * bk)
            by = round(H - 75.17 * bk)
        _draw_lock_button(lock, bx, by, rb, 'flashlight')
        _draw_lock_button(lock, W - bx, by, rb, 'camera')

    # ---- 底部横条（仅锁屏层；SE 没有 Home Indicator）
    if top != 'se':
        hbw = min(150, max(56, round(min(W, H) * 0.335))) if is_ipad else min(148, max(56, round(W * 0.335)))
        hbh = 5
        d.rounded_rectangle([W // 2 - hbw // 2, H - 13, W // 2 + hbw // 2, H - 13 + hbh],
                            radius=hbh // 2.0, fill=(255, 255, 255, 205))
    lock_rest = lock                          # 只剩底部按钮 + 横条（不含日期/大时钟）
    lock_aod = Image.alpha_composite(lock_rest, time_layer)
    lock_full = Image.alpha_composite(lock_aod, status)
    lock_front = Image.alpha_composite(lock_rest, status)
    return {'hw': hw, 'lock': lock_full, 'lock_aod': lock_aod,
            'time': time_layer, 'lock_rest': lock_rest, 'lock_front': lock_front,
            'status': status, 'desk': desk}


def _ui_layer(W, H, top, mode='lock'):
    """整张叠加 UI（用于单张图片预览等静态场景）：默认锁屏完整界面，mode='unlock' 为解锁桌面。"""
    parts = _ui_parts(W, H, top)
    if mode == 'hardware':
        return parts['hw']
    if mode == 'unlock':
        return Image.alpha_composite(parts['hw'], parts['desk'])
    return Image.alpha_composite(parts['hw'], parts['lock'])


def draw_mock_ui(img, W, H, top):
    return Image.alpha_composite(img.convert('RGBA'), _ui_layer(W, H, top)).convert('RGB')


def round_corners(img, radius):
    if radius <= 0:
        return img
    mask = Image.new('L', img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=radius, fill=255)
    out = Image.new('RGBA', img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def simulate_device(src, base_w, base_h, dev, anchor='center', with_ui=True):
    """按 aspect-fill 把原画铺到目标机型画布上并叠加模拟锁屏 UI。返回 (图像, 信息文本)。"""
    name, W, H, sc, top = dev
    s = max(W / base_w, H / base_h)
    sw, sh = max(W, round(base_w * s)), max(H, round(base_h * s))
    big = src.resize((sw, sh), Image.LANCZOS)
    left = (sw - W) // 2
    if anchor == 'top':
        topc = 0
    elif anchor == 'bottom':
        topc = sh - H
    else:
        topc = (sh - H) // 2
    topc = max(0, min(sh - H, topc))
    screen = big.crop((left, topc, left + W, topc + H))
    if with_ui:
        screen = draw_mock_ui(screen, W, H, top)
    r = corner_radius(W, top, H)
    mask = device_mask((W, H), top, r)
    out_img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    out_img.paste(screen.convert('RGBA'), (0, 0), mask)
    screen = out_img
    scale_pct = s * 100
    crop_v = (1 - H / (base_h * s)) * 100
    crop_h = (1 - W / (base_w * s)) * 100
    line1 = '%d×%dpt @%dx' % (W, H, sc)
    line2 = '缩放 %.1f%%' % scale_pct
    if crop_v > 0.05:
        line2 += '  上下裁 %.1f%%' % crop_v
    if crop_h > 0.05:
        line2 += '  左右裁 %.1f%%' % crop_h
    if abs(crop_v) <= 0.05 and abs(crop_h) <= 0.05:
        line2 += '  不裁切'
    return screen, line1, line2


def build_sheet(src, base_w, base_h, devices, anchor='center', with_ui=True,
                title='多机型模拟预览', per_row_width=1900, thumb_h=520):
    """生成带标题和机型信息的完整对比图。"""
    results = []
    for dev in devices:
        screen, l1, l2 = simulate_device(src, base_w, base_h, dev, anchor, with_ui)
        W, H = dev[1], dev[2]
        tw = round(W * thumb_h / H)
        disp = screen.resize((tw, thumb_h), Image.LANCZOS)
        results.append(dict(name=dev[0], tw=tw, img=disp, line1=l1, line2=l2))

    PAD, GAP, LABEL_H = 40, 34, 58
    rows, cur, curw = [], [], 0
    for r in results:
        wneed = r['tw'] + (GAP if cur else 0)
        if cur and curw + wneed > per_row_width:
            rows.append(cur)
            cur, curw = [], 0
        cur.append(r)
        curw += r['tw'] + (GAP if len(cur) > 1 else 0)
    if cur:
        rows.append(cur)

    row_h = [max(x['img'].height for x in row) + LABEL_H + 46 for row in rows]
    HEAD = 74
    sheet_w = per_row_width + PAD * 2
    sheet_h = HEAD + sum(row_h) + GAP * (len(rows) - 1) + PAD
    sheet = Image.new('RGB', (sheet_w, sheet_h), (18, 20, 26))
    dr = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(F_CNB, 30)
    fs = ImageFont.truetype(F_CN, 15)
    f1 = ImageFont.truetype(F_CNB, 15)
    f2 = ImageFont.truetype(F_CN, 13)
    dr.text((PAD, 22), title, font=ft, fill=(240, 242, 248))
    dr.text((sheet_w - PAD, 32), '模拟：%d×%d 原画等比铺满 + 裁切 + 锁屏 UI 叠加（非真机截图）' % (base_w, base_h),
            font=fs, fill=(150, 156, 170), anchor='ra')
    y = HEAD
    for row, rh in zip(rows, row_h):
        total_w = sum(x['tw'] for x in row) + GAP * (len(row) - 1)
        x = (sheet_w - total_w) // 2
        for it in row:
            cx = x + it['tw'] // 2
            dr.text((cx, y), it['name'], font=f1, fill=(235, 238, 245), anchor='ma')
            dr.text((cx, y + 22), it['line1'], font=f2, fill=(160, 168, 184), anchor='ma')
            dr.text((cx, y + 40), it['line2'], font=f2, fill=(130, 170, 140), anchor='ma')
            sy = y + LABEL_H
            sheet.paste(it['img'], (x, sy), it['img'] if it['img'].mode == 'RGBA' else None)
            x += it['tw'] + GAP
        y += rh + GAP
    return sheet


# ---------------------------------------------------------------- 单机型三态对比图 / 三态对比动画导出
SHEET_BG = (18, 20, 26)
STATE_CN = {'Locked': '锁屏', 'Unlock': '解锁', 'Sleep': '息屏'}
STATE_ORDER = ('Locked', 'Unlock', 'Sleep')
TRIPLE_STATE = '三态'   # 状态帧「三态」选项：同时查看 Locked / Unlock / Sleep（直接复用已缓存的帧）
TRANS_STATE = '状态动画'   # 状态帧「状态动画」选项：按包内 stateTransitions 播放 锁屏→解锁→锁屏→息屏→锁屏 循环
STATE_CACHE_SCALE = 3.0   # 载入时把三态缓存帧按 3× 分辨率渲染，三态缩略/放大预览都不糊
DEFAULT_SPRING = dict(damping=50.0, mass=2.0, stiffness=300.0, velocity=0.0, duration=0.8)
TRANS_LOCK_HOLD = 0.9      # 开场锁屏停留
TRANS_UNLOCK_HOLD = 2.0    # 解锁态停留
TRANS_LOCK_GAP = 0.7       # 回锁后、去息屏前在锁屏停留
TRANS_SLEEP_HOLD = 2.0     # 全天候/息屏停留
SLEEP_DIM_STRENGTH = 0.30  # 全天候(Sleep)画面减暗强度：叠 30% 黑色（0.45 会把深色壁纸压成一片黑，看着像糊）


def _safe_fname(s):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', str(s)).strip('_')


def _make_border_sprite(w, h, radius, color=(70, 76, 92), width=1, pad=2):
    """生成抗锯齿圆角描边贴片（4× 超采样后缩小），返回 (RGBA 贴片, 外扩 pad)。只需生成一次，每帧直接贴。"""
    ss = 4
    ov = Image.new('RGBA', ((w + pad * 2) * ss, (h + pad * 2) * ss), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([pad * ss, pad * ss, (pad + w) * ss - 1, (pad + h) * ss - 1],
                         radius=int(round(radius * ss)), outline=color + (255,),
                         width=max(1, int(round(width * ss))))
    ov = ov.resize((w + pad * 2, h + pad * 2), Image.LANCZOS)
    return ov, pad


def _device_info_lines(dev, base_w, base_h):
    """和 simulate_device 一致的机型信息两行文字（高清重渲染的导出用）。"""
    name, W, H, sc, top = dev
    s = max(W / base_w, H / base_h)
    line1 = '%d×%dpt @%dx' % (W, H, sc)
    line2 = '缩放 %.1f%%' % (s * 100)
    crop_v = (1 - H / (base_h * s)) * 100
    crop_h = (1 - W / (base_w * s)) * 100
    if crop_v > 0.05:
        line2 += '  上下裁 %.1f%%' % crop_v
    if crop_h > 0.05:
        line2 += '  左右裁 %.1f%%' % crop_h
    if abs(crop_v) <= 0.05 and abs(crop_h) <= 0.05:
        line2 += '  不裁切'
    return line1, line2


def build_state_sheet(pkg, dev, anchor='center', with_ui=True, title='',
                      per_row_width=1900, thumb_h=1000):
    """单机型三态对比图：同一机型并排展示 Locked / Unlock / Sleep 三帧（t=0）。
    用 ThumbRenderer 直接从原画素材高清渲染（不再从 1× 逻辑分辨率放大）。"""
    name, W, H, sc, top = dev
    PAD, GAP, HEAD, LABEL_H, FOOT = 40, 34, 74, 84, 34
    col_max = (per_row_width - GAP * 2) // 3
    th = min(thumb_h, max(140, int(round(col_max * H / W))))
    tw = max(1, int(round(W * th / H)))
    line1, line2 = _device_info_lines(dev, pkg['W'], pkg['H'])
    tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
    cols = [dict(state=st, img=tr.render(st, 0.0)) for st in STATE_ORDER]

    ft = ImageFont.truetype(F_CNB, 30)
    fs = ImageFont.truetype(F_CN, 15)
    f1 = ImageFont.truetype(F_CNB, 22)
    f2 = ImageFont.truetype(F_CN, 13)
    f3 = ImageFont.truetype(F_CNB, 13)
    note = '状态帧：Locked 锁屏 / Unlock 解锁 / Sleep 息屏（动画首帧 t=0，非真机截图）'
    foot = '设备：%s · 原画 %d×%d → 等比铺满 + 裁切%s · 原画素材高清渲染' % (
        name, pkg['W'], pkg['H'], ' + 模拟锁屏界面叠加' if with_ui else '')
    probe = ImageDraw.Draw(Image.new('RGB', (8, 8)))
    row_w = tw * 3 + GAP * 2
    need_w = int(max(probe.textlength(title, font=ft) + probe.textlength(note, font=fs) + PAD * 3,
                     probe.textlength(foot, font=f2) + PAD * 2))
    sheet_w = max(row_w + PAD * 2, 1200, need_w)
    sheet_h = HEAD + LABEL_H + th + FOOT + PAD
    sheet = Image.new('RGB', (sheet_w, sheet_h), SHEET_BG)
    dr = ImageDraw.Draw(sheet)
    dr.text((PAD, 22), title, font=ft, fill=(240, 242, 248))
    dr.text((sheet_w - PAD, 32), note, font=fs, fill=(150, 156, 170), anchor='ra')
    x = (sheet_w - row_w) // 2
    y0 = HEAD
    for it in cols:
        cx = x + tw // 2
        dr.text((cx, y0), it['state'], font=f1, fill=(235, 238, 245), anchor='ma')
        dr.text((cx, y0 + 32), '%s · %s' % (STATE_CN[it['state']], line1),
                font=f2, fill=(160, 168, 184), anchor='ma')
        dr.text((cx, y0 + 52), line2, font=f3, fill=(130, 170, 140), anchor='ma')
        sy = y0 + LABEL_H
        sheet.paste(it['img'], (x, sy), it['img'])
        dr.text((cx, sy + th + 8), STATE_CN[it['state']], font=f2, fill=(140, 146, 160), anchor='ma')
        x += tw + GAP
    dr.text((PAD, sheet_h - PAD // 2 - 4), foot, font=f2, fill=(120, 126, 140), anchor='ls')
    return sheet


def _state_video_template(pkg, dev, tw, th, anchor, with_ui, title):
    """三态对比视频的静态模板：标题、三列状态标签、页脚。返回 (模板 RGB, 三列左上角坐标, 列宽, 列高)。"""
    name, W, H, sc, top = dev
    k = max(0.35, th / 1100.0)
    PAD = int(round(46 * k))
    GAP = int(round(34 * k))
    HEAD = int(round(84 * k))
    LABEL_H = int(round(100 * k))
    FOOT = int(round(54 * k))
    ft = ImageFont.truetype(F_CNB, max(15, int(round(33 * k))))
    fs = ImageFont.truetype(F_CN, max(10, int(round(17 * k))))
    f1 = ImageFont.truetype(F_CNB, max(13, int(round(27 * k))))
    f2 = ImageFont.truetype(F_CN, max(10, int(round(16 * k))))
    f3 = ImageFont.truetype(F_CNB, max(10, int(round(15 * k))))
    note = 'Locked 锁屏 / Unlock 解锁 / Sleep 息屏 · 同一时间轴同步播放（非真机截图）'
    foot = '设备：%s · 原画 %d×%d → 等比铺满 + 裁切%s · 原画素材高清渲染' % (
        name, pkg['W'], pkg['H'], ' + 模拟锁屏界面叠加' if with_ui else '')
    line1, line2 = _device_info_lines(dev, pkg['W'], pkg['H'])
    row_w = tw * 3 + GAP * 2
    probe = ImageDraw.Draw(Image.new('RGB', (8, 8)))
    need_w = int(max(probe.textlength(title, font=ft) + probe.textlength(note, font=fs) + PAD * 3,
                     probe.textlength(foot, font=f2) + PAD * 2))
    sheet_w = max(row_w + PAD * 2, int(round(1280 * k)), need_w)
    sheet_h = HEAD + LABEL_H + th + FOOT
    tmpl = Image.new('RGB', (sheet_w, sheet_h), SHEET_BG)
    dr = ImageDraw.Draw(tmpl)
    dr.text((PAD, int(round(26 * k))), title, font=ft, fill=(240, 242, 248))
    dr.text((sheet_w - PAD, int(round(38 * k))), note, font=fs, fill=(150, 156, 170), anchor='ra')
    y0 = HEAD
    x0 = (sheet_w - row_w) // 2
    for i, st in enumerate(STATE_ORDER):
        cx = x0 + i * (tw + GAP) + tw // 2
        dr.text((cx, y0), st, font=f1, fill=(235, 238, 245), anchor='ma')
        dr.text((cx, y0 + int(round(40 * k))), '%s · %s' % (STATE_CN[st], line1),
                font=f2, fill=(160, 168, 184), anchor='ma')
        dr.text((cx, y0 + int(round(64 * k))), line2, font=f3, fill=(130, 170, 140), anchor='ma')
    dr.text((PAD, sheet_h - int(round(18 * k))), foot, font=f2, fill=(120, 126, 140), anchor='ls')
    slots = [(x0 + i * (tw + GAP), HEAD + LABEL_H) for i in range(3)]
    border_sprite = None   # 不再绘制机型描边（导出图/视频的圆角处不要浅色描边线）
    return tmpl, slots, border_sprite


def _compose_state_video_frame(tmpl, slots, tw, th, renderer, t, border_sprite=None):
    """在模板上贴入三态同一时刻 t 的高清画面，得到一帧完整的对比画面（RGB）。"""
    frame = tmpl.copy()
    for (sx, sy), st in zip(slots, STATE_ORDER):
        im = renderer.render(st, t)
        frame.paste(im, (sx, sy), im)
    if border_sprite is not None:
        bs, bpad = border_sprite
        for (sx, sy) in slots:
            frame.paste(bs, (sx - 1 - bpad, sy - 1 - bpad), bs)
    return frame


def export_device_animation(pkg, dev, out_path, anchor='center', with_ui=True,
                            fps=30, max_duration=15.0, max_frames=360, progress=None,
                            thumb_h=1100, title=''):
    """导出一个机型的「Locked / Unlock / Sleep 三态对比」动画视频（一轮动画，最长 max_duration 秒）。
    - 三列并排、同一时间轴同步播放，从原画素材按 thumb_h 高清渲染；
    - .mp4 用 PyAV（内置 libx264，crf 16）；环境里没有 av 或指定 .gif 时回退写成较小尺寸的 GIF 动图。
    返回 (实际保存路径, 帧数, 帧率, 时长秒, 说明文字)。
    """
    period = float(pkg.get('period') or 1.0)
    dur = max(0.5, min(period if period > 0 else 1.0, float(max_duration)))
    gif_mode = str(out_path).lower().endswith('.gif')
    if not gif_mode:
        try:
            import av  # noqa: F401
        except Exception:
            gif_mode = True
            out_path = os.path.splitext(out_path)[0] + '.gif'
    if gif_mode:
        fps = min(fps, 12)
        dur_g = min(dur, 8.0)
        n = max(2, min(int(round(dur_g * fps)), 96))
        th = min(int(thumb_h), 560)
        tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
        tmpl, slots, border_sprite = _state_video_template(pkg, dev, tr.tw, th, anchor, with_ui, title)
        frames = []
        for i in range(n):
            frame = _compose_state_video_frame(tmpl, slots, tr.tw, th, tr, dur_g * i / n, border_sprite)
            frames.append(frame.convert('P', palette=Image.ADAPTIVE, colors=128))
            if progress:
                progress(i + 1, n)
        frames[0].save(out_path, save_all=True, append_images=frames[1:],
                       duration=max(20, int(round(1000.0 * dur_g / n))), loop=0, optimize=True)
        return out_path, n, n / dur_g, dur_g, 'GIF 动图（三态对比，%d 帧）' % n

    import av
    from fractions import Fraction
    n = max(2, min(int(round(dur * fps)), int(max_frames)))
    rate = Fraction(n, 1) / Fraction(dur).limit_denominator(1000)
    th = int(thumb_h)
    tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
    tmpl, slots, border_sprite = _state_video_template(pkg, dev, tr.tw, th, anchor, with_ui, title)
    w, h = tmpl.size
    pw, ph = w + (w & 1), h + (h & 1)      # yuv420p 要求宽高为偶数
    container = av.open(out_path, mode='w')
    try:
        stream = container.add_stream('libx264', rate=rate)
        try:
            stream.cctx.width = pw
            stream.cctx.height = ph
            stream.cctx.pix_fmt = 'yuv420p'
        except Exception:
            stream.width = pw
            stream.height = ph
            stream.pix_fmt = 'yuv420p'
        stream.options = {'crf': '18', 'preset': 'superfast'}
        for i in range(n):
            frame = _compose_state_video_frame(tmpl, slots, tr.tw, th, tr, dur * i / n, border_sprite)
            if (pw, ph) != frame.size:
                bg = Image.new('RGB', (pw, ph), SHEET_BG)
                bg.paste(frame, (0, 0))
                frame = bg
            vf = av.VideoFrame.from_image(frame).reformat(format='yuv420p')
            for packet in stream.encode(vf):
                container.mux(packet)
            if progress:
                progress(i + 1, n)
        for packet in stream.encode():
            container.mux(packet)
    finally:
        container.close()
    return out_path, n, float(rate), dur, 'MP4（H.264 三态对比，%d 帧，%g fps，%d×%d）' % (n, float(rate), pw, ph)


def _has_av_encoder():
    try:
        import av  # noqa: F401
        return True
    except Exception:
        return False


def _single_state_cycle_pkg(pkg):
    """返回用于单机型状态动画的 pkg：没有显式 stateTransitions 时，复用默认弹簧时长合成状态过渡，
    保证任意壁纸包都能导出 锁屏→解锁→回锁→全天候→回锁 循环。"""
    if pkg.get('has_transitions'):
        return pkg
    p2 = dict(pkg)
    p2['has_transitions'] = True
    p2.pop('_trans_cycle', None)
    return p2


def _single_state_label_text(pkg, t):
    cn = {'Locked': '锁屏', 'Unlock': '解锁', 'Sleep': '全天候'}
    if pkg.get('has_transitions'):
        sA, sB, te, ph = transition_timeline(pkg, t)
        if ph:
            return '%s → %s' % (cn.get(sA, sA), cn.get(sB, sB))
        return '%s · %s' % (cn.get(sA, sA), sA)
    return '锁屏 · Locked'


def _fit_text_width(text, font, max_w):
    """把文字按像素宽度裁剪，超出部分用省略号（避免小画布上标题压到右侧标注）。"""
    probe = ImageDraw.Draw(Image.new('RGB', (8, 8)))
    try:
        if probe.textlength(text, font=font) <= max_w:
            return text
        while len(text) > 1 and probe.textlength(text + '…', font=font) > max_w:
            text = text[:-1]
        return text + '…'
    except Exception:
        return text


def _single_state_video_template(pkg, dev, tw, th, title='', subtitle=''):
    """单机型状态动画视频模板：竖屏居中展示一台手机，顶部标题、底部动态状态标签区。"""
    name, W, H, sc, top = dev
    k = max(0.45, th / 1100.0)
    PADX = round(40 * k)
    HEAD = round(94 * k)
    FOOT = round(96 * k)
    W_out = max(tw + PADX * 2, int(round(720 * k)))
    H_out = max(th + HEAD + FOOT, int(round(1280 * k)))
    # 竖屏 iPhone 时尽量保持 9:16 画布并让手机充满高度
    if H_out == int(round(1280 * k)) and th + HEAD + FOOT <= H_out:
        pass
    tmpl = Image.new('RGB', (W_out, H_out), SHEET_BG)
    dr = ImageDraw.Draw(tmpl)
    f_title = _ui_font('semibold', max(14, int(round(26 * k))))
    f_sub = _ui_font('medium', max(10, int(round(14 * k))))
    f_note = _ui_font('regular', max(9, int(round(11.5 * k))))
    title = title or (name + ' 状态动画')
    _probe = ImageDraw.Draw(Image.new('RGB', (8, 8)))
    try:
        _note_w = int(_probe.textlength('单机型状态动画', font=f_sub))
    except Exception:
        _note_w = 0
    _title_max = max(60, W_out - PADX * 2 - _note_w - int(round(16 * k)))
    dr.text((PADX, int(round(18 * k))), _fit_text_width(title, f_title, _title_max),
            font=f_title, fill=(242, 244, 250))
    if not subtitle:
        subtitle = '%s · 原画 %d×%d → 等比铺满 + 裁切%s' % (
            name, pkg['W'], pkg['H'], ' + 模拟锁屏界面叠加' if True else '')
    dr.text((PADX, int(round(54 * k))), subtitle, font=f_sub, fill=(150, 156, 170))
    # 右上角小字标注
    dr.text((W_out - PADX, int(round(24 * k))), '单机型状态动画', font=f_sub,
            fill=(120, 170, 190), anchor='ra')
    sx = (W_out - tw) // 2
    avail_h = H_out - HEAD - FOOT
    sy = HEAD + max(0, (avail_h - th) // 2)
    # 底部提示
    dr.text((W_out // 2, H_out - int(round(16 * k))),
            '模拟 UI 效果 · 非真机截图 · 循环：锁屏 → 解锁 → 回锁 → 全天候 → 回锁',
            font=f_note, fill=(112, 118, 132), anchor='ms')
    return tmpl, sx, sy, k


def _draw_single_state_pill(frame, text, k):
    """在视频帧底部动态绘制当前状态胶囊标签。"""
    Wf, Hf = frame.size
    f_state = _ui_font('semibold', max(11, int(round(20 * k))))
    dr = ImageDraw.Draw(frame)
    probe = ImageDraw.Draw(Image.new('RGB', (8, 8)))
    try:
        tw = probe.textlength(text, font=f_state)
    except Exception:
        tw = len(text) * 20 * k
    pw = int(tw + 34 * k)
    ph = int(round(34 * k))
    px = (Wf - pw) // 2
    # 状态胶囊放在手机下方（底部信息区），避免遮挡手机底部的 Home Bar / 手电相机按钮
    footer_top = Hf - int(round(96 * k))
    py = footer_top + int(round(10 * k))
    dr.rounded_rectangle([px, py, px + pw, py + ph], radius=ph // 2,
                         fill=(28, 32, 42, 235), outline=(92, 102, 124, 210),
                         width=max(1, int(round(1.2 * k))))
    dr.text((Wf // 2, py + ph // 2 - max(1, int(round(1.0 * k)))), text,
            font=f_state, fill=(238, 242, 250), anchor='mm')


class _ExportCancelled(Exception):
    """用户在导出途中关闭窗口时抛出，用于安全中止导出并清理半成品。"""
    pass


_ACTIVE_EXPORTS = []
_ACTIVE_EXPORTS_LOCK = threading.Lock()


def _register_active_export(ev, th):
    with _ACTIVE_EXPORTS_LOCK:
        _ACTIVE_EXPORTS.append((ev, th))


def _unregister_active_export(ev):
    with _ACTIVE_EXPORTS_LOCK:
        _ACTIVE_EXPORTS[:] = [(e, t) for (e, t) in _ACTIVE_EXPORTS if e is not ev]


def _wait_active_exports_on_exit():
    try:
        with _ACTIVE_EXPORTS_LOCK:
            jobs = list(_ACTIVE_EXPORTS)
        for ev, _th in jobs:
            try:
                ev.set()
            except Exception:
                pass
        for ev, th in jobs:
            try:
                th.join(8.0)
            except Exception:
                pass
    except Exception:
        pass


try:
    import atexit as _atexit
    _atexit.register(_wait_active_exports_on_exit)
except Exception:
    pass


def export_single_state_animation(pkg, dev, out_path, anchor='center', with_ui=True,
                                  fps=24, max_duration=30.0, max_frames=900,
                                  progress=None, thumb_h=1200, title='', pkg_name='',
                                  cancel_event=None):
    """导出单机型状态动画视频：一台手机依次播放 锁屏 → 解锁 → 回锁 → 全天候 → 回锁 循环（一轮）。
    - 优先 .mp4（PyAV / libx264），环境缺少编码器或指定 .gif 时回退 GIF；
    - 返回 (实际保存路径, 帧数, 帧率, 时长秒, 说明文字)。"""
    pkg_eff = _single_state_cycle_pkg(pkg)
    total = float(transition_cycle(pkg_eff)['total'])
    dur = max(0.5, min(total, float(max_duration)))
    base = pkg_name or title or '壁纸'
    gif_mode = str(out_path).lower().endswith('.gif')
    if not gif_mode and not _has_av_encoder():
        gif_mode = True
        out_path = os.path.splitext(out_path)[0] + '.gif'
    sub = '%s · %s · 单机型' % (dev[0], '模拟锁屏界面' if with_ui else '原画预览')
    if gif_mode:
        fps = min(fps, 12)
        dur_g = min(dur, 8.0)
        n = max(2, min(int(round(dur_g * fps)), 96))
        th = min(int(thumb_h), 640)
        tr = ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
        tmpl, sx, sy, k = _single_state_video_template(pkg, dev, tr.tw, th,
                                                       title='%s · %s 状态动画' % (base, dev[0]), subtitle=sub)
        frames = []
        for i in range(n):
            if cancel_event is not None and cancel_event.is_set():
                raise _ExportCancelled()
            t = dur_g * i / n
            frame = tmpl.copy()
            im = tr.render(TRANS_STATE, t)
            frame.paste(im, (sx, sy), im)
            _draw_single_state_pill(frame, _single_state_label_text(pkg_eff, t), k)
            frames.append(frame.convert('P', palette=Image.ADAPTIVE, colors=128))
            if progress:
                progress(i + 1, n)
        frames[0].save(out_path, save_all=True, append_images=frames[1:],
                       duration=max(20, int(round(1000.0 * dur_g / n))), loop=0, optimize=True)
        return out_path, n, n / dur_g, dur_g, 'GIF 动图（单机型状态动画，%d 帧）' % n

    _log('导出: 准备导入 PyAV（thread=%s）' % threading.current_thread().name)
    import av
    _log('导出: PyAV %s 已导入' % getattr(av, '__version__', '?'))
    from fractions import Fraction
    n = max(2, min(int(round(dur * fps)), int(max_frames)))
    rate = Fraction(n, 1) / Fraction(dur).limit_denominator(1000)
    th = int(thumb_h)
    _log('导出: n=%d rate=%s dur=%s fps=%s thumb_h=%s dev=%s anchor=%s ui=%s' % (
        n, rate, dur, fps, th, dev[0], anchor, with_ui))
    tr = ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
    _log('导出: ThumbRenderer 创建完成 tw=%s th=%s' % (tr.tw, th))
    tmpl, sx, sy, k = _single_state_video_template(pkg, dev, tr.tw, th,
                                                   title='%s · %s 状态动画' % (base, dev[0]), subtitle=sub)
    w, h = tmpl.size
    pw, ph = w + (w & 1), h + (h & 1)
    _log('导出: 模板完成 %dx%d -> %dx%d，准备 av.open(%s)' % (w, h, pw, ph, out_path))
    container = av.open(out_path, mode='w')
    _cancelled = [False]
    _log('导出: av.open 成功，准备 add_stream(libx264)')
    try:
        stream = container.add_stream('libx264', rate=rate)
        _log('导出: add_stream 成功')
        try:
            stream.cctx.width = pw
            stream.cctx.height = ph
            stream.cctx.pix_fmt = 'yuv420p'
        except Exception:
            stream.width = pw
            stream.height = ph
            stream.pix_fmt = 'yuv420p'
        stream.options = {'crf': '18', 'preset': 'superfast'}
        # 多线程并行渲染多帧（PIL 的缩放/旋转/合成会释放 GIL），并与主线程编码流水线重叠
        from concurrent.futures import ThreadPoolExecutor
        _nw = max(2, min(6, (os.cpu_count() or 4) - 1, max(2, n // 8)))
        if n < 16:
            _nw = 1
        _trs = [tr]
        if _nw > 1:
            try:                                # 先把原图素材一次解码完，避免多线程读同一个 zip
                for _gl, _st in pkg_eff['groups']:
                    for _L in _gl:
                        _a = _L['asset']
                        if _a not in pkg_eff['orig']:
                            pkg_eff['orig'][_a] = Image.open(
                                io.BytesIO(pkg_eff['z'].read(_a))).convert('RGBA')
            except Exception:
                pass
            for _range_i in range(_nw - 1):
                _trs.append(ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor,
                                          with_ui, th, prefer_orig=True, fast=True))
        _chunk = max(_nw * 2, 12)
        _pool = ThreadPoolExecutor(max_workers=_nw) if _nw > 1 else None
        _log('导出: 启用 %d 个渲染线程（chunk=%d）' % (_nw, _chunk))
        _job = None
        def _submit(_c0, _c1):
            return [_pool.submit(_job, _i, dur * _i / n) for _i in range(_c0, _c1)]
        try:
            if _pool is not None:
                def _job(_i, _tt):
                    return _trs[_i % _nw].render(TRANS_STATE, _tt)
                _futs = _submit(0, min(n, _chunk))
            else:
                _futs = None
            for c0 in range(0, n, _chunk):
                c1 = min(n, c0 + _chunk)
                _next_futs = _submit(c1, min(n, c1 + _chunk)) if (_pool is not None and c1 < n) else None
                if _futs is not None:
                    _ims = [f.result() for f in _futs]
                else:
                    _ims = [tr.render(TRANS_STATE, dur * _i / n) for _i in range(c0, c1)]
                _futs = _next_futs
                for _i, im in zip(range(c0, c1), _ims):
                    if cancel_event is not None and cancel_event.is_set():
                        _cancelled[0] = True
                        break
                    t = dur * _i / n
                    frame = tmpl.copy()
                    frame.paste(im, (sx, sy), im)
                    _draw_single_state_pill(frame, _single_state_label_text(pkg_eff, t), k)
                    if (pw, ph) != frame.size:
                        bg = Image.new('RGB', (pw, ph), SHEET_BG)
                        bg.paste(frame, (0, 0))
                        frame = bg
                    vf = av.VideoFrame.from_image(frame).reformat(format='yuv420p')
                    for packet in stream.encode(vf):
                        container.mux(packet)
                    if _i == 0 or _i == n - 1 or (_i + 1) % max(1, n // 8) == 0:
                        _log('导出: 已编码 %d/%d' % (_i + 1, n))
                    if progress:
                        progress(_i + 1, n)
                if _cancelled[0]:
                    break
        finally:
            if _pool is not None:
                _pool.shutdown(wait=True)
        if _cancelled[0]:
            raise _ExportCancelled()
        _log('导出: 渲染线程池已结束，flush 编码器')
        for packet in stream.encode():
            container.mux(packet)
        _log('导出: 编码 flush 完成，准备关闭容器')
    finally:
        try:
            container.close()
        except Exception as _ce:
            _log('导出: container.close 异常 %r' % (_ce,))
            raise
        if _cancelled[0]:
            try:
                os.remove(out_path)
            except OSError:
                pass
            _log('导出: 已取消并清理半成品 %s' % out_path)
        else:
            _log('导出: container.close 完成')
    _log('导出: 成功 %s' % out_path)
    return out_path, n, float(rate), dur, 'MP4（H.264 单机型状态动画，%d 帧，%g fps，%d×%d）' % (
        n, float(rate), pw, ph)


def _unique_video_path(outdir, prefix, ext):
    stem = '%s%s' % (prefix, ext)
    path = os.path.join(outdir, stem)
    k = 2
    while (os.path.exists(path) or
           os.path.exists(os.path.splitext(path)[0] + '.gif') or
           os.path.exists(os.path.splitext(path)[0] + '.mp4')):
        path = os.path.join(outdir, '%s_%d%s' % (prefix, k, ext))
        k += 1
    return path


def export_single_state_animations_batch(items, dev, outdir, anchor='center', with_ui=True,
                                         progress=None, thumb_h=1200, fps=24, cancel_event=None):
    """批量导出多个壁纸包的单机型状态动画；items 为 [(path, parsed_pkg), ...]。
    progress(file_idx_0based, total_files, base, frame_i, frame_n)。返回 (results, errors)：
    results=[(out_path, base, note)], errors=[(path, msg)]"""
    os.makedirs(outdir, exist_ok=True)
    _log('批量导出开始: %d 个文件, dev=%s, outdir=%s, anchor=%s, ui=%s, thumb_h=%s, fps=%s' % (
        len(items), dev[0], outdir, anchor, with_ui, thumb_h, fps))
    ext = '.mp4' if _has_av_encoder() else '.gif'
    _log('批量导出: 编码器检查完成 ext=%s' % ext)
    results, errors = [], []
    total = max(1, len(items))
    for idx, (path, pkg) in enumerate(items):
        if cancel_event is not None and cancel_event.is_set():
            raise _ExportCancelled()
        base = os.path.splitext(os.path.basename(path))[0]
        prefix = '状态动画_%s_%s' % (base[:36], _safe_fname(dev[0]))
        out_path = _unique_video_path(outdir, prefix, ext)
        _log('批量导出: 开始第 %d/%d 个: %s -> %s' % (idx + 1, total, path, out_path))

        def _prog(i, n, _idx=idx, _base=base):
            if progress:
                progress(_idx, total, _base, i, n)

        try:
            res = export_single_state_animation(
                pkg, dev, out_path, anchor, with_ui, fps=fps, thumb_h=thumb_h,
                progress=_prog, title='%s 状态动画' % base, pkg_name=base,
                cancel_event=cancel_event)
        except _ExportCancelled:
            raise
        except Exception as e:
            _log('批量导出: 第 %d 个失败: %s: %s' % (idx + 1, type(e).__name__, e))
            errors.append((path, str(e)))
        else:
            _log('批量导出: 第 %d 个成功: %s' % (idx + 1, res[0]))
            results.append((res[0], base, res[4]))
    _log('批量导出结束: 成功 %d 个, 失败 %d 个' % (len(results), len(errors)))
    return results, errors


def show_states_window(root, pkg, dev, base='', anchor='center', with_ui=True, title=''):
    """软件内单机型三态帧预览：弹出窗口并排显示 Locked / Unlock / Sleep 三帧（高清渲染，自适应屏幕大小）。"""
    import base64
    import tkinter as tk
    tt = title or ('%s · %s 三态帧' % (base, dev[0]))
    sheet = build_state_sheet(pkg, dev, anchor, with_ui, tt, thumb_h=760)
    try:
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    except Exception:
        sw, sh = 1920, 1080
    max_w, max_h = int(sw * 0.92), int(sh * 0.86)
    disp = sheet
    if disp.width > max_w or disp.height > max_h:
        k = min(max_w / float(disp.width), max_h / float(disp.height))
        disp = disp.resize((max(1, int(disp.width * k)), max(1, int(disp.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    disp.save(buf, 'PNG')
    b64 = base64.b64encode(buf.getvalue())
    try:
        photo = tk.PhotoImage(data=b64)
    except Exception:
        photo = tk.PhotoImage(data=b64.decode('ascii'))
    win = tk.Toplevel(root)
    win.title('三态帧预览 · ' + dev[0])
    win.configure(bg='#12141a')
    lbl = tk.Label(win, image=photo, bg='#12141a', bd=0, highlightthickness=0)
    lbl.image = photo
    win._photo_ref = photo
    lbl.pack()
    win.bind('<Escape>', lambda e: win.destroy())
    win.update_idletasks()
    ww, wh = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        rx, ry = root.winfo_rootx(), root.winfo_rooty()
        rw, rh = root.winfo_width(), root.winfo_height()
        x = rx + (rw - ww) // 2
        y = ry + (rh - wh) // 2
    except Exception:
        x = y = 100
    x = max(0, min(x, sw - ww - 10))
    y = max(0, min(y, sh - wh - 40))
    win.geometry('+%d+%d' % (x, y))
    try:
        win.transient(root)
    except Exception:
        pass
    try:
        win.focus_set()
        win.lift()
    except Exception:
        pass
    return win


# ---------------------------------------------------------------- .tendies / .tendiex 解析
class TendiexPasswordRequired(Exception):
    pass


class TendiexPasswordError(Exception):
    pass


class _TendiexZip:
    """读取 191 等站点下载的 .tendiex（WinZip AES-256 加密的 ZIP，结构同 .tendies）。"""

    def __init__(self, path, password=None):
        self.path = path
        self._zf = zipfile.ZipFile(path)
        self._infos = {i.filename: i for i in self._zf.infolist()}
        self._cache = {}
        self._encrypted = any(i.flag_bits & 0x1 for i in self._zf.infolist())
        self._password = password
        if self._encrypted and password is None:
            raise TendiexPasswordRequired('这个 .tendiex 包已加密，需要输入密码')

    def namelist(self):
        return self._zf.namelist()

    def set_password(self, password):
        self._password = password
        self._cache.clear()

    @staticmethod
    def _aes_extra(info):
        ex = info.extra or b''
        off = 0
        while off + 4 <= len(ex):
            hid, ln = struct.unpack('<HH', ex[off:off + 4])
            off += 4
            data = ex[off:off + ln]
            off += ln
            if hid == 0x9901 and len(data) >= 7:
                ver, vendor, strength, comp = struct.unpack('<H2sBH', data[:7])
                return strength, comp
        return None

    def _read_aes(self, info):
        if not _ensure_faes():
            raise RuntimeError('缺少 AES 解密组件（需要 pycryptodome）')
        if self._password is None:
            raise TendiexPasswordRequired('这个 .tendiex 包已加密，需要输入密码')
        extra = self._aes_extra(info)
        if extra is None:
            raise ValueError('tendiex 加密信息缺失或格式不支持')
        strength, comp_method = extra
        salt_len = {1: 8, 2: 12, 3: 16}.get(strength, 16)
        key_len = {1: 16, 2: 24, 3: 32}.get(strength, 32)
        fp = self._zf.fp
        fp.seek(info.header_offset)
        hdr = fp.read(30)
        if len(hdr) < 30 or hdr[:4] != b'PK\x03\x04':
            raise ValueError('tendiex 局部文件头损坏')
        fn_len, ex_len = struct.unpack('<HH', hdr[26:30])
        fp.seek(info.header_offset + 30 + fn_len + ex_len)
        raw = fp.read(info.compress_size)
        if len(raw) < salt_len + 2 + 10:
            raise ValueError('tendiex 加密数据不完整')
        salt = raw[:salt_len]
        pwv = raw[salt_len:salt_len + 2]
        ct = raw[salt_len + 2:-10]
        mac = raw[-10:]
        password = self._password
        if isinstance(password, str):
            password = password.encode('utf-8')
        dk = _FPBKDF2(password, salt, 2 * key_len + 2, count=1000, hmac_hash_module=_FSHA1)
        enc_key = dk[:key_len]
        auth_key = dk[key_len:2 * key_len]
        verifier = dk[2 * key_len:2 * key_len + 2]
        if not hmac.compare_digest(verifier, pwv):
            raise TendiexPasswordError('密码不正确')
        hh = _FHMAC.new(auth_key, digestmod=_FSHA1)
        hh.update(ct)
        mac_ok = hmac.compare_digest(hh.digest()[:10], mac)
        if not mac_ok:
            # 有些 .tendiex 实现（如 nxflux 兼容的包）把 salt+verifier 也算进 HMAC
            hh2 = _FHMAC.new(auth_key, digestmod=_FSHA1)
            hh2.update(raw[:-10])
            mac_ok = hmac.compare_digest(hh2.digest()[:10], mac)
        if not mac_ok:
            raise TendiexPasswordError('密码不正确或文件已损坏')

        def _decrypt_data(little_endian):
            ctr = _FAESCounter.new(128, initial_value=1, little_endian=little_endian)
            cipher = _FAES.new(enc_key, _FAES.MODE_CTR, counter=ctr)
            plain = cipher.decrypt(ct)
            if comp_method == 0:
                data = plain
            elif comp_method == 8:
                # ZIP/WinZip 的 method 8 是裸 DEFLATE 流（无 zlib 头）
                try:
                    data = zlib.decompress(plain, -15)
                except zlib.error:
                    data = zlib.decompress(plain)
            elif comp_method == 12:
                import bz2
                data = bz2.decompress(plain)
            elif comp_method == 14:
                import lzma
                data = lzma.decompress(plain)
            else:
                raise ValueError('不支持的 tendiex 压缩方式：%s' % comp_method)
            if info.CRC and (zlib.crc32(data) & 0xffffffff) != info.CRC:
                raise ValueError('tendiex 解压校验失败')
            return data

        # 标准 WinZip AES：小端计数器；部分兼容包用了大端计数器，失败时回退
        try:
            return _decrypt_data(True)
        except Exception:
            if comp_method == 0:
                raise
            return _decrypt_data(False)

    def read(self, name):
        if name in self._cache:
            return self._cache[name]
        info = self._infos[name]
        if info.flag_bits & 0x1:
            data = self._read_aes(info)
        else:
            data = self._zf.read(info)
        if len(self._cache) > 80:
            self._cache.pop(next(iter(self._cache)))
        self._cache[name] = data
        return data

    def close(self):
        try:
            self._zf.close()
        except Exception:
            pass


def open_wallpaper_package(pkg_path, password=None):
    """打开 .tendies / .tendiex；tendiex 为 WinZip AES 加密 ZIP。"""
    if str(pkg_path).lower().endswith('.tendiex'):
        return _TendiexZip(pkg_path, password)
    z = zipfile.ZipFile(pkg_path)
    if any(i.flag_bits & 0x1 for i in z.infolist()):
        z.close()
        return _TendiexZip(pkg_path, password)
    return z


def parse_tendies(pkg_path, password=None):
    """解析 iPhone 版 .tendies / .tendiex 包（自动识别画布尺寸）：图层、状态值、关键帧动画。"""
    z = open_wallpaper_package(pkg_path, password)
    names = z.namelist()
    pat = re.compile(r'_(Background|Floating|Foreground)-(\d+)w-(\d+)h@(\d+)x~iphone\.ca/main\.caml$')
    cands = {}
    for n in names:
        m = pat.search(n)
        if m:
            cands.setdefault(m.group(1), []).append((int(m.group(2)), int(m.group(3)), int(m.group(4)), n))
    if 'Background' not in cands:
        raise ValueError('包里找不到 iPhone 版的 Background caml（不是 .tendies 或为新格式）')
    bw, bh, bsc, bn = max(cands['Background'], key=lambda t: t[0] * t[1])
    W, H = bw, bh

    def group_caml(tag):
        lst = cands.get(tag)
        if not lst:
            return None, None
        same = [t for t in lst if (t[0], t[1]) == (W, H)]
        pick = same[0] if same else lst[0]
        n = pick[3]
        return z.read(n).decode('utf-8', 'ignore'), n.rsplit('/main.caml', 1)[0]

    def _tag(e):
        return e.tag.split('}')[-1]

    def parse_caml(s, base):
        layers, states, transitions, bgcol = [], {}, [], None
        root = ET.fromstring(s)
        for el in root.iter():
            t = _tag(el)
            if t == 'CALayer':
                if bgcol is None and el.attrib.get('backgroundColor'):
                    try:
                        p = [float(v) for v in el.attrib['backgroundColor'].split()]
                        if len(p) >= 3:
                            bgcol = tuple(int(round(min(1.0, max(0.0, v)) * 255)) for v in p[:3])
                    except Exception:
                        pass
                src = None
                for ch in el:                       # 只认直接子节点 <contents>
                    if _tag(ch) == 'contents':
                        for g in ch:
                            if _tag(g) == 'CGImage':
                                src = g.attrib.get('src')
                if not src:
                    continue
                b = [float(v) for v in el.attrib.get('bounds', '0 0 1 1').split()]
                p = [float(v) for v in el.attrib.get('position', '0 0').split()]
                anims = []
                for ch in el:
                    if _tag(ch) != 'animations':
                        continue
                    for a in ch:
                        if _tag(a) != 'animation':
                            continue
                        kp = a.attrib.get('keyPath', '')
                        raw = []
                        for v in a.iter():
                            vt = _tag(v)
                            try:
                                if vt == 'CGPoint':
                                    xx, yy = v.attrib.get('value', '0 0').split()
                                    raw.append((float(xx), float(yy)))
                                elif vt in ('real', 'integer', 'float'):
                                    raw.append(float(v.attrib.get('value', '0')))
                            except Exception:
                                pass
                        if not raw:
                            continue
                        try:
                            dur = float(a.attrib.get('duration', '0') or 0)
                            spd = float(a.attrib.get('speed', '1') or 1)
                        except Exception:
                            dur, spd = 0.0, 1.0
                        if dur <= 0 or spd == 0:
                            continue
                        auto = a.attrib.get('autoreverses', '0') in ('1', 'true', 'YES', 'yes')
                        rep = a.attrib.get('repeatCount', '')
                        rep_inf = rep in ('inf', 'INF', 'infinity') or a.attrib.get('repeatDuration', '') in ('inf', 'INF')
                        anims.append(dict(kp=kp, vals=raw, duration=dur, speed=spd, auto=auto, rep_inf=rep_inf))
                layers.append(dict(
                    id=el.attrib.get('id', ''), w=b[2] - b[0], h=b[3] - b[1],
                    x=p[0], y=p[1], z=float(el.attrib.get('zPosition', '0') or 0),
                    op=float(el.attrib.get('opacity', '1') or 1),
                    rot=float(el.attrib.get('transform.rotation.z', '0') or 0),
                    anims=anims, asset=base + '/' + src))
            elif t == 'LKState':
                name = el.attrib.get('name', '')
                d = {}
                for sv in el.iter():
                    if _tag(sv) != 'LKStateSetValue':
                        continue
                    tid, kp, val = sv.attrib.get('targetId', ''), sv.attrib.get('keyPath', ''), None
                    for v in sv.iter():
                        if _tag(v) == 'value':
                            try:
                                val = float(v.attrib.get('value', ''))
                            except Exception:
                                val = None
                            break
                    if val is not None:
                        d.setdefault(tid, {})[kp] = val
                states[name] = d
        # 解析 <stateTransitions>：每个 LKStateTransition 下包一层 <elements>，里面是各图层的过渡弹簧参数
        for el in root.iter():
            if _tag(el) != 'LKStateTransition':
                continue
            elems = []
            for sub in el.iter():
                if _tag(sub) != 'LKStateTransitionElement':
                    continue
                tid = sub.attrib.get('targetId', '')
                key = sub.attrib.get('key', '')
                kp = sub.attrib.get('keyPath', '')
                params = dict(DEFAULT_SPRING)
                for a in sub.iter():
                    if _tag(a) == 'animation':
                        if a.attrib.get('keyPath'):
                            kp = kp or a.attrib['keyPath']
                        for k in ('damping', 'mass', 'stiffness', 'velocity', 'duration'):
                            if k in a.attrib:
                                try:
                                    params[k] = float(a.attrib[k])
                                except Exception:
                                    pass
                        break
                elems.append(dict(targetId=tid, key=key, keyPath=kp, params=params))
            transitions.append(dict(fromState=el.attrib.get('fromState', ''),
                                    toState=el.attrib.get('toState', ''),
                                    elements=elems))
        return layers, states, transitions, bgcol

    so, base = group_caml('Background')
    bg_layers, bg_states, bg_trans, bg_col = parse_caml(so, base)
    fl_layers, fl_states, fl_trans, fl_col = [], {}, [], None
    sf, basef = group_caml('Floating')
    if sf:
        fl_layers, fl_states, fl_trans, fl_col = parse_caml(sf, basef)
    fg_layers, fg_states, fg_trans, fg_col = [], {}, [], None
    sfg, baseg = group_caml('Foreground')
    if sfg:
        fg_layers, fg_states, fg_trans, fg_col = parse_caml(sfg, baseg)
    back_rgb = bg_col or fl_col or fg_col or (0, 0, 0)
    trans_groups = [bg_trans, fl_trans, fg_trans]
    has_transitions = (any(bool(tt) for tt in trans_groups) and
                       any(('Locked' in st and 'Unlock' in st)
                           for st in (bg_states, fl_states, fg_states)))

    period = 0.0
    anim_count = 0
    for layers, _ in ((bg_layers, bg_states), (fl_layers, fl_states), (fg_layers, fg_states)):
        for L in layers:
            for a in L['anims']:
                anim_count += 1
                loop = a['duration'] / a['speed'] * (2.0 if a['auto'] else 1.0)
                period = max(period, loop)
    return dict(z=z, W=W, H=H, back_rgb=back_rgb,
                groups=[(bg_layers, bg_states), (fl_layers, fl_states), (fg_layers, fg_states)],
                transitions=trans_groups, has_transitions=has_transitions,
                period=period, anim_count=anim_count, orig={}, resized={})


def _eval_anim(an, t):
    dur, spd = an['duration'], an['speed']
    u = (t * spd) / dur
    if an['auto']:
        u = u % 2.0
        if u > 1.0:
            u = 2.0 - u
    elif an['rep_inf']:
        u = u % 1.0
    else:
        u = min(1.0, max(0.0, u))
    vals = an['vals']
    n = len(vals)
    if n == 1:
        return vals[0]
    f = u * (n - 1)
    i = min(int(f), n - 2)
    fr = f - i
    a, b = vals[i], vals[i + 1]
    if isinstance(a, tuple):
        return (a[0] + (b[0] - a[0]) * fr, a[1] + (b[1] - a[1]) * fr)
    return a + (b - a) * fr


def _spring_progress_at(elapsed, params):
    """CASpringAnimation 进度：elapsed=过渡已过秒数；返回 0..1（过阻尼/临界/欠阻尼统一处理）。"""
    params = params or DEFAULT_SPRING
    dur = float(params.get('duration', 0.8) or 0.8)
    if dur <= 1e-4:
        return 1.0 if elapsed > 0.0 else 0.0
    u = elapsed / dur
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    m = float(params.get('mass', 2.0) or 1.0)
    k = float(params.get('stiffness', 300.0) or 1.0)
    c = float(params.get('damping', 50.0) or 0.0)
    t = elapsed
    omega0 = math.sqrt(k / m)
    zeta = c / (2.0 * math.sqrt(k * m))
    if zeta > 1.0 + 1e-6:
        s = omega0 * math.sqrt(zeta * zeta - 1.0)
        r1 = -zeta * omega0 + s
        r2 = -zeta * omega0 - s
        A = -r2 / (r1 - r2)
        B = r1 / (r1 - r2)
        disp = A * math.exp(r1 * t) + B * math.exp(r2 * t)
    elif zeta >= 1.0 - 1e-6:
        disp = (1.0 + omega0 * t) * math.exp(-omega0 * t)
    else:
        wd = omega0 * math.sqrt(1.0 - zeta * zeta)
        disp = math.exp(-zeta * omega0 * t) * (
            math.cos(wd * t) + (zeta * omega0 / wd) * math.sin(wd * t))
    return max(0.0, min(1.0, 1.0 - disp))


def _find_transition_params(transitions, from_s, to_s, target_id, key):
    best = None
    best_pri = 99
    for tr in (transitions or []):
        f, t_ = tr.get('fromState', ''), tr.get('toState', '')
        pri = None
        if f == from_s and t_ == to_s:
            pri = 0
        elif f == from_s and t_ == '*':
            pri = 1
        elif f == '*' and t_ == to_s:
            pri = 2
        elif f == '*' and t_ == '*':
            pri = 3
        if pri is None:
            continue
        for el in tr.get('elements', []):
            if el.get('targetId') != target_id:
                continue
            if el.get('key') == key or el.get('keyPath') == key:
                if pri < best_pri:
                    best_pri = pri
                    best = el.get('params')
    return best


def _pair_transition_duration(pkg, from_s, to_s):
    dur = 0.0
    for trans in (pkg.get('transitions') or []):
        for tr in (trans or []):
            f, t_ = tr.get('fromState', ''), tr.get('toState', '')
            if not ((f == from_s and t_ in (to_s, '*')) or (f == '*' and t_ == to_s) or
                    (f == '*' and t_ == '*')):
                continue
            for el in tr.get('elements', []):
                d = float(el.get('params', {}).get('duration', 0.8) or 0.8)
                if d > dur:
                    dur = d
    return dur if dur > 0 else float(DEFAULT_SPRING['duration'])


def transition_cycle(pkg):
    """返回状态动画循环时间轴：
    Locked 停留 → 解锁(Locked→Unlock) → Unlock 停留 → 回锁(Unlock→Locked)
    → Locked 停留 → 全天候(Locked→Sleep) → Sleep 停留 → 回锁(Sleep→Locked)。"""
    cyc = pkg.get('_trans_cycle')
    if cyc is None:
        fwd = max(0.1, min(3.0, _pair_transition_duration(pkg, 'Locked', 'Unlock')))
        back = max(0.1, min(3.0, _pair_transition_duration(pkg, 'Unlock', 'Locked')))
        to_sleep = max(0.1, min(3.0, _pair_transition_duration(pkg, 'Locked', 'Sleep')))
        wake = max(0.1, min(3.0, _pair_transition_duration(pkg, 'Sleep', 'Locked')))
        cyc = dict(lock=TRANS_LOCK_HOLD, fwd=fwd, unlock=TRANS_UNLOCK_HOLD, back=back,
                   gap=TRANS_LOCK_GAP, to_sleep=to_sleep, sleep=TRANS_SLEEP_HOLD, wake=wake)
        cyc['total'] = (cyc['lock'] + cyc['fwd'] + cyc['unlock'] + cyc['back'] +
                        cyc['gap'] + cyc['to_sleep'] + cyc['sleep'] + cyc['wake'])
        pkg['_trans_cycle'] = cyc
    return cyc


def transition_timeline(pkg, t):
    """返回 (起始状态, 目标状态, 过渡已过秒数, 是否正在过渡)。"""
    cyc = transition_cycle(pkg)
    tt = t % cyc['total']
    if tt < cyc['lock']:
        return 'Locked', 'Locked', 0.0, False
    tt -= cyc['lock']
    if tt < cyc['fwd']:
        return 'Locked', 'Unlock', tt, True
    tt -= cyc['fwd']
    if tt < cyc['unlock']:
        return 'Unlock', 'Unlock', 0.0, False
    tt -= cyc['unlock']
    if tt < cyc['back']:
        return 'Unlock', 'Locked', tt, True
    tt -= cyc['back']
    if tt < cyc['gap']:
        return 'Locked', 'Locked', 0.0, False
    tt -= cyc['gap']
    if tt < cyc['to_sleep']:
        return 'Locked', 'Sleep', tt, True
    tt -= cyc['to_sleep']
    if tt < cyc['sleep']:
        return 'Sleep', 'Sleep', 0.0, False
    tt -= cyc['sleep']
    if tt < cyc['wake']:
        return 'Sleep', 'Locked', tt, True
    return 'Locked', 'Locked', 0.0, False


def _ease01(u):
    u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
    return u * u * (3.0 - 2.0 * u)


def overlay_state_params(pkg, state, t):
    """返回 (锁屏界面透明度, 解锁桌面状态栏透明度, 全天候减暗量 0~1)。
    Locked：锁屏完整界面；Unlock：锁屏界面淡出、桌面状态栏淡入；
    Sleep：保留锁屏界面并整体减暗；状态动画中按过渡进度平滑切换。"""
    if state == TRANS_STATE and pkg.get('has_transitions'):
        sA, sB, te, trans_phase = transition_timeline(pkg, t)
        if not trans_phase:
            state = sA
        else:
            dur = max(0.1, _pair_transition_duration(pkg, sA, sB))
            p = _ease01(te / dur)
            if sA == 'Locked' and sB == 'Unlock':
                return 1.0 - p, p, 0.0
            if sA == 'Unlock' and sB == 'Locked':
                return p, 1.0 - p, 0.0
            if sA == 'Locked' and sB == 'Sleep':
                return 1.0, 0.0, p
            if sA == 'Sleep' and sB == 'Locked':
                return 1.0, 0.0, 1.0 - p
            return 1.0, 0.0, 0.0
    if state == 'Unlock':
        return 0.0, 1.0, 0.0
    if state == 'Sleep':
        return 1.0, 0.0, 1.0
    return 1.0, 0.0, 0.0


def _alpha_scaled(im, op):
    """返回按比例缩放 alpha 的副本（op>=1 时直接返回原图）。"""
    if op >= 0.999:
        return im
    out = im.copy()
    a = out.split()[3].point(lambda v: int(v * op))
    out.putalpha(a)
    return out


_DIM_LUT_CACHE = {}


def _dim_lut(q):
    lut = _DIM_LUT_CACHE.get(q)
    if lut is None:
        lut = [int(i * q / 255.0) for i in range(256)]
        if len(_DIM_LUT_CACHE) > 64:
            _DIM_LUT_CACHE.clear()
        _DIM_LUT_CACHE[q] = lut
    return lut


def _dim_rgba(im, k):
    """把 RGBA 图层的 RGB 乘上亮度系数 k（alpha 不变），用于全天候只压暗壁纸/人物、不压暗时钟。"""
    if k >= 0.999:
        return im
    q = max(0, min(255, int(round(k * 255.0))))
    lut = _dim_lut(q)
    r, g, b, a = im.split()
    return Image.merge('RGBA', (r.point(lut), g.point(lut), b.point(lut), a))


def composite_time_ui(out, ui_parts_small, pkg, state, t):
    """CPU 路径：在背景与人物图层之间叠加锁屏日期/大时钟（真机景深效果）。"""
    if not ui_parts_small:
        return out
    lock_op, _desk_op, _dim = overlay_state_params(pkg, state, t)
    im = ui_parts_small.get('time')
    if lock_op > 0.001 and im is not None:
        out.alpha_composite(_alpha_scaled(im, lock_op))
    return out


def composite_front_ui(out, ui_parts_small, pkg, state, t):
    """CPU 路径：在人物图层之上叠加锁屏按钮/横条、状态栏、桌面栏、灵动岛与横条，再返回画面。"""
    if not ui_parts_small:
        return out
    lock_op, desk_op, dim = overlay_state_params(pkg, state, t)
    if desk_op > 0.001:
        out.alpha_composite(_alpha_scaled(ui_parts_small['desk'], desk_op))
    if lock_op > 0.001:
        if 'lock_rest' in ui_parts_small and 'status' in ui_parts_small:
            out.alpha_composite(_alpha_scaled(ui_parts_small['lock_rest'], lock_op))
            _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
            if _sop > 0.001:
                out.alpha_composite(_alpha_scaled(ui_parts_small['status'], _sop))
        elif 'lock_aod' in ui_parts_small and 'status' in ui_parts_small:
            out.alpha_composite(_alpha_scaled(ui_parts_small['lock_aod'], lock_op))
            _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
            if _sop > 0.001:
                out.alpha_composite(_alpha_scaled(ui_parts_small['status'], _sop))
        else:
            out.alpha_composite(_alpha_scaled(ui_parts_small['lock'], lock_op))
    out.alpha_composite(ui_parts_small['hw'])
    return out


def composite_state_ui(out, ui_parts_small, pkg, state, t):
    """旧接口（扁平画面用，非真机景深路径）：一次性叠齐全套 UI。"""
    lock_op, desk_op, dim = overlay_state_params(pkg, state, t)
    if dim > 0.001:
        da = int(round(255 * SLEEP_DIM_STRENGTH * dim))
        if da > 0:
            out.alpha_composite(Image.new('RGBA', out.size, (0, 0, 0, da)))
    if ui_parts_small:
        if desk_op > 0.001:
            out.alpha_composite(_alpha_scaled(ui_parts_small['desk'], desk_op))
        if lock_op > 0.001:
            if 'lock_aod' in ui_parts_small and 'status' in ui_parts_small:
                out.alpha_composite(_alpha_scaled(ui_parts_small['lock_aod'], lock_op))
                _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                if _sop > 0.001:
                    out.alpha_composite(_alpha_scaled(ui_parts_small['status'], _sop))
            else:
                out.alpha_composite(_alpha_scaled(ui_parts_small['lock'], lock_op))
        out.alpha_composite(ui_parts_small['hw'])
    return out


def layer_geom_transition(pkg, gi, L, states, from_s, to_s, elapsed, t):
    """状态过渡中的图层几何/透明度：两端状态值按各自过渡弹簧进度插值；无显式参数的属性用默认弹簧近似。"""
    gA = layer_geom(L, states, from_s, t)
    gB = layer_geom(L, states, to_s, t)
    if gA == gB:
        return gA
    tl = pkg.get('transitions') or []
    trs = tl[gi] if 0 <= gi < len(tl) else []
    keys = ('bounds.size.width', 'bounds.size.height', 'position.x', 'position.y',
            'opacity', 'transform.rotation.z')
    out = []
    for a, b, key in zip(gA, gB, keys):
        if abs(a - b) < 1e-9:
            out.append(a)
            continue
        params = _find_transition_params(trs, from_s, to_s, L['id'], key) or DEFAULT_SPRING
        p = _spring_progress_at(elapsed, params)
        out.append(a + (b - a) * p)
    return tuple(out)


def layer_geom(L, states, state, t):
    """计算某图层在 state 状态下、时刻 t 的几何/透明度：(w, h, x, y, op, rot)。"""
    st = states.get(state, {}).get(L['id'], {})
    anm = {}
    if t > 0.0 and L['anims']:
        for a in L['anims']:
            anm[a['kp']] = _eval_anim(a, t)
    w = st.get('bounds.size.width', L['w'])
    h = st.get('bounds.size.height', L['h'])
    if 'bounds.size.width' in anm and 'bounds.size.width' not in st:
        w = anm['bounds.size.width']
    if 'bounds.size.height' in anm and 'bounds.size.height' not in st:
        h = anm['bounds.size.height']
    scale = st.get('transform.scale', anm.get('transform.scale', 1.0))
    w *= scale
    h *= scale
    if 'position.x' in st:
        x = st['position.x']
    elif 'position.x' in anm:
        x = anm['position.x']
    elif 'position' in anm:
        x = anm['position'][0]
    else:
        x = L['x']
    if 'position.y' in st:
        y = st['position.y']
    elif 'position.y' in anm:
        y = anm['position.y']
    elif 'position' in anm:
        y = anm['position'][1]
    else:
        y = L['y']
    y += anm.get('transform.translation.y', 0.0)
    op = st.get('opacity', anm.get('opacity', L['op']))
    rot = st.get('transform.rotation.z', anm.get('transform.rotation.z', L['rot']))
    return w, h, x, y, op, rot


def render_tendies_frame(pkg, state='Locked', t=0.0, scale=1.0):
    """渲染某一状态在时刻 t（秒）的全尺寸帧；t=0 即动画首帧。返回 RGB 图。
    scale>1 时按更高分辨率渲染（用于三态预览缓存，放大看也不糊）。"""
    W0, H0 = pkg['W'], pkg['H']
    sc = float(scale) if scale and scale > 0 else 1.0
    W = max(1, int(round(W0 * sc)))
    H = max(1, int(round(H0 * sc)))
    sx = W / float(W0)
    sy = H / float(H0)
    z, orig_cache, res_cache = pkg['z'], pkg['orig'], pkg['resized']
    cv = Image.new('RGBA', (W, H), pkg['back_rgb'] + (255,))
    trans_on = (state == TRANS_STATE and pkg.get('has_transitions'))
    if trans_on:
        sA, sB, te, trans_phase = transition_timeline(pkg, t)
    for gi, (layers, states) in enumerate(pkg['groups']):
        for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
            if trans_on:
                if trans_phase:
                    g = layer_geom_transition(pkg, gi, L, states, sA, sB, te, t)
                else:
                    g = layer_geom(L, states, sA, t)
            else:
                g = layer_geom(L, states, state, t)
            w, h, x, y, op, rot = g
            if op <= 0.001:
                continue
            if sc != 1.0:
                w *= sx
                h *= sy
                x *= sx
                y *= sy
            px_f = x - w / 2.0
            py_f = (H - y) - h / 2.0
            margin = max(w, h) if abs(rot) > 1e-4 else 0.0
            if (px_f + w + margin <= 0 or px_f - margin >= W or
                    py_f + h + margin <= 0 or py_f - margin >= H):
                continue                            # 完全在屏幕外，直接跳过
            iw, ih = max(1, int(round(w))), max(1, int(round(h)))
            key = (L['asset'], iw, ih)
            im = res_cache.get(key)
            if im is None:
                if L['asset'] not in orig_cache:
                    try:
                        orig_cache[L['asset']] = Image.open(io.BytesIO(z.read(L['asset']))).convert('RGBA')
                    except KeyError:
                        orig_cache[L['asset']] = None
                im0 = orig_cache[L['asset']]
                if im0 is None:
                    continue
                # 若同素材已有尺寸接近的缓存（动画缩放 1~3% 时），从它快速缩放，避免每帧重采样大图
                src = im0
                best_ratio = 1.35
                for (a, cw0, ch0), cim in res_cache.items():
                    # v8: 只复用比目标更大的缓存（相当于降采样），禁止小图放大，避免缩放动画越画越糊
                    if a == L['asset'] and cw0 >= iw and ch0 >= ih:
                        rat = max(cw0 / float(iw), ch0 / float(ih))
                        if rat < best_ratio:
                            best_ratio = rat
                            src = cim
                if src is im0:
                    im = im0.resize((iw, ih), Image.LANCZOS)
                else:
                    im = src.resize((iw, ih), Image.LANCZOS)
                if len(res_cache) > 260:
                    res_cache.pop(next(iter(res_cache)))
                res_cache[key] = im
            if abs(rot) > 1e-4:                     # CA 正角度在 iOS(y 向下)为顺时针，PIL 为逆时针
                im = im.rotate(-math.degrees(rot), expand=True, resample=Image.BICUBIC)
            if op < 0.999:
                im = im.copy()
                a = im.split()[3].point(lambda v: int(v * op))
                im.putalpha(a)
            px = int(round(x - im.width / 2))
            py = int(round((H - y) - im.height / 2))
            dx0, dy0 = max(0, px), max(0, py)
            dx1, dy1 = min(cv.width, px + im.width), min(cv.height, py + im.height)
            if dx1 <= dx0 or dy1 <= dy0:
                continue
            piece = im.crop((dx0 - px, dy0 - py, dx1 - px, dy1 - py))
            cv.alpha_composite(piece, (dx0, dy0))
    return cv.convert('RGB')


def _geom_time_invariant(L, states, state):
    """该图层在 state 状态下的几何/透明度是否与时间无关（采样多个时刻判断），
    时间无关的图层可以一次性烘焙进静态底图，避免逐帧重复重采样导致画面越来越糊。"""
    if not L['anims']:
        return True
    g0 = layer_geom(L, states, state, 0.001)
    for tt in (0.37, 1.13, 2.9, 6.7):
        g = layer_geom(L, states, state, tt)
        for a, b in zip(g0, g):
            if abs(a - b) > 1e-6:
                return False
    return True


class ThumbRenderer:
    """按单个机型的缩略图尺寸直接渲染动画帧（不调用显卡，纯 CPU PIL）：
    静态图层一次性预合成为背景块，动态图层逐帧用缓存小图叠加。"""
    def __init__(self, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False, fast=False):
        self.pkg = pkg
        self.dev = dev
        self.TH = TH
        self.prefer_orig = bool(prefer_orig)   # 放大预览：直接用原图，避免把 1x 缓存再放大糊掉
        self.fast = bool(fast)                 # 视频导出加速：动态图层用双线性重采样
        W, H, top = dev[1], dev[2], dev[4]
        self.tw = tw = round(W * TH / H)
        s = max(W / bw, H / bh)
        cw, ch = W / s, H / s
        self.x0 = (bw - cw) / 2.0
        if anchor == 'top':
            y0 = 0.0
        elif anchor == 'bottom':
            y0 = bh - ch
        else:
            y0 = (bh - ch) / 2.0
        self.y0 = max(0.0, min(bh - ch, y0))
        self.kx = tw / cw
        self.ky = TH / ch
        self.base_h = pkg['H']
        parts = _ui_parts(W, H, top) if with_ui else None
        self.ui_parts = ({k: v.resize((tw, TH), Image.LANCZOS) for k, v in parts.items()}
                         if parts else None)
        self.ui_t = (Image.alpha_composite(self.ui_parts['hw'], self.ui_parts['lock'])
                     if self.ui_parts else None)
        r = corner_radius(W, top, H)
        self.mask = device_mask((tw, TH), top, max(1, round(r * TH / H)))
        self.small = {}      # (asset, iw, ih) -> RGBA 缩略小图
        self.prepped = {}    # state -> (base_img, rest_list)

    def _get_img(self, asset, iw, ih, fw, fh):
        key = (asset, iw, ih)
        im = self.small.get(key)
        if im is not None:
            return im
        pkg = self.pkg
        # 同一壁纸包的多台机型共享缩略图缓存，避免每台机重复把大图缩放数十次
        gcache = pkg.setdefault('_small_cache', {})
        gkey = (asset, iw, ih, bool(self.prefer_orig))
        im = gcache.get(gkey)
        if im is not None:
            self.small[key] = im
            return im
        src = None
        if not self.prefer_orig:
            src = pkg['resized'].get((asset, fw, fh))
        if src is None:
            best = None
            br = 1.35
            for (a, cw0, ch0), cim in self.small.items():
                # v8: 只允许“拿更大的缓存缩小”。过去允许小图放大复用，
                # 图层前后缩放时会一路用越来越小的源图插值，越画越糊。
                if a == asset and cw0 >= iw and ch0 >= ih:
                    rat = max(cw0 / float(iw), ch0 / float(ih))
                    if rat < br:
                        br = rat
                        best = cim
            src = best
        if src is None:
            if asset not in pkg['orig']:
                try:
                    pkg['orig'][asset] = Image.open(io.BytesIO(pkg['z'].read(asset))).convert('RGBA')
                except KeyError:
                    pkg['orig'][asset] = None
            src = pkg['orig'][asset]
            if src is None:
                return None
            # v8: 大图缩小先用 box 快速降采样（reduce），再用 LANCZOS 收尾。
            # 锐度与直接 LANCZOS 基本一致，但 6MP 素材每帧省下几十毫秒。
            _k = min(src.width // max(1, iw), src.height // max(1, ih))
            if _k >= 3:
                _rc = pkg.setdefault('_reduce_cache', {})
                _rk = (asset, _k - 1)
                _rim = _rc.get(_rk)
                if _rim is None:
                    _rim = src.reduce(_k - 1)
                    if len(_rc) > 24:
                        _rc.clear()
                    _rc[_rk] = _rim
                src = _rim
            im = src.resize((iw, ih), Image.LANCZOS)
        else:
            im = src.resize((iw, ih), Image.LANCZOS)  # v8: 由大缩小，用 LANCZOS 保持锐利
        if len(self.small) > 48:
            try:
                self.small.pop(next(iter(self.small)))
            except Exception:
                pass
        self.small[key] = im
        if len(gcache) > 300:
            try:
                gcache.pop(next(iter(gcache)))
            except Exception:
                pass
        gcache[gkey] = im
        return im

    def _draw_layer(self, dst, L, g, bright=1.0):
        w, h, x, y, op, rot = g
        if op <= 0.001:
            return
        kx, ky = self.kx, self.ky
        ww, hh = w * kx, h * ky
        px = (x - w / 2.0 - self.x0) * kx
        py = ((self.base_h - y) - h / 2.0 - self.y0) * ky
        margin = max(ww, hh) if abs(rot) > 1e-4 else 0.0
        if (px + ww + margin <= 0 or px - margin >= self.tw or
                py + hh + margin <= 0 or py - margin >= self.TH):
            return
        iw, ih = max(1, int(round(ww))), max(1, int(round(hh)))
        im = self._get_img(L['asset'], iw, ih, int(round(w)), int(round(h)))
        if im is None:
            return
        if abs(rot) > 1e-4:
            # expand=True 后画布中心不变；粘贴点必须按旋转后尺寸重新算，否则旋转中心会偏移
            im = im.rotate(-math.degrees(rot), expand=True, resample=Image.BICUBIC)
            px += ww / 2.0 - im.width / 2.0
            py += hh / 2.0 - im.height / 2.0
        if op < 0.999:
            im = im.copy()
            a = im.split()[3].point(lambda v: int(v * op))
            im.putalpha(a)
        if bright < 0.999:
            im = _dim_rgba(im, bright)
        pxi, pyi = int(round(px)), int(round(py))
        if pxi >= 0 and pyi >= 0 and pxi + im.width <= dst.width and pyi + im.height <= dst.height:
            dst.alpha_composite(im, (pxi, pyi))     # 整块都在画布内：不用裁，省掉一次 copy
            return
        dx0, dy0 = max(0, pxi), max(0, pyi)
        dx1, dy1 = min(dst.width, pxi + im.width), min(dst.height, pyi + im.height)
        if dx1 <= dx0 or dy1 <= dy0:
            return
        piece = im.crop((dx0 - pxi, dy0 - pyi, dx1 - pxi, dy1 - pyi))
        dst.alpha_composite(piece, (dx0, dy0))

    def _prep(self, state):
        res = self.prepped.get(state)
        if res is not None:
            return res
        tw, TH = self.tw, self.TH
        seq = []
        cur = Image.new('RGBA', (tw, TH), self.pkg['back_rgb'] + (255,))
        cur_on = True
        boundary = False

        def _flush():
            nonlocal cur, cur_on
            if cur_on and cur is not None:
                seq.append(('static', cur))
                cur = None
                cur_on = False

        for gi, (layers, states) in enumerate(self.pkg['groups']):
            if gi == 1:
                # 背景组画完：插入大时钟层，随后才画 Floating 人物组（真机景深遮挡）
                _flush()
                seq.append(('time', None))
                boundary = True
            for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
                g0 = layer_geom(L, states, state, 0.001)
                if L['anims'] and not _geom_time_invariant(L, states, state):
                    _flush()
                    seq.append(('dyn', (L, states)))
                else:
                    if not cur_on:
                        cur = Image.new('RGBA', (tw, TH), (0, 0, 0, 0))
                        cur_on = True
                    self._draw_layer(cur, L, g0)
        _flush()
        if not boundary:
            seq.append(('time', None))
        if seq and seq[0][0] == 'static':
            res = (seq[0][1], seq[1:])
        else:
            res = (Image.new('RGBA', (tw, TH), self.pkg['back_rgb'] + (255,)), seq)
        self.prepped[state] = res
        return res

    def _prep_pair(self, sA, sB):
        """过渡帧的静态底图缓存：两态之间几何不变的图层只烘焙一次，只有真正在动的图层逐帧绘制。"""
        key = ('pair', sA, sB)
        res = self.prepped.get(key)
        if res is not None:
            return res
        tw, TH = self.tw, self.TH
        seq = []
        cur = Image.new('RGBA', (tw, TH), self.pkg['back_rgb'] + (255,))
        cur_on = True
        boundary = False

        def _flush():
            nonlocal cur, cur_on
            if cur_on and cur is not None:
                seq.append(('static', cur))
                cur = None
                cur_on = False

        for gi, (layers, states) in enumerate(self.pkg['groups']):
            if gi == 1:
                _flush()
                seq.append(('time', None))
                boundary = True
            for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
                gA = layer_geom(L, states, sA, 0.001)
                gB = layer_geom(L, states, sB, 0.001)
                moving = any(abs(a - b) > 1e-6 for a, b in zip(gA, gB))
                _dyn = moving
                if not _dyn and L['anims']:
                    _dyn = not (_geom_time_invariant(L, states, sA) and
                                _geom_time_invariant(L, states, sB))
                if _dyn:
                    _flush()
                    seq.append(('dyn', (L, states, gi)))
                else:
                    if not cur_on:
                        cur = Image.new('RGBA', (tw, TH), (0, 0, 0, 0))
                        cur_on = True
                    self._draw_layer(cur, L, gA)
        _flush()
        if not boundary:
            seq.append(('time', None))
        if seq and seq[0][0] == 'static':
            res = (seq[0][1], seq[1:])
        else:
            res = (Image.new('RGBA', (tw, TH), self.pkg['back_rgb'] + (255,)), seq)
        self.prepped[key] = res
        return res

    def _render_transition(self, t):
        sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
        if not trans_phase:
            # 停在某个状态里：走状态渲染路径，复用静态底图缓存（原来这里每帧重画全部图层，又慢又糊）
            return self.render(sA, t)
        base, rest = self._prep_pair(sA, sB)
        _lo, _do, dim = overlay_state_params(self.pkg, TRANS_STATE, t)
        k = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))
        out = _dim_rgba(base, k) if k < 0.999 else base.copy()
        for kind, obj in rest:
            if kind == 'time':
                composite_time_ui(out, self.ui_parts, self.pkg, TRANS_STATE, t)
                continue
            if kind == 'static':
                out.alpha_composite(_dim_rgba(obj, k) if k < 0.999 else obj)
                continue
            L, states, gi = obj
            self._draw_layer(out, L, layer_geom_transition(self.pkg, gi, L, states, sA, sB, te, t), bright=k)
        composite_front_ui(out, self.ui_parts, self.pkg, TRANS_STATE, t)
        out.putalpha(self.mask)
        return out

    def render(self, state, t):
        if state == TRANS_STATE and self.pkg.get('has_transitions'):
            return self._render_transition(t)
        base, rest = self._prep(state)
        _lo, _do, dim = overlay_state_params(self.pkg, state, t)
        k = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))
        out = _dim_rgba(base, k) if k < 0.999 else base.copy()
        for kind, obj in rest:
            if kind == 'time':
                composite_time_ui(out, self.ui_parts, self.pkg, state, t)
            elif kind == 'static':
                out.alpha_composite(_dim_rgba(obj, k) if k < 0.999 else obj)
            else:
                L, states = obj
                self._draw_layer(out, L, layer_geom(L, states, state, t), bright=k)
        composite_front_ui(out, self.ui_parts, self.pkg, state, t)
        out.putalpha(self.mask)
        return out


# ---------------------------------------------------------------- 显卡(OpenGL)渲染
_GL_CTX = None
_GL_FAILED = False

_GL_VS = """#version 330 core
layout(location = 0) in vec2 in_pos;
layout(location = 1) in vec2 in_uv;
uniform vec2 u_res;
uniform vec4 u_rect;    // 中心x, 中心y, 宽, 高（原点在左上角，单位像素）
uniform float u_rot;
out vec2 v_uv;
void main() {
    vec2 local = (in_pos - 0.5) * u_rect.zw;
    float c = cos(u_rot), s = sin(u_rot);
    vec2 r = vec2(local.x * c - local.y * s, local.x * s + local.y * c);
    vec2 px = u_rect.xy + r;
    vec2 ndc = vec2(px.x / u_res.x * 2.0 - 1.0, 1.0 - px.y / u_res.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_uv = in_uv;
}
"""

_GL_FS = """#version 330 core
in vec2 v_uv;
uniform sampler2D u_tex;
uniform float u_opacity;
uniform float u_bright;
out vec4 f_color;
void main() {
    vec4 c = texture(u_tex, v_uv);
    f_color = vec4(c.rgb * u_bright, c.a * u_opacity);
}
"""


def gpu_info():
    """返回显卡渲染器名称；不可用时返回 None。"""
    global _GL_CTX, _GL_FAILED
    if _GL_CTX is not None:
        return _GL_CTX['renderer']
    if _GL_FAILED:
        return None
    try:
        _get_gl()
        return _GL_CTX['renderer']
    except Exception:
        return None


def _compile_gl_shader(GL, sh_type, src):
    sh = GL.glCreateShader(sh_type)
    if not sh:
        raise RuntimeError('glCreateShader returned 0')
    buf = ctypes.create_string_buffer(src.encode())
    arr = (ctypes.POINTER(ctypes.c_char) * 1)(ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    GL.glShaderSource(sh, 1, arr, None)
    GL.glCompileShader(sh)
    ok = GL.GLint()
    GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS, ctypes.byref(ok))
    if not ok.value:
        log = ctypes.create_string_buffer(2048)
        ln = GL.GLsizei()
        GL.glGetShaderInfoLog(sh, 2048, ctypes.byref(ln), log)
        raise RuntimeError('shader compile failed: %s' % log.value[:200])
    return sh


def _build_gl_quad(GL, vs_src, fs_src, extra_uniforms=()):
    vs = _compile_gl_shader(GL, GL.GL_VERTEX_SHADER, vs_src)
    fs = _compile_gl_shader(GL, GL.GL_FRAGMENT_SHADER, fs_src)
    prog = GL.glCreateProgram()
    GL.glAttachShader(prog, vs)
    GL.glAttachShader(prog, fs)
    GL.glLinkProgram(prog)
    ok = GL.GLint()
    GL.glGetProgramiv(prog, GL.GL_LINK_STATUS, ctypes.byref(ok))
    if not ok.value:
        raise RuntimeError('shader link failed')
    verts = (ctypes.c_float * 24)(0, 0, 0, 0,  1, 0, 1, 0,  1, 1, 1, 1,
                                  0, 0, 0, 0,  1, 1, 1, 1,  0, 1, 0, 1)
    vao = GL.GLuint()
    GL.glGenVertexArrays(1, ctypes.byref(vao))
    GL.glBindVertexArray(vao)
    vbo = GL.GLuint()
    GL.glGenBuffers(1, ctypes.byref(vbo))
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
    GL.glBufferData(GL.GL_ARRAY_BUFFER, ctypes.sizeof(verts), verts, GL.GL_STATIC_DRAW)
    GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 16, ctypes.c_void_p(0))
    GL.glEnableVertexAttribArray(0)
    GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, False, 16, ctypes.c_void_p(8))
    GL.glEnableVertexAttribArray(1)
    d = dict(prog=prog, vao=vao, vbo=vbo,
             u_res=GL.glGetUniformLocation(prog, b'u_res'),
             u_rect=GL.glGetUniformLocation(prog, b'u_rect'),
             u_rot=GL.glGetUniformLocation(prog, b'u_rot'),
             u_op=GL.glGetUniformLocation(prog, b'u_opacity'),
             u_tex=GL.glGetUniformLocation(prog, b'u_tex'))
    for name in extra_uniforms:
        d[name] = GL.glGetUniformLocation(prog, name.encode())
    return d


def _make_gl_ctx(win):
    """在给定 pyglet 窗口的 OpenGL 上下文里编译旧版离屏渲染着色器。"""
    import pyglet.gl as GL
    renderer = win.context.get_info().get_renderer()
    d = _build_gl_quad(GL, _GL_VS, _GL_FS, ('u_bright',))
    return dict(window=win, GL=GL, renderer=renderer, **d)


def _get_gl():
    global _GL_CTX, _GL_FAILED
    if _GL_CTX is not None:
        return _GL_CTX
    if _GL_FAILED:
        raise RuntimeError('OpenGL 不可用')
    try:
        import pyglet
        # 隐藏窗口仅用来拿 OpenGL 上下文，不做显示
        win = pyglet.window.Window(width=16, height=16, visible=False)
        ctx = _make_gl_ctx(win)
        _GL_CTX = ctx
        return ctx
    except Exception:
        _GL_FAILED = True
        raise


def _gl_make_tex(ctx, img):
    GL = ctx['GL']
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    w, h = img.size
    data = img.tobytes()
    buf = ctypes.create_string_buffer(data, len(data))
    tex = GL.GLuint()
    GL.glGenTextures(1, ctypes.byref(tex))
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA,
                    GL.GL_UNSIGNED_BYTE, ctypes.cast(buf, ctypes.c_void_p))
    return tex


class GpuThumbRenderer:
    """显卡(OpenGL)渲染的单机型缩略动画：
    静态图层在 CPU 一次性预合成后传成贴图，动态图层的位移/缩放/旋转/透明度由 GPU 每帧合成，
    再把结果读回给 Tk 显示。"""
    def __init__(self, pkg, dev, bw, bh, anchor, with_ui, TH):
        ctx = _get_gl()
        self.ctx = ctx
        self.pkg = pkg
        self.cpu = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, TH)
        self.x0 = self.cpu.x0
        self.y0 = self.cpu.y0
        self.kx = self.cpu.kx
        self.ky = self.cpu.ky
        self.base_h = self.cpu.base_h
        self.tw = self.cpu.tw
        self.TH = TH
        self.mask = self.cpu.mask
        self._textures = []
        self._state_cache = {}
        self._closed = False
        GL = ctx['GL']
        fb = GL.GLuint()
        GL.glGenFramebuffers(1, ctypes.byref(fb))
        tex = GL.GLuint()
        GL.glGenTextures(1, ctypes.byref(tex))
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, self.tw, TH, 0,
                        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fb)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                                  GL.GL_TEXTURE_2D, tex, 0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        self.fbo = fb
        self.fbo_tex = tex
        self._textures.append(tex)
        self.buf = ctypes.create_string_buffer(self.tw * TH * 4)
        self.ui_t = self.cpu.ui_t
        self.ui_texs = {}
        if self.cpu.ui_parts:
            for _k, _im in self.cpu.ui_parts.items():
                _t = _gl_make_tex(ctx, _im)
                self._textures.append(_t)
                self.ui_texs[_k] = _t
        self._black_tex = _gl_make_tex(ctx, Image.new('RGBA', (1, 1), (0, 0, 0, 255)))
        self._textures.append(self._black_tex)

    def _prep_transition_gpu(self):
        items = []
        for gi, (layers, states) in enumerate(self.pkg['groups']):
            if gi == 1:
                items.append(('time', None))
            for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
                _gs = [layer_geom(L, states, _sn, 0.0) for _sn in ('Locked', 'Unlock', 'Sleep')]
                _vis = [g for g in _gs if g[4] > 0.001] or _gs
                g0 = max(_vis, key=lambda g: g[0] * g[1])
                w0, h0 = g0[0], g0[1]
                iw = max(1, int(round(w0 * self.kx)))
                ih = max(1, int(round(h0 * self.ky)))
                img = self.cpu._get_img(L['asset'], iw, ih, int(round(w0)), int(round(h0)))
                if img is None:
                    continue
                tex = _gl_make_tex(self.ctx, img)
                self._textures.append(tex)
                items.append(('trans', (gi, L, states, tex)))
        self.cpu.small.clear()
        self.cpu.prepped.clear()
        return items

    def _prep_gpu(self, state):
        cached = self._state_cache.get(state)
        if cached is not None:
            return cached
        if state == TRANS_STATE and self.pkg.get('has_transitions'):
            items = self._prep_transition_gpu()
            self._state_cache[state] = items
            return items
        base, rest = self.cpu._prep(state)
        items = []
        t = _gl_make_tex(self.ctx, base)
        self._textures.append(t)
        items.append(('static', t))
        for kind, obj in rest:
            if kind == 'time':
                items.append(('time', None))
                continue
            if kind == 'static':
                t = _gl_make_tex(self.ctx, obj)
                self._textures.append(t)
                items.append(('static', t))
            else:
                L, states = obj
                g0 = layer_geom(L, states, state, 0.0)
                w0, h0 = g0[0], g0[1]
                iw = max(1, int(round(w0 * self.kx)))
                ih = max(1, int(round(h0 * self.ky)))
                img = self.cpu._get_img(L['asset'], iw, ih, int(round(w0)), int(round(h0)))
                if img is None:
                    continue
                tex = _gl_make_tex(self.ctx, img)
                self._textures.append(tex)
                items.append(('dyn', (L, states, tex)))
        self.cpu.small.clear()
        self.cpu.prepped.clear()
        self._state_cache[state] = items
        return items

    def _draw(self, tex, cx, cy, w, h, rot, op, bright=1.0):
        GL = self.ctx['GL']
        ctx = self.ctx
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glUniform4f(ctx['u_rect'], float(cx), float(cy), float(w), float(h))
        GL.glUniform1f(ctx['u_rot'], float(rot))
        GL.glUniform1f(ctx['u_op'], float(op))
        GL.glUniform1f(ctx['u_bright'], float(bright))
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)

    def render(self, state, t):
        items = self._prep_gpu(state)
        trans_on = (state == TRANS_STATE and self.pkg.get('has_transitions'))
        if trans_on:
            sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
        lock_op, desk_op, dim = overlay_state_params(self.pkg, state, t)
        kdim = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))
        ctx = self.ctx
        GL = ctx['GL']
        tw, TH = self.tw, self.TH
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glViewport(0, 0, tw, TH)
        r, g, b = self.pkg['back_rgb']
        GL.glClearColor(r / 255.0, g / 255.0, b / 255.0, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUseProgram(ctx['prog'])
        GL.glUniform2f(ctx['u_res'], float(tw), float(TH))
        GL.glUniform1i(ctx['u_tex'], 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindVertexArray(ctx['vao'])
        for kind, obj in items:
            if kind == 'time':
                if lock_op > 0.001 and 'time' in self.ui_texs:
                    self._draw(self.ui_texs['time'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                continue
            if kind == 'static':
                self._draw(obj, tw / 2.0, TH / 2.0, tw, TH, 0.0, 1.0, kdim)
            else:
                if kind == 'trans':
                    gi2, L, states, tex = obj
                    if trans_phase:
                        w, h, x, y, op, rot = layer_geom_transition(self.pkg, gi2, L, states, sA, sB, te, t)
                    else:
                        w, h, x, y, op, rot = layer_geom(L, states, sA, t)
                else:
                    L, states, tex = obj
                    w, h, x, y, op, rot = layer_geom(L, states, state, t)
                if op <= 0.001:
                    continue
                cx = (x - self.x0) * self.kx
                cy = ((self.base_h - y) - self.y0) * self.ky
                ww = w * self.kx
                hh = h * self.ky
                margin = max(ww, hh) if abs(rot) > 1e-4 else 0.0
                if (cx + ww / 2 + margin <= 0 or cx - ww / 2 - margin >= tw or
                        cy + hh / 2 + margin <= 0 or cy - hh / 2 - margin >= TH):
                    continue
                self._draw(tex, cx, cy, ww, hh, rot, op, kdim)
        if self.ui_texs:
            if desk_op > 0.001:
                self._draw(self.ui_texs['desk'], tw / 2.0, TH / 2.0, tw, TH, 0.0, desk_op)
            if lock_op > 0.001:
                if 'lock_rest' in self.ui_texs and 'status' in self.ui_texs:
                    self._draw(self.ui_texs['lock_rest'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                    if _sop > 0.001:
                        self._draw(self.ui_texs['status'], tw / 2.0, TH / 2.0, tw, TH, 0.0, _sop)
                elif 'lock_aod' in self.ui_texs and 'status' in self.ui_texs:
                    self._draw(self.ui_texs['lock_aod'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                    if _sop > 0.001:
                        self._draw(self.ui_texs['status'], tw / 2.0, TH / 2.0, tw, TH, 0.0, _sop)
                else:
                    self._draw(self.ui_texs['lock'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
            self._draw(self.ui_texs['hw'], tw / 2.0, TH / 2.0, tw, TH, 0.0, 1.0)
        GL.glReadPixels(0, 0, tw, TH, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, self.buf)
        img = Image.frombuffer('RGBA', (tw, TH), self.buf, 'raw', 'RGBA', 0, 1)
        img = img.transpose(Image.FLIP_TOP_BOTTOM)
        img.putalpha(self.mask)
        return img

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            GL = self.ctx['GL']
            if self._textures:
                arr = (GL.GLuint * len(self._textures))(*self._textures)
                GL.glDeleteTextures(len(self._textures), arr)
            GL.glDeleteFramebuffers(1, ctypes.byref(self.fbo))
        except Exception:
            pass
        self._textures = []


_GL_FS_DIRECT = """#version 330 core
in vec2 v_uv;
uniform sampler2D u_tex;
uniform sampler2D u_mask;
uniform float u_opacity;
uniform int u_flip;
uniform int u_use_mask;
uniform vec4 u_tint;
uniform int u_bicubic;
out vec4 f_color;
vec4 _tex_bicubic(sampler2D tex, vec2 uv) {
    // v9: Catmull-Rom 双三次采样（4x4 texel），缩放/旋转/亚像素位移时保持线条锐利
    vec2 size = vec2(textureSize(tex, 0));
    vec2 pos = uv * size - 0.5;
    vec2 fl = floor(pos);
    vec2 f = pos - fl;
    float x2 = f.x * f.x, x3 = x2 * f.x;
    float y2 = f.y * f.y, y3 = y2 * f.y;
    vec4 wx = vec4(-0.5 * x3 + x2 - 0.5 * f.x,
                    1.5 * x3 - 2.5 * x2 + 1.0,
                   -1.5 * x3 + 2.0 * x2 + 0.5 * f.x,
                    0.5 * x3 - 0.5 * x2);
    vec4 wy = vec4(-0.5 * y3 + y2 - 0.5 * f.y,
                    1.5 * y3 - 2.5 * y2 + 1.0,
                   -1.5 * y3 + 2.0 * y2 + 0.5 * f.y,
                    0.5 * y3 - 0.5 * y2);
    ivec2 base = ivec2(fl);
    ivec2 hi = ivec2(size) - 1;
    vec4 sum = vec4(0.0);
    for (int j = 0; j < 4; j++) {
        vec4 row = vec4(0.0);
        for (int i = 0; i < 4; i++) {
            row += wx[i] * texelFetch(tex, clamp(base + ivec2(i - 1, j - 1), ivec2(0), hi), 0);
        }
        sum += wy[j] * row;
    }
    return sum;
}
void main() {
    vec2 tuv = v_uv;
    if (u_flip == 1) tuv.y = 1.0 - tuv.y;
    vec4 c = (u_bicubic == 1 ? _tex_bicubic(u_tex, tuv) : texture(u_tex, tuv)) * u_tint;
    float a = c.a * u_opacity;
    if (u_use_mask == 1) a *= texture(u_mask, v_uv).r;
    f_color = vec4(c.rgb, a);
}
"""


def _make_direct_ctx(win):
    """给直绘窗口建立带圆角蒙版/翻转/着色支持的着色器上下文。"""
    import pyglet.gl as GL
    renderer = win.context.get_info().get_renderer()
    try:
        d = _build_gl_quad(GL, _GL_VS, _GL_FS_DIRECT,
                           ('u_mask', 'u_use_mask', 'u_flip', 'u_tint', 'u_bicubic'))
    except Exception:
        # 个别驱动首次创建上下文时偶尔返回空着色器，清空错误状态后再试一次
        try:
            while GL.glGetError() != GL.GL_NO_ERROR:
                pass
        except Exception:
            pass
        d = _build_gl_quad(GL, _GL_VS, _GL_FS_DIRECT,
                           ('u_mask', 'u_use_mask', 'u_flip', 'u_tint', 'u_bicubic'))
    ctx = dict(window=win, GL=GL, renderer=renderer, **d)
    white = Image.new('RGBA', (1, 1), (255, 255, 255, 255))
    ctx['white_tex'] = _gl_make_tex(ctx, white)
    return ctx


def gl_draw_tex(ctx, tex, x, y, w, h, opacity=1.0, rot=0.0, flip=0,
                use_mask=0, mask_tex=None, tint=(1.0, 1.0, 1.0, 1.0), bicubic=0):
    """把贴图画到当前帧缓冲。x/y 是左上角像素坐标（原点左上）。"""
    GL = ctx['GL']
    GL.glUseProgram(ctx['prog'])
    GL.glBindVertexArray(ctx['vao'])
    GL.glActiveTexture(GL.GL_TEXTURE0)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glUniform1i(ctx['u_tex'], 0)
    if mask_tex is not None:
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, mask_tex)
    GL.glUniform1i(ctx['u_mask'], 1)
    GL.glUniform4f(ctx['u_rect'], float(x + w / 2.0), float(y + h / 2.0), float(w), float(h))
    GL.glUniform1f(ctx['u_rot'], float(rot))
    GL.glUniform1f(ctx['u_op'], float(opacity))
    GL.glUniform1i(ctx['u_flip'], 1 if flip else 0)
    GL.glUniform1i(ctx['u_use_mask'], 1 if use_mask else 0)
    GL.glUniform4f(ctx['u_tint'], float(tint[0]), float(tint[1]), float(tint[2]), float(tint[3]))
    GL.glUniform1i(ctx['u_bicubic'], 1 if bicubic else 0)
    GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)


class GpuDirectDevice:
    """单机型 GPU 直绘：整帧在显存 FBO 里合成，再把 FBO 贴图直接画到窗口，
    全程不回读 CPU、不经过 PIL/Tk 图片。"""
    def __init__(self, ctx, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False, mipmap=False):
        self.ctx = ctx
        self.pkg = pkg
        self.cpu = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=prefer_orig)
        self.x0 = self.cpu.x0
        self.y0 = self.cpu.y0
        self.kx = self.cpu.kx
        self.ky = self.cpu.ky
        self.base_h = self.cpu.base_h
        self.tw = self.cpu.tw
        self.TH = TH
        self.mipmap = bool(mipmap)
        self._textures = []
        self._state_cache = {}
        self._closed = False
        self.mask_tex = _gl_make_tex(ctx, self.cpu.mask)
        self._textures.append(self.mask_tex)
        self._ui_tex = None
        self.ui_texs = {}
        if self.cpu.ui_parts:
            for _k, _im in self.cpu.ui_parts.items():
                _t = _gl_make_tex(ctx, _im)
                self._textures.append(_t)
                self.ui_texs[_k] = _t
        GL = ctx['GL']
        fb = GL.GLuint()
        GL.glGenFramebuffers(1, ctypes.byref(fb))
        tex = GL.GLuint()
        GL.glGenTextures(1, ctypes.byref(tex))
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR_MIPMAP_LINEAR if self.mipmap else GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, self.tw, TH, 0,
                        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fb)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                                  GL.GL_TEXTURE_2D, tex, 0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        self.fbo = fb
        self.fbo_tex = tex
        self._textures.append(tex)

    def _prep_transition_gpu(self):
        items = []
        for gi, (layers, states) in enumerate(self.pkg['groups']):
            if gi == 1:
                items.append(('time', None))
            for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
                _gs = [layer_geom(L, states, _sn, 0.0) for _sn in ('Locked', 'Unlock', 'Sleep')]
                _vis = [g for g in _gs if g[4] > 0.001] or _gs
                g0 = max(_vis, key=lambda g: g[0] * g[1])
                w0, h0 = g0[0], g0[1]
                iw = max(1, int(round(w0 * self.kx)))
                ih = max(1, int(round(h0 * self.ky)))
                img = self.cpu._get_img(L['asset'], iw, ih, int(round(w0)), int(round(h0)))
                if img is None:
                    continue
                tex = _gl_make_tex(self.ctx, img)
                self._textures.append(tex)
                items.append(('trans', (gi, L, states, tex)))
        self.cpu.small.clear()
        self.cpu.prepped.clear()
        return items

    def _prep_gpu(self, state):
        cached = self._state_cache.get(state)
        if cached is not None:
            return cached
        if state == TRANS_STATE and self.pkg.get('has_transitions'):
            items = self._prep_transition_gpu()
            self._state_cache[state] = items
            return items
        base, rest = self.cpu._prep(state)
        items = []
        t = _gl_make_tex(self.ctx, base)
        self._textures.append(t)
        items.append(('static', t))
        for kind, obj in rest:
            if kind == 'time':
                items.append(('time', None))
                continue
            if kind == 'static':
                t = _gl_make_tex(self.ctx, obj)
                self._textures.append(t)
                items.append(('static', t))
            else:
                L, states = obj
                g0 = layer_geom(L, states, state, 0.0)
                w0, h0 = g0[0], g0[1]
                iw = max(1, int(round(w0 * self.kx)))
                ih = max(1, int(round(h0 * self.ky)))
                img = self.cpu._get_img(L['asset'], iw, ih, int(round(w0)), int(round(h0)))
                if img is None:
                    continue
                tex = _gl_make_tex(self.ctx, img)
                self._textures.append(tex)
                items.append(('dyn', (L, states, tex)))
        self.cpu.small.clear()
        self.cpu.prepped.clear()
        self._state_cache[state] = items
        return items

    def _render_fbo(self, state, t):
        items = self._prep_gpu(state)
        trans_on = (state == TRANS_STATE and self.pkg.get('has_transitions'))
        if trans_on:
            sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
        lock_op, desk_op, dim = overlay_state_params(self.pkg, state, t)
        kdim = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))
        tint_dim = (kdim, kdim, kdim, 1.0)
        ctx = self.ctx
        GL = ctx['GL']
        tw, TH = self.tw, self.TH
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glViewport(0, 0, tw, TH)
        r, g, b = self.pkg['back_rgb']
        GL.glClearColor(r / 255.0, g / 255.0, b / 255.0, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUseProgram(ctx['prog'])
        GL.glUniform2f(ctx['u_res'], float(tw), float(TH))
        GL.glBindVertexArray(ctx['vao'])
        for kind, obj in items:
            if kind == 'time':
                if lock_op > 0.001 and 'time' in self.ui_texs:
                    gl_draw_tex(ctx, self.ui_texs['time'], 0, 0, tw, TH, opacity=lock_op)
                continue
            if kind == 'static':
                gl_draw_tex(ctx, obj, 0, 0, tw, TH, tint=tint_dim)
            else:
                if kind == 'trans':
                    gi2, L, states, tex = obj
                    if trans_phase:
                        w, h, x, y, op, rot = layer_geom_transition(self.pkg, gi2, L, states, sA, sB, te, t)
                    else:
                        w, h, x, y, op, rot = layer_geom(L, states, sA, t)
                else:
                    L, states, tex = obj
                    w, h, x, y, op, rot = layer_geom(L, states, state, t)
                if op <= 0.001:
                    continue
                cx = (x - self.x0) * self.kx
                cy = ((self.base_h - y) - self.y0) * self.ky
                ww = w * self.kx
                hh = h * self.ky
                margin = max(ww, hh) if abs(rot) > 1e-4 else 0.0
                if (cx + ww / 2 + margin <= 0 or cx - ww / 2 - margin >= tw or
                        cy + hh / 2 + margin <= 0 or cy - hh / 2 - margin >= TH):
                    continue
                gl_draw_tex(ctx, tex, cx - ww / 2, cy - hh / 2, ww, hh, opacity=op, rot=rot,
                            tint=tint_dim, bicubic=1)  # v9: 动态图层双三次采样，缩放不发糊
        if self.ui_texs:
            if desk_op > 0.001:
                gl_draw_tex(ctx, self.ui_texs['desk'], 0, 0, tw, TH, opacity=desk_op)
            if lock_op > 0.001:
                if 'lock_rest' in self.ui_texs and 'status' in self.ui_texs:
                    gl_draw_tex(ctx, self.ui_texs['lock_rest'], 0, 0, tw, TH, opacity=lock_op)
                    _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                    if _sop > 0.001:
                        gl_draw_tex(ctx, self.ui_texs['status'], 0, 0, tw, TH, opacity=_sop)
                elif 'lock_aod' in self.ui_texs and 'status' in self.ui_texs:
                    gl_draw_tex(ctx, self.ui_texs['lock_aod'], 0, 0, tw, TH, opacity=lock_op)
                    _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                    if _sop > 0.001:
                        gl_draw_tex(ctx, self.ui_texs['status'], 0, 0, tw, TH, opacity=_sop)
                else:
                    gl_draw_tex(ctx, self.ui_texs['lock'], 0, 0, tw, TH, opacity=lock_op)
            gl_draw_tex(ctx, self.ui_texs['hw'], 0, 0, tw, TH)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        if self.mipmap:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.fbo_tex)
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)

    def draw_window(self, x, y, state, t, vw, vh):
        """先把该机型合成到显存 FBO，再带着圆角蒙版直接贴到窗口（左上角 x,y）。"""
        self._render_fbo(state, t)
        ctx = self.ctx
        GL = ctx['GL']
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        GL.glViewport(0, 0, vw, vh)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glUseProgram(ctx['prog'])
        GL.glUniform2f(ctx['u_res'], float(vw), float(vh))
        GL.glBindVertexArray(ctx['vao'])
        gl_draw_tex(ctx, self.fbo_tex, x, y, self.tw, self.TH,
                    flip=1, use_mask=1, mask_tex=self.mask_tex)

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            GL = self.ctx['GL']
            if self._textures:
                arr = (GL.GLuint * len(self._textures))(*self._textures)
                GL.glDeleteTextures(len(self._textures), arr)
            GL.glDeleteFramebuffers(1, ctypes.byref(self.fbo))
        except Exception:
            pass
        self._textures = []


def render_tendies_states(pkg_path, out_dir):
    """渲染三态静帧（动画首帧），返回 ({'Locked':..., 'Unlock':..., 'Sleep':...}, W, H)。"""
    pkg = parse_tendies(pkg_path)
    os.makedirs(out_dir, exist_ok=True)
    out = {}
    for state in ('Locked', 'Unlock', 'Sleep'):
        rgb = render_tendies_frame(pkg, state, 0.0)
        rgb.save(os.path.join(out_dir, '%s.jpg' % state), quality=92)
        out[state] = rgb
    return out, pkg['W'], pkg['H']


# ---------------------------------------------------------------- 自测模式
def _selftest():
    """无素材冒烟测试：合成一个 1 秒动画的最小壁纸包，验证三态对比图、三态对比视频与圆角抗锯齿。"""
    import tempfile
    try:
        import av
        print('PyAV', av.__version__)
    except Exception as e:
        print('FAIL: PyAV 不可用:', e)
        return 1
    W, H = 120, 260
    tile = Image.new('RGBA', (240, 520), (0, 0, 0, 0))
    tp = tile.load()
    for yy in range(520):
        for xx in range(240):
            a = 255 if (40 < xx < 200 and 40 < yy < 480) else 0
            tp[xx, yy] = ((xx * 3) % 256, (yy * 2) % 256, 160, a)
    buf = io.BytesIO()
    tile.save(buf, 'PNG')
    png = buf.getvalue()

    class _Z:
        def read(self, name):
            return png

    layer = dict(id='b', w=W, h=H, x=W / 2.0, y=H / 2.0, z=0, op=1.0, rot=0.0,
                 anims=[dict(kp='position',
                             vals=[(W * 0.35, H / 2.0), (W * 0.65, H / 2.0)], duration=1.0,
                             speed=1.0, auto=False, rep_inf=False)],
                 asset='b/base.png')
    pkg = dict(z=_Z(), W=W, H=H, back_rgb=(12, 14, 20),
               groups=[([layer], {}), ([], {}), ([], {})],
               period=1.0, anim_count=1, orig={}, resized={})
    dev = next(d for d in DEVICES if d[0].startswith('iPhone 18 Pro ('))
    td = tempfile.gettempdir()
    sheet = build_state_sheet(pkg, dev, 'center', True, '自测', per_row_width=900, thumb_h=420)
    out1 = os.path.join(td, 'wall_sim_selftest_sheet.jpg')
    sheet.save(out1, quality=90)
    print('OK sheet', out1, sheet.size)
    out2 = os.path.join(td, 'wall_sim_selftest.mp4')
    out_path, n, fpsy, dury, note = export_device_animation(
        pkg, dev, out2, 'center', True, fps=10, max_duration=0.5, max_frames=6,
        thumb_h=420, title='自测')
    if not str(out_path).lower().endswith('.mp4') or not os.path.exists(out_path) or os.path.getsize(out_path) < 1000:
        print('FAIL: MP4 导出失败 ->', out_path)
        return 1
    print('OK video', out_path, note)
    r = corner_radius(dev[1], dev[4], dev[2])
    m = device_mask((220, 480), dev[4], max(1, round(r * 480 / dev[2])))
    levels = len(set(m.getdata()))
    if levels < 8:
        print('FAIL: 圆角 mask 抗锯齿级数不足', levels)
        return 1
    print('OK mask AA alpha levels', levels)
    return 0

# ---------------------------------------------------------------- GUI 圆角按钮控件
class RoundButton:
    """纯 Tk Canvas 绘制的圆角按钮，兼容 ttk.Button 常用的 text/style/state/command。"""
    _PALETTE = {
        'TButton':        ('#222633', '#2d3345', '#1b1f2b', '#e8ebf2', False),
        'Accent.TButton': ('#4f8cff', '#3d78e8', '#3569cf', '#ffffff', True),
        'Tab.TButton':    ('#222633', '#2d3345', '#1b1f2b', '#98a1b3', False),
        'TabSel.TButton': ('#4f8cff', '#3d78e8', '#3569cf', '#ffffff', True),
    }

    def __init__(self, master, text='', command=None, style='TButton', state='normal',
                 height=34, radius=13, **kw):
        import tkinter as tk
        from tkinter import font as tkfont
        self._tk = tk
        kw.setdefault('bg', '#1b1e27')
        kw.setdefault('width', 1)
        kw.setdefault('highlightthickness', 0)
        kw.setdefault('bd', 0)
        kw.setdefault('cursor', 'hand2')
        self._canvas = tk.Canvas(master, height=height, **kw)
        self._text = text
        self._command = command
        self._style = style
        self._state = state
        self._height = height
        self._radius = radius
        self._hover = False
        self._pressed = False
        self._font_normal = tkfont.Font(family='Microsoft YaHei UI', size=10, weight='normal')
        self._font_bold = tkfont.Font(family='Microsoft YaHei UI', size=10, weight='bold')
        self._font_small = tkfont.Font(family='Microsoft YaHei UI', size=9, weight='normal')
        self._canvas.bind('<Configure>', lambda e: self._draw())
        self._canvas.bind('<Enter>', self._on_enter)
        self._canvas.bind('<Leave>', self._on_leave)
        self._canvas.bind('<ButtonPress-1>', self._on_press)
        self._canvas.bind('<ButtonRelease-1>', self._on_release)
        self._draw()

    # 代理常用容器方法，让调用方像使用普通控件一样使用
    def pack(self, *a, **kw):
        self._canvas.pack(*a, **kw)
    def pack_forget(self, *a, **kw):
        self._canvas.pack_forget(*a, **kw)
    def grid(self, *a, **kw):
        self._canvas.grid(*a, **kw)
    def grid_remove(self, *a, **kw):
        self._canvas.grid_remove(*a, **kw)
    def place(self, *a, **kw):
        self._canvas.place(*a, **kw)
    def place_forget(self, *a, **kw):
        self._canvas.place_forget(*a, **kw)
    def bind(self, *a, **kw):
        return self._canvas.bind(*a, **kw)
    def winfo_children(self, *a, **kw):
        return self._canvas.winfo_children(*a, **kw)

    def config(self, cnf=None, **kw):
        return self.configure(cnf, **kw)

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            merged = dict(cnf)
            merged.update(kw)
            cnf, kw = merged, {}
        if cnf is not None:
            return self._canvas.configure(cnf)
        changed = False
        for key in ('text', 'style', 'state'):
            if key in kw:
                setattr(self, '_' + key, kw.pop(key))
                changed = True
        if kw:
            self._canvas.configure(**kw)
        if changed:
            self._draw()

    def cget(self, key):
        if key == 'text':
            return self._text
        if key == 'style':
            return self._style
        if key == 'state':
            return self._state
        return self._canvas.cget(key)

    def invoke(self):
        if self._state != 'disabled' and self._command is not None:
            return self._command()

    def _palette(self):
        base, hover, press, fg, bold = self._PALETTE.get(self._style, self._PALETTE['TButton'])
        if self._state == 'disabled':
            return '#20242e', '#20242e', '#20242e', '#6c7486', bold
        if self._pressed:
            return press, press, press, fg, bold
        if self._hover:
            return hover, hover, hover, fg, bold
        return base, hover, press, fg, bold

    def _round_points(self, x1, y1, x2, y2, r):
        r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
        return [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]

    def _draw(self):
        c = self._canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1 or h <= 1:
            return
        c.delete('all')
        fill, _, _, fg, bold = self._palette()
        pad = 1
        pts = self._round_points(pad, pad, w - pad, h - pad, self._radius)
        c.create_polygon(pts, smooth=True, splinesteps=32, fill=fill, outline=fill)
        f = self._font_small if h <= 30 else (self._font_bold if bold else self._font_normal)
        c.create_text(w / 2, h / 2 + 0.5, text=self._text, fill=fg, font=f)

    def _on_enter(self, _e=None):
        if self._state != 'disabled':
            self._hover = True
            self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e=None):
        if self._state != 'disabled':
            self._pressed = True
            self._draw()

    def _on_release(self, e=None):
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self._state != 'disabled':
            w = self._canvas.winfo_width()
            h = self._canvas.winfo_height()
            if e is None or (0 <= e.x <= w and 0 <= e.y <= h):
                self.invoke()


# ---------------------------------------------------------------- GUI（旧 Tk 图片版，作为直绘失败时的回退）
def run_gui_tk():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    from PIL import ImageTk
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
    except Exception:
        TkinterDnD, DND_FILES = None, None

    BG = '#12141a'
    PANEL = '#1b1e27'
    CARD = '#222633'
    LISTBG = '#171b24'
    FG = '#e8ebf2'
    SUB = '#98a1b3'
    ACC = '#4f8cff'

    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    try:
        root.report_callback_exception = _tk_exc_hook
    except Exception:
        pass
    root.title(APP_TITLE)
    root.geometry('1360x900')
    root.minsize(1120, 720)
    root.configure(bg=BG)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('TFrame', background=BG)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('TLabel', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.configure('Sub.TLabel', background=PANEL, foreground=SUB, font=('Microsoft YaHei UI', 9))
    style.configure('Title.TLabel', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 14, 'bold'))
    style.configure('TCheckbutton', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.map('TCheckbutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TButton', background=CARD, foreground=FG, borderwidth=0,
                    font=('Microsoft YaHei UI', 10), padding=(10, 6))
    style.map('TButton', background=[('active', '#2d3345'), ('disabled', '#1a1d26')],
              foreground=[('disabled', '#5c6475')])
    style.configure('Accent.TButton', background=ACC, foreground='#ffffff', font=('Microsoft YaHei UI', 10, 'bold'))
    style.map('Accent.TButton', background=[('active', '#3d78e8')])
    style.configure('TRadiobutton', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.map('TRadiobutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TCombobox', fieldbackground=CARD, background=CARD, foreground=FG)
    style.configure('TEntry', fieldbackground=CARD, foreground=FG, insertcolor=FG)
    style.configure('Group.TLabel', background=PANEL, foreground=ACC, font=('Microsoft YaHei UI', 10, 'bold'))
    style.configure('List.TFrame', background=LISTBG)
    style.configure('Dev.TCheckbutton', background=LISTBG, foreground=FG, font=('Microsoft YaHei UI', 9), padding=(0, 0))
    style.map('Dev.TCheckbutton', background=[('active', LISTBG)], foreground=[('active', FG)])
    style.configure('DevTag.TLabel', background=LISTBG, foreground=SUB, font=('Microsoft YaHei UI', 8))
    style.configure('Tab.TButton', background=CARD, foreground=SUB, borderwidth=0,
                    font=('Microsoft YaHei UI', 10), padding=(10, 6))
    style.map('Tab.TButton', background=[('active', '#2d3345')])
    style.configure('TabSel.TButton', background=ACC, foreground='#ffffff', borderwidth=0,
                    font=('Microsoft YaHei UI', 10, 'bold'), padding=(10, 6))
    style.map('TabSel.TButton', background=[('active', '#3d78e8')])

    state = dict(src=None, src_name='（未载入）', states=None, cur_state='Locked',
                 base_w=402, base_h=874, parsed=None, playing=False, t0=0.0, orient='portrait')
    _default_iphone_names = {
        'iPhone 18 Pro Max (6.9″)', 'iPhone 18 Pro (6.3″)',
        'iPhone 17 Pro Max (6.9″)', 'iPhone 17 Pro (6.3″)', 'iPhone 17 (6.3″)',
        'iPhone Air (6.5″)', 'iPhone 17e (6.1″)',
    }
    dev_vars = [tk.BooleanVar(value=(d[0] in _default_iphone_names)) for d in DEVICES]
    anchor_var = tk.StringVar(value='center')
    ui_var = tk.BooleanVar(value=True)
    bw_var = tk.StringVar(value='402')
    bh_var = tk.StringVar(value='874')

    # ---- 左侧控制面板
    left = ttk.Frame(root, style='Panel.TFrame', width=330, padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    ttk.Label(left, text='壁纸机型模拟器', style='Title.TLabel').pack(anchor='w')
    ttk.Label(left, text='拖入 .tendies / .tendiex / 预览图，查看各机型裁切效果',
              style='Sub.TLabel', wraplength=290, justify='left').pack(anchor='w', pady=(1, 3))

    RoundButton(left, text='① 打开预览图片 (PNG/JPG/IOS 帧)…', command=lambda: pick_image(), height=32, radius=13).pack(fill='x', pady=2)
    RoundButton(left, text='① 打开 .tendies / .tendiex 包（渲染三态帧）…', command=lambda: pick_tendies(), height=32, radius=13).pack(fill='x', pady=2)
    src_lbl = ttk.Label(left, text='图片：' + state['src_name'], style='Sub.TLabel', wraplength=290)
    src_lbl.pack(anchor='w', pady=(3, 1))
    ttk.Label(left, text='💡 拖入打开 · 点击机型卡片可放大预览（滚轮缩放）', style='Sub.TLabel', wraplength=290).pack(anchor='w', pady=(0, 2))

    # 状态选择（.tendies 时可用）：三个分段按钮，播放动画时也能直接切换三态
    st_frame = ttk.Frame(left, style='Panel.TFrame')
    st_frame.pack(fill='x', pady=(1, 2))
    ttk.Label(st_frame, text='状态帧：').pack(side='left')
    state_var = tk.StringVar(value='Locked')
    state_btn_box = ttk.Frame(st_frame, style='Panel.TFrame')
    state_btn_box.pack(side='left', fill='x', expand=True)
    state_btns = {}

    def _refresh_state_buttons():
        cur = state_var.get()
        has_states = bool(state.get('states'))
        pkg_ = state.get('parsed')
        has_tr = bool(pkg_ is not None and pkg_.get('has_transitions'))
        for _nm, _b in state_btns.items():
            en = has_states and (_nm != TRANS_STATE or has_tr)
            try:
                _b.configure(style='TabSel.TButton' if _nm == cur else 'Tab.TButton',
                             state='normal' if en else 'disabled')
            except Exception:
                pass

    def _pick_state_btn(name):
        if not state.get('states'):
            return
        if state_var.get() != name:
            state_var.set(name)
        on_state_change()

    for _sname in ('Locked', 'Unlock', 'Sleep'):
        _sb = RoundButton(state_btn_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=26, radius=10)
        _sb.pack(side='left', expand=True, fill='x', padx=(4 if _sname != 'Locked' else 0, 0))
        state_btns[_sname] = _sb
    # 「三态」「状态动画」各自单独占一行，放在三个状态按钮下方
    extra_state_box = ttk.Frame(left, style='Panel.TFrame')
    extra_state_box.pack(fill='x', pady=(0, 2))
    for _sname in (TRIPLE_STATE, TRANS_STATE):
        _sb = RoundButton(extra_state_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=26, radius=10)
        _sb.pack(fill='x', pady=(0, 2))
        state_btns[_sname] = _sb
    _refresh_state_buttons()
    play_btn = RoundButton(left, text='▶ 播放动画', command=lambda: toggle_play(), state='disabled', height=30, radius=12)
    play_btn.pack(fill='x', pady=(0, 1))

    def _update_play_btn_state():
        pkg_ = state.get('parsed')
        if pkg_ is not None and (pkg_.get('anim_count', 0) > 0 or
                                 (pkg_.get('has_transitions') and state_var.get() == TRANS_STATE)):
            try:
                play_btn.config(state='normal',
                                text='⏸ 暂停动画' if state.get('playing') else '▶ 播放动画')
            except Exception:
                pass
        elif pkg_ is not None:
            try:
                play_btn.config(state='disabled', text='▶ 播放动画（此包无动画）')
            except Exception:
                pass
        else:
            try:
                play_btn.config(state='disabled', text='▶ 播放动画')
            except Exception:
                pass
    gpu_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=290)
    gpu_lbl.pack(anchor='w', pady=(0, 2))

    size_frame = ttk.Frame(left, style='Panel.TFrame')
    size_frame.pack(fill='x', pady=(2, 1))
    ttk.Label(size_frame, text='原画尺寸(pt)：').pack(side='left')
    tk.Entry(size_frame, textvariable=bw_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
             relief='flat', font=('Segoe UI', 10)).pack(side='left', padx=2)
    ttk.Label(size_frame, text='×').pack(side='left')
    tk.Entry(size_frame, textvariable=bh_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
             relief='flat', font=('Segoe UI', 10)).pack(side='left', padx=2)
    ttk.Label(size_frame, text='= 402 874', style='Sub.TLabel').pack(side='left', padx=4)

    # 锚点
    af = ttk.Frame(left, style='Panel.TFrame')
    af.pack(fill='x', pady=1)
    ttk.Label(af, text='裁切重心：').pack(side='left')
    for txt, val in (('居中', 'center'), ('靠上', 'top'), ('靠下', 'bottom')):
        ttk.Radiobutton(af, text=txt, value=val, variable=anchor_var, command=lambda: refresh()).pack(side='left', padx=2)
    ttk.Checkbutton(left, text='叠加模拟锁屏界面（时钟 / 灵动岛 / 刘海）', variable=ui_var,
                    command=lambda: refresh()).pack(anchor='w', pady=(1, 2))

    ttk.Separator(left).pack(fill='x', pady=2)
    ttk.Label(left, text='机型（选一组切换，勾选要一起对比的）', style='Sub.TLabel').pack(anchor='w')

    n_iph = len(IPHONE_DEVICES)
    n_ipad = len(IPAD_DEVICES)

    tab_bar = ttk.Frame(left, style='Panel.TFrame')
    tab_bar.pack(fill='x', pady=(1, 2))
    tab_btn_iph = RoundButton(tab_bar, text='iPhone', style='TabSel.TButton',
                              command=lambda: show_tab('iphone'), height=34, radius=13)
    tab_btn_iph.pack(side='left', expand=True, fill='x')
    tab_btn_ipad = RoundButton(tab_bar, text='iPad', style='Tab.TButton',
                               command=lambda: show_tab('ipad'), height=34, radius=13)
    tab_btn_ipad.pack(side='left', expand=True, fill='x', padx=(6, 0))

    orient_bar = ttk.Frame(left, style='Panel.TFrame')
    orient_bar.pack(fill='x', pady=(0, 1))
    ttk.Label(orient_bar, text='屏幕方向：', style='Sub.TLabel').pack(side='left')
    btn_orient_port = RoundButton(orient_bar, text='竖屏', style='TabSel.TButton',
                                  command=lambda: set_orient('portrait'), height=28, radius=10)
    btn_orient_port.pack(side='left', expand=True, fill='x')
    btn_orient_land = RoundButton(orient_bar, text='横屏', style='Tab.TButton',
                                  command=lambda: set_orient('landscape'), height=28, radius=10)
    btn_orient_land.pack(side='left', expand=True, fill='x', padx=(6, 0))
    ttk.Label(left, text='横屏仅作用于 iPad / iPhone Duo 内屏', style='Sub.TLabel').pack(anchor='w', pady=(0, 1))

    dev_box = ttk.Frame(left, style='Panel.TFrame', height=202)
    dev_box.pack(fill='x', pady=(0, 2))
    dev_box.pack_propagate(False)
    grp_iphone = ttk.Frame(dev_box, style='Panel.TFrame')
    grp_ipad = ttk.Frame(dev_box, style='Panel.TFrame')

    def _clear_other_group(idx):
        if idx < n_iph:
            others = range(n_iph, n_iph + n_ipad)
        else:
            others = range(0, n_iph)
        changed = False
        for k in others:
            if dev_vars[k].get():
                dev_vars[k].set(False)
                changed = True
        return changed

    def _build_scroll_group(parent, title, start, count):
        outer = ttk.Frame(parent, style='Panel.TFrame')
        card = tk.Canvas(outer, bg=PANEL, highlightthickness=0, bd=0, height=180, width=1)
        card.pack(fill='both', expand=True)
        holder = tk.Frame(card, bg=LISTBG)
        holder_id = card.create_window((9, 9), window=holder, anchor='nw')
        def _draw_card(_e=None):
            cw, ch = card.winfo_width(), card.winfo_height()
            if cw <= 1 or ch <= 1:
                return
            card.delete('cardbg')
            rr = 14
            pad = 1
            pts = [pad + rr, pad, cw - pad - rr, pad, cw - pad, pad, cw - pad, pad + rr,
                   cw - pad, ch - pad - rr, cw - pad, ch - pad, cw - pad - rr, ch - pad,
                   pad + rr, ch - pad, pad, ch - pad, pad, ch - pad - rr, pad, pad + rr, pad, pad]
            card.create_polygon(pts, smooth=True, splinesteps=32, fill=LISTBG, outline=LISTBG, tags='cardbg')
            card.tag_lower('cardbg')
            card.itemconfigure(holder_id, width=max(1, cw - 18), height=max(1, ch - 18))
        card.bind('<Configure>', _draw_card)
        canvas = tk.Canvas(holder, bg=LISTBG, highlightthickness=0, bd=0, yscrollincrement=24, height=170)
        vsb = ttk.Scrollbar(holder, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y', padx=(0, 2), pady=2)
        canvas.pack(side='left', fill='both', expand=True, padx=(4, 1), pady=2)
        inner_box = ttk.Frame(canvas, style='List.TFrame')
        win = canvas.create_window((0, 0), window=inner_box, anchor='nw')
        inner_box.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(win, width=e.width))
        wheel_widgets = [card, holder, canvas, vsb, inner_box]
        for j in range(count):
            idx = start + j
            dev = DEVICES[idx]
            row = ttk.Frame(inner_box, style='List.TFrame')
            row.pack(fill='x')
            def _on_toggle(i=idx):
                if dev_vars[i].get():
                    _clear_other_group(i)
                refresh()
            cb = ttk.Checkbutton(row, text=dev[0], variable=dev_vars[idx], style='Dev.TCheckbutton',
                                 command=_on_toggle)
            cb.pack(side='left')
            tag = ttk.Label(row, text='%d×%d pt' % (dev[1], dev[2]), style='DevTag.TLabel')
            tag.pack(side='right', padx=(0, 2))
            wheel_widgets.extend([row, cb, tag])
        bf = ttk.Frame(outer, style='Panel.TFrame')
        bf.pack(fill='x', pady=(4, 2))
        def _set_group(on, s=start, c=count):
            if on:
                others = range(n_iph, n_iph + n_ipad) if s == 0 else range(0, n_iph)
                for k in others:
                    dev_vars[k].set(False)
            for k in range(s, s + c):
                dev_vars[k].set(on)
            refresh()
        ba = RoundButton(bf, text=title + ' 全选', command=lambda: _set_group(True), height=30, radius=11)
        ba.pack(side='left', expand=True, fill='x')
        bn = RoundButton(bf, text=title + ' 全不选', command=lambda: _set_group(False), height=30, radius=11)
        bn.pack(side='left', expand=True, fill='x', padx=(6, 0))
        def _wheel(e):
            canvas.yview_scroll(int(-e.delta / 120) * 2, 'units')
            return 'break'
        for w in wheel_widgets + [bf, ba, bn]:
            w.bind('<MouseWheel>', _wheel)
        return outer, ba, bn, canvas

    grp_iphone, btn_all, btn_none, iph_canvas = _build_scroll_group(dev_box, 'iPhone', 0, n_iph)
    grp_ipad, btn_ipad_all, btn_ipad_none, ipad_canvas = _build_scroll_group(dev_box, 'iPad', n_iph, n_ipad)

    def show_tab(which, clear_other=True):
        changed = False
        if which == 'ipad':
            if clear_other:
                for k in range(0, n_iph):
                    if dev_vars[k].get():
                        dev_vars[k].set(False)
                        changed = True
            grp_iphone.pack_forget()
            grp_ipad.pack(fill='both', expand=True)
            tab_btn_iph.configure(style='Tab.TButton')
            tab_btn_ipad.configure(style='TabSel.TButton')
        else:
            if clear_other:
                for k in range(n_iph, n_iph + n_ipad):
                    if dev_vars[k].get():
                        dev_vars[k].set(False)
                        changed = True
            grp_ipad.pack_forget()
            grp_iphone.pack(fill='both', expand=True)
            tab_btn_ipad.configure(style='Tab.TButton')
            tab_btn_iph.configure(style='TabSel.TButton')
        if changed:
            refresh()
    show_tab('iphone', clear_other=False)

    def set_orient(which):
        state['orient'] = which
        btn_orient_port.configure(style='TabSel.TButton' if which == 'portrait' else 'Tab.TButton')
        btn_orient_land.configure(style='TabSel.TButton' if which == 'landscape' else 'Tab.TButton')
        refresh()

    ttk.Separator(left).pack(fill='x', pady=2)
    btn_export_sheet = RoundButton(left, text='💾 导出对比图…', style='Accent.TButton', command=lambda: export_sheet(), height=32, radius=14)
    btn_export_sheet.pack(fill='x', pady=2)
    exp2 = ttk.Frame(left, style='Panel.TFrame')
    exp2.pack(fill='x', pady=(0, 2))
    btn_export_states = RoundButton(exp2, text='🖼 三态图…', command=lambda: export_states(), height=32, radius=12)
    btn_export_states.pack(side='left', expand=True, fill='x')
    btn_export_video = RoundButton(exp2, text='🎬 视频…', command=lambda: export_video(), height=32, radius=12)
    btn_export_video.pack(side='left', expand=True, fill='x', padx=(6, 0))
    btn_export_state_anim = RoundButton(left, text='🎬 单机型状态动画（可批量）…',
                                       command=lambda: export_state_anim_batch(), height=30, radius=12)
    btn_export_state_anim.pack(fill='x', pady=(0, 1))
    stat_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=290)
    stat_lbl.pack(anchor='w', pady=(2, 0))

    # ---- 右侧预览
    right = ttk.Frame(root, style='TFrame')
    right.pack(side='left', fill='both', expand=True)
    cv = tk.Canvas(right, bg=BG, highlightthickness=0)
    vsb = ttk.Scrollbar(right, orient='vertical', command=cv.yview)
    cv.configure(yscrollcommand=vsb.set)
    vsb.pack(side='right', fill='y')
    cv.pack(side='left', fill='both', expand=True)
    inner = tk.Frame(cv, bg=BG)
    win_id = cv.create_window((0, 0), window=inner, anchor='nw')

    def on_conf(e=None):
        cv.configure(scrollregion=cv.bbox('all'))

    inner.bind('<Configure>', on_conf)
    cv.bind('<Configure>', lambda e: cv.itemconfigure(win_id, width=e.width))

    def on_root_configure(e):
        if e.widget is root:
            state['move_until'] = time.monotonic() + 0.35
    root.bind('<Configure>', on_root_configure)

    def mouse_wheel(e):
        state['scroll_until'] = time.monotonic() + 0.35
        cv.yview_scroll(int(-e.delta / 120), 'units')
    cv.bind_all('<MouseWheel>', mouse_wheel)
    cv.bind('<ButtonPress-1>', lambda e: state.update(scroll_until=time.monotonic() + 0.4))
    cv.bind('<B1-Motion>', lambda e: state.update(scroll_until=time.monotonic() + 0.4))

    # 占位
    placeholder = tk.Label(inner, text='把 .tendies / .tendiex 或预览图拖进窗口，或在左侧点击打开',
                           bg=BG, fg=SUB, font=('Microsoft YaHei UI', 12))
    placeholder.pack(pady=80)

    photo_refs = []
    cells = []
    ui_cache = {}
    mask_cache = {}

    def _get_ui_thumb(dev, tw, TH, with_ui):
        key = (dev[0], dev[1], dev[2], tw, TH, with_ui)
        if key in ui_cache:
            return ui_cache[key]
        W, H, top = dev[1], dev[2], dev[4]
        ui_t = _ui_layer(W, H, top).resize((tw, TH), Image.LANCZOS) if with_ui else None
        ui_cache[key] = ui_t
        return ui_t

    def _get_ui_parts_thumb(dev, tw, TH):
        key = ('parts', dev[0], dev[1], dev[2], tw, TH)
        res = ui_cache.get(key)
        if res is None:
            W, H, top = dev[1], dev[2], dev[4]
            parts = _ui_parts(W, H, top)
            res = {k: v.resize((tw, TH), Image.LANCZOS) for k, v in parts.items()}
            ui_cache[key] = res
        return res

    def _get_mask_thumb(dev, tw, TH):
        key = (dev[0], tw, TH)
        m = mask_cache.get(key)
        if m is None:
            W, H = dev[1], dev[2]
            r = corner_radius(W, dev[4], H)
            m = device_mask((tw, TH), dev[4], max(1, round(r * TH / H)))
            mask_cache[key] = m
        return m

    def _fast_thumb(frame, bw, bh, dev, anchor, with_ui, TH, state=None, pkg=None):
        """动画/三态缩略：从画布裁切到缩略尺寸，按状态叠加锁屏/桌面 UI 与全天候减暗。"""
        W, H = dev[1], dev[2]
        s = max(W / bw, H / bh)
        cw, ch = W / s, H / s
        x0 = (bw - cw) / 2.0
        if anchor == 'top':
            y0 = 0.0
        elif anchor == 'bottom':
            y0 = bh - ch
        else:
            y0 = (bh - ch) / 2.0
        y0 = max(0.0, min(bh - ch, y0))
        tw = round(W * TH / H)
        rx = frame.width / float(bw)
        ry = frame.height / float(bh)
        bx0 = max(0.0, min(float(frame.width), x0 * rx))
        by0 = max(0.0, min(float(frame.height), y0 * ry))
        bx1 = max(bx0, min(float(frame.width), (x0 + cw) * rx))
        by1 = max(by0, min(float(frame.height), (y0 + ch) * ry))
        _rs = Image.LANCZOS if frame.height > TH * 1.15 else Image.BILINEAR
        disp = frame.resize((tw, TH), _rs, box=(bx0, by0, bx1, by1)).convert('RGBA')
        if pkg is not None and state:
            lock_op, desk_op, dim = overlay_state_params(pkg, state, 0.0)
            if dim > 0.001:
                da = int(round(255 * SLEEP_DIM_STRENGTH * dim))
                if da > 0:
                    disp.alpha_composite(Image.new('RGBA', disp.size, (0, 0, 0, da)))
            if with_ui:
                parts = _get_ui_parts_thumb(dev, tw, TH)
                if desk_op > 0.001:
                    disp.alpha_composite(_alpha_scaled(parts['desk'], desk_op))
                if lock_op > 0.001:
                    if 'lock_aod' in parts and 'status' in parts:
                        disp.alpha_composite(_alpha_scaled(parts['lock_aod'], lock_op))
                        _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                        if _sop > 0.001:
                            disp.alpha_composite(_alpha_scaled(parts['status'], _sop))
                    else:
                        disp.alpha_composite(_alpha_scaled(parts['lock'], lock_op))
                disp.alpha_composite(parts['hw'])
        elif with_ui:
            ui_t = _get_ui_thumb(dev, tw, TH, with_ui)
            if ui_t is not None:
                disp = Image.alpha_composite(disp, ui_t)
        disp.putalpha(_get_mask_thumb(dev, tw, TH))
        return disp

    def get_src():
        return state['src']

    def refresh():
        nonlocal placeholder
        for w in inner.winfo_children():
            w.destroy()
        for c in cells:
            r = c.get('rend')
            if r is not None and hasattr(r, 'close'):
                try:
                    r.close()
                except Exception:
                    pass
        photo_refs.clear()
        cells.clear()
        src = get_src()
        if src is None:
            tk.Label(inner, text='把 .tendies / .tendiex 或预览图拖进窗口，或在左侧点击打开',
                     bg=BG, fg=SUB, font=('Microsoft YaHei UI', 12)).pack(pady=80)
            stat_lbl.config(text='')
            return
        try:
            bw = max(1, int(float(bw_var.get())))
            bh = max(1, int(float(bh_var.get())))
        except Exception:
            bw, bh = 402, 874
        state['base_w'], state['base_h'] = bw, bh
        orient = state.get('orient', 'portrait')
        sel = [(i, effective_device(DEVICES[i], orient)) for i, v in enumerate(dev_vars) if v.get()]
        stat_lbl.config(text='已选 %d 个机型；原画 %d×%d pt' % (len(sel), bw, bh))
        if not sel:
            tk.Label(inner, text='没有勾选机型', bg=BG, fg=SUB, font=('Microsoft YaHei UI', 11)).pack(pady=60)
            return

        # 「三态」：直接用载入壁纸包时已缓存的三帧（Locked / Unlock / Sleep）做缩略展示，不重新渲染
        if state_var.get() == TRIPLE_STATE and state.get('states'):
            TH = 300
            PADX, PADY, GAPX = 14, 20, 8
            try:
                avail = cv.winfo_width() - 36
            except Exception:
                avail = 0
            if avail < 420:
                avail = 960
            single_dev = (len(sel) == 1)
            rowf = None
            row_w = 0
            for pos, (di, dev) in enumerate(sel):
                W, H = dev[1], dev[2]
                th_w = (avail - PADX * 2 - GAPX * 2 - 6) * H / (3.0 * W)
                th_cap = 680 if single_dev else 300
                TH = int(max(140, min(th_cap, th_w)))
                tw = round(W * TH / H)
                sc_ = max(W / bw, H / bh)
                spec_txt = '%d×%dpt @%dx   缩放 %.1f%%' % (W, H, dev[3], sc_ * 100)
                crop_v_ = (1 - H / (bh * sc_)) * 100
                crop_h_ = (1 - W / (bw * sc_)) * 100
                if crop_v_ > 0.05:
                    spec_txt += '  上下裁 %.1f%%' % crop_v_
                if crop_h_ > 0.05:
                    spec_txt += '  左右裁 %.1f%%' % crop_h_
                item_w = int(max(tw * 3 + GAPX * 2, len(dev[0]) * 11.5, len(spec_txt) * 6.8)) + PADX * 2
                if rowf is None or (row_w > 0 and row_w + item_w > avail):
                    rowf = tk.Frame(inner, bg=BG)
                    rowf.pack(anchor='n', pady=PADY)
                    row_w = 0
                row_w += item_w
                grp = tk.Frame(rowf, bg=BG)
                grp.pack(side='left', padx=PADX)
                tk.Label(grp, text=dev[0], bg=BG, fg=FG, font=('Microsoft YaHei UI', 10, 'bold')).pack()
                tk.Label(grp, text=spec_txt, bg=BG, fg='#7fc79a', font=('Microsoft YaHei UI', 8)).pack(pady=(1, 5))
                cols_f = tk.Frame(grp, bg=BG)
                cols_f.pack()
                for ci, st in enumerate(STATE_ORDER):
                    col = tk.Frame(cols_f, bg=BG)
                    col.pack(side='left', padx=(0 if ci == 0 else GAPX, 0))
                    tk.Label(col, text='%s · %s' % (st, STATE_CN[st]), bg=BG, fg=SUB,
                             font=('Microsoft YaHei UI', 9, 'bold')).pack(pady=(0, 3))
                    disp = _fast_thumb(state['states'][st], bw, bh, dev, anchor_var.get(), ui_var.get(), TH,
                                       state=st, pkg=state.get('parsed'))
                    ph = ImageTk.PhotoImage(disp)
                    photo_refs.append(ph)
                    lbl = tk.Label(col, image=ph, bg=BG, bd=0)
                    lbl.pack()
                    cells.append(dict(dev=dev, lbl=lbl, TH=TH, ph=ph, tstate=st))
            inner.update_idletasks()
            on_conf()
            return

        # 按卡片实际宽度流式排布（横屏宽卡自动换行，不重叠）；勾选少时自动放大机型
        PADX, PADY = 14, 20
        try:
            avail = cv.winfo_width() - 36
        except Exception:
            avail = 0
        if avail < 420:
            avail = 960
        try:
            avail_h = cv.winfo_height() - 150
        except Exception:
            avail_h = 700
        if avail_h < 240:
            avail_h = 700
        n_sel = len(sel)
        _cap = 700 if n_sel <= 1 else (600 if n_sel <= 3 else (440 if n_sel == 4 else (350 if n_sel <= 6 else 300)))
        base_TH = int(max(200, min(_cap, avail_h)))
        pkg_cur = state.get('parsed')
        rowf = None
        row_w = 0
        for pos, (di, dev) in enumerate(sel):
            W, H = dev[1], dev[2]
            max_tw = ((avail - PADX * 2 * n_sel) / float(n_sel)) if n_sel <= 4 else (avail - PADX * 4)
            max_tw = max(80.0, max_tw)
            TH_use = int(min(base_TH, max(120, max_tw * H / float(W))))
            tw = round(W * TH_use / H)
            if pkg_cur is not None and state.get('states'):
                name_cur = state_var.get() if state_var.get() in ('Locked', 'Unlock', 'Sleep') else 'Locked'
                sc_ = max(W / float(bw), H / float(bh))
                spec_txt = '%d×%dpt @%dx   缩放 %.1f%%' % (W, H, dev[3], sc_ * 100)
                crop_v_ = (1 - H / (bh * sc_)) * 100
                crop_h_ = (1 - W / (bw * sc_)) * 100
                if crop_v_ > 0.05:
                    spec_txt += '  上下裁 %.1f%%' % crop_v_
                if crop_h_ > 0.05:
                    spec_txt += '  左右裁 %.1f%%' % crop_h_
                disp = _fast_thumb(src, bw, bh, dev, anchor_var.get(), ui_var.get(), TH_use,
                                   state=name_cur, pkg=pkg_cur)
            else:
                screen, l1, l2 = simulate_device(src, bw, bh, dev, anchor_var.get(), ui_var.get())
                spec_txt = l1 + '   ' + l2
                disp = screen.resize((tw, TH_use), Image.LANCZOS)
            item_w = int(max(tw, len(dev[0]) * 11.5, len(spec_txt) * 6.8)) + PADX * 2
            if rowf is None or (row_w > 0 and row_w + item_w > avail):
                rowf = tk.Frame(inner, bg=BG)
                rowf.pack(anchor='n', pady=PADY)
                row_w = 0
            row_w += item_w
            ph = ImageTk.PhotoImage(disp)
            photo_refs.append(ph)
            cell = tk.Frame(rowf, bg=BG)
            cell.pack(side='left', padx=PADX)
            tk.Label(cell, text=dev[0], bg=BG, fg=FG, font=('Microsoft YaHei UI', 10, 'bold')).pack()
            tk.Label(cell, text=spec_txt, bg=BG, fg='#7fc79a', font=('Microsoft YaHei UI', 8)).pack(pady=(1, 5))
            lbl = tk.Label(cell, image=ph, bg=BG, bd=0)
            lbl.pack()
            cells.append(dict(dev=dev, lbl=lbl, TH=TH_use, ph=ph))
        inner.update_idletasks()
        on_conf()

    def _stop_play():
        state['playing'] = False
        aid = state.pop('after_id', None)
        if aid:
            try:
                root.after_cancel(aid)
            except Exception:
                pass
        play_btn.config(text='▶ 播放动画')

    def _tick_play():
        if not state.get('playing'):
            return
        frame_start = time.monotonic()
        pkg = state.get('parsed')
        if pkg is None:
            _stop_play()
            return
        name = state_var.get()
        if name == TRIPLE_STATE:
            _stop_play()
            return
        is_trans = (name == TRANS_STATE and pkg.get('has_transitions'))
        if not is_trans and name not in ('Locked', 'Unlock', 'Sleep'):
            name = 'Locked'
        per = pkg['period'] or 1.0
        if is_trans:
            t = time.monotonic() - state['t0']
        else:
            t = (time.monotonic() - state['t0']) % per
        if time.monotonic() < max(state.get('scroll_until', 0.0), state.get('move_until', 0.0)):
            # 正在滚动画布或拖动窗口：暂停刷新图像，让交互保持流畅，松手后自动恢复
            if state.get('playing'):
                state['after_id'] = root.after(30, _tick_play)
            return
        try:
            bw = max(1, int(float(bw_var.get())))
            bh = max(1, int(float(bh_var.get())))
        except Exception:
            bw, bh = 402, 874
        anchor = anchor_var.get()
        with_ui = bool(ui_var.get())
        rkey = (name, bw, bh, anchor, with_ui, state.get('orient', 'portrait'))
        if not state.get('gpu_checked'):
            info = gpu_info()
            state['gpu_checked'] = True
            state['gpu_available'] = info is not None
            if info:
                gpu_lbl.config(text='🎮 显卡渲染：%s' % info)
            else:
                gpu_lbl.config(text='⚠ 显卡不可用，使用 CPU 渲染')
        for c in list(cells):
            try:
                if c.get('rkey') != rkey or c.get('rend') is None:
                    old = c.get('rend')
                    if old is not None and hasattr(old, 'close'):
                        try:
                            old.close()
                        except Exception:
                            pass
                    rend = None
                    if state.get('gpu_available'):
                        try:
                            rend = GpuThumbRenderer(pkg, c['dev'], bw, bh, anchor, with_ui, c['TH'])
                        except Exception:
                            state['gpu_available'] = False
                            gpu_lbl.config(text='⚠ 显卡初始化失败，已回退 CPU 渲染')
                    if rend is None:
                        rend = ThumbRenderer(pkg, c['dev'], bw, bh, anchor, with_ui, c['TH'])
                    c['rend'] = rend
                    c['rkey'] = rkey
                disp = c['rend'].render(name, t)
                if c.get('ph') is not None and c['ph'].width() == disp.width and c['ph'].height() == disp.height:
                    c['ph'].paste(disp)
                else:
                    ph = ImageTk.PhotoImage(disp)
                    c['ph'] = ph
                    c['lbl'].config(image=ph)
            except Exception:
                pass
        cost = time.monotonic() - frame_start
        target_ms = 16 if state.get('gpu_available') else 33
        if state.get('playing'):
            state['after_id'] = root.after(max(1, int(target_ms - cost * 1000)), _tick_play)

    def toggle_play():
        pkg = state.get('parsed')
        if pkg is None or (pkg['anim_count'] <= 0 and
                           not (pkg.get('has_transitions') and state_var.get() == TRANS_STATE)):
            return
        if state_var.get() == TRIPLE_STATE:
            return
        if state.get('playing'):
            _stop_play()
        else:
            state['playing'] = True
            state['t0'] = time.monotonic()
            play_btn.config(text='⏸ 暂停动画')
            _tick_play()

    def load_image_file(path):
        img = Image.open(path).convert('RGB')
        state['src'] = img
        state['src_name'] = os.path.basename(path)
        state['states'] = None
        state['parsed'] = None
        state['playing'] = False
        play_btn.config(state='disabled', text='▶ 播放动画')
        src_lbl.config(text='图片：%s（%d×%d px）' % (state['src_name'], img.width, img.height))
        state_var.set('Locked')
        _refresh_state_buttons()
        # 自动按比例填原画尺寸：默认若比例 ≈ 402:874 用 402×874，否则像素尺寸
        if abs(img.width / img.height - 402 / 874) < 0.02:
            bw_var.set('402'); bh_var.set('874')
        else:
            bw_var.set(str(img.width)); bh_var.set(str(img.height))
        refresh()

    def pick_image():
        p = filedialog.askopenfilename(
            title='选择锁屏预览图',
            filetypes=[('图片', '*.png *.jpg *.jpeg *.webp *.bmp'), ('所有文件', '*.*')])
        if not p:
            return
        try:
            load_image_file(p)
        except Exception as e:
            messagebox.showerror('打开失败', str(e))

    def load_tendies_file(p):
        state['playing'] = False
        state.pop('after_id', None)
        pw = os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        while True:
            try:
                pkg = parse_tendies(p, password=pw)
                break
            except TendiexPasswordRequired:
                pw = simpledialog.askstring('tendiex 密码', '这个 .tendiex 包已加密，请输入密码：',
                                            show='*', parent=root)
                if pw is None:
                    return
            except TendiexPasswordError:
                messagebox.showerror('密码错误', '密码不正确，请重新输入。')
                pw = simpledialog.askstring('tendiex 密码', '密码不正确，请重新输入：',
                                            show='*', parent=root)
                if pw is None:
                    return
        states = {s: render_tendies_frame(pkg, s, 0.0, scale=STATE_CACHE_SCALE) for s in ('Locked', 'Unlock', 'Sleep')}
        pw, ph = pkg['W'], pkg['H']
        state['parsed'] = pkg
        state['states'] = states
        state['cur_state'] = 'Locked'
        state_var.set('Locked')
        _refresh_state_buttons()
        state['src'] = states['Locked']
        state['src_name'] = os.path.basename(p)
        state['pkg_path'] = p
        if pkg['anim_count'] > 0 or pkg.get('has_transitions'):
            play_btn.config(state='normal', text='▶ 播放动画')
            extra = '，含状态动画' if pkg.get('has_transitions') else ''
            src_lbl.config(text='壁纸包：%s（%d×%d pt，%d 条动画，周期 %.1fs%s）'
                           % (os.path.basename(p), pw, ph, pkg['anim_count'], pkg['period'], extra))
        else:
            play_btn.config(state='disabled', text='▶ 播放动画（此包无动画）')
            src_lbl.config(text='壁纸包：%s（%d×%d pt，无动画）' % (os.path.basename(p), pw, ph))
        bw_var.set(str(pw)); bh_var.set(str(ph))
        refresh()

    def pick_tendies():
        p = filedialog.askopenfilename(title='选择 .tendies / .tendiex 壁纸包',
                                       filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
        if not p:
            return
        try:
            load_tendies_file(p)
        except Exception as e:
            messagebox.showerror('无法渲染这个包', str(e) + '\n\n只支持 iPhone 版 .tendies / .tendiex 包（内含 Background/Floating/Foreground 的 caml）。')

    def on_state_change():
        if state.get('states'):
            name = state_var.get()
            if name == TRANS_STATE:
                pkg = state.get('parsed')
                if pkg is not None and pkg.get('has_transitions'):
                    state['t_frozen'] = 0.0
                    state['t0'] = time.monotonic()
                    was_playing = bool(state.get('playing'))
                    state['playing'] = True
                    state['cur_state'] = TRANS_STATE
                    try:
                        play_btn.config(state='normal', text='⏸ 暂停动画')
                    except Exception:
                        pass
                    refresh()
                    # 刷新完成后再起表，确保从 Locked 停留段开始播放
                    state['t0'] = time.monotonic()
                    if not was_playing:
                        _tick_play()
                    _refresh_state_buttons()
                    return
            elif name == TRIPLE_STATE:
                state['playing'] = False
                _update_play_btn_state()
                refresh()
            elif name in state['states']:
                state['src'] = state['states'][name]
                state['cur_state'] = name
                if state.get('playing'):
                    # 播放中不重建卡片控件，下一帧由 _tick_play 按新状态重渲染，切换更顺滑
                    state['t0'] = time.monotonic()
                else:
                    _update_play_btn_state()
                    refresh()
        _refresh_state_buttons()

    def export_sheet():
        src = get_src()
        if src is None:
            messagebox.showinfo('提示', '先打开一张预览图或 .tendies / .tendiex 包')
            return
        if state.get('playing') and state.get('parsed') is not None:
            try:
                per = state['parsed']['period'] or 1.0
                t_now = (time.monotonic() - state['t0']) % per
                st_name = state_var.get() if state_var.get() in ('Locked', 'Unlock', 'Sleep') else 'Locked'
                src = render_tendies_frame(state['parsed'], st_name, t_now, scale=STATE_CACHE_SCALE)
            except Exception:
                pass
        try:
            bw = int(float(bw_var.get())); bh = int(float(bh_var.get()))
        except Exception:
            bw, bh = 402, 874
        sel = [effective_device(DEVICES[i], state.get('orient', 'portrait'))
               for i, v in enumerate(dev_vars) if v.get()]
        if not sel:
            messagebox.showinfo('提示', '至少勾选一个机型')
            return
        default_name = '机型模拟_%s_%s.jpg' % (os.path.splitext(state['src_name'])[0][:24], state_var.get()
                                              if state['states'] else 'preview')
        p = filedialog.asksaveasfilename(title='导出对比图', defaultextension='.jpg',
                                         initialfile=default_name,
                                         filetypes=[('JPEG 图片', '*.jpg'), ('PNG 图片', '*.png')])
        if not p:
            return
        try:
            title = '%s 多机型模拟预览' % os.path.splitext(state['src_name'])[0]
            sheet = build_sheet(src, bw, bh, sel, anchor_var.get(), ui_var.get(), title)
            if p.lower().endswith('.png'):
                sheet.save(p, 'PNG')
            else:
                sheet.save(p, quality=93)
            stat_lbl.config(text='已导出：' + os.path.basename(p))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))

    def _sel_one_dev(what):
        sel = [effective_device(DEVICES[i], state.get('orient', 'portrait'))
               for i, v in enumerate(dev_vars) if v.get()]
        if not sel:
            messagebox.showinfo('提示', '至少勾选一个机型')
            return None
        if len(sel) > 1:
            messagebox.showinfo('提示', '%s一次只导出 1 个机型，请在左侧列表里只勾选 1 个机型。' % what)
            return None
        return sel[0]

    def export_states(path=None):
        pkg = state.get('parsed')
        if pkg is None or not state.get('states'):
            messagebox.showinfo('提示', '三态对比图需要先打开一个 .tendies / .tendiex 壁纸包')
            return
        dev = _sel_one_dev('三态对比图')
        if dev is None:
            return
        base = os.path.splitext(state['src_name'])[0]
        if path is None:
            default_name = '三态对比_%s_%s.jpg' % (base[:24], _safe_fname(dev[0]))
            path = filedialog.asksaveasfilename(
                title='导出三态对比图（单机型 × Locked / Unlock / Sleep）', defaultextension='.jpg',
                initialfile=default_name, filetypes=[('JPEG 图片', '*.jpg'), ('PNG 图片', '*.png')])
            if not path:
                return
        try:
            stat_lbl.config(text='正在生成三态对比图…')
            stat_lbl.update_idletasks()
            title = '%s · %s 三态对比' % (base, dev[0])
            sheet = build_state_sheet(pkg, dev, anchor_var.get(), bool(ui_var.get()), title)
            if str(path).lower().endswith('.png'):
                sheet.save(path, 'PNG')
            else:
                sheet.save(path, quality=93)
            stat_lbl.config(text='已导出：' + os.path.basename(path))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))

    def _set_export_btns(enabled):
        for _b in (btn_export_sheet, btn_export_states, btn_export_video, btn_export_state_anim):
            try:
                _b.configure(state='normal' if enabled else 'disabled')
            except Exception:
                pass

    def export_video(path=None):
        pkg = state.get('parsed')
        if pkg is None or not state.get('states'):
            messagebox.showinfo('提示', '三态对比视频需要先打开一个 .tendies / .tendiex 壁纸包')
            return
        if pkg.get('anim_count', 0) <= 0:
            messagebox.showinfo('提示', '这个壁纸包里没有动画，导出不了三态对比视频')
            return
        if state.get('_exporting_video'):
            return
        dev = _sel_one_dev('三态对比视频')
        if dev is None:
            return
        base = os.path.splitext(state['src_name'])[0]
        if path is None:
            try:
                import av  # noqa: F401
                ext, ftypes = '.mp4', [('MP4 视频', '*.mp4'), ('GIF 动图', '*.gif')]
            except Exception:
                ext, ftypes = '.gif', [('GIF 动图', '*.gif')]
            default_name = '三态动画_%s_%s%s' % (base[:24], _safe_fname(dev[0]), ext)
            path = filedialog.asksaveasfilename(
                title='导出三态对比动画视频（单机型 × Locked / Unlock / Sleep 同步动画）',
                defaultextension=ext, initialfile=default_name, filetypes=ftypes)
            if not path:
                return

        state['_exporting_video'] = True
        _set_export_btns(False)
        stat_lbl.config(text='正在渲染三态动画…')
        q = queue.Queue()
        job = dict(anchor=anchor_var.get(), ui=bool(ui_var.get()),
                   title='%s · %s 三态对比动画' % (base, dev[0]))

        def _worker():
            try:
                res = export_device_animation(
                    pkg, dev, path, job['anchor'], job['ui'],
                    progress=lambda i, n: q.put(('prog', i, n)),
                    title=job['title'])
            except Exception as e:
                q.put(('err', e))
            else:
                q.put(('ok', res))

        def _finish(ok, payload):
            state['_exporting_video'] = False
            _set_export_btns(True)
            if not ok:
                stat_lbl.config(text='导出失败')
                messagebox.showerror('导出失败', str(payload))
                return
            out, n, fpsy, dury, note = payload
            stat_lbl.config(text='已导出：%s（%s）' % (os.path.basename(out), note))
            if os.path.normcase(os.path.abspath(out)) != os.path.normcase(os.path.abspath(path)):
                messagebox.showinfo('已改存为 GIF 动图',
                                    '当前环境没有可用的 MP4 编码器，已改为导出 GIF 动图：\n' + out)

        def _poll():
            last = None
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == 'prog':
                        last = item
                    elif item[0] == 'ok':
                        _finish(True, item[1])
                        return
                    else:
                        _finish(False, item[1])
                        return
            except queue.Empty:
                pass
            if last is not None:
                _i, _n = last[1], last[2]
                stat_lbl.config(text='正在渲染三态动画 %d/%d（%d%%）…' % (
                    _i, _n, int(round(_i * 100.0 / max(1, _n)))))
            if state.get('_exporting_video'):
                root.after(80, _poll)

        threading.Thread(target=_worker, daemon=True).start()
        root.after(60, _poll)

    # ---- 拖放打开文件（Windows）
    def export_state_anim_batch(paths=None, outdir=None):
        """单机型状态动画导出（可批量）：多选 .tendies / .tendiex 壁纸包，每个包导出一段
        锁屏→解锁→回锁→全天候→回锁 循环视频到指定文件夹。"""
        if paths is None and outdir is None:
            messagebox.showinfo('单机型状态动画（可批量）使用方法',
                '使用步骤：\n'
                '1. 先在左侧机型列表里只勾选 1 个机型（一次只导出一个机型）；\n'
                '2. 点击“确定”后，在文件选择窗口按住 Ctrl 逐个点选，或按住 Shift 连选多个 .tendies / .tendiex 壁纸包；\n'
                '3. 选择保存文件夹后，程序会为每个壁纸包各导出一段「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」循环视频（MP4，无编码器时回退 GIF）。\n\n'
                '提示：加密 .tendiex 会逐个提示输入密码，取消即跳过该文件；同名文件自动加 _2。')
        if state.get('_exporting_video'):
            return
        dev = _sel_one_dev('单机型状态动画')
        if dev is None:
            return
        if paths is None:
            init_dir = ''
            if state.get('pkg_path'):
                init_dir = os.path.dirname(state['pkg_path'])
            if not init_dir or not os.path.isdir(init_dir):
                init_dir = os.path.join(os.path.expanduser('~'), 'Desktop')
            paths = filedialog.askopenfilenames(
                title='选择要导出状态动画的壁纸包（可多选）', initialdir=init_dir,
                filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
            if not paths:
                return
            paths = list(paths)
        if outdir is None:
            first_dir = os.path.dirname(paths[0]) if paths else ''
            outdir = filedialog.askdirectory(
                title='选择状态动画保存文件夹（每个壁纸导出一个视频）',
                initialdir=first_dir if os.path.isdir(first_dir) else os.path.expanduser('~'))
            if not outdir:
                return
        # 在主线程解析壁纸包（加密 .tendiex 会在需要时弹密码框）
        stat_lbl.config(text='正在解析壁纸包…')
        try:
            stat_lbl.update_idletasks()
        except Exception:
            pass
        items, parse_errors = [], []
        env_pw = os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        for _p in paths:
            if not str(_p).lower().endswith(('.tendies', '.tendiex')):
                parse_errors.append((_p, '不是 .tendies / .tendiex 壁纸包'))
                continue
            pw = env_pw
            pkg = None
            while True:
                try:
                    pkg = parse_tendies(_p, password=pw)
                    break
                except TendiexPasswordRequired:
                    pw = simpledialog.askstring('tendiex 密码', '“%s”已加密，请输入密码：' %
                                                os.path.basename(_p), show='*', parent=root)
                    if pw is None:
                        break
                except TendiexPasswordError:
                    messagebox.showerror('密码错误', '“%s”的密码不正确，请重新输入。' % os.path.basename(_p))
                    pw = simpledialog.askstring('tendiex 密码', '请重新输入密码：', show='*', parent=root)
                    if pw is None:
                        break
                except Exception as _e:
                    parse_errors.append((_p, str(_e)))
                    break
            if pkg is not None:
                items.append((_p, pkg))
        if not items:
            msg = '没有可导出的壁纸包。'
            if parse_errors:
                msg += '\n\n' + '\n'.join('• %s：%s' % (os.path.basename(_a), _b)
                                           for _a, _b in parse_errors[:6])
            messagebox.showerror('无法导出', msg)
            return

        state['_exporting_video'] = True
        _set_export_btns(False)
        stat_lbl.config(text='正在导出单机型状态动画 1/%d…' % len(items))
        q = queue.Queue()
        job = dict(anchor=anchor_var.get(), ui=bool(ui_var.get()))
        _cancel_ev = threading.Event()
        state['_export_cancel'] = _cancel_ev

        def _worker():
            _log('导出线程: 启动（dev=%s, items=%d）' % (dev[0], len(items)))
            try:
                res, errs = export_single_state_animations_batch(
                    items, dev, outdir, job['anchor'], job['ui'],
                    progress=lambda fi, ft, base, i, n: q.put(('prog', fi, ft, base, i, n)),
                    cancel_event=_cancel_ev)
            except _ExportCancelled:
                _log('导出线程: 用户取消，已清理半成品')
                q.put(('cancelled',))
            except Exception as _e:
                try:
                    import traceback as _tb
                    _log('导出线程: 异常\n' + _tb.format_exc())
                except Exception:
                    pass
                q.put(('err', _e))
            else:
                _log('导出线程: 正常结束 res=%d errs=%d' % (len(res), len(errs)))
                q.put(('done', res, errs))
            finally:
                _unregister_active_export(_cancel_ev)
            _log('导出线程: 退出')

        def _finish_batch(payload):
            state['_exporting_video'] = False
            state['_export_cancel'] = None
            _set_export_btns(True)
            kind = payload[0]
            if kind == 'cancelled':
                stat_lbl.config(text='已取消导出')
                return
            if kind == 'err':
                stat_lbl.config(text='导出失败')
                messagebox.showerror('导出失败', str(payload[1]))
                return
            results, errs = payload[1], payload[2]
            all_errs = list(parse_errors) + list(errs)
            if results:
                stat_lbl.config(text='已导出 %d 个状态动画：%s' % (len(results), outdir))
                lines = ['已导出 %d 个单机型状态动画：' % len(results), outdir, '']
                for _out, _base, _note in results[:12]:
                    lines.append('• %s — %s' % (os.path.basename(_out), _note))
                if len(results) > 12:
                    lines.append('… 以及另外 %d 个文件' % (len(results) - 12))
                if all_errs:
                    lines.append('')
                    lines.append('跳过/失败 %d 个：' % len(all_errs))
                    for _p, _m in all_errs[:6]:
                        lines.append('• %s：%s' % (os.path.basename(_p), _m))
                messagebox.showinfo('单机型状态动画导出完成', '\n'.join(lines))
            else:
                stat_lbl.config(text='导出失败')
                msg = '没有成功导出视频。'
                if all_errs:
                    msg += '\n\n' + '\n'.join('• %s：%s' % (os.path.basename(_a), _b)
                                               for _a, _b in all_errs[:6])
                messagebox.showerror('导出失败', msg)

        def _poll_batch():
            last = None
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == 'prog':
                        last = item
                    else:
                        _log('主线程: 收到导出结果 %r' % (item[0],))
                        try:
                            _finish_batch(item)
                        except Exception:
                            try:
                                import traceback as _tb
                                _log('主线程: _finish_batch 异常\n' + _tb.format_exc())
                            except Exception:
                                pass
                            raise
                        _log('主线程: 导出结果处理完成')
                        return
            except queue.Empty:
                pass
            if last is not None:
                _fi, _ft, _base, _i, _n = last[1], last[2], last[3], last[4], last[5]
                pct = int(round(_i * 100.0 / max(1, _n)))
                stat_lbl.config(text='正在导出状态动画 %d/%d：%s %d/%d（%d%%）' % (
                    _fi + 1, _ft, _base[:18], _i, _n, pct))
            if state.get('_exporting_video'):
                root.after(80, _poll_batch)

        _eth = threading.Thread(target=_worker, daemon=True)
        state['_export_thread'] = _eth
        _register_active_export(_cancel_ev, _eth)
        _eth.start()
        root.after(60, _poll_batch)

    def _handle_dropped(p):
        try:
            low = p.lower()
            if low.endswith(('.tendies', '.tendiex')):
                load_tendies_file(p)
            elif low.endswith(('.png', '.jpg', '.jpeg', '.webp', '.bmp')):
                load_image_file(p)
        except Exception as e:
            messagebox.showerror('打开失败', str(e))

    def _on_drop(files):
        for f in files:
            if isinstance(f, bytes):
                try:
                    f = f.decode('gbk')
                except Exception:
                    f = f.decode('utf-8', 'ignore')
            path = str(f).strip().strip('"')
            root.after(0, lambda pp=path: _handle_dropped(pp))

    def _on_drop_event(event):
        try:
            files = root.tk.splitlist(event.data)
        except Exception:
            files = [event.data]
        _on_drop(files)
        return getattr(event, 'action', 'copy')

    if TkinterDnD is not None and hasattr(root, 'drop_target_register'):
        try:
            root.drop_target_register(DND_FILES)
            root.dnd_bind('<<Drop>>', _on_drop_event)
        except Exception:
            pass

    # 启动时不自动加载任何壁纸，保持空状态等用户拖入或打开
    _test_pkg = os.environ.get('WALLSIM_TEST_PKG')
    if _test_pkg:
        root.after(300, lambda: _handle_dropped(_test_pkg))
    _test_state = os.environ.get('WALLSIM_TEST_STATE')
    if _test_state:
        for _sti, _stn in enumerate(_test_state.split(',')):
            root.after(int(os.environ.get('WALLSIM_TEST_STATE_AT', '1000')) + _sti * 650, lambda _n=_stn: _pick_state_btn(_n))
    _tk_shot = os.environ.get('WALLSIM_TEST_SHOT')
    if _tk_shot:
        def _tk_snap_and_quit():
            try:
                from PIL import ImageGrab
                x, y = root.winfo_rootx(), root.winfo_rooty()
                ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height())).save(_tk_shot)
            except Exception:
                pass
            root.destroy()
        root.after(int(os.environ.get('WALLSIM_TEST_DELAY', '3000')), _tk_snap_and_quit)
    root.mainloop()
    return 0


# ---------------------------------------------------------------- GUI（GPU 直绘主界面）
_DIRECT_LEAK = {}


def run_gui_direct():
    """左侧保持 Tk 控制面板；右侧把一个无边框 pyglet/OpenGL 子窗口嵌进 Tk Frame，
    所有机型的动画帧都在显卡里合成并直接显示，不再回读像素给 Tk。"""
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    import traceback
    from ctypes import wintypes
    import pyglet
    import pyglet.gl as GL
    from PIL import ImageGrab

    BG = '#12141a'
    PANEL = '#1b1e27'
    CARD = '#222633'
    LISTBG = '#171b24'
    FG = '#e8ebf2'
    SUB = '#98a1b3'
    ACC = '#4f8cff'
    BG_RGB = (0x12 / 255.0, 0x14 / 255.0, 0x1a / 255.0)
    FG_RGBA = (232, 235, 242, 255)
    SUB_RGBA = (152, 161, 179, 255)
    GREEN_RGBA = (127, 199, 154, 255)

    root = tk.Tk()
    try:
        root.report_callback_exception = _tk_exc_hook
    except Exception:
        pass
    _DIRECT_LEAK['root'] = root
    root.title(APP_TITLE)
    root.geometry('1360x900')
    root.minsize(1120, 720)
    root.configure(bg=BG)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('TFrame', background=BG)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('TLabel', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.configure('Sub.TLabel', background=PANEL, foreground=SUB, font=('Microsoft YaHei UI', 9))
    style.configure('Title.TLabel', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 14, 'bold'))
    style.configure('TCheckbutton', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.map('TCheckbutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TButton', background=CARD, foreground=FG, borderwidth=0,
                    font=('Microsoft YaHei UI', 10), padding=(10, 6))
    style.map('TButton', background=[('active', '#2d3345'), ('disabled', '#1a1d26')],
              foreground=[('disabled', '#5c6475')])
    style.configure('Accent.TButton', background=ACC, foreground='#ffffff', font=('Microsoft YaHei UI', 10, 'bold'))
    style.map('Accent.TButton', background=[('active', '#3d78e8')])
    style.configure('TRadiobutton', background=PANEL, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.map('TRadiobutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TCombobox', fieldbackground=CARD, background=CARD, foreground=FG)
    style.configure('TEntry', fieldbackground=CARD, foreground=FG, insertcolor=FG)
    style.configure('List.TFrame', background=LISTBG)
    style.configure('Dev.TCheckbutton', background=LISTBG, foreground=FG, font=('Microsoft YaHei UI', 9), padding=(0, 0))
    style.map('Dev.TCheckbutton', background=[('active', LISTBG)], foreground=[('active', FG)])
    style.configure('DevTag.TLabel', background=LISTBG, foreground=SUB, font=('Microsoft YaHei UI', 8))
    style.configure('Tab.TButton', background=CARD, foreground=SUB, borderwidth=0,
                    font=('Microsoft YaHei UI', 10), padding=(10, 6))
    style.map('Tab.TButton', background=[('active', '#2d3345')])
    style.configure('TabSel.TButton', background=ACC, foreground='#ffffff', borderwidth=0,
                    font=('Microsoft YaHei UI', 10, 'bold'), padding=(10, 6))
    style.map('TabSel.TButton', background=[('active', '#3d78e8')])

    state = dict(src=None, src_name='（未载入）', states=None, cur_state='Locked',
                 base_w=402, base_h=874, parsed=None, playing=False, t0=0.0,
                 orient='portrait', t_frozen=0.0, dirty=True, scroll=0.0, scroll_target=0.0,
                 content_h=0.0, drag=None, prev_down=False, frames=0,
                 zoom=None, press=None, press_moved=False, prev_esc=False,
                 mouse=(0, 0, False), zoom_hover_close=False, zoom_last_click=None)
    _default_iphone_names = {
        'iPhone 18 Pro Max (6.9″)', 'iPhone 18 Pro (6.3″)',
        'iPhone 17 Pro Max (6.9″)', 'iPhone 17 Pro (6.3″)', 'iPhone 17 (6.3″)',
        'iPhone Air (6.5″)', 'iPhone 17e (6.1″)',
    }
    dev_vars = [tk.BooleanVar(value=(d[0] in _default_iphone_names)) for d in DEVICES]
    anchor_var = tk.StringVar(value='center')
    ui_var = tk.BooleanVar(value=True)
    bw_var = tk.StringVar(value='402')
    bh_var = tk.StringVar(value='874')

    # ---- 左侧控制面板
    left = ttk.Frame(root, style='Panel.TFrame', width=330, padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    ttk.Label(left, text='壁纸机型模拟器', style='Title.TLabel').pack(anchor='w')
    ttk.Label(left, text='拖入 .tendies / .tendiex / 预览图，查看各机型裁切效果',
              style='Sub.TLabel', wraplength=290, justify='left').pack(anchor='w', pady=(1, 3))

    RoundButton(left, text='① 打开预览图片 (PNG/JPG/IOS 帧)…', command=lambda: pick_image(), height=32, radius=13).pack(fill='x', pady=2)
    RoundButton(left, text='① 打开 .tendies / .tendiex 包（渲染三态帧）…', command=lambda: pick_tendies(), height=32, radius=13).pack(fill='x', pady=2)
    src_lbl = ttk.Label(left, text='图片：' + state['src_name'], style='Sub.TLabel', wraplength=290)
    src_lbl.pack(anchor='w', pady=(3, 1))
    ttk.Label(left, text='💡 拖入打开 · 点击机型卡片可放大预览（滚轮缩放）', style='Sub.TLabel', wraplength=290, justify='left').pack(anchor='w', pady=(0, 2))

    # 状态选择（.tendies 时可用）：三个分段按钮，播放动画时也能直接切换三态
    st_frame = ttk.Frame(left, style='Panel.TFrame')
    st_frame.pack(fill='x', pady=(1, 2))
    ttk.Label(st_frame, text='状态帧：').pack(side='left')
    state_var = tk.StringVar(value='Locked')
    state_btn_box = ttk.Frame(st_frame, style='Panel.TFrame')
    state_btn_box.pack(side='left', fill='x', expand=True)
    state_btns = {}

    def _refresh_state_buttons():
        cur = state_var.get()
        has_states = bool(state.get('states'))
        pkg_ = state.get('parsed')
        has_tr = bool(pkg_ is not None and pkg_.get('has_transitions'))
        for _nm, _b in state_btns.items():
            en = has_states and (_nm != TRANS_STATE or has_tr)
            try:
                _b.configure(style='TabSel.TButton' if _nm == cur else 'Tab.TButton',
                             state='normal' if en else 'disabled')
            except Exception:
                pass

    def _pick_state_btn(name):
        if not state.get('states'):
            return
        if state_var.get() != name:
            state_var.set(name)
        on_state_change()

    for _sname in ('Locked', 'Unlock', 'Sleep'):
        _sb = RoundButton(state_btn_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=26, radius=10)
        _sb.pack(side='left', expand=True, fill='x', padx=(4 if _sname != 'Locked' else 0, 0))
        state_btns[_sname] = _sb
    # 「三态」「状态动画」各自单独占一行，放在三个状态按钮下方
    extra_state_box = ttk.Frame(left, style='Panel.TFrame')
    extra_state_box.pack(fill='x', pady=(0, 2))
    for _sname in (TRIPLE_STATE, TRANS_STATE):
        _sb = RoundButton(extra_state_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=26, radius=10)
        _sb.pack(fill='x', pady=(0, 2))
        state_btns[_sname] = _sb
    _refresh_state_buttons()
    play_btn = RoundButton(left, text='▶ 播放动画', command=lambda: toggle_play(), state='disabled', height=30, radius=12)
    play_btn.pack(fill='x', pady=(0, 1))

    def _update_play_btn_state():
        pkg_ = state.get('parsed')
        if pkg_ is not None and (pkg_.get('anim_count', 0) > 0 or
                                 (pkg_.get('has_transitions') and state_var.get() == TRANS_STATE)):
            try:
                play_btn.config(state='normal',
                                text='⏸ 暂停动画' if state.get('playing') else '▶ 播放动画')
            except Exception:
                pass
        elif pkg_ is not None:
            try:
                play_btn.config(state='disabled', text='▶ 播放动画（此包无动画）')
            except Exception:
                pass
        else:
            try:
                play_btn.config(state='disabled', text='▶ 播放动画')
            except Exception:
                pass
    gpu_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=290)
    gpu_lbl.pack(anchor='w', pady=(0, 2))

    size_frame = ttk.Frame(left, style='Panel.TFrame')
    size_frame.pack(fill='x', pady=(2, 1))
    ttk.Label(size_frame, text='原画尺寸(pt)：').pack(side='left')
    bw_entry = tk.Entry(size_frame, textvariable=bw_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
                        relief='flat', font=('Segoe UI', 10))
    bw_entry.pack(side='left', padx=2)
    ttk.Label(size_frame, text='×').pack(side='left')
    bh_entry = tk.Entry(size_frame, textvariable=bh_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
                        relief='flat', font=('Segoe UI', 10))
    bh_entry.pack(side='left', padx=2)
    ttk.Label(size_frame, text='（回车应用）', style='Sub.TLabel').pack(side='left', padx=2)
    for _e in (bw_entry, bh_entry):
        _e.bind('<Return>', lambda ev: refresh(reset_scroll=False))
        _e.bind('<FocusOut>', lambda ev: refresh(reset_scroll=False))

    af = ttk.Frame(left, style='Panel.TFrame')
    af.pack(fill='x', pady=1)
    ttk.Label(af, text='裁切重心：').pack(side='left')
    for txt, val in (('居中', 'center'), ('靠上', 'top'), ('靠下', 'bottom')):
        ttk.Radiobutton(af, text=txt, value=val, variable=anchor_var,
                        command=lambda: refresh(reset_scroll=False)).pack(side='left', padx=2)
    ttk.Checkbutton(left, text='叠加模拟锁屏界面（时钟 / 灵动岛 / 刘海）', variable=ui_var,
                    command=lambda: refresh(reset_scroll=False)).pack(anchor='w', pady=(1, 2))

    ttk.Separator(left).pack(fill='x', pady=2)
    ttk.Label(left, text='机型（选一组切换，勾选要一起对比的）', style='Sub.TLabel').pack(anchor='w')

    n_iph = len(IPHONE_DEVICES)
    n_ipad = len(IPAD_DEVICES)

    tab_bar = ttk.Frame(left, style='Panel.TFrame')
    tab_bar.pack(fill='x', pady=(1, 2))
    tab_btn_iph = RoundButton(tab_bar, text='iPhone', style='TabSel.TButton',
                              command=lambda: show_tab('iphone'), height=34, radius=13)
    tab_btn_iph.pack(side='left', expand=True, fill='x')
    tab_btn_ipad = RoundButton(tab_bar, text='iPad', style='Tab.TButton',
                               command=lambda: show_tab('ipad'), height=34, radius=13)
    tab_btn_ipad.pack(side='left', expand=True, fill='x', padx=(6, 0))

    orient_bar = ttk.Frame(left, style='Panel.TFrame')
    orient_bar.pack(fill='x', pady=(0, 1))
    ttk.Label(orient_bar, text='屏幕方向：', style='Sub.TLabel').pack(side='left')
    btn_orient_port = RoundButton(orient_bar, text='竖屏', style='TabSel.TButton',
                                  command=lambda: set_orient('portrait'), height=28, radius=10)
    btn_orient_port.pack(side='left', expand=True, fill='x')
    btn_orient_land = RoundButton(orient_bar, text='横屏', style='Tab.TButton',
                                  command=lambda: set_orient('landscape'), height=28, radius=10)
    btn_orient_land.pack(side='left', expand=True, fill='x', padx=(6, 0))
    ttk.Label(left, text='横屏仅作用于 iPad / iPhone Duo 内屏', style='Sub.TLabel').pack(anchor='w', pady=(0, 1))

    dev_box = ttk.Frame(left, style='Panel.TFrame', height=202)
    dev_box.pack(fill='x', pady=(0, 2))
    dev_box.pack_propagate(False)
    grp_iphone = ttk.Frame(dev_box, style='Panel.TFrame')
    grp_ipad = ttk.Frame(dev_box, style='Panel.TFrame')

    def _clear_other_group(idx):
        if idx < n_iph:
            others = range(n_iph, n_iph + n_ipad)
        else:
            others = range(0, n_iph)
        changed = False
        for k in others:
            if dev_vars[k].get():
                dev_vars[k].set(False)
                changed = True
        return changed

    _groups = {}

    def _on_toggle(i):
        if dev_vars[i].get():
            _clear_other_group(i)
        refresh(reset_scroll=False)

    def _set_group(on, start, count):
        if on:
            others = range(n_iph, n_iph + n_ipad) if start == 0 else range(0, n_iph)
            for k in others:
                if dev_vars[k].get():
                    dev_vars[k].set(False)
        for k in range(start, start + count):
            if bool(dev_vars[k].get()) != bool(on):
                dev_vars[k].set(on)
        refresh(reset_scroll=False)

    def _ensure_group(which):
        rec = _groups.get(which)
        if rec is not None:
            return rec
        parent = grp_iphone if which == 'iphone' else grp_ipad
        title = 'iPhone' if which == 'iphone' else 'iPad'
        start, count = (0, n_iph) if which == 'iphone' else (n_iph, n_ipad)
        outer = parent
        card = tk.Canvas(outer, bg=PANEL, highlightthickness=0, bd=0, height=176, width=1)
        card.pack(fill='both', expand=True)
        holder = tk.Frame(card, bg=LISTBG)
        holder_id = card.create_window((9, 9), window=holder, anchor='nw')
        def _draw_card(_e=None):
            cw, ch = card.winfo_width(), card.winfo_height()
            if cw <= 1 or ch <= 1:
                return
            card.delete('cardbg')
            rr = 14
            pad = 1
            pts = [pad + rr, pad, cw - pad - rr, pad, cw - pad, pad, cw - pad, pad + rr,
                   cw - pad, ch - pad - rr, cw - pad, ch - pad, cw - pad - rr, ch - pad,
                   pad + rr, ch - pad, pad, ch - pad, pad, ch - pad - rr, pad, pad + rr, pad, pad]
            card.create_polygon(pts, smooth=True, splinesteps=32, fill=LISTBG, outline=LISTBG, tags='cardbg')
            card.tag_lower('cardbg')
            card.itemconfigure(holder_id, width=max(1, cw - 18), height=max(1, ch - 18))
        card.bind('<Configure>', _draw_card)
        canvas = tk.Canvas(holder, bg=LISTBG, highlightthickness=0, bd=0, yscrollincrement=24, height=168)
        vsb = ttk.Scrollbar(holder, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y', padx=(0, 2), pady=2)
        canvas.pack(side='left', fill='both', expand=True, padx=(4, 1), pady=2)
        inner = ttk.Frame(canvas, style='List.TFrame')
        win = canvas.create_window((0, 0), window=inner, anchor='nw')
        inner.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(win, width=e.width))
        wheel_widgets = [card, holder, canvas, vsb, inner]
        for j in range(count):
            idx = start + j
            dev = DEVICES[idx]
            cb = ttk.Checkbutton(inner, text=dev[0], variable=dev_vars[idx], style='Dev.TCheckbutton',
                                 command=lambda i=idx: _on_toggle(i))
            cb.pack(anchor='w', fill='x')
            wheel_widgets.append(cb)
        bf = ttk.Frame(outer, style='Panel.TFrame')
        bf.pack(fill='x', pady=(4, 2))
        ba = RoundButton(bf, text=title + ' 全选', command=lambda: _set_group(True, start, count), height=30, radius=11)
        ba.pack(side='left', expand=True, fill='x')
        bn = RoundButton(bf, text=title + ' 全不选', command=lambda: _set_group(False, start, count), height=30, radius=11)
        bn.pack(side='left', expand=True, fill='x', padx=(6, 0))
        def _wheel(e):
            canvas.yview_scroll(int(-e.delta / 120) * 2, 'units')
            return 'break'
        for w in wheel_widgets + [bf, ba, bn]:
            w.bind('<MouseWheel>', _wheel)
        rec = {'all': ba, 'none': bn, 'canvas': canvas, 'title': title}
        _groups[which] = rec
        return rec

    def show_tab(which, clear_other=True, lazy=False):
        changed = False
        if which == 'ipad':
            if clear_other:
                for k in range(0, n_iph):
                    if dev_vars[k].get():
                        dev_vars[k].set(False)
                        changed = True
            grp_iphone.pack_forget()
            grp_ipad.pack(fill='both', expand=True)
            tab_btn_iph.configure(style='Tab.TButton')
            tab_btn_ipad.configure(style='TabSel.TButton')
        else:
            if clear_other:
                for k in range(n_iph, n_iph + n_ipad):
                    if dev_vars[k].get():
                        dev_vars[k].set(False)
                        changed = True
            grp_ipad.pack_forget()
            grp_iphone.pack(fill='both', expand=True)
            tab_btn_ipad.configure(style='Tab.TButton')
            tab_btn_iph.configure(style='TabSel.TButton')
        if which not in _groups:
            if lazy:
                root.after(20, lambda w=which: _ensure_group(w))
            else:
                _ensure_group(which)
        if changed:
            refresh(reset_scroll=False)
    show_tab('iphone', clear_other=False, lazy=True)

    def set_orient(which):
        state['orient'] = which
        btn_orient_port.configure(style='TabSel.TButton' if which == 'portrait' else 'Tab.TButton')
        btn_orient_land.configure(style='TabSel.TButton' if which == 'landscape' else 'Tab.TButton')
        refresh()

    ttk.Separator(left).pack(fill='x', pady=2)
    btn_export_sheet = RoundButton(left, text='💾 导出对比图…', style='Accent.TButton', command=lambda: export_sheet(), height=32, radius=14)
    btn_export_sheet.pack(fill='x', pady=2)
    exp2 = ttk.Frame(left, style='Panel.TFrame')
    exp2.pack(fill='x', pady=(0, 2))
    btn_export_states = RoundButton(exp2, text='🖼 三态图…', command=lambda: export_states(), height=32, radius=12)
    btn_export_states.pack(side='left', expand=True, fill='x')
    btn_export_video = RoundButton(exp2, text='🎬 视频…', command=lambda: export_video(), height=32, radius=12)
    btn_export_video.pack(side='left', expand=True, fill='x', padx=(6, 0))
    btn_export_state_anim = RoundButton(left, text='🎬 单机型状态动画（可批量）…',
                                       command=lambda: export_state_anim_batch(), height=30, radius=12)
    btn_export_state_anim.pack(fill='x', pady=(0, 1))
    stat_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=290)
    stat_lbl.pack(anchor='w', pady=(2, 0))

    # ---- 右侧：Tk Frame 作为 OpenGL 子窗口的容器
    right = ttk.Frame(root, style='TFrame')
    right.pack(side='left', fill='both', expand=True)
    gl_frame = tk.Frame(right, bg=BG, highlightthickness=0, bd=0)
    gl_frame.pack(fill='both', expand=True)
    root.update_idletasks()
    if gl_frame.winfo_width() <= 1:
        root.update()
    fh = gl_frame.winfo_id()

    user32 = ctypes.windll.user32
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SetParent.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetAncestor.restype = wintypes.HWND
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                     wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    _kernel32 = ctypes.windll.kernel32
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _my_pid = os.getpid()
    _HWND_TOPMOST = ctypes.c_void_p(-1 & 0xFFFFFFFFFFFFFFFF)
    _HWND_NOTOPMOST = ctypes.c_void_p(-2 & 0xFFFFFFFFFFFFFFFF)

    def app_focused():
        try:
            fg = user32.GetForegroundWindow()
            pid_w = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(fg, ctypes.byref(pid_w))
            return int(pid_w.value) == _my_pid
        except Exception:
            return False

    def _main_root_hwnd():
        try:
            return user32.GetAncestor(fh, 2) or fh   # GA_ROOT = 2
        except Exception:
            return fh

    def _activate_main_window(force=False):
        """点击页面内容区时把整个程序窗口提到最前并激活。
        注意：点击嵌入的 GL 子窗口时，Windows 可能把前台切给同进程的子窗口，
        此时 GetForegroundWindow() 并不等于 Tk 顶层窗口，不能只按 PID 判断“已激活”。"""
        root_hwnd = _main_root_hwnd()
        try:
            fg0 = user32.GetForegroundWindow()
            if not force and fg0 == root_hwnd and not user32.IsIconic(root_hwnd):
                return
            # 同进程的弹窗（文件选择框 / 消息框 / Tk Toplevel）在最前时，
            # 主窗口不能把它压下去抢焦点，否则用户会点不到弹窗上的“确定”。
            if fg0 and fg0 != root_hwnd and fg0 != gl_hwnd:
                fg_root = user32.GetAncestor(fg0, 2) or fg0
                if fg_root != root_hwnd:
                    pid_w = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(fg0, ctypes.byref(pid_w))
                    if int(pid_w.value) == _my_pid:
                        return
        except Exception:
            pass
        try:
            if user32.IsIconic(root_hwnd):
                user32.ShowWindow(root_hwnd, 9)         # SW_RESTORE
        except Exception:
            pass
        # 先做一次 TOPMOST → NOTOPMOST，强制把主窗口提到普通窗口 Z 序最上面
        try:
            swp = 0x0002 | 0x0001 | 0x0010 | 0x0040   # NOMOVE|NOSIZE|NOACTIVATE|SHOWWINDOW
            user32.SetWindowPos(root_hwnd, _HWND_TOPMOST, 0, 0, 0, 0, swp)
            user32.SetWindowPos(root_hwnd, _HWND_NOTOPMOST, 0, 0, 0, 0, swp)
        except Exception:
            pass
        try:
            fg = user32.GetForegroundWindow()
            t_fg = 0
            if fg:
                try:
                    t_fg = user32.GetWindowThreadProcessId(fg, None)
                except Exception:
                    t_fg = 0
            t_cur = _kernel32.GetCurrentThreadId()
            try:
                t_root = user32.GetWindowThreadProcessId(root_hwnd, None)
            except Exception:
                t_root = 0
            attached = []
            for tt in (t_fg, t_root):
                if tt and tt != t_cur and tt not in attached:
                    if user32.AttachThreadInput(t_cur, tt, True):
                        attached.append(tt)
            user32.ShowWindow(root_hwnd, 5)             # SW_SHOW
            user32.BringWindowToTop(root_hwnd)
            user32.SetForegroundWindow(root_hwnd)
            for tt in reversed(attached):
                user32.AttachThreadInput(t_cur, tt, False)
        except Exception:
            pass
        try:
            if user32.GetForegroundWindow() != root_hwnd:
                root.lift()
                root.attributes('-topmost', True)
                root.update_idletasks()
                root.attributes('-topmost', False)
                root.update_idletasks()
                root.focus_force()
        except Exception:
            pass

    def _on_app_press(event=None):
        """Tk 左侧面板/标题栏等区域的点击兜底：仅当前台是其他程序时才抬升主窗口。
        如果前台是同进程的弹窗/文件选择框，或只是 GL 子窗口，交给正常窗口激活处理，
        避免把弹窗压到后面导致点不到“确定”。"""
        try:
            fg = user32.GetForegroundWindow()
            if not fg or fg == _main_root_hwnd():
                return
            fg_root = user32.GetAncestor(fg, 2) or fg
            if fg_root == _main_root_hwnd():
                return
            pid_w = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(fg, ctypes.byref(pid_w))
            if int(pid_w.value) == _my_pid:
                return
            _activate_main_window()
        except Exception:
            pass

    root.bind_all('<ButtonPress-1>', _on_app_press, add='+')

    rc = wintypes.RECT()
    user32.GetClientRect(fh, ctypes.byref(rc))
    gl_w = max(64, rc.right)
    gl_h = max(64, rc.bottom)

    gl_win = pyglet.window.Window(width=gl_w, height=gl_h, caption=APP_TITLE,
                                  resizable=False,
                                  style=pyglet.window.Window.WINDOW_STYLE_BORDERLESS,
                                  visible=False, vsync=False, file_drops=True)
    _DIRECT_LEAK['gl'] = gl_win
    gl_hwnd = gl_win._hwnd
    user32.SetParent(gl_hwnd, fh)
    _st = user32.GetWindowLongW(gl_hwnd, -16)
    # 必须一并清掉 WS_POPUP，否则同时带 WS_CHILD|WS_POPUP 的畸形窗口
    # 点击预览区时只激活子窗口、不抬升 Tk 顶层主窗口
    _st = (_st & ~(0x00C00000 | 0x00040000 | 0x80000000)) | 0x40000000 | 0x10000000
    user32.SetWindowLongW(gl_hwnd, -16, _st)
    user32.MoveWindow(gl_hwnd, 0, 0, gl_w, gl_h, True)
    user32.SetWindowPos(gl_hwnd, None, 0, 0, gl_w, gl_h, 0x0020 | 0x0004 | 0x0010)  # FRAMECHANGED|NOZORDER|NOACTIVATE
    user32.ShowWindow(gl_hwnd, 5)

    def _on_gl_press(x, y, button, modifiers):
        """点击右侧预览页面（GL 窗口）时立刻把主窗口抬到最前。"""
        if button == 1:
            try:
                if user32.GetForegroundWindow() != _main_root_hwnd():
                    _activate_main_window()
            except Exception:
                pass
        return None
    try:
        gl_win.push_handlers(on_mouse_press=_on_gl_press)
    except Exception:
        pass

    def _pump_gl_events():
        """只派发属于 GL 预览子窗口的消息。
        不能调用 gl_win.dispatch_events()：pyglet 内部会 PeekMessage(0) 抽走整个线程的
        消息并 DispatchMessage，其中包含 Tk 主窗口、TkDND 拖放和标题栏拖动消息，
        在 Tk 的 after 回调里重入 Tk 消息循环会在拖入壁纸后立即拖窗时触发 Fatal abort。"""
        msg = wintypes.MSG()
        n = 0
        try:
            gl_win._allow_dispatch_event = True
            while n < 80 and user32.PeekMessageW(ctypes.byref(msg), gl_hwnd, 0, 0, 0x0001):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
                n += 1
        finally:
            try:
                gl_win._allow_dispatch_event = False
            except Exception:
                pass
        try:
            gl_win.dispatch_pending_events()
        except Exception:
            pass

    gl_ctx = _make_direct_ctx(gl_win)
    gpu_lbl.config(text='🎮 显卡直绘：%s（无回读）' % gl_ctx['renderer'])

    label_cache = {}
    chip_cache = {}
    zoom_label_cache = {}
    img_tex_cache = {}
    ui_thumb_cache = {}
    mask_thumb_cache = {}
    gpu_cache = {}
    cells = []
    last_cfg = [None]
    GRID_TH = 300
    ROW_H = 380
    _collect_stats = os.environ.get('WALLSIM_TEST_STATS') == '1'
    frame_times = []
    frame_costs = []

    def layout_cells():
        """按每张卡片的真实宽度流式排布并逐行居中，横屏宽卡不会再和相邻列重叠。
        行高按该行卡片实际高度计算（单机型三态放大时卡片更高）。"""
        if not cells:
            state['content_h'] = 0.0
            return
        pad_x = 9.0
        gap_x = 26.0
        usable = max(1.0, gl_w - pad_x * 2.0)
        y_cur = 0.0
        row_items = []
        row_w = 0.0
        def _flush(items, width, y):
            start_x = max(pad_x, (gl_w - width) / 2.0)
            cx = start_x
            for c in items:
                c['cx'] = cx + c['item_w'] / 2.0
                c['x'] = cx
                c['y'] = y + 10.0
                cx += c['item_w'] + gap_x
            return y + max(c['TH'] for c in items) + 80.0
        for c in cells:
            tw_l = c['title'][1]
            sw_l = c['spec'][1]
            c['item_w'] = float(max(c['tw'], tw_l, sw_l)) + 18.0
            if row_items and (c.get('row_start') or row_w + gap_x + c['item_w'] > usable):
                y_cur = _flush(row_items, row_w, y_cur)
                row_items = []
                row_w = 0.0
            if not row_items:
                row_w = c['item_w']
            else:
                row_w += gap_x + c['item_w']
            row_items.append(c)
        y_cur = _flush(row_items, row_w, y_cur)
        state['content_h'] = y_cur + 10.0

    def layout_triple_groups():
        """三态模式：每个机型是一组（机型名 + 参数一行，下面并排 Locked/Unlock/Sleep 三列），
        多组按宽度流式排布、整行居中，和 Mac 版三态布局一致。"""
        groups = state.get('triple_groups') or []
        if not groups:
            state['content_h'] = 0.0
            return
        pad_x = 16.0
        gap_gx = 30.0
        gap_gy = 14.0
        gap_col = 8.0
        usable = max(1.0, gl_w - pad_x * 2.0)

        def _measure(g):
            cs = g['cells']
            cols_w = sum(c['tw'] for c in cs) + gap_col * (len(cs) - 1)
            g['cols_w'] = cols_w
            g['w'] = float(max(cols_w, g['title'][1], g['spec'][1]))
            g['head_h'] = float(g['title'][2] + 1 + g['spec'][2] + 6)
            g['label_h'] = float(max(c['title'][2] for c in cs) + 4)
            g['h'] = g['head_h'] + g['label_h'] + max(c['TH'] for c in cs) + 10.0

        def _place(row, width, y0):
            x0 = max(pad_x, (gl_w - width) / 2.0)
            gx = x0
            for g in row:
                g['x'] = gx
                g['cx'] = gx + g['w'] / 2.0
                g['y'] = y0
                colx = gx + (g['w'] - g['cols_w']) / 2.0
                for c in g['cells']:
                    c['cx'] = colx + c['tw'] / 2.0
                    c['label_y'] = y0 + g['head_h']
                    c['card_y'] = y0 + g['head_h'] + g['label_h']
                    colx += c['tw'] + gap_col
                gx += g['w'] + gap_gx
            return y0 + max(g['h'] for g in row) + gap_gy

        row = []
        row_w = 0.0
        y_cur = 0.0
        for g in groups:
            _measure(g)
            if row and row_w + gap_gx + g['w'] > usable:
                y_cur = _place(row, row_w, y_cur)
                row = []
                row_w = 0.0
            row_w += (gap_gx if row else 0.0) + g['w']
            row.append(g)
        if row:
            y_cur = _place(row, row_w, y_cur)
        state['content_h'] = y_cur + 16.0

    # ---------------- 放大预览（点击机型卡片进入，滚轮缩放 / 拖动平移） ----------------
    ZOOM_MAX = 3.0
    ZOOM_TOP = 56.0
    ZOOM_BOTTOM = 44.0

    def zoom_render_th(dev, bw, bh):
        """放大预览的渲染高度：给约 2.8 倍原画分辨率（上限 2400），放大到 3× 仍接近 1:1 清晰。"""
        _n, W, H, _sc, _top = dev
        s = max(W / float(bw), H / float(bh))
        cw = W / s
        th = 2.8 * cw * H / W
        return int(round(max(480.0, min(2400.0, th))))

    def zoom_metrics(z):
        avail_h = max(120.0, gl_h - ZOOM_TOP - ZOOM_BOTTOM - 20.0)
        avail_w = max(120.0, gl_w - 96.0)
        fit_h = min(avail_h, avail_w * z['TH'] / float(z['tw']))
        fit_w = fit_h * z['tw'] / float(z['TH'])
        return fit_w, fit_h, gl_w / 2.0, ZOOM_TOP + 10.0 + avail_h / 2.0

    def zoom_clamp(z):
        fit_w, fit_h, _cfx, _cfy = zoom_metrics(z)
        dw = fit_w * z['scale']
        dh = fit_h * z['scale']
        view_h = max(60.0, gl_h - ZOOM_TOP - ZOOM_BOTTOM)
        max_ox = max(0.0, (dw - gl_w) / 2.0)
        max_oy = max(0.0, (dh - view_h) / 2.0)
        z['ox'] = max(-max_ox, min(max_ox, z['ox']))
        z['oy'] = max(-max_oy, min(max_oy, z['oy']))

    def apply_zoom_scroll(mx, my, steps):
        z = state.get('zoom')
        if z is None:
            return False
        old = z['scale']
        new = max(1.0, min(ZOOM_MAX, old * (1.18 ** steps)))
        if abs(new - old) < 1e-4:
            return True
        fit_w, fit_h, cfx, cfy = zoom_metrics(z)
        cx0 = cfx + z['ox']
        cy0 = cfy + z['oy']
        ow, oh = fit_w * old, fit_h * old
        u = (mx - (cx0 - ow / 2.0)) / max(1.0, ow)
        v = (my - (cy0 - oh / 2.0)) / max(1.0, oh)
        nw, nh = fit_w * new, fit_h * new
        z['scale'] = new
        z['ox'] = (mx - u * nw + nw / 2.0) - cfx
        z['oy'] = (my - v * nh + nh / 2.0) - cfy
        if new <= 1.0001:
            z['ox'] = 0.0
            z['oy'] = 0.0
        zoom_clamp(z)
        state['dirty'] = True
        return True

    def close_zoom():
        z = state.get('zoom')
        if z is None:
            return
        state['zoom'] = None
        state['zoom_hover_close'] = False
        state['zoom_last_click'] = None
        try:
            if z.get('rend') is not None:
                z['rend'].close()
        except Exception:
            pass
        try:
            if z.get('tex'):
                gl_del_tex(z['tex'])
        except Exception:
            pass
        for tex, _w, _h in zoom_label_cache.values():
            try:
                gl_del_tex(tex)
            except Exception:
                pass
        zoom_label_cache.clear()
        state['dirty'] = True

    def zoom_hint_label(text):
        key = (text, 11)
        rec = zoom_label_cache.get(key)
        if rec is not None:
            return rec
        try:
            font = ImageFont.truetype(F_CN, 11)
        except Exception:
            font = ImageFont.load_default()
        bbox = ImageDraw.Draw(Image.new('RGBA', (8, 8))).textbbox((0, 0), text, font=font)
        w = max(1, bbox[2] - bbox[0] + 4)
        h = max(1, bbox[3] - bbox[1] + 4)
        im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((2 - bbox[0], 2 - bbox[1]), text, font=font, fill=SUB_RGBA)
        tex = _gl_make_tex(gl_ctx, im)
        rec = (tex, w, h)
        zoom_label_cache[key] = rec
        return rec

    def make_chip(text, size=11, bold=True, fg=FG_RGBA, bg=(38, 44, 60, 240), pad_x=12, pad_y=7,
                  radius=14, border=None):
        key = (text, size, bold, fg, bg, pad_x, pad_y, radius, border)
        rec = chip_cache.get(key)
        if rec is not None:
            return rec
        try:
            font = ImageFont.truetype(F_CNB if bold else F_CN, size)
        except Exception:
            font = ImageFont.load_default()
        bbox = ImageDraw.Draw(Image.new('RGBA', (8, 8))).textbbox((0, 0), text, font=font)
        tw_ = max(1, bbox[2] - bbox[0])
        th_ = max(1, bbox[3] - bbox[1])
        w = tw_ + pad_x * 2 + 2
        h = th_ + pad_y * 2 + 2
        im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(radius, h // 2), fill=bg,
                            outline=border, width=1 if border else 0)
        d.text((pad_x + 1 - bbox[0], pad_y + 1 - bbox[1]), text, font=font, fill=fg)
        tex = _gl_make_tex(gl_ctx, im)
        rec = (tex, w, h)
        chip_cache[key] = rec
        return rec

    def zoom_close_btn():
        hover = bool(state.get('zoom_hover_close'))
        rec = make_chip('× 退出放大 (Esc)', 11, True, (244, 247, 253, 255),
                        bg=(64, 96, 168, 245) if hover else (38, 44, 60, 240),
                        pad_x=12, pad_y=7, radius=15,
                        border=(124, 162, 244, 255) if hover else (72, 82, 108, 255))
        _tex, w, h = rec
        x = gl_w - w - 18.0
        y = 11.0
        return rec, (x, y, float(w), float(h))

    def zoom_hit_close(mx, my):
        if state.get('zoom') is None:
            return False
        _rec, (bx, by, bw_, bh_) = zoom_close_btn()
        return bx <= mx <= bx + bw_ and by <= my <= by + bh_

    def cell_at(mx, my):
        sy = my + state['scroll']
        for c in cells:
            if c.get('triple'):
                half = max(c['tw'], c['title'][1]) / 2.0 + 10.0
                cy0 = c.get('card_y', c['y'])
                if (c['cx'] - half <= mx <= c['cx'] + half and
                        cy0 - 18.0 <= sy <= cy0 + c['TH'] + 8.0):
                    return c
                continue
            half = max(c['tw'], c['title'][1], c['spec'][1]) / 2.0 + 10.0
            if (c['cx'] - half <= mx <= c['cx'] + half and
                    c['y'] <= sy <= c['y'] + 54.0 + c['TH'] + 6.0):
                return c
        return None

    def enter_zoom(idx):
        cell = None
        if isinstance(idx, dict):
            cell = idx
        else:
            for c in cells:
                if c.get('idx') == idx and not c.get('tstate'):
                    cell = c
                    break
            if cell is None:
                for c in cells:
                    if c.get('idx') == idx:
                        cell = c
                        break
        if cell is None:
            return
        close_zoom()
        dev = cell['dev']
        bw, bh = state['base_w'], state['base_h']
        zth = zoom_render_th(dev, bw, bh)
        pkg = state.get('parsed')
        tstate = cell.get('tstate')
        z = dict(idx=cell['idx'], dev=dev, kind='pkg' if pkg is not None else 'img',
                 scale=1.0, ox=0.0, oy=0.0, rend=None, tex=None, tw=cell['tw'], TH=cell['TH'], tstate=tstate)
        if pkg is not None:
            rend = GpuDirectDevice(gl_ctx, pkg, dev, bw, bh, anchor_var.get(),
                                   bool(ui_var.get()), zth, prefer_orig=True, mipmap=True)
            if pkg.get('has_transitions') and state_var.get() == TRANS_STATE:
                try:
                    rend._prep_gpu(TRANS_STATE)
                    state['t0'] = time.monotonic()
                except Exception:
                    pass
            z.update(rend=rend, tw=rend.tw, TH=rend.TH)
        else:
            src = state['src']
            im = fast_thumb(src, bw, bh, dev, anchor_var.get(), bool(ui_var.get()), zth)
            tex = _gl_make_tex(gl_ctx, im)
            z.update(tex=tex, tw=im.width, TH=im.height)
        state['zoom'] = z
        state['zoom_hover_close'] = False
        state['zoom_last_click'] = None
        zoom_clamp(z)
        state['dirty'] = True

    def handle_click_release(mx, my, inside):
        pr = state.get('press')
        state['press'] = None
        if pr is None or state.get('press_moved'):
            return
        _mx0, _my0, t0_, kind = pr
        if time.monotonic() - t0_ > 0.45:
            return
        z = state.get('zoom')
        if z is not None:
            if inside and zoom_hit_close(mx, my):
                close_zoom()
                return
            now = time.monotonic()
            last = state.get('zoom_last_click')
            if (last is not None and now - last[0] < 0.4 and
                    abs(mx - last[1]) < 10 and abs(my - last[2]) < 10):
                z['scale'] = 1.0
                z['ox'] = 0.0
                z['oy'] = 0.0
                zoom_clamp(z)
                state['zoom_last_click'] = None
                state['dirty'] = True
            else:
                state['zoom_last_click'] = (now, mx, my)
            return
        if inside and kind == 'content':
            c = cell_at(mx, my)
            if c is not None:
                enter_zoom(c)

    def gl_del_tex(tex):
        try:
            arr = (GL.GLuint * 1)(tex)
            GL.glDeleteTextures(1, arr)
        except Exception:
            pass

    def make_label(text, size=11, bold=False, color=FG_RGBA):
        key = (text, size, bold, color)
        rec = label_cache.get(key)
        if rec is not None:
            return rec
        try:
            font = ImageFont.truetype(F_CNB if bold else F_CN, size)
        except Exception:
            font = ImageFont.load_default()
        probe = Image.new('RGBA', (8, 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(probe)
        bbox = d.textbbox((0, 0), text, font=font)
        w = max(1, bbox[2] - bbox[0] + 4)
        h = max(1, bbox[3] - bbox[1] + 4)
        im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((2 - bbox[0], 2 - bbox[1]), text, font=font, fill=color)
        tex = _gl_make_tex(gl_ctx, im)
        rec = (tex, w, h)
        label_cache[key] = rec
        return rec

    def clear_img_cache():
        for tex, _w, _h in img_tex_cache.values():
            gl_del_tex(tex)
        img_tex_cache.clear()
        ui_thumb_cache.clear()
        mask_thumb_cache.clear()

    def clear_gpu_cache():
        for d in gpu_cache.values():
            try:
                d.close()
            except Exception:
                pass
        gpu_cache.clear()

    def get_ui_thumb(dev, tw, TH, with_ui):
        key = (dev[0], dev[1], dev[2], tw, TH, with_ui)
        if key in ui_thumb_cache:
            return ui_thumb_cache[key]
        W, H, top = dev[1], dev[2], dev[4]
        ui_t = _ui_layer(W, H, top).resize((tw, TH), Image.LANCZOS) if with_ui else None
        ui_thumb_cache[key] = ui_t
        return ui_t

    def get_mask_thumb(dev, tw, TH):
        key = (dev[0], tw, TH)
        m = mask_thumb_cache.get(key)
        if m is None:
            W, H = dev[1], dev[2]
            r = corner_radius(W, dev[4], H)
            m = device_mask((tw, TH), dev[4], max(1, round(r * TH / H)))
            mask_thumb_cache[key] = m
        return m

    def fast_thumb(frame, bw, bh, dev, anchor, with_ui, TH):
        W, H = dev[1], dev[2]
        s = max(W / bw, H / bh)
        cw = min(float(bw), W / s)
        ch = min(float(bh), H / s)
        x0 = max(0.0, min(bw - cw, (bw - cw) / 2.0))
        if anchor == 'top':
            y0 = 0.0
        elif anchor == 'bottom':
            y0 = max(0.0, bh - ch)
        else:
            y0 = max(0.0, min(bh - ch, (bh - ch) / 2.0))
        tw = round(W * TH / H)
        rx = frame.width / float(bw)
        ry = frame.height / float(bh)
        bx0 = max(0.0, min(float(frame.width), x0 * rx))
        by0 = max(0.0, min(float(frame.height), y0 * ry))
        bx1 = max(bx0, min(float(frame.width), (x0 + cw) * rx))
        by1 = max(by0, min(float(frame.height), (y0 + ch) * ry))
        _rs = Image.LANCZOS if frame.height > TH * 1.15 else Image.BILINEAR
        disp = frame.resize((tw, TH), _rs, box=(bx0, by0, bx1, by1)).convert('RGBA')
        ui_t = get_ui_thumb(dev, tw, TH, with_ui)
        if ui_t is not None:
            disp = Image.alpha_composite(disp, ui_t)
        disp.putalpha(get_mask_thumb(dev, tw, TH))
        return disp

    def refresh(reset_scroll=False):
        nonlocal cells
        state['triple_view'] = False
        state['triple_groups'] = []
        close_zoom()
        src = state['src']
        if src is None:
            cells = []
            state['content_h'] = 0.0
            state['scroll'] = 0.0
            state['scroll_target'] = 0.0
            state['dirty'] = True
            return
        try:
            bw = max(1, int(float(bw_var.get())))
            bh = max(1, int(float(bh_var.get())))
        except Exception:
            bw, bh = 402, 874
        state['base_w'], state['base_h'] = bw, bh
        orient = state.get('orient', 'portrait')
        sel = [(i, effective_device(DEVICES[i], orient)) for i, v in enumerate(dev_vars) if v.get()]
        stat_lbl.config(text='已选 %d 个机型；原画 %d×%d pt' % (len(sel), bw, bh))
        if not sel:
            cells = []
            state['content_h'] = 0.0
            state['scroll'] = 0.0
            state['scroll_target'] = 0.0
            state['dirty'] = True
            return
        pkg = state.get('parsed')
        anchor = anchor_var.get()
        with_ui = bool(ui_var.get())
        cfg = (id(pkg) if pkg is not None else id(src), bw, bh, anchor, with_ui, orient)
        if last_cfg[0] is not None and cfg != last_cfg[0]:
            clear_img_cache()
            clear_gpu_cache()
        last_cfg[0] = cfg
        new_cells = []
        triple_mode = (state_var.get() == TRIPLE_STATE and pkg is not None and bool(state.get('states')))
        state['triple_view'] = bool(triple_mode)
        if triple_mode:
            # 「三态」：每个机型一组（机型名+参数一行，三列 Locked/Unlock/Sleep），
            # 用 GPU 直绘渲染器逐状态渲染，可和导出视频一样三列同时间轴同步播放动画。
            single_dev = (len(sel) == 1)
            avail = max(420.0, gl_w - 36.0)
            groups = []
            for idx, dev in sel:
                name, _W, _H = dev[0], dev[1], dev[2]
                th_w = (avail - 28.0 - 16.0 - 6.0) * _H / (3.0 * _W)
                th_cap = 680 if single_dev else (360 if len(sel) <= 2 else GRID_TH)
                TH_use = int(max(140, min(th_cap, th_w)))
                sc_ = max(_W / float(bw), _H / float(bh))
                spec_txt = '%d×%dpt @%dx   缩放 %.1f%%' % (_W, _H, dev[3], sc_ * 100)
                crop_v_ = (1 - _H / (bh * sc_)) * 100
                crop_h_ = (1 - _W / (bw * sc_)) * 100
                if crop_v_ > 0.05:
                    spec_txt += '  上下裁 %.1f%%' % crop_v_
                if crop_h_ > 0.05:
                    spec_txt += '  左右裁 %.1f%%' % crop_h_
                g_title = make_label(name, 12, True, FG_RGBA)
                g_spec = make_label(spec_txt, 9, False, GREEN_RGBA)
                key = (id(pkg), idx, bw, bh, anchor, with_ui, TH_use, orient)
                rend = gpu_cache.get(key)
                if rend is None or getattr(rend, '_closed', False):
                    rend = GpuDirectDevice(gl_ctx, pkg, dev, bw, bh, anchor, with_ui, TH_use)
                    gpu_cache[key] = rend
                gcells = []
                for ci, st in enumerate(STATE_ORDER):
                    title_rec = make_label('%s · %s' % (st, STATE_CN[st]), 10, True, FG_RGBA)
                    c = dict(kind='pkg', idx=idx, dev=dev, rend=rend, tw=rend.tw, TH=rend.TH,
                             title=title_rec, spec=None, tstate=st, triple=True)
                    new_cells.append(c)
                    gcells.append(c)
                groups.append(dict(title=g_title, spec=g_spec, cells=gcells))
            cells = new_cells
            state['triple_groups'] = groups
            layout_triple_groups()
            maxs = max(0.0, state['content_h'] - gl_h)
            if reset_scroll:
                state['scroll'] = 0.0
                state['scroll_target'] = 0.0
            else:
                state['scroll'] = max(0.0, min(state['scroll'], maxs))
                state['scroll_target'] = max(0.0, min(state['scroll_target'], maxs))
            state['dirty'] = True
            return
        # 勾选少时自动放大机型卡片：1 个最大，2~3 个次之，4 个及更多逐级缩小
        n_sel = len(sel)
        if n_sel <= 1:
            _cap = 760
        elif n_sel <= 3:
            _cap = 640
        elif n_sel == 4:
            _cap = 480
        elif n_sel <= 6:
            _cap = 380
        else:
            _cap = GRID_TH
        _avail_h = max(260, gl_h - 150)
        base_th = int(max(240, min(_cap, _avail_h)))
        _pad_x, _gap_x = 9.0, 26.0
        _usable_w = max(1.0, gl_w - _pad_x * 2.0)
        if n_sel <= 4:
            _per_w = max(120.0, (_usable_w - _gap_x * (n_sel - 1)) / float(n_sel))
        else:
            _per_w = max(120.0, _usable_w - 34.0)
        for idx, dev in sel:
            name, W, H, sc, top = dev
            _th_by_w = int(max(140, _per_w * H / float(W)))
            TH_use = int(max(140, min(base_th, _th_by_w)))
            s = max(W / bw, H / bh)
            crop_v = (1 - H / (bh * s)) * 100
            crop_h = (1 - W / (bw * s)) * 100
            l1 = '%d×%dpt @%dx' % (W, H, sc)
            l2 = '缩放 %.1f%%' % (s * 100)
            if crop_v > 0.05:
                l2 += '  上下裁 %.1f%%' % crop_v
            if crop_h > 0.05:
                l2 += '  左右裁 %.1f%%' % crop_h
            if abs(crop_v) <= 0.05 and abs(crop_h) <= 0.05:
                l2 += '  不裁切'
            spec_text = l1 + '   ' + l2
            title_rec = make_label(name, 12, True, FG_RGBA)
            spec_rec = make_label(spec_text, 9, False, GREEN_RGBA)
            if pkg is not None:
                key = (id(pkg), idx, bw, bh, anchor, with_ui, TH_use, orient)
                rend = gpu_cache.get(key)
                if rend is None or getattr(rend, '_closed', False):
                    rend = GpuDirectDevice(gl_ctx, pkg, dev, bw, bh, anchor, with_ui, TH_use)
                    gpu_cache[key] = rend
                if pkg.get('has_transitions') and state_var.get() == TRANS_STATE:
                    # 预合成过渡图层纹理，避免首帧合成耗时把动画时间轴吃掉（多机型时可达数秒）
                    try:
                        rend._prep_gpu(TRANS_STATE)
                    except Exception:
                        pass
                new_cells.append(dict(kind='pkg', idx=idx, dev=dev, rend=rend,
                                      tw=rend.tw, TH=TH_use, title=title_rec, spec=spec_rec))
            else:
                key = (id(src), idx, bw, bh, anchor, with_ui, TH_use, orient)
                rec = img_tex_cache.get(key)
                if rec is None:
                    im = fast_thumb(src, bw, bh, dev, anchor, with_ui, TH_use)
                    tex = _gl_make_tex(gl_ctx, im)
                    rec = (tex, im.width, im.height)
                    img_tex_cache[key] = rec
                tex, tw, th = rec
                new_cells.append(dict(kind='img', idx=idx, dev=dev, tex=tex,
                                      tw=tw, TH=th, title=title_rec, spec=spec_rec))
        cells = new_cells
        layout_cells()
        maxs = max(0.0, state['content_h'] - gl_h)
        if reset_scroll:
            state['scroll'] = 0.0
            state['scroll_target'] = 0.0
        else:
            state['scroll'] = max(0.0, min(state['scroll'], maxs))
            state['scroll_target'] = max(0.0, min(state['scroll_target'], maxs))
        state['dirty'] = True

    def _stop_play():
        state['playing'] = False
        play_btn.config(text='▶ 播放动画')

    def toggle_play():
        pkg = state.get('parsed')
        if pkg is None or (pkg['anim_count'] <= 0 and
                           not (pkg.get('has_transitions') and state_var.get() == TRANS_STATE)):
            return
        if state['playing']:
            _stop_play()
            state['dirty'] = True
        else:
            state['playing'] = True
            state['t0'] = time.monotonic()
            state['t_frozen'] = 0.0
            play_btn.config(text='⏸ 暂停动画')
            state['dirty'] = True

    def load_image_file(path):
        nonlocal last_cfg
        close_zoom()
        img = Image.open(path).convert('RGB')
        clear_img_cache()
        clear_gpu_cache()
        last_cfg[0] = None
        state['src'] = img
        state['src_name'] = os.path.basename(path)
        state['states'] = None
        state['parsed'] = None
        state['playing'] = False
        state['t_frozen'] = 0.0
        state['cur_state'] = 'Locked'
        play_btn.config(state='disabled', text='▶ 播放动画')
        src_lbl.config(text='图片：%s（%d×%d px）' % (state['src_name'], img.width, img.height))
        state_var.set('Locked')
        _refresh_state_buttons()
        if abs(img.width / img.height - 402 / 874) < 0.02:
            bw_var.set('402'); bh_var.set('874')
        else:
            bw_var.set(str(img.width)); bh_var.set(str(img.height))
        refresh(reset_scroll=True)

    def pick_image():
        p = filedialog.askopenfilename(
            title='选择锁屏预览图',
            filetypes=[('图片', '*.png *.jpg *.jpeg *.webp *.bmp'), ('所有文件', '*.*')])
        if not p:
            return
        try:
            load_image_file(p)
        except Exception as e:
            messagebox.showerror('打开失败', str(e))

    def load_tendies_file(p):
        nonlocal last_cfg
        close_zoom()
        state['playing'] = False
        pw = os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        while True:
            try:
                pkg = parse_tendies(p, password=pw)
                break
            except TendiexPasswordRequired:
                pw = simpledialog.askstring('tendiex 密码', '这个 .tendiex 包已加密，请输入密码：',
                                            show='*', parent=root)
                if pw is None:
                    return
            except TendiexPasswordError:
                messagebox.showerror('密码错误', '密码不正确，请重新输入。')
                pw = simpledialog.askstring('tendiex 密码', '密码不正确，请重新输入：',
                                            show='*', parent=root)
                if pw is None:
                    return
        states = {s: render_tendies_frame(pkg, s, 0.0, scale=STATE_CACHE_SCALE) for s in ('Locked', 'Unlock', 'Sleep')}
        pw, ph = pkg['W'], pkg['H']
        clear_img_cache()
        clear_gpu_cache()
        last_cfg[0] = None
        state['parsed'] = pkg
        state['states'] = states
        state['cur_state'] = 'Locked'
        state['t_frozen'] = 0.0
        state_var.set('Locked')
        _refresh_state_buttons()
        state['src'] = states['Locked']
        state['src_name'] = os.path.basename(p)
        state['pkg_path'] = p
        if pkg['anim_count'] > 0 or pkg.get('has_transitions'):
            play_btn.config(state='normal', text='▶ 播放动画')
            extra = '，含状态动画' if pkg.get('has_transitions') else ''
            src_lbl.config(text='壁纸包：%s（%d×%d pt，%d 条动画，周期 %.1fs%s）'
                           % (os.path.basename(p), pw, ph, pkg['anim_count'], pkg['period'], extra))
        else:
            play_btn.config(state='disabled', text='▶ 播放动画（此包无动画）')
            src_lbl.config(text='壁纸包：%s（%d×%d pt，无动画）' % (os.path.basename(p), pw, ph))
        bw_var.set(str(pw)); bh_var.set(str(ph))
        refresh(reset_scroll=True)

    def pick_tendies():
        p = filedialog.askopenfilename(title='选择 .tendies / .tendiex 壁纸包',
                                       filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
        if not p:
            return
        try:
            load_tendies_file(p)
        except Exception as e:
            messagebox.showerror('无法渲染这个包', str(e) + '\n\n只支持 iPhone 版 .tendies / .tendiex 包（内含 Background/Floating/Foreground 的 caml）。')

    def on_state_change():
        if state.get('states'):
            name = state_var.get()
            if name == TRANS_STATE:
                pkg = state.get('parsed')
                if pkg is not None and pkg.get('has_transitions'):
                    state['t_frozen'] = 0.0
                    state['t0'] = time.monotonic()
                    state['playing'] = True
                    state['cur_state'] = TRANS_STATE
                    state['triple_view'] = False
                    try:
                        play_btn.config(state='normal', text='⏸ 暂停动画')
                    except Exception:
                        pass
                    if state.get('zoom') is not None:
                        state['zoom']['tstate'] = TRANS_STATE
                        zr = state['zoom'].get('rend')
                        if zr is not None:
                            try:
                                zr._prep_gpu(TRANS_STATE)
                            except Exception:
                                pass
                        _update_play_btn_state()
                        state['dirty'] = True
                    else:
                        refresh(reset_scroll=False)
                    # 在刷新/合成完成后再起表，避免首帧因刷新耗时跳过 Locked 停留段
                    state['t0'] = time.monotonic()
                _refresh_state_buttons()
                return
            if name == TRIPLE_STATE:
                state['t_frozen'] = 0.0
                if state.get('playing'):
                    state['t0'] = time.monotonic()
                _update_play_btn_state()
                refresh(reset_scroll=False)
            elif name in state['states']:
                was_triple = bool(state.get('triple_view'))
                state['src'] = state['states'][name]
                state['cur_state'] = name
                state['t_frozen'] = 0.0
                if state.get('zoom') is not None and state['zoom'].get('tstate') == TRANS_STATE:
                    state['zoom']['tstate'] = None
                if state.get('playing'):
                    state['t0'] = time.monotonic()
                if was_triple:
                    refresh(reset_scroll=False)
                _update_play_btn_state()
                state['dirty'] = True
        _refresh_state_buttons()

    def export_sheet():
        src = state['src']
        bw = int(state['base_w']); bh = int(state['base_h'])
        if src is None:
            messagebox.showinfo('提示', '先打开一张预览图或 .tendies / .tendiex 包')
            return
        if state.get('playing') and state.get('parsed') is not None:
            try:
                per = state['parsed']['period'] or 1.0
                t_now = (time.monotonic() - state['t0']) % per
                st_name = state_var.get() if state_var.get() in ('Locked', 'Unlock', 'Sleep') else 'Locked'
                src = render_tendies_frame(state['parsed'], st_name, t_now, scale=STATE_CACHE_SCALE)
            except Exception:
                pass
        sel = [effective_device(DEVICES[i], state.get('orient', 'portrait'))
               for i, v in enumerate(dev_vars) if v.get()]
        if not sel:
            messagebox.showinfo('提示', '至少勾选一个机型')
            return
        default_name = '机型模拟_%s_%s.jpg' % (os.path.splitext(state['src_name'])[0][:24],
                                              state_var.get() if state['states'] else 'preview')
        p = filedialog.asksaveasfilename(title='导出对比图', defaultextension='.jpg',
                                         initialfile=default_name,
                                         filetypes=[('JPEG 图片', '*.jpg'), ('PNG 图片', '*.png')])
        if not p:
            return
        try:
            title = '%s 多机型模拟预览' % os.path.splitext(state['src_name'])[0]
            sheet = build_sheet(src, bw, bh, sel, anchor_var.get(), bool(ui_var.get()), title)
            if p.lower().endswith('.png'):
                sheet.save(p, 'PNG')
            else:
                sheet.save(p, quality=93)
            stat_lbl.config(text='已导出：' + os.path.basename(p))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))

    def _sel_one_dev(what):
        sel = [effective_device(DEVICES[i], state.get('orient', 'portrait'))
               for i, v in enumerate(dev_vars) if v.get()]
        if not sel:
            messagebox.showinfo('提示', '至少勾选一个机型')
            return None
        if len(sel) > 1:
            messagebox.showinfo('提示', '%s一次只导出 1 个机型，请在左侧列表里只勾选 1 个机型。' % what)
            return None
        return sel[0]

    def export_states(path=None):
        pkg = state.get('parsed')
        if pkg is None or not state.get('states'):
            messagebox.showinfo('提示', '三态对比图需要先打开一个 .tendies / .tendiex 壁纸包')
            return
        dev = _sel_one_dev('三态对比图')
        if dev is None:
            return
        base = os.path.splitext(state['src_name'])[0]
        if path is None:
            default_name = '三态对比_%s_%s.jpg' % (base[:24], _safe_fname(dev[0]))
            path = filedialog.asksaveasfilename(
                title='导出三态对比图（单机型 × Locked / Unlock / Sleep）', defaultextension='.jpg',
                initialfile=default_name, filetypes=[('JPEG 图片', '*.jpg'), ('PNG 图片', '*.png')])
            if not path:
                return
        try:
            stat_lbl.config(text='正在生成三态对比图…')
            stat_lbl.update_idletasks()
            title = '%s · %s 三态对比' % (base, dev[0])
            sheet = build_state_sheet(pkg, dev, anchor_var.get(), bool(ui_var.get()), title)
            if str(path).lower().endswith('.png'):
                sheet.save(path, 'PNG')
            else:
                sheet.save(path, quality=93)
            stat_lbl.config(text='已导出：' + os.path.basename(path))
        except Exception as e:
            messagebox.showerror('导出失败', str(e))

    def _set_export_btns(enabled):
        for _b in (btn_export_sheet, btn_export_states, btn_export_video, btn_export_state_anim):
            try:
                _b.configure(state='normal' if enabled else 'disabled')
            except Exception:
                pass

    def export_video(path=None):
        pkg = state.get('parsed')
        if pkg is None or not state.get('states'):
            messagebox.showinfo('提示', '三态对比视频需要先打开一个 .tendies / .tendiex 壁纸包')
            return
        if pkg.get('anim_count', 0) <= 0:
            messagebox.showinfo('提示', '这个壁纸包里没有动画，导出不了三态对比视频')
            return
        if state.get('_exporting_video'):
            return
        dev = _sel_one_dev('三态对比视频')
        if dev is None:
            return
        base = os.path.splitext(state['src_name'])[0]
        if path is None:
            try:
                import av  # noqa: F401
                ext, ftypes = '.mp4', [('MP4 视频', '*.mp4'), ('GIF 动图', '*.gif')]
            except Exception:
                ext, ftypes = '.gif', [('GIF 动图', '*.gif')]
            default_name = '三态动画_%s_%s%s' % (base[:24], _safe_fname(dev[0]), ext)
            path = filedialog.asksaveasfilename(
                title='导出三态对比动画视频（单机型 × Locked / Unlock / Sleep 同步动画）',
                defaultextension=ext, initialfile=default_name, filetypes=ftypes)
            if not path:
                return

        state['_exporting_video'] = True
        _set_export_btns(False)
        stat_lbl.config(text='正在渲染三态动画…')
        q = queue.Queue()
        job = dict(anchor=anchor_var.get(), ui=bool(ui_var.get()),
                   title='%s · %s 三态对比动画' % (base, dev[0]))

        def _worker():
            try:
                res = export_device_animation(
                    pkg, dev, path, job['anchor'], job['ui'],
                    progress=lambda i, n: q.put(('prog', i, n)),
                    title=job['title'])
            except Exception as e:
                q.put(('err', e))
            else:
                q.put(('ok', res))

        def _finish(ok, payload):
            state['_exporting_video'] = False
            _set_export_btns(True)
            if not ok:
                stat_lbl.config(text='导出失败')
                messagebox.showerror('导出失败', str(payload))
                return
            out, n, fpsy, dury, note = payload
            stat_lbl.config(text='已导出：%s（%s）' % (os.path.basename(out), note))
            if os.path.normcase(os.path.abspath(out)) != os.path.normcase(os.path.abspath(path)):
                messagebox.showinfo('已改存为 GIF 动图',
                                    '当前环境没有可用的 MP4 编码器，已改为导出 GIF 动图：\n' + out)

        def _poll():
            last = None
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == 'prog':
                        last = item
                    elif item[0] == 'ok':
                        _finish(True, item[1])
                        return
                    else:
                        _finish(False, item[1])
                        return
            except queue.Empty:
                pass
            if last is not None:
                _i, _n = last[1], last[2]
                stat_lbl.config(text='正在渲染三态动画 %d/%d（%d%%）…' % (
                    _i, _n, int(round(_i * 100.0 / max(1, _n)))))
            if state.get('_exporting_video'):
                root.after(80, _poll)

        threading.Thread(target=_worker, daemon=True).start()
        root.after(60, _poll)

    def export_state_anim_batch(paths=None, outdir=None):
        """单机型状态动画导出（可批量）：多选 .tendies / .tendiex 壁纸包，每个包导出一段
        锁屏→解锁→回锁→全天候→回锁 循环视频到指定文件夹。"""
        if paths is None and outdir is None:
            messagebox.showinfo('单机型状态动画（可批量）使用方法',
                '使用步骤：\n'
                '1. 先在左侧机型列表里只勾选 1 个机型（一次只导出一个机型）；\n'
                '2. 点击“确定”后，在文件选择窗口按住 Ctrl 逐个点选，或按住 Shift 连选多个 .tendies / .tendiex 壁纸包；\n'
                '3. 选择保存文件夹后，程序会为每个壁纸包各导出一段「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」循环视频（MP4，无编码器时回退 GIF）。\n\n'
                '提示：加密 .tendiex 会逐个提示输入密码，取消即跳过该文件；同名文件自动加 _2。')
        if state.get('_exporting_video'):
            return
        dev = _sel_one_dev('单机型状态动画')
        if dev is None:
            return
        if paths is None:
            init_dir = ''
            if state.get('pkg_path'):
                init_dir = os.path.dirname(state['pkg_path'])
            if not init_dir or not os.path.isdir(init_dir):
                init_dir = os.path.join(os.path.expanduser('~'), 'Desktop')
            paths = filedialog.askopenfilenames(
                title='选择要导出状态动画的壁纸包（可多选）', initialdir=init_dir,
                filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
            if not paths:
                return
            paths = list(paths)
        if outdir is None:
            first_dir = os.path.dirname(paths[0]) if paths else ''
            outdir = filedialog.askdirectory(
                title='选择状态动画保存文件夹（每个壁纸导出一个视频）',
                initialdir=first_dir if os.path.isdir(first_dir) else os.path.expanduser('~'))
            if not outdir:
                return
        # 在主线程解析壁纸包（加密 .tendiex 会在需要时弹密码框）
        stat_lbl.config(text='正在解析壁纸包…')
        try:
            stat_lbl.update_idletasks()
        except Exception:
            pass
        items, parse_errors = [], []
        env_pw = os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        for _p in paths:
            if not str(_p).lower().endswith(('.tendies', '.tendiex')):
                parse_errors.append((_p, '不是 .tendies / .tendiex 壁纸包'))
                continue
            pw = env_pw
            pkg = None
            while True:
                try:
                    pkg = parse_tendies(_p, password=pw)
                    break
                except TendiexPasswordRequired:
                    pw = simpledialog.askstring('tendiex 密码', '“%s”已加密，请输入密码：' %
                                                os.path.basename(_p), show='*', parent=root)
                    if pw is None:
                        break
                except TendiexPasswordError:
                    messagebox.showerror('密码错误', '“%s”的密码不正确，请重新输入。' % os.path.basename(_p))
                    pw = simpledialog.askstring('tendiex 密码', '请重新输入密码：', show='*', parent=root)
                    if pw is None:
                        break
                except Exception as _e:
                    parse_errors.append((_p, str(_e)))
                    break
            if pkg is not None:
                items.append((_p, pkg))
        if not items:
            msg = '没有可导出的壁纸包。'
            if parse_errors:
                msg += '\n\n' + '\n'.join('• %s：%s' % (os.path.basename(_a), _b)
                                           for _a, _b in parse_errors[:6])
            messagebox.showerror('无法导出', msg)
            return

        state['_exporting_video'] = True
        _set_export_btns(False)
        stat_lbl.config(text='正在导出单机型状态动画 1/%d…' % len(items))
        q = queue.Queue()
        job = dict(anchor=anchor_var.get(), ui=bool(ui_var.get()))
        _cancel_ev = threading.Event()
        state['_export_cancel'] = _cancel_ev

        def _worker():
            _log('导出线程: 启动（dev=%s, items=%d）' % (dev[0], len(items)))
            try:
                res, errs = export_single_state_animations_batch(
                    items, dev, outdir, job['anchor'], job['ui'],
                    progress=lambda fi, ft, base, i, n: q.put(('prog', fi, ft, base, i, n)),
                    cancel_event=_cancel_ev)
            except _ExportCancelled:
                _log('导出线程: 用户取消，已清理半成品')
                q.put(('cancelled',))
            except Exception as _e:
                try:
                    import traceback as _tb
                    _log('导出线程: 异常\n' + _tb.format_exc())
                except Exception:
                    pass
                q.put(('err', _e))
            else:
                _log('导出线程: 正常结束 res=%d errs=%d' % (len(res), len(errs)))
                q.put(('done', res, errs))
            finally:
                _unregister_active_export(_cancel_ev)
            _log('导出线程: 退出')

        def _finish_batch(payload):
            state['_exporting_video'] = False
            state['_export_cancel'] = None
            _set_export_btns(True)
            kind = payload[0]
            if kind == 'cancelled':
                stat_lbl.config(text='已取消导出')
                return
            if kind == 'err':
                stat_lbl.config(text='导出失败')
                messagebox.showerror('导出失败', str(payload[1]))
                return
            results, errs = payload[1], payload[2]
            all_errs = list(parse_errors) + list(errs)
            if results:
                stat_lbl.config(text='已导出 %d 个状态动画：%s' % (len(results), outdir))
                lines = ['已导出 %d 个单机型状态动画：' % len(results), outdir, '']
                for _out, _base, _note in results[:12]:
                    lines.append('• %s — %s' % (os.path.basename(_out), _note))
                if len(results) > 12:
                    lines.append('… 以及另外 %d 个文件' % (len(results) - 12))
                if all_errs:
                    lines.append('')
                    lines.append('跳过/失败 %d 个：' % len(all_errs))
                    for _p, _m in all_errs[:6]:
                        lines.append('• %s：%s' % (os.path.basename(_p), _m))
                messagebox.showinfo('单机型状态动画导出完成', '\n'.join(lines))
            else:
                stat_lbl.config(text='导出失败')
                msg = '没有成功导出视频。'
                if all_errs:
                    msg += '\n\n' + '\n'.join('• %s：%s' % (os.path.basename(_a), _b)
                                               for _a, _b in all_errs[:6])
                messagebox.showerror('导出失败', msg)

        def _poll_batch():
            last = None
            try:
                while True:
                    item = q.get_nowait()
                    if item[0] == 'prog':
                        last = item
                    else:
                        _log('主线程: 收到导出结果 %r' % (item[0],))
                        try:
                            _finish_batch(item)
                        except Exception:
                            try:
                                import traceback as _tb
                                _log('主线程: _finish_batch 异常\n' + _tb.format_exc())
                            except Exception:
                                pass
                            raise
                        _log('主线程: 导出结果处理完成')
                        return
            except queue.Empty:
                pass
            if last is not None:
                _fi, _ft, _base, _i, _n = last[1], last[2], last[3], last[4], last[5]
                pct = int(round(_i * 100.0 / max(1, _n)))
                stat_lbl.config(text='正在导出状态动画 %d/%d：%s %d/%d（%d%%）' % (
                    _fi + 1, _ft, _base[:18], _i, _n, pct))
            if state.get('_exporting_video'):
                root.after(80, _poll_batch)

        _eth = threading.Thread(target=_worker, daemon=True)
        state['_export_thread'] = _eth
        _register_active_export(_cancel_ev, _eth)
        _eth.start()
        root.after(60, _poll_batch)

    def _handle_dropped(p):
        try:
            low = p.lower()
            if low.endswith(('.tendies', '.tendiex')):
                load_tendies_file(p)
            elif low.endswith(('.png', '.jpg', '.jpeg', '.webp', '.bmp')):
                load_image_file(p)
        except Exception as e:
            messagebox.showerror('打开失败', str(e))

    def _on_drop(files):
        for f in files:
            if isinstance(f, bytes):
                try:
                    f = f.decode('gbk')
                except Exception:
                    f = f.decode('utf-8', 'ignore')
            path = str(f).strip().strip('"')
            root.after(0, lambda pp=path: _handle_dropped(pp))

    def _on_drop_event(event):
        try:
            files = root.tk.splitlist(event.data)
        except Exception:
            files = [event.data]
        _on_drop(files)
        return getattr(event, 'action', 'copy')

    def _enable_dnd():
        """tkinterdnd2 会让 Tk 启动多花约 0.4 秒，窗口显示后再加载它挂到根窗口上。"""
        try:
            import types
            from tkinterdnd2 import DND_FILES as _DND_FILES
            from tkinterdnd2.TkinterDnD import require as _dnd_require, DnDWrapper
            _dnd_require(root)
            for _n in ('drop_target_register', 'drop_target_unregister', 'dnd_bind', '_dnd_bind', '_substitute_dnd'):
                setattr(root, _n, types.MethodType(getattr(DnDWrapper, _n), root))
            root._subst_format_dnd = DnDWrapper._subst_format_dnd
            root._subst_format_str_dnd = DnDWrapper._subst_format_str_dnd
            root.drop_target_register(_DND_FILES)
            root.dnd_bind('<<Drop>>', _on_drop_event)
        except Exception:
            pass
    root.after(120, _enable_dnd)

    # pyglet 子窗口原生拖放事件（WM_DROPFILES）与滚轮事件
    def _on_gl_scroll(x, y, scroll_x, scroll_y):
        if state.get('zoom') is not None:
            ptc = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(ptc))
            user32.ScreenToClient(gl_hwnd, ctypes.byref(ptc))
            apply_zoom_scroll(float(ptc.x), float(ptc.y), scroll_y)
            return
        maxs = max(0.0, state['content_h'] - gl_h)
        state['scroll_target'] = max(0.0, min(maxs, state['scroll_target'] - scroll_y * 90.0))
        state['dirty'] = True

    def _on_gl_drop(x, y, paths):
        if paths:
            root.after(0, lambda pp=list(paths): [_handle_dropped(p) for p in pp])

    try:
        gl_win.push_handlers(on_mouse_scroll=_on_gl_scroll, on_file_drop=_on_gl_drop)
    except Exception:
        pass

    def scrollbar_info():
        if state['content_h'] <= gl_h:
            return None
        track_x = gl_w - 10
        track_top = 10.0
        track_h = max(10.0, gl_h - 20.0)
        thumb_h = max(40.0, track_h * gl_h / state['content_h'])
        maxs = max(1e-6, state['content_h'] - gl_h)
        ratio = max(0.0, min(1.0, state['scroll'] / maxs))
        thumb_y = track_top + (track_h - thumb_h) * ratio
        return track_x, track_top, track_h, thumb_h, thumb_y

    def draw_zoom_scene(t, cur_state):
        z = state['zoom']
        dev = z['dev']
        # 放大后的设备画面（显卡离屏高分辨率渲染，放大到 3× 仍接近 1:1 像素）
        fit_w, fit_h, cfx, cfy = zoom_metrics(z)
        sc = z['scale']
        dw = fit_w * sc
        dh = fit_h * sc
        dx = cfx + z['ox'] - dw / 2.0
        dy = cfy + z['oy'] - dh / 2.0
        if z['kind'] == 'pkg':
            rend = z['rend']
            z_st = z.get('tstate') if z.get('tstate') in ('Locked', 'Unlock', 'Sleep', TRANS_STATE) else cur_state
            rend._render_fbo(z_st, t)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
            GL.glViewport(0, 0, gl_w, gl_h)
            GL.glUseProgram(gl_ctx['prog'])
            GL.glBindVertexArray(gl_ctx['vao'])
            GL.glUniform2f(gl_ctx['u_res'], float(gl_w), float(gl_h))
            gl_draw_tex(gl_ctx, rend.fbo_tex, dx, dy, dw, dh, flip=1, use_mask=1, mask_tex=rend.mask_tex)
        else:
            gl_draw_tex(gl_ctx, z['tex'], dx, dy, dw, dh)
        # 顶部标题栏（盖在放大图之上）
        gl_draw_tex(gl_ctx, gl_ctx['white_tex'], 0, 0, gl_w, ZOOM_TOP, tint=(0.075, 0.082, 0.105, 1.0))
        gl_draw_tex(gl_ctx, gl_ctx['white_tex'], 0, ZOOM_TOP - 1.0, gl_w, 1.0, tint=(1.0, 1.0, 1.0, 0.07))
        _zt = z.get('tstate')
        if _zt is None and cur_state == TRANS_STATE:
            _zt = TRANS_STATE
        if _zt == TRANS_STATE:
            _ztitle = '放大预览  ·  ' + dev[0] + '  ·  ' + TRANS_STATE
        else:
            _ztitle = '放大预览  ·  ' + dev[0] + (('  ·  %s · %s' % (_zt, STATE_CN.get(_zt, ''))) if _zt else '')
        ntex, nw, nh = make_label(_ztitle, 14, True, FG_RGBA)
        gl_draw_tex(gl_ctx, ntex, 22, round((ZOOM_TOP - nh) / 2.0), nw, nh)
        spec = '%d×%d pt @%dx' % (dev[1], dev[2], dev[3])
        stex, sw, sh = make_label(spec, 10, False, GREEN_RGBA)
        gl_draw_tex(gl_ctx, stex, 22 + nw + 10, round((ZOOM_TOP - sh) / 2.0) + 1, sw, sh)
        (ctex, _cw, _ch), (bx, by, bw_, bh_) = zoom_close_btn()
        gl_draw_tex(gl_ctx, ctex, bx, by, bw_, bh_)
        # 底部提示栏
        gl_draw_tex(gl_ctx, gl_ctx['white_tex'], 0, gl_h - ZOOM_BOTTOM, gl_w, ZOOM_BOTTOM, tint=(0.075, 0.082, 0.105, 1.0))
        gl_draw_tex(gl_ctx, gl_ctx['white_tex'], 0, gl_h - ZOOM_BOTTOM, gl_w, 1.0, tint=(1.0, 1.0, 1.0, 0.07))
        hint = '缩放 %.2f×（滚轮缩放 · 按住拖动平移 · 双击复位 · Esc 退出）' % sc
        htex, hw, hh = zoom_hint_label(hint)
        gl_draw_tex(gl_ctx, htex, round((gl_w - hw) / 2.0), round(gl_h - ZOOM_BOTTOM + (ZOOM_BOTTOM - hh) / 2.0), hw, hh)

    def draw_scene(t):
        gl_win.switch_to()
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        GL.glViewport(0, 0, gl_w, gl_h)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glClearColor(BG_RGB[0], BG_RGB[1], BG_RGB[2], 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glUseProgram(gl_ctx['prog'])
        GL.glUniform2f(gl_ctx['u_res'], float(gl_w), float(gl_h))
        GL.glBindVertexArray(gl_ctx['vao'])

        cur_state = state_var.get() if state_var.get() in ('Locked', 'Unlock', 'Sleep', TRANS_STATE) else 'Locked'
        if state.get('zoom') is not None:
            draw_zoom_scene(t, cur_state)
            gl_win.flip()
            state['frames'] += 1
            if _collect_stats:
                frame_times.append(time.monotonic())
            return
        if cells:
            for g in (state.get('triple_groups') or []):
                gy = g['y'] - state['scroll']
                if gy + g['h'] + 16.0 < 0 or gy > gl_h:
                    continue
                gt, gw_, gh_ = g['title']
                gs, gsw_, gsh_ = g['spec']
                gl_draw_tex(gl_ctx, gt, round(g['cx'] - gw_ / 2.0), round(gy + 4), gw_, gh_)
                gl_draw_tex(gl_ctx, gs, round(g['cx'] - gsw_ / 2.0),
                            round(gy + 4 + gh_ + 1), gsw_, gsh_)
            for c in cells:
                if c.get('triple'):
                    cy = c.get('card_y', c.get('y', 0.0)) - state['scroll']
                    if cy + c['TH'] + 20.0 < 0 or cy > gl_h:
                        continue
                    ly = c.get('label_y', cy - 18.0) - state['scroll']
                    cx = c['cx']
                    ttex, tw_l, th_l = c['title']
                    gl_draw_tex(gl_ctx, ttex, round(cx - tw_l / 2.0), round(ly), tw_l, th_l)
                    px = round(cx - c['tw'] / 2.0)
                    py = round(cy)
                    c['rend'].draw_window(px, py, c['tstate'], t, gl_w, gl_h)
                    continue
                ry = c['y'] - state['scroll']
                if ry + c['TH'] + 90.0 < 0 or ry > gl_h:
                    continue
                cx = c['cx']
                ttex, tw_l, th_l = c['title']
                stex, sw_l, sh_l = c['spec']
                gl_draw_tex(gl_ctx, ttex, round(cx - tw_l / 2.0), round(ry + 10), tw_l, th_l)
                gl_draw_tex(gl_ctx, stex, round(cx - sw_l / 2.0), round(ry + 32), sw_l, sh_l)
                px = round(cx - c['tw'] / 2.0)
                py = round(ry + 54)
                if c['kind'] == 'pkg':
                    c['rend'].draw_window(px, py, c.get('tstate') or cur_state, t, gl_w, gl_h)
                else:
                    gl_draw_tex(gl_ctx, c['tex'], px, py, c['tw'], c['TH'])
        else:
            msg = '把 .tendies / .tendiex 或预览图拖进窗口，或在左侧点击打开' if state['src'] is None else '没有勾选机型'
            mtex, mw, mh = make_label(msg, 13, False, SUB_RGBA)
            gl_draw_tex(gl_ctx, mtex, round((gl_w - mw) / 2.0), max(40, gl_h // 2 - 100), mw, mh)

        sb = scrollbar_info()
        if sb is not None:
            tx, tt, th, thumb_h, thumb_y = sb
            gl_draw_tex(gl_ctx, gl_ctx['white_tex'], tx, tt, 4, th, tint=(1.0, 1.0, 1.0, 0.08))
            gl_draw_tex(gl_ctx, gl_ctx['white_tex'], tx, thumb_y, 4, thumb_h, tint=(1.0, 1.0, 1.0, 0.35))
        gl_win.flip()
        state['frames'] += 1
        if _collect_stats:
            frame_times.append(time.monotonic())

    prev_t = [time.monotonic()]

    _tick_after = [None]
    _closing = [False]

    def _log_direct_error():
        try:
            with open(os.path.join(os.environ.get('TEMP', '.'), 'wall_sim_direct_error.log'),
                      'w', encoding='utf-8') as _f:
                _f.write(traceback.format_exc())
        except Exception:
            pass

    def _tick_body():
        nonlocal gl_w, gl_h, last_cfg
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - prev_t[0]))
        prev_t[0] = now

        rc2 = wintypes.RECT()
        user32.GetClientRect(fh, ctypes.byref(rc2))
        nw = max(1, rc2.right)
        nh = max(1, rc2.bottom)
        if (nw, nh) != (gl_w, gl_h):
            gl_w, gl_h = nw, nh
            user32.MoveWindow(gl_hwnd, 0, 0, gl_w, gl_h, True)
            if cells:
                if state.get('triple_view'):
                    layout_triple_groups()
                else:
                    layout_cells()
            maxs = max(0.0, state['content_h'] - gl_h)
            state['scroll'] = max(0.0, min(state['scroll'], maxs))
            state['scroll_target'] = max(0.0, min(state['scroll_target'], maxs))
            if state.get('zoom') is not None:
                zoom_clamp(state['zoom'])
            state['dirty'] = True

        sp = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(sp))
        pt = wintypes.POINT(sp.x, sp.y)
        user32.ScreenToClient(gl_hwnd, ctypes.byref(pt))
        mx, my = pt.x, pt.y
        geom_inside = (0 <= mx < gl_w and 0 <= my < gl_h)
        # 以 WindowFromPoint 做真实命中测试：弹窗/文件选择框盖在预览区上时，
        # 鼠标坐标虽然仍落在 GL 的矩形范围内，但实际点中的是弹窗，不能当成预览区点击，
        # 否则轮询会把主窗口反复抬到前台，和弹窗抢触控导致点不到“确定”。
        hit = user32.WindowFromPoint(sp)
        fg_hwnd = user32.GetForegroundWindow()
        fg_root = (user32.GetAncestor(fg_hwnd, 2) or fg_hwnd) if fg_hwnd else 0
        own_popup_fg = False
        if fg_hwnd and fg_hwnd not in (_main_root_hwnd(), gl_hwnd) and fg_root != _main_root_hwnd():
            try:
                _fg_pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(_fg_pid))
                own_popup_fg = (int(_fg_pid.value) == _my_pid)
            except Exception:
                own_popup_fg = False
        inside = bool(geom_inside and hit == gl_hwnd and not own_popup_fg)
        state['mouse'] = (mx, my, inside)
        down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        # 用户按住鼠标在 GL 预览区之外（拖标题栏移动窗口 / 拖边框缩放窗口）时，
        # 暂停 GL 消息泵与绘制：既避免在 Windows 的模态拖动循环里重入窗口过程，
        # 也避免 OpenGL 交换缓冲和窗口移动同时发生。松手后下一帧立即补画。
        win_dragging = down and not inside
        if win_dragging:
            state['dirty'] = True
        else:
            try:
                _pump_gl_events()
            except Exception:
                pass
        zoom_on = state.get('zoom') is not None
        if zoom_on:
            hv = inside and zoom_hit_close(mx, my)
            if bool(state.get('zoom_hover_close')) != hv:
                state['zoom_hover_close'] = hv
                state['dirty'] = True
        esc = bool(user32.GetAsyncKeyState(0x1B) & 0x8000)
        if esc and not state.get('prev_esc') and zoom_on and app_focused():
            close_zoom()
            zoom_on = False
        state['prev_esc'] = esc
        if down and not state['prev_down']:
            # 点击预览页面：前台窗口只要不是 Tk 顶层主窗口（可能是同进程 GL 子窗口或其他程序），
            # 就把主窗口抬回最前并激活；弹窗在前台时上面已把 inside 判为 False，不会走到这里。
            if inside and fg_hwnd != _main_root_hwnd():
                _activate_main_window()
            state['press'] = None
            state['press_moved'] = False
            if inside:
                if zoom_on:
                    nowp = time.monotonic()
                    if zoom_hit_close(mx, my):
                        state['press'] = (mx, my, nowp, 'close')
                    else:
                        state['press'] = (mx, my, nowp, 'zoom')
                        state['drag'] = ('zoom', mx, my, state['zoom']['ox'], state['zoom']['oy'])
                elif mx >= gl_w - 16 and scrollbar_info() is not None:
                    tx, tt, th, thumb_h, ty = scrollbar_info()
                    if ty <= my <= ty + thumb_h:
                        state['drag'] = ('bar', my - ty)
                    else:
                        ratio = (my - tt - thumb_h / 2.0) / max(1.0, th - thumb_h)
                        ratio = max(0.0, min(1.0, ratio))
                        v = ratio * max(0.0, state['content_h'] - gl_h)
                        state['scroll'] = v
                        state['scroll_target'] = v
                        state['drag'] = ('bar', my - (tt + ratio * (th - thumb_h)))
                    state['press'] = (mx, my, time.monotonic(), 'bar')
                    state['dirty'] = True
                else:
                    state['drag'] = ('content', my, state['scroll_target'])
                    state['press'] = (mx, my, time.monotonic(), 'content')
        elif down and state.get('drag'):
            d = state['drag']
            maxs = max(0.0, state['content_h'] - gl_h)
            if d[0] == 'zoom':
                z = state.get('zoom')
                if z is not None:
                    z['ox'] = d[3] + (mx - d[1])
                    z['oy'] = d[4] + (my - d[2])
                    zoom_clamp(z)
                    if abs(mx - d[1]) > 4 or abs(my - d[2]) > 4:
                        state['press_moved'] = True
                    state['dirty'] = True
            elif d[0] == 'content':
                v = d[2] - (my - d[1])
                v = max(0.0, min(maxs, v))
                state['scroll'] = v
                state['scroll_target'] = v
                if abs(my - d[1]) > 4:
                    state['press_moved'] = True
                state['dirty'] = True
            elif d[0] == 'bar':
                sb = scrollbar_info()
                if sb is not None:
                    tx, tt, th, thumb_h, ty = sb
                    ratio = (my - d[1] - tt) / max(1.0, th - thumb_h)
                    ratio = max(0.0, min(1.0, ratio))
                    v = ratio * maxs
                    state['scroll'] = v
                    state['scroll_target'] = v
                    state['dirty'] = True
                state['press_moved'] = True
        if not down:
            if state['prev_down'] and state.get('press') is not None:
                handle_click_release(mx, my, inside)
            state['drag'] = None
            state['press'] = None
        state['prev_down'] = down

        smoothing = False
        if abs(state['scroll_target'] - state['scroll']) > 0.25:
            state['scroll'] += (state['scroll_target'] - state['scroll']) * min(1.0, dt * 20.0)
            state['dirty'] = True
            smoothing = True
        elif state['scroll'] != state['scroll_target']:
            state['scroll'] = state['scroll_target']
            state['dirty'] = True

        pkg = state.get('parsed')
        playing = bool(state.get('playing')) and pkg is not None
        if playing:
            if state_var.get() == TRANS_STATE and pkg.get('has_transitions'):
                t = now - state['t0']
            else:
                per = pkg['period'] or 1.0
                t = (now - state['t0']) % per
            state['t_frozen'] = t
        else:
            t = state.get('t_frozen', 0.0)

        if (playing or state.get('dirty') or state.get('drag')) and not win_dragging:
            _ds = time.monotonic()
            try:
                draw_scene(t)
                state['dirty'] = False
                if _collect_stats:
                    frame_costs.append(time.monotonic() - _ds)
            except Exception:
                try:
                    with open(os.path.join(os.environ.get('TEMP', '.'), 'wall_sim_direct_error.log'),
                              'w', encoding='utf-8') as _f:
                        _f.write(traceback.format_exc())
                except Exception:
                    pass
                state['dirty'] = False

        busy = playing or smoothing or state.get('drag') is not None or state.get('dirty')
        if busy:
            spent_ms = (time.monotonic() - now) * 1000.0
            delay_ms = max(1, int(round(16.67 - spent_ms)))
            _tick_after[0] = root.after(delay_ms, tick)
        else:
            _tick_after[0] = root.after(35, tick)

    def tick():
        if _closing[0]:
            return
        _tick_after[0] = None
        try:
            _tick_body()
        except Exception:
            _log_direct_error()
            if not _closing[0] and _tick_after[0] is None:
                try:
                    _tick_after[0] = root.after(60, tick)
                except Exception:
                    pass

    def on_close_app():
        if _closing[0]:
            return
        _closing[0] = True
        try:
            _th = state.get('_export_thread')
            if state.get('_exporting_video') and _th is not None and _th.is_alive():
                _log('关闭: 检测到导出仍在进行，取消并等待导出线程退出')
                _ev = state.get('_export_cancel')
                if _ev is not None:
                    _ev.set()
                try:
                    stat_lbl.config(text='正在取消导出…')
                    root.update_idletasks()
                except Exception:
                    pass
                _th.join(8.0)
                _log('关闭: 导出线程存活=%s' % _th.is_alive())
        except Exception:
            try:
                import traceback as _tb
                _log('关闭: 等待导出线程异常\n' + _tb.format_exc())
            except Exception:
                pass
        aid = _tick_after[0]
        if aid is not None:
            try:
                root.after_cancel(aid)
            except Exception:
                pass
            _tick_after[0] = None
        try:
            state['playing'] = False
        except Exception:
            pass
        try:
            close_zoom()
            clear_img_cache()
            clear_gpu_cache()
            if 'white_tex' in gl_ctx:
                gl_del_tex(gl_ctx['white_tex'])
            for tex, _w, _h in label_cache.values():
                gl_del_tex(tex)
            label_cache.clear()
            for tex, _w, _h in chip_cache.values():
                gl_del_tex(tex)
            chip_cache.clear()
        except Exception:
            pass
        try:
            gl_win.close()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass
        _DIRECT_LEAK.clear()

    root.protocol('WM_DELETE_WINDOW', on_close_app)

    # 启动时不自动加载任何壁纸，保持空状态等用户拖入或打开

    _test_batch_out = os.environ.get('WALLSIM_TEST_BATCH_EXPORT')
    if _test_batch_out:
        def _run_test_batch():
            try:
                _bpkg = os.environ.get('WALLSIM_TEST_BATCH_PKG') or r'C:\Users\Administrator\Desktop\Kaneki_BW_T16_NC_全天候向屏幕内.tendies'
                _bdev_nm = os.environ.get('WALLSIM_TEST_BATCH_DEV') or 'iPhone 18 Pro Max'
                _bi = next((i for i, d in enumerate(DEVICES) if d[0].startswith(_bdev_nm)), None)
                if _bi is not None:
                    for _j, _v in enumerate(dev_vars):
                        _v.set(_j == _bi)
                    refresh(reset_scroll=False)
                    _log('TEST: 已选机型 %s' % DEVICES[_bi][0])
                if os.environ.get('WALLSIM_TEST_BATCH_NODIALOG') == '1':
                    messagebox.showinfo = lambda *a, **k: _log('DIALOG showinfo: %r' % (a[:2],))
                    messagebox.showerror = lambda *a, **k: _log('DIALOG showerror: %r' % (a[:2],))
                _log('TEST: 触发 export_state_anim_batch out=%s' % _test_batch_out)
                export_state_anim_batch(paths=[_bpkg], outdir=_test_batch_out)
            except Exception:
                import traceback as _tb
                _log('TEST: 触发异常\n' + _tb.format_exc())
        _ac = os.environ.get('WALLSIM_TEST_BATCH_AUTOCLOSE_MS')
        if _ac:
            def _test_auto_close():
                _log('TEST: 自动关闭窗口')
                try:
                    root.destroy()
                except Exception:
                    pass
                _log('TEST: root.destroy 已调用')
            root.after(int(_ac), _test_auto_close)
        root.after(int(os.environ.get('WALLSIM_TEST_BATCH_AT', '2400')), _run_test_batch)

    _direct_export = os.environ.get('WALLSIM_TEST_DIRECT_EXPORT')
    if _direct_export:
        def _run_direct_export():
            _lg = _direct_export + '.log'
            try:
                _epkg = parse_tendies(r'C:\Users\Administrator\Desktop\Tokyo_Ghoul.tendies')
                _edev = next(d for d in DEVICES if d[0].startswith('iPhone 16 Pro (6.3'))
                _eres, _eerrs = export_single_state_animations_batch(
                    [(r'C:\Users\Administrator\Desktop\Tokyo_Ghoul.tendies', _epkg)], _edev,
                    _direct_export, 'center', True, None, thumb_h=600, fps=15)
                with open(_lg, 'w', encoding='utf-8') as _ef:
                    _ef.write('OK\n' + repr((_eres, _eerrs)) + '\n')
            except Exception as _e:
                import traceback as _tb
                try:
                    with open(_lg, 'w', encoding='utf-8') as _ef:
                        _ef.write(_tb.format_exc() + '\n')
                except Exception:
                    pass
        root.after(2600, _run_direct_export)

    # 可选自动化测试钩子（不影响正常使用）
    _test_pkg = os.environ.get('WALLSIM_TEST_PKG')
    if _test_pkg:
        root.after(300, lambda: _handle_dropped(_test_pkg))
    if os.environ.get('WALLSIM_TEST_ALL') == '1':
        def _test_all_devs():
            for v in dev_vars:
                v.set(True)
            refresh(reset_scroll=False)
        root.after(700, _test_all_devs)
    def _invoke_group(which, key):
        try:
            _ensure_group(which)[key].invoke()
        except Exception:
            pass
    _sel_actions = {'all': lambda: _invoke_group('iphone', 'all'),
                    'none': lambda: _invoke_group('iphone', 'none'),
                    'ipad_all': lambda: _invoke_group('ipad', 'all'),
                    'ipad_none': lambda: _invoke_group('ipad', 'none')}
    for _si, _sel in enumerate((os.environ.get('WALLSIM_TEST_SELECT') or '').split(',')):
        _sel = _sel.strip()
        if _sel in _sel_actions:
            root.after(800 + _si * 150, _sel_actions[_sel])
    if os.environ.get('WALLSIM_TEST_PLAY') == '1':
        root.after(int(os.environ.get('WALLSIM_TEST_PLAY_AT', '1100')), toggle_play)
    _test_state = os.environ.get('WALLSIM_TEST_STATE')
    if _test_state:
        for _sti, _stn in enumerate(_test_state.split(',')):
            root.after(int(os.environ.get('WALLSIM_TEST_STATE_AT', '1000')) + _sti * 650, lambda _n=_stn: _pick_state_btn(_n))
    _resize = os.environ.get('WALLSIM_TEST_RESIZE')
    if _resize:
        root.after(500, lambda: root.geometry(_resize))
    _tab_seq = [t.strip() for t in (os.environ.get('WALLSIM_TEST_TAB') or '').split(',') if t.strip() in ('iphone', 'ipad')]
    for _ti, _tab in enumerate(_tab_seq):
        root.after(650 + _ti * 350, lambda _t=_tab: show_tab(_t))
    _chk_name = os.environ.get('WALLSIM_TEST_CHECK_NAME')
    if _chk_name or os.environ.get('WALLSIM_TEST_CHECK_NAMES'):
        def _test_check_name():
            _names = [x.strip() for x in (os.environ.get('WALLSIM_TEST_CHECK_NAMES') or _chk_name).split('|') if x.strip()]
            for _i, _d in enumerate(DEVICES):
                if any(_nm and _nm in _d[0] for _nm in _names):
                    dev_vars[_i].set(True)
            refresh(reset_scroll=False)
        root.after(int(os.environ.get('WALLSIM_TEST_CHECK_AT', '820')), _test_check_name)
    _exp_states = os.environ.get('WALLSIM_TEST_EXPORT_STATES')
    if _exp_states:
        root.after(1500, lambda: export_states(_exp_states))
    _exp_video = os.environ.get('WALLSIM_TEST_EXPORT_VIDEO')
    if _exp_video:
        root.after(1550, lambda: export_video(_exp_video))
    _test_orient = os.environ.get('WALLSIM_TEST_ORIENT')
    if _test_orient in ('portrait', 'landscape'):
        root.after(780, lambda: set_orient(_test_orient))
    _zoom_target = os.environ.get('WALLSIM_TEST_ZOOM')
    if _zoom_target is not None:
        _zretry = [0]

        def _test_zoom_enter():
            try:
                if not cells:
                    _zretry[0] += 1
                    if _zretry[0] <= 40:
                        root.after(150, _test_zoom_enter)
                    return
                cell = None
                if _zoom_target in ('1', 'first'):
                    cell = cells[0]
                elif _zoom_target.isdigit():
                    k = int(_zoom_target)
                    cell = cells[k] if 0 <= k < len(cells) else cells[0]
                else:
                    for c in cells:
                        if _zoom_target in c['dev'][0]:
                            cell = c
                            break
                    if cell is None:
                        cell = cells[0]
                enter_zoom(cell['idx'])
            except Exception:
                _log_direct_error()
        root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_AT', '1200')), _test_zoom_enter)
        _zw = os.environ.get('WALLSIM_TEST_ZOOM_WHEEL')
        if _zw:
            def _test_zoom_wheel():
                try:
                    z = state.get('zoom')
                    if z is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_wheel)
                        return
                    spec = _zw
                    fx, fy = 0.5, 0.5
                    if '@' in spec:
                        spec, pos = spec.split('@', 1)
                        fx, fy = [float(v) for v in pos.split(',')]
                    steps = int(round(float(spec)))
                    fit_w, fit_h, cfx, cfy = zoom_metrics(z)
                    px = cfx + z['ox'] + (fx - 0.5) * fit_w * z['scale']
                    py = cfy + z['oy'] + (fy - 0.5) * fit_h * z['scale']
                    for _ in range(abs(steps)):
                        apply_zoom_scroll(px, py, 1 if steps > 0 else -1)
                except Exception:
                    _log_direct_error()
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_WHEEL_AT', '1900')), _test_zoom_wheel)
        _zpan = os.environ.get('WALLSIM_TEST_ZOOM_PAN')
        if _zpan:
            def _test_zoom_pan():
                try:
                    z = state.get('zoom')
                    if z is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_pan)
                        return
                    dx, dy = [float(v) for v in _zpan.split(',')]
                    z['ox'] += dx
                    z['oy'] += dy
                    zoom_clamp(z)
                    state['dirty'] = True
                except Exception:
                    _log_direct_error()
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_PAN_AT', '2100')), _test_zoom_pan)
        _zstate = os.environ.get('WALLSIM_TEST_ZOOM_STATE')
        if _zstate in ('Locked', 'Unlock', 'Sleep'):
            def _test_zoom_state():
                if state.get('zoom') is None:
                    _zretry[0] += 1
                    if _zretry[0] <= 60:
                        root.after(150, _test_zoom_state)
                    return
                _pick_state_btn(_zstate)
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_STATE_AT', '2200')), _test_zoom_state)
        if os.environ.get('WALLSIM_TEST_ZOOM_PLAY') == '1':
            def _test_zoom_play():
                if state.get('zoom') is None:
                    _zretry[0] += 1
                    if _zretry[0] <= 60:
                        root.after(150, _test_zoom_play)
                    return
                toggle_play()
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_PLAY_AT', '2200')), _test_zoom_play)
        if os.environ.get('WALLSIM_TEST_ZOOM_ESC') == '1':
            def _test_zoom_esc_down():
                try:
                    if state.get('zoom') is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_esc_down)
                        return
                    ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)
                    root.after(150, lambda: ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0))
                except Exception:
                    pass
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_ESC_AT', '2300')), _test_zoom_esc_down)
        if os.environ.get('WALLSIM_TEST_ZOOM_CLOSE') == '1':
            def _test_zoom_close():
                _dbg = []
                try:
                    if state.get('zoom') is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_close)
                        return
                    rec, (bx, by, bw_, bh_) = zoom_close_btn()
                    cx_ = int(round(bx + bw_ / 2.0))
                    cy_ = int(round(by + bh_ / 2.0))
                    ptc = wintypes.POINT(cx_, cy_)
                    user32.ClientToScreen(gl_hwnd, ctypes.byref(ptc))
                    u = ctypes.windll.user32
                    u.SetCursorPos(ptc.x, ptc.y)
                    _dbg.append('btn=(%.0f,%.0f,%.0f,%.0f) center=(%d,%d) screen=(%d,%d)' % (bx, by, bw_, bh_, cx_, cy_, ptc.x, ptc.y))

                    def _down():
                        pt2 = wintypes.POINT()
                        user32.GetCursorPos(ctypes.byref(pt2))
                        user32.ScreenToClient(gl_hwnd, ctypes.byref(pt2))
                        _dbg.append('pre_down client=(%d,%d) mouse=%r hover=%r fg=%r' % (pt2.x, pt2.y, state.get('mouse'), state.get('zoom_hover_close'), bool(app_focused())))
                        u.mouse_event(2, 0, 0, 0, 0)

                    def _hold():
                        _dbg.append('holding press=%r drag=%r' % (state.get('press'), state.get('drag')))
                        u.mouse_event(4, 0, 0, 0, 0)

                    def _done():
                        _dbg.append('after_up zoom=%r' % (state.get('zoom') is not None,))
                        _lp = os.environ.get('WALLSIM_TEST_ZOOM_CLICK_LOG')
                        if _lp:
                            try:
                                with open(_lp, 'w', encoding='utf-8') as _f:
                                    _f.write('\n'.join(_dbg))
                            except Exception:
                                pass

                    root.after(220, _down)
                    root.after(480, _hold)
                    root.after(720, _done)
                except Exception:
                    _dbg.append(traceback.format_exc())
                    _lp = os.environ.get('WALLSIM_TEST_ZOOM_CLICK_LOG')
                    if _lp:
                        try:
                            with open(_lp, 'w', encoding='utf-8') as _f:
                                _f.write('\n'.join(_dbg))
                        except Exception:
                            pass
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_CLOSE_AT', '2300')), _test_zoom_close)
        if os.environ.get('WALLSIM_TEST_ZOOM_DBLCLICK') == '1':
            def _test_zoom_dbl():
                try:
                    z = state.get('zoom')
                    if z is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_dbl)
                        return
                    fit_w, fit_h, cfx, cfy = zoom_metrics(z)
                    px_ = int(round(cfx + z['ox']))
                    py_ = int(round(cfy + z['oy']))
                    ptc = wintypes.POINT(px_, py_)
                    user32.ClientToScreen(gl_hwnd, ctypes.byref(ptc))
                    u = ctypes.windll.user32
                    u.SetCursorPos(ptc.x, ptc.y)
                    root.after(220, lambda: u.mouse_event(2, 0, 0, 0, 0))
                    root.after(280, lambda: u.mouse_event(4, 0, 0, 0, 0))
                    root.after(420, lambda: u.mouse_event(2, 0, 0, 0, 0))
                    root.after(480, lambda: u.mouse_event(4, 0, 0, 0, 0))
                except Exception:
                    _log_direct_error()
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_DBLCLICK_AT', '2800')), _test_zoom_dbl)
        _zdr = os.environ.get('WALLSIM_TEST_ZOOM_DRAG')
        if _zdr:
            def _test_zoom_drag():
                try:
                    z = state.get('zoom')
                    if z is None:
                        _zretry[0] += 1
                        if _zretry[0] <= 60:
                            root.after(150, _test_zoom_drag)
                        return
                    dx, dy = [float(v) for v in _zdr.split(',')]
                    fit_w, fit_h, cfx, cfy = zoom_metrics(z)
                    sx = int(round(cfx + z['ox']))
                    sy = int(round(cfy + z['oy']))
                    ptc = wintypes.POINT(sx, sy)
                    user32.ClientToScreen(gl_hwnd, ctypes.byref(ptc))
                    u = ctypes.windll.user32
                    u.SetCursorPos(ptc.x, ptc.y)
                    steps = 4
                    root.after(220, lambda: u.mouse_event(2, 0, 0, 0, 0))
                    for _k in range(1, steps + 1):
                        def _mk_move(_kk):
                            _tx = int(round(ptc.x + dx * _kk / steps))
                            _ty = int(round(ptc.y + dy * _kk / steps))
                            return lambda: u.SetCursorPos(_tx, _ty)
                        root.after(220 + _k * 85, _mk_move(_k))
                    root.after(220 + steps * 85 + 90, lambda: u.mouse_event(4, 0, 0, 0, 0))
                except Exception:
                    _log_direct_error()
            root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_DRAG_AT', '2600')), _test_zoom_drag)
    if os.environ.get('WALLSIM_TEST_ZOOM_CLICK') == '1':
        _zk = [0]

        def _test_zoom_click():
            _dbg = []
            try:
                if not cells:
                    _zk[0] += 1
                    if _zk[0] <= 40:
                        root.after(150, _test_zoom_click)
                    return
                c = cells[0]
                cx_ = int(round(c['cx']))
                cy_ = int(round(c['y'] - state['scroll'] + 54 + c['TH'] / 2.0))
                ptc = wintypes.POINT(cx_, cy_)
                ok_c2s = user32.ClientToScreen(gl_hwnd, ctypes.byref(ptc))
                u = ctypes.windll.user32
                ok_sp = u.SetCursorPos(ptc.x, ptc.y)
                _dbg.append('clickpt=(%d,%d) c2s=%r screen=(%d,%d) sp=%r' % (cx_, cy_, ok_c2s, ptc.x, ptc.y, ok_sp))

                def _stage_down():
                    pt2 = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt2))
                    user32.ScreenToClient(gl_hwnd, ctypes.byref(pt2))
                    _dbg.append('pre_down client=(%d,%d) mouse=%r fg=%r' % (pt2.x, pt2.y, state.get('mouse'), bool(app_focused())))
                    u.mouse_event(2, 0, 0, 0, 0)

                def _stage_hold():
                    _dbg.append('holding press=%r drag=%r moved=%r' % (state.get('press'), state.get('drag'), state.get('press_moved')))
                    u.mouse_event(4, 0, 0, 0, 0)

                def _stage_done():
                    _dbg.append('after_up zoom=%r press=%r' % (state.get('zoom') is not None, state.get('press')))
                    _lp = os.environ.get('WALLSIM_TEST_ZOOM_CLICK_LOG')
                    if _lp:
                        try:
                            with open(_lp, 'w', encoding='utf-8') as _f:
                                _f.write('\n'.join(_dbg))
                        except Exception:
                            pass

                root.after(220, _stage_down)
                root.after(480, _stage_hold)
                root.after(720, _stage_done)
            except Exception:
                _dbg.append(traceback.format_exc())
                _lp = os.environ.get('WALLSIM_TEST_ZOOM_CLICK_LOG')
                if _lp:
                    try:
                        with open(_lp, 'w', encoding='utf-8') as _f:
                            _f.write('\n'.join(_dbg))
                    except Exception:
                        pass
        root.after(int(os.environ.get('WALLSIM_TEST_ZOOM_CLICK_AT', '1300')), _test_zoom_click)
    _list_scroll = os.environ.get('WALLSIM_TEST_LIST_SCROLL')
    if _list_scroll:
        def _test_list_scroll():
            try:
                frac = float(_list_scroll)
                cv_target = _ensure_group('ipad' if (_tab_seq and _tab_seq[-1] == 'ipad') else 'iphone')['canvas']
                cv_target.yview_moveto(frac)
            except Exception:
                pass
        root.after(900, _test_list_scroll)
    if os.environ.get('WALLSIM_TEST_WHEEL'):
        def _test_wheel():
            try:
                import struct
                delta = int(os.environ.get('WALLSIM_TEST_WHEEL', '-120'))
                wp = (delta & 0xFFFF) << 16
                lp = ((gl_h // 2) << 16) | (gl_w // 2)
                user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                for _ in range(3):
                    user32.PostMessageW(gl_hwnd, 0x020A, wp, lp)
            except Exception:
                pass
        root.after(1500, _test_wheel)
    if os.environ.get('WALLSIM_TEST_GLDROP'):
        _gldrop_path = os.environ.get('WALLSIM_TEST_GLDROP')
        _gldrop_hold = []
        def _test_gldrop():
            try:
                import struct
                k32 = ctypes.windll.kernel32
                k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
                k32.GlobalAlloc.restype = ctypes.c_void_p
                k32.GlobalLock.argtypes = [ctypes.c_void_p]
                k32.GlobalLock.restype = ctypes.c_void_p
                k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
                data = struct.pack('<IiiII', 20, 0, 0, 0, 1) + (_gldrop_path + '\0\0').encode('utf-16-le')
                h = k32.GlobalAlloc(0x0042, len(data))
                p = k32.GlobalLock(h)
                ctypes.memmove(p, data, len(data))
                k32.GlobalUnlock(h)
                _gldrop_hold.append(h)
                user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                user32.PostMessageW(gl_hwnd, 0x0233, h, 0)
            except Exception:
                try:
                    with open(os.path.join(os.environ.get('TEMP', '.'), 'wall_sim_direct_error.log'),
                              'w', encoding='utf-8') as _f:
                        _f.write('gldrop: ' + traceback.format_exc())
                except Exception:
                    pass
        root.after(900, _test_gldrop)
    if os.environ.get('WALLSIM_TEST_DRAG') == '1':
        def _test_drag():
            import threading
            rx, ry = root.winfo_rootx(), root.winfo_rooty()
            rw = root.winfo_width()
            def _drag():
                try:
                    u = ctypes.windll.user32
                    u.SetCursorPos(rx + rw // 2, ry - 12)
                    time.sleep(0.1)
                    u.mouse_event(2, 0, 0, 0, 0)
                    time.sleep(0.1)
                    for i in range(150):
                        u.SetCursorPos(rx + rw // 2 + i, ry - 12 + i // 2)
                        time.sleep(0.01)
                    u.mouse_event(4, 0, 0, 0, 0)
                except Exception:
                    pass
            threading.Thread(target=_drag, daemon=True).start()
        root.after(1500, _test_drag)
    _shot = os.environ.get('WALLSIM_TEST_SHOT')
    if _shot:
        def _snap_and_quit():
            if state.get('_exporting_video'):
                root.after(400, _snap_and_quit)
                return
            try:
                try:
                    root.lift()
                    root.attributes('-topmost', True)
                    root.update()
                except Exception:
                    pass
                root.update_idletasks()
                x, y = root.winfo_rootx(), root.winfo_rooty()
                w, h = root.winfo_width(), root.winfo_height()
                ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(_shot)
                try:
                    ImageGrab.grab().save(_shot + '_full.png')
                except Exception:
                    pass
                wr = wintypes.RECT(); user32.GetWindowRect(gl_hwnd, ctypes.byref(wr))
                with open(_shot + '.txt', 'w', encoding='utf-8') as _f:
                    _f.write('frames=%d renderer=%s src=%s scroll=%.2f cells=%d sel=%d stat=%s\n'
                             % (state['frames'], gl_ctx['renderer'], state['src_name'], state['scroll'],
                                len(cells), len([v for v in dev_vars if v.get()]), stat_lbl.cget('text')))
                    _f.write('root=%r bbox=%r\n' % (root.geometry(), (x, y, w, h)))
                    _f.write('glframe=%r\n' % ((gl_frame.winfo_x(), gl_frame.winfo_y(), gl_frame.winfo_width(), gl_frame.winfo_height()),))
                    _f.write('client=%r glwinrect=%r visible=%r\n' % ((gl_w, gl_h), (wr.left, wr.top, wr.right, wr.bottom), bool(user32.IsWindowVisible(gl_hwnd))))
                    _zz = state.get('zoom')
                    if _zz is not None:
                        _f.write('zoom=%r\n' % (dict(idx=_zz.get('idx'), name=_zz['dev'][0], kind=_zz['kind'],
                                                       scale=round(_zz['scale'], 3), ox=round(_zz['ox'], 1),
                                                       oy=round(_zz['oy'], 1), tw=_zz['tw'], TH=_zz['TH'],
                                                       state=state['cur_state']),))
                    else:
                        _f.write('zoom=None\n')
                    if frame_times:
                        t0 = frame_times[0]
                        buckets = {}
                        for tt in frame_times:
                            b = round((tt - t0) * 2) / 2
                            buckets[b] = buckets.get(b, 0) + 1
                        _f.write('fps_buckets=%r\n' % sorted(buckets.items()))
                        iv = [frame_times[i + 1] - frame_times[i] for i in range(len(frame_times) - 1)]
                        if iv:
                            iv2 = sorted(iv)
                            _f.write('interval_ms avg=%.2f med=%.2f min=%.2f max=%.2f n=%d\n'
                                     % (sum(iv) / len(iv) * 1000, iv2[len(iv2) // 2] * 1000,
                                        iv2[0] * 1000, iv2[-1] * 1000, len(iv)))
                        if frame_costs:
                            fc = sorted(frame_costs)
                            _f.write('draw_ms avg=%.2f med=%.2f max=%.2f n=%d\n'
                                     % (sum(frame_costs) / len(frame_costs) * 1000, fc[len(fc) // 2] * 1000,
                                        fc[-1] * 1000, len(fc)))
            except Exception:
                try:
                    with open(_shot + '.txt', 'w', encoding='utf-8') as _f:
                        _f.write('SNAPFAIL ' + traceback.format_exc())
                except Exception:
                    pass
            on_close_app()
        root.after(int(os.environ.get('WALLSIM_TEST_DELAY', '2500')), _snap_and_quit)

    tick()
    root.mainloop()
    return 0


def _cleanup_direct_leak():
    """direct 初始化失败时先彻底销毁半成品窗口，避免回退 Tk 时出现两个 Tk 根导致闪退。"""
    gl = _DIRECT_LEAK.pop('gl', None)
    root = _DIRECT_LEAK.pop('root', None)
    if gl is not None:
        try:
            gl.close()
        except Exception:
            pass
    if root is not None:
        try:
            root.destroy()
        except Exception:
            pass


def run_gui():
    if os.environ.get('WALLSIM_FORCE_TK') == '1':
        _log('GUI: Tk 模式')
        try:
            r = run_gui_tk()
            _log('GUI: Tk 主循环正常返回')
            return r
        except BaseException:
            try:
                import traceback as _tb
                _log('GUI: Tk 异常\n' + _tb.format_exc())
            except Exception:
                pass
            raise
    try:
        _log('GUI: 直绘模式启动')
        r = run_gui_direct()
        _log('GUI: 直绘主循环正常返回')
        return r
    except Exception:
        try:
            import traceback as _tb
            _log('GUI: 直绘启动异常，回退 Tk\n' + _tb.format_exc())
        except Exception:
            pass
        try:
            import tempfile
            with open(os.path.join(tempfile.gettempdir(), 'wall_sim_direct_error.log'), 'w', encoding='utf-8') as _f:
                import traceback
                _f.write(traceback.format_exc())
        except Exception:
            pass
        _cleanup_direct_leak()
        try:
            r = run_gui_tk()
            _log('GUI: 回退 Tk 主循环正常返回')
            return r
        except BaseException:
            try:
                import traceback as _tb
                _log('GUI: 回退 Tk 异常\n' + _tb.format_exc())
            except Exception:
                pass
            raise


if __name__ == '__main__':
    if '--gpucheck' in sys.argv:
        info = gpu_info()
        p = os.path.join(os.environ.get('TEMP', '.'), 'wall_sim_gpucheck.txt')
        try:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(str(info))
        except Exception:
            pass
        sys.exit(0 if info else 1)
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    sys.exit(run_gui())