# -*- coding: utf-8 -*-
"""壁纸机型模拟器 —— 把 402×874 的 iOS 锁屏预览图（或 .tendies / .tendiex 包渲染出的帧）
按各 iPhone 机型画布等比铺满(裁切)并叠加模拟锁屏界面，看看在不同机型上的显示效果。
"""
import io
import base64
import math
import os
import glob
import datetime
import re
import sys
import time
import hmac
import struct
import hashlib
import zlib
import ctypes
import tempfile
import xml.etree.ElementTree as ET
import zipfile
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

from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter, ImageEnhance
try:
    import pillow_heif as _pillow_heif
    if hasattr(_pillow_heif, 'register_heif_opener'):
        _pillow_heif.register_heif_opener()
except Exception:
    pass

APP_TITLE = '壁纸机型模拟器'
APP_VERSION = '2.1.0'
APP_FULL_TITLE = '%s v%s' % (APP_TITLE, APP_VERSION)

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

_IS_MAC = (sys.platform == 'darwin')

# macOS Tk 的界面字号看起来偏小：统一按 1.25 倍换算（Windows 运行 mac 源码测试时保持原样）
_UI_SCALE = 1.25 if _IS_MAC else 1.0


def _us(n):
    return max(8, int(round(n * _UI_SCALE)))


def _first_font(*cands):
    for p in cands:
        if p and os.path.exists(p):
            return p
    return ''


def _scan_cjk_fonts():
    """在常见字体目录里列出支持中文的字体（云端 CI 可能没有系统自带中文字体）。"""
    keys = ('pingfang', 'heiti', 'hiragino', 'songti', 'stheit', 'notosanssc',
            'notosanscjk', 'sourcehansans', 'arialunicode')
    out = []
    for d in (os.path.expanduser('~/Library/Fonts'), '/Library/Fonts',
              '/System/Library/Fonts', '/System/Library/Fonts/Supplemental'):
        try:
            for fn in sorted(os.listdir(d)):
                low = fn.lower().replace(' ', '')
                if any(k in low for k in keys):
                    out.append(os.path.join(d, fn))
        except Exception:
            pass
    return out


def _scan_cjk_font():
    lst = _scan_cjk_fonts()
    return lst[0] if lst else ''


if _IS_MAC:
    _UI_FONT = 'PingFang SC'
    F_BOLD = _first_font('/System/Library/Fonts/Supplemental/Arial Bold.ttf',
                         '/System/Library/Fonts/Helvetica.ttc',
                         '/System/Library/Fonts/STHeiti Medium.ttc',
                         '/System/Library/Fonts/PingFang.ttc')
    F_CN = _first_font('/System/Library/Fonts/STHeiti Light.ttc',
                       '/System/Library/Fonts/PingFang.ttc',
                       '/System/Library/Fonts/Hiragino Sans GB.ttc') or _scan_cjk_font()
    F_CNB = _first_font('/System/Library/Fonts/STHeiti Medium.ttc',
                        '/System/Library/Fonts/PingFang.ttc',
                        '/System/Library/Fonts/Hiragino Sans GB.ttc') or _scan_cjk_font() or F_CN
    if not F_BOLD:
        F_BOLD = F_CNB
else:
    _UI_FONT = 'Microsoft YaHei UI'
    F_BOLD = r'C:\Windows\Fonts\seguisb.ttf'
    F_CN = r'C:\Windows\Fonts\msyh.ttc'
    F_CNB = r'C:\Windows\Fonts\msyhbd.ttc'


def _load_font(path, size):
    """跨平台加载字体；字体缺失/不可用时依次尝试扫描到的中文字体，最后退回 PIL 默认字体。"""
    def _try(p):
        if not p:
            return None
        for kw in ({}, {'index': 0}):
            try:
                return ImageFont.truetype(p, size, **kw)
            except Exception:
                pass
        return None

    def _is_ft(f):
        try:
            return f is not None and isinstance(f, ImageFont.FreeTypeFont)
        except Exception:
            return f is not None

    f = _try(path)
    if _is_ft(f):
        return f
    for alt in _scan_cjk_fonts():
        if alt == path:
            continue
        fa = _try(alt)
        if _is_ft(fa):
            return fa
    if f is not None:
        return f
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()

_PINGFANG_TTC = ''
if _IS_MAC:
    _pf_cands = ['/System/Library/Fonts/PingFang.ttc',
                 '/System/Library/Fonts/Supplemental/PingFang.ttc']
    for _p in _pf_cands:
        if os.path.exists(_p):
            _PINGFANG_TTC = _p
            break
    if not _PINGFANG_TTC:
        try:
            for _p in glob.glob('/System/Library/AssetsV2/com_apple_MobileAsset_Font*/**/PingFang.ttc',
                                recursive=True):
                if os.path.exists(_p):
                    _PINGFANG_TTC = _p
                    break
        except Exception:
            pass

_UI_FONT_CACHE = {}


def _ui_font(weight, size):
    """锁屏/状态栏 UI 专用字体：Mac 优先使用苹方 PingFang SC（Medium / Semibold），
    找不到时回退到系统黑体。weight: 'regular' | 'medium' | 'semibold'。"""
    size = int(max(8, round(size)))
    key = (weight, size)
    f = _UI_FONT_CACHE.get(key)
    if f is not None:
        return f
    if _IS_MAC and _PINGFANG_TTC:
        idx = {'regular': 3, 'medium': 7, 'semibold': 11}.get(weight, 11)
        try:
            f = ImageFont.truetype(_PINGFANG_TTC, size, index=idx)
        except Exception:
            f = None
    if f is None:
        f = _load_font(F_CNB if weight in ('medium', 'semibold') else F_CN, size)
    _UI_FONT_CACHE[key] = f
    return f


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
        'iVBORw0KGgoAAAANSUhEUgAAAK4AAAAtCAYAAAA3KFCYAAAR4UlEQVR4nO1daYxkVRX+qnqr3oeeAYfBZRiNIi7gjIKgIW4YFPco'
        'SkT9YWKi8S+JJq6Jhh8aE42J0WjiDxKNiZiIGkWFGBEVCG64oRkN4AA9Q09PT093dXV3lbnm++LH4b5Xr3qqx5rBk7x0be++e889'
        '9yzfOfd2rdPp4P90WtEEgGEAaeKO4wlKiQEnS6MAxgE0eCWGLgNoAljpQ/v/p/8K7ByAXQCeTN7+akB5nORgjH2uAWjxWhokwZ0E'
        'cBGADwHYDWAVwJ8AfBLA/dg+GiWDWmSOm47mNj9Xz6ufguclmgLwdgDvIo9HATwI4L3k8RoGh5KwzgC4BsCzqdTmAXwTwN/7Jbz9'
        'ENwRdvRJAPZS2/6LzJ3i+35Sg4vlKQB28BmLANr8vkNhjj5QEratku7t8PUQgLP42aNcrIcALGD76H5q2/M4/tSHVwK4CcCxARLe'
        'IQrvhQBeQTl4CMAP+B0GRXDbYXLrbLdu3/WTkqC+FcC1XCyJMRIqXbU+CGvR/WpfvDvGhfo5AHdvk/Cmxf8XAHcA2MnnJ032Wn7W'
        'GiDBrXFOJjlXNSq3cbNQAyG4OdouoVWfExP2ADgHwDQ/b/PazJhy9Enb6q8WZ42Ts8q/wxXdmym+rrO9TV450vOSwN4J4FUcc/ps'
        'H4BLAGxQULqNo208aW+H78nnpP6ss+8N8iVp274hAVUYnQZWtcPy9UbonJ+sxstRm+2PmOlJk36CDFvjd+iT4PpEg2OqUXiGTBi7'
        'mcExXlcA2A/gZQBmAfyNbkCaaJG3JSvSYHA2y3ZGeX0MwHc4/m7kVmmdc5sWwz10t3olWbuWvR8iz0ZtoYh3jYpypkXdrCq4igKl'
        'tUDtVmVCdJ1gR2vUAifCIMv6Uas4Ab4gkqAeJvOX7DMJWL8WjyZ8mD79S+lz1smvThcrUyd/032vo8VIbT2dE5QWnaidee4QF2TD'
        '+CUFcV1FV0Ht6lkLFJgUTOdognM4nRG6orE2GHvMmezs4HgPkXfih8+N82/YLMEm/64VCe6MaQ+Z3RZvlAbL0SSZ1+bfDjs8TZxx'
        'V5cJHeZzRziB44R4imCeOOD0jG8B+AYnQqbKfd1+aF7XfHs47hdybJ0KzxEPFbQqwALH7Ga0iF9yUWK7kxUUDEyhgO7NJvtSJLRp'
        'rO/nQpvLtOWv63bVGLxOsH+pz5+w+dIYOiVtSiF9CcBPiwQ3df5iAM8E8AK+T9DFw2T0Ronm0r3JhIHC+1QArwfwCDVohKucRvn7'
        'hEgcBHAfgHtpQlcLXBUxR4trkQHSUQrDcGaCY/+L+lMvYGaLQZJ8yXl+Nl5BaKUMhoNvu0qTvRLGmXM71N9hE0DxVVeOfAF7G8t8'
        '/mLQ9jHImiMEd67xXItVz3feymKPGU8c45/md+Kt+93OQ2nbmZziVKCTVsarKWw72cCVJRqgHdqYYGdkzpIgvo8TsmEoQxFJyC5h'
        'h79Mvy8xtohq1qZMeJ39uIgDlub1e0Sa7Mi4OMltCtdhYqeaNA/Suvm3TfJI7Y2wb8eJCtxGa9Ex37DMVWnbeCKSkrsvjr/F5yyT'
        'zznrVjP3QGOWCZclju1GXiqArXO8K7zP/Xm13aYsCjFR/KAg7zEkpo9zZe3k6qoHDRAj3qFMp4d4SVCneG2EAeUYpEldpyZTWrOq'
        'iXdhS4J7PaEyZ6IPXu99xeeEVmM/wSzVDfa9a70qvrQLowQuLcyfA/gxF0ZOe0Yhrpd8V5WGrA9rXRIoEuA2+bBIi7iSWTCyKkN0'
        'o3bwN0kGHgDwD96XC3g36V5cFOSr3i0ogqlkacpmwaC8sVHTuOqITN8xG0zRxMpsjNvzuwU6kSSAau88an0JpK9qGDTjjCtzEZp0'
        'XeR/R21fFeZxn3vd+rFsQWmEEqOrNGbPq4r4RJIgVlUMG3xWsgqf5SJeMBdDi17xTRLADwO4lLKRhPYzFPgjBVa7TuX5TmYJ5VJp'
        'kT2GZHZ8csWQBKb/nqY7mkLXwKljFzBalqpPq/K7zCqtGESSo+TzvNGibJ+MXoRXg5PPuGSC6+3JwggFAQVTJlAWQqQFLO2yYbir'
        'Xgs/LuuvM79JbbTOS756FVrDyVMvKWq5LzXy9RjRgXTlaIZjOmoCv05ZeIBxT44muHiP8z75xCjTuC0T3CYF7yZifPPmlCMj/Sko'
        'O8C89G4y9iAj/QfNH3IN58K0k59fx7Y8Os0Ju2s6adpR8zmXqBWmMqu1zeDqWVwss9TyqZ83Uhu0TZPUjCeqCYgLoVeNKy2iMYg3'
        'g0q1oBWHKiiUGBgrIVG2YAQASEH4PBc+IOb5V7hC7jfVXkQSdMErMinz/NstBdo2nC76gVUw2Hr4bTK7Pwk+sgdps/S1rjAfPGmP'
        'W4miLFutg1saoQoTZkG0MOTfl5le76MHM6cDbViaW8iI0JU4R+PmHiqWUGJiMlh2jV+B2Qx/43Lpv8+uDNeICjx6CY4ivrpeksaM'
        '5FrL/aVeNJlDbmUpzDED/Ee44JpcYMu8FGXLz4o8k6vgbkI3V8H7WYStDiK1zY2a5MJV0OW8kVWepOXdYYu7bkmJsVAEpQUxbSl8'
        't0j+tzA4c03Qi/PunXeUoZcJ6WoeSp6FopWZoQ3zY8XAFp8dEx85v1Ouj9rwGokcHhrJF2TUPINKwxS4NL63sUZCMQTCWMaZdHq+'
        'JVvOYUnmS+j7OsqjeVQNx8steCztkG6WphOAP7IFhvoKqypI8Te6V8JU9hw9S0FS1T565N4xXLVKG01OyJjVTMgUFuXiIwQFWzSD'
        '7t8O8bUCtAOMEbSoYzWe3Amlo+We7ee1EfivuZ4xN2Q0wGZZVKHM3FeliJHqqqo5/V6118uk5hbJLM3OaPB3p5gFmiJza/zt0yh4'
        'q6FfTfr50sRTGa3pgWIRec2BeN0eoHLEMlKdyTD5oaxYbo7ky7YsjS++eXCm8ceCnOh+ZEmC6wB8VOFVyTVYDsgvo4gkVAHz/UJ4'
        '3hxRimvob4nBm+ZPqYAkPet5AL5mgLwHB/PMs99B/zcGkL24U26N5BM2TwNXoUVNeYL8OGqpfJcVCeG4lQCM2uJfzOyTk8xpu88u'
        'q4solAfXRC6w6EHwXHgiPNSLGYz57iLhLZpk/70quHZbJhBmpqRB9Lny4XI/HL5rU8jrVpklhur3EsgyIRaGrPtdcAedGgy2l5mO'
        '/2VJAKws7PV0DWCJi9+wDU/EaD4nqFCSL/yGbiW3XqUTzX0vWkCZIGGq3nY30gR6wKM2c8Kby1gpzThiWnOFTFoI98mPmgkB1QY1'
        'gixGk20u2f1NTqL8YQV6VVAFJXtULSV/OpuLHzBqW63Bo8S9F4K5B/k2zTEdMxhtiZr6MDVvdAc2Da1QqaWw+XYZM51xQ/RHzmba'
        'NJbcaSCiHUzxzZpTPUbB2Mv3Zfn2ObYRtVmRBsuZJ/+tfKs7rWZCvmydDErjupyuwiaZdYtlelTxtU7M96AFIwoaY41CN/dGfRwL'
        'C3aradtTSRIgpb9PlOwl3CT/BDkOm9AfL9HUwn5XM7XJhXCYZ8Wk6j/CSVvqUgSevnsGhVdgcyqN/Lyl+7rVOuy1rS/dgh33peOK'
        '1OvE2NtZX6BMjwRnhinqfXxui4J5I5m7h5v8LmAi40fUMArOpJHdj/cFVETqg5AHoSGnQ3DWttee+cuR5iS6nt1iF923WaVexYOz'
        'WK0lDC4XgES3wrMkHQrHxXywikki5oqSNrZK8d5cXlzO/3HLEirDt8I9XS/mGK5kUBbxyogoVEEValaQ5Hi5Sv0Gneq0FtO0xjG7'
        'pYBzkvydCjDhLHkf957JVVBA5/W3XQUXGUBceFwr87sizeKrS/horjIs16ENg1nKagCKVq3KBLuRtN6kaUuNc5klhm/iBJ0P4D0A'
        'Pk3L42bdtWwVdGHTQHawrfkBRxU61nelea+m4C5n6i2EDpxDpEY7INL7q2jNVg1JcEXVoWBfZanhQoopX3VC1VALFUy9qq2U4pMj'
        'r8zK0UwFu3dKgVIjBDi94LhNy754lO4ujgPmqqlwwLzOz1J/f8EMUerXZUQmtOMh8iw3phzpLAYB+Rvkb6zRGBTq2OsxE8DLiRas'
        'ZcoEpKymLTGjHcivYX1ItC7S1trCPmeBcNfqMN0sJzpF11+kmVzqElylTr4IwAc5wW1uv/kUI9CcM+6dnyME8mZqI1WqFU1mbjCN'
        '8J3wWfXT0Y4x07by17QTRHn0m1lLmnxgcLL+GRZCVTRBNMLi9nELWB7p4f7/JdXIq03Ot28Q8PnwehNtDlCqWAG7XEfdq0Us3mo+'
        'pFi8MvFxqIJ2VM7TBByh8N3Hz8poF6+m7RaYZ8DzQIH5dq2Yslh/5e93Udj1fc78Omaq10pNns3FI4Qj+tWCa/aynFJFNOczoNzL'
        '92eZCf8dF/N+ashDPe7OcME92w7GaHOsgw6HtQ3qbNteNX2GYO6FSm0Y/t2hfGkHuEOa7l6C96zxt0d43+NqQJTCSzfdZTswF7lZ'
        'ssrxSQ6md0yLK2LuBrCfoGZXfjsJyW9LDs2LWTOZ/nHCXNcXVBlJcLUrVpkajeEG29aucwsatARXUmCT1v1oENqqNRlDPDZKmkUw'
        'nBb8oNEm//q+rwXuuL3Lyl2HzZ0UKpUW6DuI3DQpfN8G8AcK/UhICAnXblCR7eaW+YeoOB4HGbq/diu3ZEiYZbK7UZkbUWVCl0y7'
        '6xA7Ly3sRhJKMUOBl4o2/DceUHmNrhg+Hj7zgy60fV9blDwoq5IaH+WWIp1C02H9r/ztQaSOmXHtCE7+/w9pLXJjF+qwn8FYnfP5'
        'M+6qcWXo2nfY5k/PWyNvhuhSritlrB9LSDSZQ1s8vrKegUeq0ErYQVp2yolDT75o5G8eN181alyEeoxYo+FtOlZbp7ZZZF+VofMk'
        'SBXenG9FPxvMJA2qf1u3ks9VG+OK7UVcy5xo06HiUDJnives8rvFTMq9aQckuq+7yqD/Yn73sBRKhLlOJm8eaxZ6mRAv3I6CG9/n'
        '2ta+sORTf4VMaARfKi4kr9SKdci5Wokm3YVFi3xzlW05GqP7oj6t09Qe3YbTLPtFSp2neOXP9D2PWqXcWsEcKbumfWPKno3YPTkL'
        'E/mg2KhObP1SxkIpI3pzvw69i4LkNQS9UBWTmas8U+GxtgshCGXnJDNFMMRFroJXepUdWifzeQEnv8OJvZcC3Mv5bKeSVsm7r/Js'
        'W7lO2jHSjRTIOVJUhdw9U83CPtYAX0gX5J5+CK5DTmWJg35RrSCjoxOwhQZsFJRqijpb8NuHTWuqtiLWLEQap+l8DoVdCM5B8+EG'
        'lVYss9irXywNKpRhV5dC+0jiS4PBmmKM1e08ZvRU0ijN8LmEwZZN+0kruk8r8gUWtXiRUKvEcQ/dBT8VsqhWQYy/lP1TFdofB1xo'
        't0qegAJ5NMvjvVKAVpV0MpIOzFMFYIphVs8EwW2wKOaAHWTS6pPgRgHukKHaR+VwXJFfP8oEzS4rql5gAdCZLrgd2xFxNWHOUUsR'
        '50oBVC/d5txea3jwCs+IOyMEd5TJBCUNEOodsIUj3Mv8MTFW7sJil0LyER55P8f7Fgk7Hu3zgcqDQoIz77W08AS3Rn2BSIrS3JFf'
        '+kxp+AZdhBnD/BNs2j4TBBcUiOOWBYzlmo4UyOfNaVz3h3PCKw1Sp+8aN/7lSKA6rBrtbhZan6nUZrLhHlqoWfJBZycgk8Rx0ndS'
        'Bm3LWt6eg8NOR1phzv/XFkw4U5QajgGUC29OU7rQ6/ew8rvLaP5VQ+yughf7LPIfd7yFv1/gpA4qDNYPalKRpP+L8QGWic4Zr+Jp'
        '5RE7V6mjTsBZJQz3fc5zsx+Cu26n+B2xiLIXCKTX5y1SWFUt/z0e+aTD9pwZLriROgWF4bFwRIIpTXsWGXshPzsccuoOF7XYt0VW'
        'nN1W8dT1052WiJx8nGnzffz/bL4jRTxXMK33rYDAHKLrcYtqWWp9+M+S4/Rf3k1N1GSO+esVjm/aCk2QCfvIBN9esxbw1Kh59Tdq'
        '0247F3wHhcrvnmunrR9jTv3Rgh0NO2gyDzD7c98ZrnER0reCK3O1y+665eBKBXtys/6TrOqH4GpidABEm5O3uo3/9VAM0R6lU53v'
        '17P9kOUngiAODPVLcGGnSKu67FSQMmanGlYSqiBtcTpsMceZRP8GsP4Sx0/g+6EAAAAASUVORK5CYII='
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


_CLOCK_FONT_CACHE = {}
_CLOCK_TEXT = '09:41'
_CLOCK_SF_ROUNDED = '/System/Library/Fonts/SFNSRounded.ttf'


def _clock_rounded_font(px, weight=760):
    """v1.3.46: 锁屏时钟改用系统 SF Pro Rounded 可变字体真实排版，不再从真机照片抠字形。
    SFNSRounded.ttf 的轴为 [GRAD 400..1000, Weight 1..1000]；weight 760 比默认字重更粗，
    配合收紧字距（tracking -0.045em）得到接近 iOS 27 锁屏大时钟的饱满字形。"""
    key = (int(px), int(weight))
    f = _CLOCK_FONT_CACHE.get(key)
    if f is not None:
        return f
    try:
        if os.path.exists(_CLOCK_SF_ROUNDED):
            f = ImageFont.truetype(_CLOCK_SF_ROUNDED, key[0])
            try:
                f.set_variation_by_axes([400, key[1]])
            except Exception:
                pass
        else:
            f = _ui_font('semibold', key[0])
    except Exception:
        f = _ui_font('semibold', key[0])
    _CLOCK_FONT_CACHE[key] = f
    return f


def _paste_ui_clock(layer, cx, cy, size):
    """锁屏大时钟（v1.3.46）：用系统 SF Pro Rounded 真实文字渲染「09:41」，
    字重 760 + 负字距加粗加厚，再叠两层柔和暗影（亮色漫画背景上也看得清）。"""
    target_h = max(8, int(round(size * (_UI_CLOCK_REF_H / _UI_CLOCK_REF_SIZE))))
    # Rounded 字形 ink 高约 0.73em（旧 bits 基准 ink 高 = 0.725 * size），据此换算字号
    px = max(8, int(round(size * 0.99)))
    track_em = -0.060
    ss = 2  # 超采样绘制后再缩回目标尺寸，圆角边缘更顺滑
    f_ss = _clock_rounded_font(px * ss, 760)
    char_adv = []
    total_adv = 0.0
    for ch in _CLOCK_TEXT:
        a = f_ss.getlength(ch) + track_em * px * ss
        char_adv.append(a)
        total_adv += a
    pad_ss = px * ss
    canvas_w = int(math.ceil(total_adv + pad_ss * 2))
    canvas_h = int(math.ceil(px * ss * 1.55))
    tmp = Image.new('L', (max(8, canvas_w), max(8, canvas_h)), 0)
    dr = ImageDraw.Draw(tmp)
    x = float(pad_ss)
    y = float(px * ss * 0.24)
    # v1.3.52: SF Pro Rounded 的冒号「:」墨迹天然偏低（两个点落在数字下半部），
    # 这里按「数字墨迹垂直中心」校正冒号 y 偏移，使其与数字视觉居中。
    colon_dy = 0.0
    try:
        def _render_chars(only_colon):
            t2 = Image.new('L', (max(8, canvas_w), max(8, canvas_h)), 0)
            d2 = ImageDraw.Draw(t2)
            xx = float(pad_ss)
            for c2, a2 in zip(_CLOCK_TEXT, char_adv):
                if (c2 == ':') == only_colon:
                    d2.text((xx, y), c2, font=f_ss, fill=255)
                xx += a2
            return t2
        bb_d = _render_chars(False).getbbox()
        bb_c = _render_chars(True).getbbox()
        if bb_d and bb_c:
            cy_d = 0.5 * (bb_d[1] + bb_d[3])
            cy_c = 0.5 * (bb_c[1] + bb_c[3])
            colon_dy = cy_d - cy_c
    except Exception:
        colon_dy = 0.0
    for ch, a in zip(_CLOCK_TEXT, char_adv):
        yy = y + (colon_dy if ch == ':' else 0.0)
        dr.text((x, yy), ch, font=f_ss, fill=255)
        x += a
    bbox = tmp.getbbox()
    if not bbox:
        return
    mask_hi = tmp.crop(bbox)
    w = max(8, int(round(mask_hi.width * target_h / float(mask_hi.height))))
    h = target_h
    mask = mask_hi.resize((w, h), Image.LANCZOS)
    im = Image.new('RGBA', (w, h), (255, 255, 255, 0))
    im.putalpha(mask)
    # 两层柔和暗影：宽而淡的环境影 + 贴近笔画的窄影；真机强度，不做粗黑描边
    pad = max(4, int(round(h * 0.16)))
    big = Image.new('L', (w + pad * 2, h + pad * 2), 0)
    big.paste(mask, (pad, pad))
    x0 = int(round(cx - w / 2.0))
    y0 = int(round(cy - h / 2.0))
    for blur_r, op, dy_f in ((max(1.2, h * 0.05), 0.42, 0.040),
                             (max(0.5, h * 0.016), 0.28, 0.012)):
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


GLASS_ALPHA = 130  # 18 系统深色玻璃（锁屏快捷按钮）统一暗度
GLASS_TINT_ALPHA = 46  # v1.3.13: Dock/搜索框浅色磨砂白底上限（约 18%）；暗部自动降到 GLASS_TINT_DARK_ALPHA，让背景模糊透出来
GLASS_TINT_DARK_ALPHA = 16  # v1.3.13: 深色背景上的白底下限（约 6%），不再把背景糊成一块平灰


def _aa_rounded_paste(layer, x0, y0, x1, y1, radius, fill, ss=4):
    """4× 超采样绘制圆角矩形/圆形再缩回，边缘平滑清晰但不过锐。"""
    px0 = int(math.floor(x0)) - 2
    py0 = int(math.floor(y0)) - 2
    px1 = int(math.ceil(x1)) + 2
    py1 = int(math.ceil(y1)) + 2
    w = max(1, px1 - px0 + 1)
    h = max(1, py1 - py0 + 1)
    hi = Image.new('RGBA', (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(hi)
    d.rounded_rectangle([(x0 - px0) * ss, (y0 - py0) * ss, (x1 - px0) * ss, (y1 - py0) * ss],
                        radius=max(0.0, radius * ss), fill=fill)
    layer.alpha_composite(hi.resize((w, h), Image.LANCZOS), (px0, py0))


def _paste_lock_button_icon(layer, cx, cy, r, kind):
    name = 'torch' if kind == 'flashlight' else 'camera'
    im = _ui_cutout(name)
    sc = (r / 25.0) / 3.0
    w = max(1, int(round(im.width * sc)))
    h = max(1, int(round(im.height * sc)))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    layer.alpha_composite(im, (int(round(cx - w / 2.0)), int(round(cy - h / 2.0))))


def _draw_lock_button(layer, cx, cy, r, kind, alpha=238):
    """iOS 18 锁屏底部手电筒 / 相机快捷按钮：深色圆形玻璃底 + 真机截图抠出的白色图标。"""
    _aa_rounded_paste(layer, cx - r, cy - r, cx + r, cy + r, r, (0, 0, 0, GLASS_ALPHA))
    _paste_lock_button_icon(layer, cx, cy, r, kind)


def _today_cn():
    now = datetime.datetime.now()
    wd = ('一', '二', '三', '四', '五', '六', '日')[now.weekday()]
    return '%d月%d日 星期%s' % (now.month, now.day, wd)


_VIDEO_UI_ASSET_SCALE = 1.25
_VIDEO_UI_SPRITES_B64 = {
    'v_dock_glass': (
        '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',
        0, 0
    ),
    'v_dock_icons': (
        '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'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEY'
        'hmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYhmEYBoPL/wcRPHrAraa1wAAAAABJ'
        'RU5ErkJggg==',
        0, 0
    ),
    'v_search_glass': (
        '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',
        0, 0
    ),
    'v_search_icons': (
        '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'
        'rkJggg==',
        0, 0
    ),
}
_VIDEO_UI_SPRITE_CACHE = {}


def _video_ui_sprite(name):
    """v1.3.7：解码从参考视频静止帧 chroma-key 抠出的真实桌面 UI 素材（透明 RGBA）。"""
    im = _VIDEO_UI_SPRITE_CACHE.get(name)
    if im is not None:
        return im
    b64, _rx, _ry = _VIDEO_UI_SPRITES_B64[name]
    im = Image.open(io.BytesIO(base64.b64decode(b64))).convert('RGBA')
    _VIDEO_UI_SPRITE_CACHE[name] = im
    return im


def _home_ui_parts(W, H, top):
    """v1.3.10: 解锁后的桌面 UI 分层（真实 18 系统毛玻璃素材，按目标像素分辨率直接缩放）：
      home_search_glass / home_dock_glass  Dock/搜索框玻璃轮廓（运行时对背后做强模糊+提饱和+浅色磨砂）
      home_search_icons / home_dock_icons  无角标的高分辨率图标/文字（透明底）
      home_search_shadow / home_dock_shadow 胶囊柔和投影
      home_icons                           空图层（v1.3.8 已去掉 Folia）
    素材按参考画面 884×1920 的 1.25× 预存，等比缩放到目标高度，仅做一次高质量下采样。"""
    s = H / 1920.0
    A = _VIDEO_UI_ASSET_SCALE

    def _scaled_layer(name, ry_ref):
        im = _video_ui_sprite(name)
        nw = max(1, int(round(im.width * s / A)))
        nh = max(1, int(round(im.height * s / A)))
        rim = im.resize((nw, nh), Image.LANCZOS) if (nw, nh) != im.size else im
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        x = int(round((W - nw) / 2.0))
        y = int(round(ry_ref * s))
        layer.alpha_composite(rim, (x, y))
        return layer

    def _normalize_glass_alpha(layer):
        # v1.3.11: 内嵌玻璃素材按旧 alpha=84 烘焙，这里按当前 GLASS_ALPHA 重新标定 alpha 上限
        a = layer.getchannel('A')
        mx = a.getextrema()[1]
        if mx and mx != GLASS_ALPHA:
            lut = [min(255, int(round(v * float(GLASS_ALPHA) / float(mx)))) for v in range(256)]
            layer.putalpha(a.point(lut))
        return layer

    def _glass_shadow(glass, sh_op, sh_blur, sh_dy):
        ga = glass.getchannel('A').point(
            lambda v: min(255, int(round(v * (255.0 / GLASS_ALPHA) * sh_op))))
        blk = Image.new('RGBA', (W, H), (0, 0, 0, 255))
        blk.putalpha(ga)
        sh = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        sh.alpha_composite(blk, (0, max(1, int(round(sh_dy * s)))))
        sh = sh.filter(ImageFilter.GaussianBlur(max(0.8, sh_blur * s)))
        sh._glass_bbox = sh.getbbox()
        return sh

    search_glass = _normalize_glass_alpha(_scaled_layer('v_search_glass', 1546))
    dock_glass = _normalize_glass_alpha(_scaled_layer('v_dock_glass', 1656))
    search_glass._glass_bbox = search_glass.getbbox()
    dock_glass._glass_bbox = dock_glass.getbbox()
    out = {
        'home_icons': Image.new('RGBA', (W, H), (0, 0, 0, 0)),
        # v1.3.14: 按参考图做回“薄薄一层”平面毛玻璃——去掉 Dock/搜索框的投影与亮边，
        # 不产生 3D 凸起/浮雕感；只保留模糊背景 + 自适应浅色磨砂这一层。
        'home_search_glass': search_glass,
        'home_search_icons': _scaled_layer('v_search_icons', 1546),
        'home_dock_glass': dock_glass,
        'home_dock_icons': _scaled_layer('v_dock_icons', 1656),
    }
    for _k in ('home_search_icons', 'home_dock_icons'):
        out[_k]._glass_bbox = out[_k].getbbox()
    return out


_UI_PARTS_CACHE = {}


def _ui_parts(W, H, top, pt_w=None):
    """生成透明底分层 UI。v1.3.10 起 W/H 即目标像素尺寸，全部按目标分辨率原生绘制
    （不再先画 1x 再放大，状态栏/运营商/电池/时间/图标边缘保持清晰）；
    pt_w 为机型逻辑宽度（用于保留旧版按逻辑像素设定的缩放系数）。"""
    if pt_w is None:
        pt_w = W
    # v1.3.31: 同一画布尺寸的 UI 分层完全一致（网格里 7 台默认机型只用 4 种画布），
    # 缓存后各 CpuDirectDevice / 标定渲染器共享，省掉每台机重复构建 ~10 份整屏图层。
    _uk = (int(W), int(H), str(top), round(float(pt_w), 3))
    _hit = _UI_PARTS_CACHE.get(_uk)
    if _hit is not None:
        return _hit
    p = float(W) / float(max(1.0, pt_w))      # 目标像素 / 逻辑像素
    pt_w = float(pt_w)

    hw = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    dh = ImageDraw.Draw(hw)
    lock = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    desk = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(desk)
    lock_bar = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    btn_glass = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    btn_icons = Image.new('RGBA', (W, H), (0, 0, 0, 0))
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
        k_pt = pt_w / 402.0
        sb_cy = 32.5 * k
        side_l = round(45 * k)
        carrier_x = round(43.7 * k)
        time_x = round(52 * k)
        side_r = round(35 * k)
        st_s = max(0.88, min(1.06, k_pt))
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
        st_s = max(0.88, min(1.06, pt_w / 402.0))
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
        st_s = max(0.86, min(1.0, pt_w / 402.0))
        lock_cy = 0; lock_s = 1.0
        date_y = round(H * 0.118)
        clk_y = round(H * 0.196)
        clk_size = round(80 * k)
        date_size = round(16 * k)
    elif is_ipad:
        k = u / 834.0
        _kr = max(0.9, min(1.15, pt_w / 834.0))
        sb_cy = round(13 * _kr * p)
        side_l = round(20 * _kr * p)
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
        _kr = max(0.9, min(1.2, pt_w / 669.0))
        sb_cy = round(15 * _kr * p)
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

    st_px = st_s * p  # 状态栏/运营商切图的真正像素缩放（3x 真机截图 -> 目标像素）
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
    if show_status:
        icons_lock = _status_icons_layer(W, H, sb_cy, st_px, side_r, is_ipad, which='lock')
        icons_home = _status_icons_layer(W, H, sb_cy, st_px, side_r, is_ipad, which='home')
        status.alpha_composite(icons_lock)
        desk.alpha_composite(icons_home)
        if show_carrier:
            _paste_ui_cutout(status, 'carrier', carrier_x + 1.3 * st_px, sb_cy - (18.5 / 3.0) * st_px, st_px)
        _paste_ui_cutout(desk, 'home_time', time_x + 0.7 * st_px, sb_cy - (18.5 / 3.0) * st_px, st_px)

    # ---- 顶部形态（硬件层，独立于锁屏界面，解锁时保留）
    if top in ('island', 'island_small'):
        if top == 'island_small':
            iw = min(W - round(36 * p), round(95 * p))
        else:
            iw = min(W - round(36 * p), round(126 * p))
        ih = max(1, round(37 * p))
        ix0 = W // 2 - iw // 2
        iy0 = max(0, round(11 * p))
        _S = 4
        _it = Image.new('RGBA', (iw * _S, ih * _S), (0, 0, 0, 0))
        _id = ImageDraw.Draw(_it)
        _id.rounded_rectangle([0, 0, iw * _S - 1, ih * _S - 1],
                              radius=(ih * _S) / 2.0, fill=(0, 0, 0, 255))
        _loff = max(14 * p, iw * 0.175)
        _lcx = (iw - _loff) * _S
        _lcy = (ih / 2.0) * _S
        _id.ellipse([_lcx - 4.2 * p * _S, _lcy - 4.2 * p * _S,
                     _lcx + 4.2 * p * _S, _lcy + 4.2 * p * _S], fill=(8, 11, 18, 255))
        _id.ellipse([_lcx - 2.0 * p * _S, _lcy - 2.0 * p * _S,
                     _lcx + 2.0 * p * _S, _lcy + 2.0 * p * _S], fill=(3, 5, 10, 255))
        hw.alpha_composite(_it.resize((iw, ih), Image.LANCZOS), (ix0, iy0))
    elif top == 'notch':
        nw = min(W - round(80 * p), max(1, round(157 * p)))
        nh = max(1, round(34 * p))
        nx0 = W // 2 - nw // 2
        _S = 4
        _nt = Image.new('RGBA', (nw * _S, nh * _S), (0, 0, 0, 0))
        _nd = ImageDraw.Draw(_nt)
        _nd.rounded_rectangle([0, -nh * _S, nw * _S - 1, nh * _S - 1],
                              radius=21 * p * _S, fill=(0, 0, 0, 255))
        _spw, _sph = max(1, round(44 * p)), max(1, round(5 * p))
        _sx0 = (nw // 2 - _spw // 2) * _S
        _sy0 = round(9 * p)
        _nd.rounded_rectangle([_sx0, _sy0 * _S, _sx0 + _spw * _S - 1, (_sy0 + _sph) * _S - 1],
                              radius=(_sph * _S) / 2.0, fill=(26, 28, 34, 255))
        hw.alpha_composite(_nt.resize((nw, nh), Image.LANCZOS), (nx0, 0))
    elif is_duo_outer:
        ccx, ccy = W - round(36 * p), round(36 * p)
        cr = 13 * p
        dh.ellipse([ccx - cr, ccy - cr, ccx + cr, ccy + cr], fill=(0, 0, 0, 255))
        dh.ellipse([ccx - 5.2 * p, ccy - 5.2 * p, ccx + 5.2 * p, ccy + 5.2 * p], fill=(7, 13, 24, 255))
        dh.ellipse([ccx - 2.0 * p, ccy - 2.0 * p, ccx + 2.0 * p, ccy + 2.0 * p], fill=(2, 4, 9, 255))

    # ---- 小锁、日期与锁屏大时钟（仅锁屏层 / 时间层）
    if show_padlock:
        _draw_padlock(d, W // 2, lock_cy, lock_s)
    # v1.3.42: 把日期与时钟拆成两层，原生预览可把「日期」留在 CA 图层，把「时钟」换成 macOS 26+
    # 真正的 NSGlassEffectView 液态玻璃（用字形 alpha 做遮罩，玻璃只出现在数字笔画里）。
    time_date = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    time_clock = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    f_date = _ui_font('semibold', max(10, date_size))
    dstr = _today_cn()
    # v1.3.48: 按用户反馈去掉锁屏日期的黑色投影——日期就是干净的纯白字，不加阴影
    # v1.3.10: 日期加粗从 0.055×字号 降到 0.010×字号（高清下仅 1px 极轻加粗，低清缩略图 0px）
    _date_sw = max(0, int(round(date_size * 0.010)))
    _td = ImageDraw.Draw(time_date)
    if _date_sw > 0:
        _td.text((W // 2, date_y), dstr, font=f_date, anchor='mm',
                 fill=(255, 255, 255, 255), stroke_width=_date_sw, stroke_fill=(255, 255, 255, 255))
    else:
        _td.text((W // 2, date_y), dstr, font=f_date, anchor='mm', fill=(255, 255, 255, 255))
    _paste_ui_clock(time_clock, W // 2, clk_y, clk_size)
    time_layer = Image.alpha_composite(time_date, time_clock)

    # ---- 底部手电筒 / 相机快捷按钮（锁屏层；v1.3.10 同步拆出毛玻璃层与图标层）
    lock_btn_geoms = []
    if show_buttons:
        if is_se:
            rb = round(19 * k)
            by = H - round(50 * k)
            bx = round(34 * k)
        else:
            bk = W / 402.0
            rb = max(18 * p, round(25.0 * bk))
            bx = round(70.8 * bk)
            by = round(H - 75.17 * bk)
        for _cx, _kind in ((bx, 'flashlight'), (W - bx, 'camera')):
            _draw_lock_button(lock, _cx, by, rb, _kind)                 # 旧版/静态回退用
            _aa_rounded_paste(btn_glass, _cx - rb, by - rb, _cx + rb, by + rb, rb, (0, 0, 0, GLASS_ALPHA))
            _paste_lock_button_icon(btn_icons, _cx, by, rb, _kind)
            lock_btn_geoms.append({'kind': _kind, 'cx': int(_cx), 'cy': int(by), 'r': int(rb)})
    btn_glass._glass_bbox = btn_glass.getbbox()
    btn_icons._glass_bbox = btn_icons.getbbox()
    btn_rim = _make_glass_rim(btn_glass, 0.14)

    # ---- 底部横条（仅锁屏层；SE 没有 Home Indicator）
    if top != 'se':
        if is_ipad:
            hbw = min(round(150 * p), max(round(56 * p), round(min(W, H) * 0.335)))
        else:
            hbw = min(round(148 * p), max(56 * round(p) if p >= 1 else 56 * p,
                                         round(W * 0.335)))
        hbh = max(1, round(5 * p))
        _bar_y = H - round(13 * p)
        _bx0 = W // 2 - hbw // 2
        _bx1 = W // 2 + hbw // 2
        _aa_rounded_paste(lock_bar, _bx0, _bar_y, _bx1, _bar_y + hbh, hbh / 2.0,
                          (255, 255, 255, 205))
        lock.alpha_composite(lock_bar)
    lock_bar._glass_bbox = lock_bar.getbbox()

    # 旧版静态合成层（三态缩略图 / draw_mock_ui 等直接使用）
    lock_rest = lock
    lock_aod = Image.alpha_composite(lock_rest, time_layer)
    lock_full = Image.alpha_composite(lock_aod, status)
    lock_front = Image.alpha_composite(lock_rest, status)
    parts = {'hw': hw, 'lock': lock_full, 'lock_aod': lock_aod,
             'time': time_layer, 'time_date': time_date, 'time_clock': time_clock,
             'lock_rest': lock_rest, 'lock_front': lock_front,
             'lock_bar': lock_bar, 'lock_btn_glass': btn_glass, 'lock_btn_rim': btn_rim,
             'lock_btn_icons': btn_icons, 'lock_btn_geoms': lock_btn_geoms,
             'status': status, 'desk': desk}
    parts.update(_home_ui_parts(W, H, top))
    for _k in ('lock_bar', 'lock_btn_glass', 'lock_btn_rim', 'lock_btn_icons'):
        if not hasattr(parts[_k], '_glass_bbox'):
            parts[_k]._glass_bbox = parts[_k].getbbox()
    try:
        if len(_UI_PARTS_CACHE) > 24:
            _UI_PARTS_CACHE.clear()
        _UI_PARTS_CACHE[_uk] = parts
    except Exception:
        pass
    return parts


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
    ft = _load_font(F_CNB, 30)
    fs = _load_font(F_CN, 15)
    f1 = _load_font(F_CNB, 15)
    f2 = _load_font(F_CN, 13)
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
STATE_CN = {'Locked': '锁屏', 'Unlock': '解锁', 'Sleep': '息屏', '解锁动画': '上滑解锁'}
STATE_ORDER = ('Locked', 'Unlock', 'Sleep')
TRIPLE_STATE = '三态'   # 状态帧「三态」选项：同时查看 Locked / Unlock / Sleep（直接复用已缓存的帧）
TRANS_STATE = '状态动画'   # v1.3.6：状态动画 = 锁屏 → 上滑解锁（含桌面图标/Dock）→ 下滑回锁 → 全天候 → 回锁
UNLOCK_ANIM_STATE = '解锁动画'   # v1.3.5 遗留常量（v1.3.6 起解锁动画已合并进「状态动画」，界面不再单独提供）
# 解锁动画（已并入状态动画）的节拍；比 v1.3.5 的 4.7s 更紧凑。
UNLOCK_ANIM_LOCK_HOLD = 0.45
UNLOCK_ANIM_FWD = 1.10  # v1.3.8: 0.88→1.10s（放慢 1.25×）
UNLOCK_ANIM_HOME_HOLD = 1.05
UNLOCK_ANIM_BACK = 0.75
UNLOCK_ANIM_TAIL = 0.25
UNLOCK_ANIM_TOTAL = (UNLOCK_ANIM_LOCK_HOLD + UNLOCK_ANIM_FWD + UNLOCK_ANIM_HOME_HOLD +
                     UNLOCK_ANIM_BACK + UNLOCK_ANIM_TAIL)
STATE_CACHE_SCALE = 3.0   # 载入时把三态缓存帧按 3× 分辨率渲染，三态缩略/放大预览都不糊
DEFAULT_SPRING = dict(damping=50.0, mass=2.0, stiffness=300.0, velocity=0.0, duration=0.8)
# v1.3.6 状态动画节拍：停留更短 + 过渡弹簧整体加速（时间轴与 layer_geom_transition 共用同一倍率）
STATE_ANIM_SPEED = 1.75
STATE_ANIM_MAX_TRANS = 1.0   # 弹簧原始时长先封顶到 1.0s，再除以 STATE_ANIM_SPEED（最长约 0.57s）
TRANS_LOCK_HOLD = 0.45    # 开场锁屏停留
TRANS_UNLOCK_HOLD = 1.05  # 解锁桌面停留
TRANS_LOCK_GAP = 0.28     # 回锁后、去息屏前在锁屏停留
TRANS_SLEEP_HOLD = 0.80   # 全天候/息屏停留
# v1.3.45: 按 iOS 27 真机录屏（1126×2436 @57fps）重新逐帧标定：
#   解锁：整张锁屏卡片 0→0.281s 先慢后快滑出屏顶，底部 Dock/搜索 0.30s 起上滑、0.53s 过冲后缓慢回落；
#   回锁：0.86s 从屏顶快速落入 + 末段橡皮筋内缩回弹，Dock 留在原位被卡片盖住（不再提前下滑）。
TRANS_FWD_DUR = 0.84
_FWD_REF_DUR = 0.84   # 与真机录屏逐帧表 1:1
TRANS_BACK_DUR = 0.86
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

    ft = _load_font(F_CNB, 30)
    fs = _load_font(F_CN, 15)
    f1 = _load_font(F_CNB, 22)
    f2 = _load_font(F_CN, 13)
    f3 = _load_font(F_CNB, 13)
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
    ft = _load_font(F_CNB, max(15, int(round(33 * k))))
    fs = _load_font(F_CN, max(10, int(round(17 * k))))
    f1 = _load_font(F_CNB, max(13, int(round(27 * k))))
    f2 = _load_font(F_CN, max(10, int(round(16 * k))))
    f3 = _load_font(F_CNB, max(10, int(round(15 * k))))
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
    """状态动画底部动态标签：与合并后的解锁 UI 阶段一致。"""
    sA, sB, te, ph = transition_timeline(pkg, t)
    cyc = transition_cycle(pkg)
    if ph:
        if sA == 'Locked' and sB == 'Unlock':
            p = _ease01(te / max(0.01, cyc['fwd']))
            return '上滑解锁中…' if p < 0.55 else '进入桌面…'
        if sA == 'Unlock' and sB == 'Locked':
            return '下滑回锁…'
        if sA == 'Locked' and sB == 'Sleep':
            return '进入全天候…'
        if sA == 'Sleep' and sB == 'Locked':
            return '返回锁屏…'
    if sA == 'Unlock':
        return '桌面 · 解锁完成'
    if sA == 'Sleep':
        return '全天候 · Sleep'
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


def _single_state_video_template(pkg, dev, tw, th, title='', subtitle='',
                                 anim_label='单机型状态动画',
                                 footer_note='模拟 UI 效果 · 非真机截图 · 循环：锁屏 → 解锁 → 回锁 → 全天候 → 回锁'):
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
        _note_w = int(_probe.textlength(anim_label, font=f_sub))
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
    dr.text((W_out - PADX, int(round(24 * k))), anim_label, font=f_sub,
            fill=(120, 170, 190), anchor='ra')
    sx = (W_out - tw) // 2
    avail_h = H_out - HEAD - FOOT
    sy = HEAD + max(0, (avail_h - th) // 2)
    # 底部提示
    dr.text((W_out // 2, H_out - int(round(16 * k))),
            footer_note, font=f_note, fill=(112, 118, 132), anchor='ms')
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
    """导出途中关闭窗口时抛出，用于安全中止导出并清理半成品。"""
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
    """导出单机型状态动画 MP4（一轮）：锁屏 → 上滑解锁（桌面图标/Dock）→ 下滑回锁 → 全天候 → 回锁。
    - 优先 .mp4（PyAV / libx264），环境缺少编码器或指定 .gif 时回退 GIF；
    - 返回 (实际保存路径, 帧数, 帧率, 时长秒, 说明文字)。"""
    anim_cn = '状态动画'
    anim_state = TRANS_STATE
    pkg_eff = _single_state_cycle_pkg(pkg)
    total = float(transition_cycle(pkg_eff)['total'])
    dur = max(0.5, min(total, float(max_duration)))
    base = pkg_name or title or '壁纸'
    gif_mode = str(out_path).lower().endswith('.gif')
    if not gif_mode and not _has_av_encoder():
        gif_mode = True
        out_path = os.path.splitext(out_path)[0] + '.gif'
    sub = '%s · %s · 单机型' % (dev[0], '模拟锁屏界面' if with_ui else '原画预览')
    anim_label = '单机型' + anim_cn
    footer_note = '模拟 UI 效果 · 非真机截图 · 循环：锁屏 → 上滑解锁 → 桌面 → 回锁 → 全天候 → 回锁'

    def _label(_t):
        return _single_state_label_text(pkg_eff, _t)

    if gif_mode:
        fps = min(fps, 12)
        dur_g = min(dur, 8.0)
        n = max(2, min(int(round(dur_g * fps)), 96))
        th = min(int(thumb_h), 640)
        tr = ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
        tmpl, sx, sy, k = _single_state_video_template(
            pkg, dev, tr.tw, th, title='%s · %s %s' % (base, dev[0], anim_cn), subtitle=sub,
            anim_label=anim_label, footer_note=footer_note)
        frames = []
        for i in range(n):
            if cancel_event is not None and cancel_event.is_set():
                raise _ExportCancelled()
            t = dur_g * i / n
            frame = tmpl.copy()
            im = tr.render(anim_state, t)
            frame.paste(im, (sx, sy), im)
            _draw_single_state_pill(frame, _label(t), k)
            frames.append(frame.convert('P', palette=Image.ADAPTIVE, colors=128))
            if progress:
                progress(i + 1, n)
        frames[0].save(out_path, save_all=True, append_images=frames[1:],
                       duration=max(20, int(round(1000.0 * dur_g / n))), loop=0, optimize=True)
        return out_path, n, n / dur_g, dur_g, 'GIF 动图（单机型%s，%d 帧）' % (anim_cn, n)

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
    tmpl, sx, sy, k = _single_state_video_template(
        pkg, dev, tr.tw, th, title='%s · %s %s' % (base, dev[0], anim_cn), subtitle=sub,
        anim_label=anim_label, footer_note=footer_note)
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
                    return _trs[_i % _nw].render(anim_state, _tt)
                _futs = _submit(0, min(n, _chunk))
            else:
                _futs = None
            for c0 in range(0, n, _chunk):
                c1 = min(n, c0 + _chunk)
                _next_futs = _submit(c1, min(n, c1 + _chunk)) if (_pool is not None and c1 < n) else None
                if _futs is not None:
                    _ims = [f.result() for f in _futs]
                else:
                    _ims = [tr.render(anim_state, dur * _i / n) for _i in range(c0, c1)]
                _futs = _next_futs
                for _i, im in zip(range(c0, c1), _ims):
                    if cancel_event is not None and cancel_event.is_set():
                        _cancelled[0] = True
                        break
                    t = dur * _i / n
                    frame = tmpl.copy()
                    frame.paste(im, (sx, sy), im)
                    _draw_single_state_pill(frame, _label(t), k)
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
    return out_path, n, float(rate), dur, 'MP4（H.264 单机型%s，%d 帧，%g fps，%d×%d）' % (
        anim_cn, n, float(rate), pw, ph)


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
    """批量导出多个壁纸包的单机型状态动画（含上滑解锁/桌面/全天候）；items 为 [(path, parsed_pkg), ...]。
    progress(file_idx_0based, total_files, base, frame_i, frame_n)。返回 (results, errors)：
    results=[(out_path, base, note)], errors=[(path, msg)]"""
    os.makedirs(outdir, exist_ok=True)
    anim_cn = '状态动画'
    _log('批量导出开始: %d 个文件, dev=%s, outdir=%s, anchor=%s, ui=%s, thumb_h=%s, fps=%s, mode=%s' % (
        len(items), dev[0], outdir, anchor, with_ui, thumb_h, fps, anim_cn))
    ext = '.mp4' if _has_av_encoder() else '.gif'
    results, errors = [], []
    total = max(1, len(items))
    for idx, (path, pkg) in enumerate(items):
        if cancel_event is not None and cancel_event.is_set():
            raise _ExportCancelled()
        base = os.path.splitext(os.path.basename(path))[0]
        prefix = '%s_%s_%s' % (anim_cn, base[:36], _safe_fname(dev[0]))
        out_path = _unique_video_path(outdir, prefix, ext)

        def _prog(i, n, _idx=idx, _base=base):
            if progress:
                progress(_idx, total, _base, i, n)

        try:
            res = export_single_state_animation(
                pkg, dev, out_path, anchor, with_ui, fps=fps, thumb_h=thumb_h,
                progress=_prog, title='%s %s' % (base, anim_cn), pkg_name=base,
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


# ---------------------------------------------------------------- 单机型状态动画 GIF（动态照片）导出
STATE_GIF_FPS = 20          # GIF 默认请求帧率（50ms/帧；有体积上限时先降到 12 fps 再起编）
STATE_GIF_THUMB_H = 720     # GIF 画面最长边（竖屏机型即高度，约 9:19.5，接近真机屏幕比例）
STATE_GIF_COLORS = 256      # GIF 调色板最大颜色数
STATE_GIF_SAT_CHROMA = 28   # 彩色像素判定阈值（RGB 最大/最小通道差）；超过的像素单独分配调色板色阶
STATE_GIF_MAX_BYTES = 2000000   # GIF 输出体积上限（2 MB = 2,000,000 字节，严格不超 2 MB）：超出时自动等比缩分辨率重压
STATE_GIF_MAX_FPS_CAP = 12.0    # 有体积上限时的起始帧率上限（20 → 约 12 fps，分辨率不动）
STATE_GIF_HIRES_COLORS = 128    # 旧版色数阶梯常量（保留兼容）
STATE_GIF_MIN_FPS = 8.0         # 分辨率缩到下限后仍超限时按比例降帧
STATE_GIF_MIN_THUMB_H = 240     # 超限缩分辨率时的长边下限（到下限还超再按比例降帧）
STATE_GIF_DELTA_THRESH = 12     # v1.3.37：相邻帧 RGB 最大通道差 ≤ 此值视为未变化（写透明增量，不重写像素）
STATE_GIF_E_MEAN = 6.0          # v1.3.37：逐帧小调色板允许的平均误差（0–255）
STATE_GIF_E_P99 = 40.0          # v1.3.37：逐帧小调色板允许的 99 分位误差


def _state_gif_screen_rgb(im):
    """把 ThumbRenderer 输出的屏幕帧转成「真机录屏」式的满幅矩形画面：只保留屏幕里的内容，
    去掉圆角遮罩的 alpha（四角仍为屏幕画面），不加任何边框、标题、状态标签或页脚文字。"""
    if im.mode == 'RGBA':
        return Image.merge('RGB', im.split()[:3])
    return im.convert('RGB')


def _state_gif_quant_palette(arr, k):
    """把 N×3 的 uint8 像素数组量化成 k 色调色板，返回长度 k*3 的 RGB 列表。"""
    np = _c2_np()
    if np is None or arr is None or k < 2 or len(arr) == 0:
        return []
    arr = np.ascontiguousarray(arr.astype(np.uint8))
    w = 512
    h = max(1, (len(arr) + w - 1) // w)
    pad = h * w - len(arr)
    if pad:
        arr = np.concatenate([arr, arr[:pad]], 0)
    k = int(max(2, min(256, k)))
    try:
        q = Image.fromarray(arr.reshape(h, w, 3), 'RGB').quantize(colors=k, method=Image.MEDIANCUT)
        p = list(q.getpalette() or [])[:k * 3]
    except Exception:
        p = []
    if len(p) < k * 3:
        p += [0] * (k * 3 - len(p))
    return p


def _state_gif_split_palette(pix, k):
    """v1.3.37：灰阶/彩色分开量化（保护彩色 Dock 图标不被大片灰阶漫画挤出调色板），返回 k*3 调色板。"""
    np = _c2_np()
    k = int(max(2, min(256, k)))
    if np is None or pix is None or len(pix) == 0 or k < 4:
        return _state_gif_quant_palette(pix, k)
    x = pix.astype(np.int16)
    chroma = x.max(axis=1) - x.min(axis=1)
    sat_mask = chroma >= STATE_GIF_SAT_CHROMA
    sat = pix[sat_mask]
    neu = pix[~sat_mask]
    if len(sat) == 0 or len(neu) == 0:
        return _state_gif_quant_palette(pix, k)
    share = float(len(sat)) / float(max(1, len(pix)))
    n_color = int(round(k * max(0.14, min(0.65, share * 1.6))))
    n_color = max(1, min(k - 1, n_color))
    if k >= 12:
        n_color = max(2, min(k - 2, n_color))
    return _state_gif_quant_palette(sat, n_color) + _state_gif_quant_palette(neu, k - n_color)


def _state_gif_palette(rgbs, colors=STATE_GIF_COLORS):
    """从整段动画里均匀抽样像素，求一套所有帧共用的全局调色板（旧编码器/无 numpy 兜底用）。"""
    if not rgbs:
        return None
    n_total = max(2, min(256, int(colors)))
    step = max(1, len(rgbs) // 25)
    samp = rgbs[::step][:25]
    np = _c2_np()
    pal = []
    if np is not None:
        try:
            px = np.concatenate([np.asarray(f, dtype=np.uint8)[::2, ::2].reshape(-1, 3) for f in samp], 0)
            chroma = px.max(axis=1).astype(np.int16) - px.min(axis=1)
            sat_mask = chroma >= STATE_GIF_SAT_CHROMA
            sat = px[sat_mask]
            neu = px[~sat_mask]
            if len(sat) == 0:
                n_color = 0
            else:
                share = float(len(sat)) / float(max(1, len(px)))
                n_color = int(round(n_total * max(0.20, min(0.65, share * 1.6))))
                n_color = max(24, min(n_total - 32, n_color))
            if n_color >= 2:
                pal += _state_gif_quant_palette(sat, n_color)
            n_neu = n_total - (n_color if n_color >= 2 else 0)
            if n_neu >= 2:
                pal += _state_gif_quant_palette(neu, n_neu)
        except Exception:
            pal = []
    if not any(pal):
        smalls = [f.resize((max(1, f.size[0] // 3), max(1, f.size[1] // 3)), Image.BILINEAR).convert('RGB')
                  for f in samp[:12]]
        sw, sh = smalls[0].size
        cols = 4
        rows = (len(smalls) + cols - 1) // cols
        mont = Image.new('RGB', (cols * sw, rows * sh))
        for i, s in enumerate(smalls):
            mont.paste(s, ((i % cols) * sw, (i // cols) * sh))
        return mont.quantize(colors=n_total, method=Image.MEDIANCUT)
    pal = list(pal)[:n_total * 3]
    if len(pal) < n_total * 3:
        pal += [0] * (n_total * 3 - len(pal))
    img = Image.new('P', (1, 1))
    img.putpalette(pal)
    return img


def _state_gif_pick_frames(rgbs, n_new):
    """从已渲染好的帧序列里均匀抽 n_new 帧（超体积时降帧率用，不必重新渲染）。"""
    n0 = len(rgbs)
    if n_new >= n0 or n_new < 2:
        return list(rgbs)
    return [rgbs[int(round(i * (n0 - 1) / float(n_new - 1)))] for i in range(n_new)]


# ---------- v1.3.37：Gifski 风格 GIF 编码器（逐帧小调色板 + 透明增量帧 + bbox 裁剪 + 小码长 LZW + 精确帧时延） ----------
def _state_gif_lzw_encode(data, mcs):
    """GIF 变长 LZW 编码（返回压缩字节流，未分块）。mcs = 最小码长（4 色表=2bit、16 色表=4bit、256 色表=8bit）。"""
    clear = 1 << mcs
    eoi = clear + 1
    out = bytearray()
    out_append = out.append
    tbl = {}
    tbl_get = tbl.get
    bitbuf = 0
    bitcnt = 0
    code_size = mcs + 1
    next_code = eoi + 1
    bitbuf |= clear << bitcnt
    bitcnt += code_size
    while bitcnt >= 8:
        out_append(bitbuf & 0xFF)
        bitbuf >>= 8
        bitcnt -= 8
    it = iter(data)
    prefix = next(it)
    for c in it:
        key = (prefix << 8) | c
        v = tbl_get(key)
        if v is not None:
            prefix = v
            continue
        bitbuf |= prefix << bitcnt
        bitcnt += code_size
        while bitcnt >= 8:
            out_append(bitbuf & 0xFF)
            bitbuf >>= 8
            bitcnt -= 8
        if next_code < 4096:
            tbl[key] = next_code
            next_code += 1
            if next_code > (1 << code_size) and code_size < 12:
                code_size += 1
        else:
            bitbuf |= clear << bitcnt
            bitcnt += code_size
            while bitcnt >= 8:
                out_append(bitbuf & 0xFF)
                bitbuf >>= 8
                bitcnt -= 8
            tbl.clear()
            tbl_get = tbl.get
            next_code = eoi + 1
            code_size = mcs + 1
        prefix = c
    bitbuf |= prefix << bitcnt
    bitcnt += code_size
    while bitcnt >= 8:
        out_append(bitbuf & 0xFF)
        bitbuf >>= 8
        bitcnt -= 8
    bitbuf |= eoi << bitcnt
    bitcnt += code_size
    while bitcnt >= 8:
        out_append(bitbuf & 0xFF)
        bitbuf >>= 8
        bitcnt -= 8
    if bitcnt:
        out_append(bitbuf & 0xFF)
    return bytes(out)


def _state_gif_subblocks(data):
    """GIF 数据子块分块（每块 ≤255 字节，0 结尾）。"""
    out = bytearray()
    for i in range(0, len(data), 255):
        chunk = data[i:i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def _state_gif_rgb_pal(pal, P):
    """把调色板列表整理成 P×3 的 uint8 数组（不足补 0）。"""
    np = _c2_np()
    arr = np.zeros((P, 3), dtype=np.uint8)
    m = min(P, len(pal) // 3)
    if m > 0:
        arr[:m] = np.asarray(pal[:m * 3], dtype=np.uint8).reshape(m, 3)
    return arr


def _state_gif_pal_image(pal, P):
    """构造 Pillow 映射用的调色板图像（只用到前 P 项）。"""
    img = Image.new('P', (1, 1))
    full = list(pal[:P * 3])
    if len(full) < 768:
        full += [0] * (768 - len(full))
    img.putpalette(full[:768])
    return img


def _state_gif_pal_err(pix, pal, k):
    """抽样估算像素对调色板的误差：(平均误差, 99 分位最大通道误差)。"""
    np = _c2_np()
    p = np.asarray(pal[:k * 3], dtype=np.int16).reshape(-1, 3)
    if len(p) == 0 or len(pix) == 0:
        return 999.0, 999.0
    x = pix.astype(np.int16)
    best = np.full(len(x), 1e9, dtype=np.float32)
    bd = np.zeros((len(x), 3), dtype=np.int16)
    ar = np.arange(len(x))
    for i in range(0, len(p), 64):
        pp = p[i:i + 64]
        d = np.abs(x[:, None, :] - pp[None, :, :]).sum(axis=2)
        j = d.argmin(axis=1)
        m = d[ar, j].astype(np.float32)
        upd = m < best
        best[upd] = m[upd]
        bd[upd] = pp[j[upd]]
    err = np.abs(x - bd).max(axis=1)
    return float(err.mean()), float(np.percentile(err, 99))


def _state_gif_encode_pil(rgbs, dur, colors=STATE_GIF_COLORS, dither=None):
    """旧版 Pillow 编码（无 numpy 环境兜底）：全局调色板 + Floyd–Steinberg 抖动。"""
    if dither is None:
        dither = Image.FLOYDSTEINBERG
    pal = _state_gif_palette(rgbs, colors)
    try:
        frames = [f.quantize(palette=pal, dither=dither) for f in rgbs]
    except Exception:
        frames = [f.quantize(palette=pal, dither=Image.NONE) for f in rgbs]
    n = len(rgbs)
    dur_ms = max(20, int(round(1000.0 * dur / n)))
    buf = io.BytesIO()
    frames[0].save(buf, format='GIF', save_all=True, append_images=frames[1:],
                   duration=dur_ms, loop=0, optimize=True)
    return buf.getvalue()


def _state_gif_encode_bytes(rgbs, dur, colors=STATE_GIF_COLORS, dither=None,
                            e_mean=None, e_p99=None, max_palette=256, stop_over=0):
    """v1.3.37 Gifski 风格编码：把帧序列（PIL RGB 图或 H×W×3 uint8）编成 GIF 字节串。
    - 首帧整帧 256 色（灰阶/彩色分开量化）；后续帧只重写「与上一帧原始画面相比有变化」的像素，
      其余写透明索引（帧处置=保留），LZW 对大片连续透明游程几乎零开销；
    - 增量帧调色板按变更像素自适应（4/8/16/32/64/128/256 表，含 1 个透明索引），从最小的开始试，
      第一套满足 (e_mean, e_p99) 误差预算的就用；表越小 LZW 最小码长越短（16 色表只要 4bit 码），
      所以增量帧常常只有 20~30 KB；
    - 只写变更像素的 bbox；帧时延按累计时间取整为 10ms 的整数倍（12fps → 80/90ms 交替），总时长精确；
    - 没变化的帧合并到上一帧时延里；stop_over>0 时一旦累计体积超过该值立即返回 None（自动压体积早停用）。"""
    np = _c2_np()
    if np is None:
        return _state_gif_encode_pil(rgbs, dur, colors, dither)
    if e_mean is None:
        e_mean = STATE_GIF_E_MEAN
    if e_p99 is None:
        e_p99 = STATE_GIF_E_P99
    n = len(rgbs)
    if n <= 0:
        return b''
    first = rgbs[0]
    if isinstance(first, Image.Image):
        W, H = first.size
    else:
        H, W = first.shape[:2]
    # 帧时延（厘秒）：累计时间取整，精确贴合总时长（如 12fps → 8/8/9cs 交替；7.93fps → 12/13cs 交替）
    cs = []
    for i in range(n):
        a = int(round(1000.0 * i * dur / n / 10.0))
        b = int(round(1000.0 * (i + 1) * dur / n / 10.0))
        cs.append(max(2, b - a))
    max_pal = max(4, min(256, int(colors), int(max_palette or colors)))
    cands = [p for p in (4, 8, 16, 32, 64, 128, 256) if p <= max_pal]
    if not cands:
        cands = [4]
    out = bytearray(b'GIF89a')
    out += struct.pack('<HHBBB', W, H, 0x80, 0, 0)   # 逻辑屏幕描述符：带 2 项占位全局色表（与 gifski 一致）
    out += bytes([0, 0, 0, 255, 255, 255])
    out += b'\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00'   # loop=0 无限循环

    def _flush(rec):
        dly, x, y, w, h, P, idx, trans, pal_b = rec
        tf = 1 if trans >= 0 else 0
        out.extend((0x21, 0xF9, 0x04, (1 << 2) | tf, dly & 0xFF, (dly >> 8) & 0xFF,
                    trans if trans >= 0 else 0, 0))
        sz = int(math.log2(P)) - 1
        out.append(0x2C)
        out.extend((x & 0xFF, x >> 8, y & 0xFF, y >> 8, w & 0xFF, w >> 8, h & 0xFF, h >> 8, 0x80 | sz))
        out.extend(pal_b)
        mcs = max(2, int(math.log2(P)))
        out.append(mcs)
        out.extend(_state_gif_subblocks(_state_gif_lzw_encode(idx.tobytes(), mcs)))

    pending = None
    prev_raw = None
    displayed = None
    SAMP_MAX = 24000
    for i in range(n):
        fr = rgbs[i]
        if isinstance(fr, Image.Image):
            f = np.asarray(fr if fr.mode == 'RGB' else fr.convert('RGB'), dtype=np.uint8)
        else:
            f = np.asarray(fr, dtype=np.uint8)
        if displayed is None:
            # 首帧：整帧写入（256 色，灰阶/彩色分开量化）
            pal = _state_gif_split_palette(f.reshape(-1, 3), min(int(colors), 256))
            pim = _state_gif_pal_image(pal, 256)
            q = Image.fromarray(f, 'RGB').quantize(
                palette=pim, dither=(Image.FLOYDSTEINBERG if dither is None else dither))
            idx = np.asarray(q, dtype=np.uint8)
            used = int(idx.max()) + 1
            P = 2
            while P < used and P < 256:
                P *= 2
            rgb_pal = _state_gif_rgb_pal(pal, P)
            displayed = rgb_pal[idx]
            pending = (cs[i], 0, 0, W, H, P, idx, -1, rgb_pal.tobytes())
            prev_raw = f
            continue
        # 变化检测：和上一帧原始画面比（≤ 阈值视为没变 → 透明，不动调色板）
        df = np.abs(f.astype(np.int16) - prev_raw.astype(np.int16)).max(axis=2)
        need = df > STATE_GIF_DELTA_THRESH
        prev_raw = f
        cnt = int(need.sum())
        if cnt == 0:
            d0, x0, y0, w0, h0, P0, idx0, t0, pb0 = pending
            pending = (d0 + cs[i], x0, y0, w0, h0, P0, idx0, t0, pb0)
            continue
        pix = f[need]
        samp = pix[::max(1, len(pix) // SAMP_MAX)]
        chosen_P, qpal = cands[-1], None
        for P in cands:
            k = P - 1
            if P == cands[-1]:
                qpal = _state_gif_split_palette(pix if len(pix) <= 60000 else samp, k)
                chosen_P = P
                break
            qp = _state_gif_split_palette(samp, k)
            em, e99 = _state_gif_pal_err(samp, qp, k)
            if em <= e_mean and e99 <= e_p99:
                chosen_P, qpal = P, qp
                break
        P = chosen_P
        if P > 4 and qpal is not None and len(pix) > len(samp):
            qpal = _state_gif_split_palette(pix if len(pix) <= 60000 else samp, P - 1)
        trans = P - 1
        pim = _state_gif_pal_image(qpal, P)
        idx_all = np.array(Image.fromarray(f, 'RGB').quantize(palette=pim, dither=Image.FLOYDSTEINBERG),
                           dtype=np.uint8)
        rgb_pal = _state_gif_rgb_pal(qpal, P)
        # v1.3.38 修复：调色板第 P-1 项是透明索引占位（补的纯黑），量化/抖动会把暗部像素
        # （尤其大面积黑发）映射到 P-1；若直接写入，GIF 解码器会把它当「透明」跳过，
        # 于是这些位置保留上一帧的旧画面（例如解锁时滑过的白色小白条残影）。
        # 这里把这些像素改映射到 0..P-2 里最近的真实颜色，保证变更像素永远不落到透明索引。
        _bad = (idx_all == trans)
        if _bad.any():
            _pok = rgb_pal[:trans].astype(np.int16)
            _bx = f[_bad].astype(np.int16)
            _ni = np.empty(len(_bx), dtype=np.uint8)
            for _s0 in range(0, len(_bx), 16384):
                _seg = _bx[_s0:_s0 + 16384]
                _d = np.abs(_seg[:, None, :] - _pok[None, :, :]).sum(axis=2)
                _ni[_s0:_s0 + 16384] = _d.argmin(axis=1).astype(np.uint8)
            idx_all[_bad] = _ni
        new_disp = rgb_pal[idx_all]
        changed = need & np.any(new_disp != displayed, axis=2)
        if not changed.any():
            d0, x0, y0, w0, h0, P0, idx0, t0, pb0 = pending
            pending = (d0 + cs[i], x0, y0, w0, h0, P0, idx0, t0, pb0)
            continue
        ys, xs = np.nonzero(changed)
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
        sub = idx_all[y0:y1, x0:x1].copy()
        sub[~changed[y0:y1, x0:x1]] = trans
        _flush(pending)
        if stop_over and len(out) > stop_over:
            return None
        pending = (cs[i], x0, y0, x1 - x0, y1 - y0, P, sub, trans, rgb_pal.tobytes())
        displayed = np.where(changed[..., None], new_disp, displayed)
    if pending is not None:
        _flush(pending)
    out.append(0x3B)
    if stop_over and len(out) > stop_over:
        return None
    return bytes(out)


def export_single_state_gif(pkg, dev, out_path, anchor='center', with_ui=True,
                            fps=STATE_GIF_FPS, thumb_h=STATE_GIF_THUMB_H,
                            colors=STATE_GIF_COLORS, progress=None, cancel_event=None,
                            max_bytes=STATE_GIF_MAX_BYTES):
    """导出单机型 GIF（动态照片）：画面只有手机屏幕内容（像真机录屏），没有标题/状态标签/页脚文字。
    循环顺序与「状态动画」完全一致：锁屏 → 上滑解锁（桌面）→ 下滑回锁 → 锁屏 → 全天候 → 回锁。
    - v1.3.37 起用 Gifski 风格编码：逐帧小调色板（灰阶/彩色分开量化）+ 透明增量帧 + bbox 裁剪 +
      小码长 LZW + 精确帧时延（见 _state_gif_encode_bytes）；
    - 体积上限 max_bytes（默认 2 MB，严格不超）——「分辨率优先」：
      ① 有上限且请求帧率 >12 时，直接按约 12 fps 起编；
      ② 超限：按 sqrt(体积比) 一次等比缩分辨率（长边下限 240），压进为止；到下限还超再按比例降帧；
      ③ 压完若预算还没用满，把分辨率按比例涨回一点（从原始帧重采样，尽量吃满预算）；
    - 返回 (实际保存路径, 帧数, 帧率, 时长秒, 说明文字)。"""
    pkg_eff = _single_state_cycle_pkg(pkg)
    dur = float(transition_cycle(pkg_eff)['total'])
    fps = max(4.0, min(30.0, float(fps)))
    try:
        _cap_probe = int(max_bytes or 0)
    except Exception:
        _cap_probe = 0
    if _cap_probe > 0 and fps > STATE_GIF_MAX_FPS_CAP + 0.5:
        fps = STATE_GIF_MAX_FPS_CAP
    n = max(2, int(round(dur * fps)))
    fps_eff = n / dur
    th = int(thumb_h)
    if dev[1] > dev[2]:                     # 横屏（宽 > 高）：把最长边限制在 thumb_h
        th = max(120, int(round(thumb_h * dev[2] / float(dev[1]))))
    tr = ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True, fast=True)
    tw = tr.tw
    # 多线程共用 pkg：先把原图素材解码完，避免线程里重复读同一个 zip
    try:
        for _gl, _st in pkg_eff['groups']:
            for _L in _gl:
                _a = _L['asset']
                if _a not in pkg_eff['orig']:
                    pkg_eff['orig'][_a] = Image.open(
                        io.BytesIO(pkg_eff['z'].read(_a))).convert('RGBA')
    except Exception:
        pass
    nw = max(1, min(4, (os.cpu_count() or 4) - 1, max(1, n // 16)))
    trs = [tr]
    for _ in range(nw - 1):
        trs.append(ThumbRenderer(pkg_eff, dev, pkg['W'], pkg['H'], anchor, with_ui, th,
                                 prefer_orig=True, fast=True))
    _log('GIF导出: 开始 %s dev=%s %dx%d 帧=%d fps=%.2f 时长=%.3fs 线程=%d' % (
        os.path.basename(out_path), dev[0], tw, th, n, fps_eff, dur, nw))

    def _render_idx(i):
        if cancel_event is not None and cancel_event.is_set():
            return None
        return _state_gif_screen_rgb(trs[i % nw].render(TRANS_STATE, dur * i / n))

    rgbs = []
    try:
        if nw <= 1:
            for i in range(n):
                im = _render_idx(i)
                if im is None:
                    raise _ExportCancelled()
                rgbs.append(im)
                if progress:
                    progress(i + 1, n)
        else:
            from concurrent.futures import ThreadPoolExecutor
            _pool = ThreadPoolExecutor(max_workers=nw)
            try:
                _chunk = max(nw * 2, 8)
                for c0 in range(0, n, _chunk):
                    c1 = min(n, c0 + _chunk)
                    chunk_res = list(_pool.map(_render_idx, range(c0, c1)))
                    for k, im in enumerate(chunk_res):
                        if im is None:
                            raise _ExportCancelled()
                        rgbs.append(im)
                        if progress:
                            progress(c0 + k + 1, n)
            finally:
                _pool.shutdown(wait=True)
    except _ExportCancelled:
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        raise
    # 编码 + 体积上限（默认 2 MB）——Gifski 风格编码 + 「分辨率优先」自适应：
    #   超限 → 按 sqrt(体积比) 等比缩分辨率（长边下限 240）→ 到下限还超再按比例降帧；
    #   压完还有预算 → 把分辨率按比例涨回一点（从原始帧重采样，避免二次缩放发糊）；
    #   每轮都在内存里用已渲染帧重编码，不重新渲染。
    cur_rgbs, cur_tw, cur_th = rgbs, tw, th
    cur_n = len(cur_rgbs)
    cur_cols = max(2, min(256, int(colors)))
    data = _state_gif_encode_bytes(cur_rgbs, dur, cur_cols, max_palette=cur_cols)
    cap = int(max_bytes or 0)
    tries = 0
    if cap > 0 and len(data) > cap:
        for _ in range(6):
            tries += 1
            ratio = float(len(data)) / float(cap * 0.93)
            h_new = int(round(cur_th / math.sqrt(max(1.0, ratio))))
            if h_new >= cur_th:
                h_new = cur_th - 1
            if h_new < STATE_GIF_MIN_THUMB_H:
                h_new = STATE_GIF_MIN_THUMB_H
            if h_new >= cur_th:
                break
            w_new = max(1, int(round(cur_tw * h_new / float(cur_th))))
            cur_rgbs = [f.resize((w_new, h_new), Image.LANCZOS) for f in cur_rgbs]
            cur_tw, cur_th = w_new, h_new
            data = _state_gif_encode_bytes(cur_rgbs, dur, cur_cols, max_palette=cur_cols)
            _log('GIF导出: 超体积缩图第 %d 次: %dx%d 帧=%d fps=%.2f 色=%d -> %.2f MB / 上限 %.2f MB' % (
                tries, cur_tw, cur_th, cur_n, cur_n / dur, cur_cols,
                len(data) / 1048576.0, cap / 1048576.0))
            if len(data) <= cap:
                break
        while len(data) > cap and cur_n > 2:
            tries += 1
            ratio = float(len(data)) / float(cap)
            n_new = int(cur_n * (cap / float(len(data))) * 0.92)
            if n_new >= cur_n:
                n_new = cur_n - 1
            n_new = max(2, min(cur_n - 1, n_new))
            cur_rgbs = _state_gif_pick_frames(cur_rgbs, n_new)
            cur_n = n_new
            data = _state_gif_encode_bytes(cur_rgbs, dur, cur_cols, max_palette=cur_cols)
            _log('GIF导出: 超体积降帧第 %d 次: %dx%d 帧=%d fps=%.2f 色=%d -> %.2f MB / 上限 %.2f MB' % (
                tries, cur_tw, cur_th, cur_n, cur_n / dur, cur_cols,
                len(data) / 1048576.0, cap / 1048576.0))
    if cap > 0 and len(data) <= cap:
        for _g in range(2):
            ratio = float(cap) * 0.98 / float(max(1, len(data)))
            if ratio <= 1.04:
                break
            h_up = int(round(cur_th * math.sqrt(ratio)))
            if h_up > th:
                h_up = th
            if h_up <= cur_th:
                break
            w_up = max(1, int(round(tw * h_up / float(th))))
            base_frames = _state_gif_pick_frames(rgbs, cur_n) if cur_n != len(rgbs) else rgbs
            cand = [f.resize((w_up, h_up), Image.LANCZOS) for f in base_frames]
            cand_data = _state_gif_encode_bytes(cand, dur, cur_cols, max_palette=cur_cols)
            if len(cand_data) > cap:
                break
            cur_rgbs, cur_tw, cur_th, data = cand, w_up, h_up, cand_data
            tries += 1
            _log('GIF导出: 预算还够，分辨率涨回 %dx%d 帧=%d fps=%.2f 色=%d -> %.2f MB / 上限 %.2f MB' % (
                cur_tw, cur_th, cur_n, cur_n / dur, cur_cols,
                len(data) / 1048576.0, cap / 1048576.0))
    with open(out_path, 'wb') as f:
        f.write(data)
    fps_out = cur_n / dur
    _log('GIF导出: 完成 %s %dx%d 帧=%d fps=%.2f 色=%d 大小=%.2fMB 重压=%d次' % (
        os.path.basename(out_path), cur_tw, cur_th, cur_n, fps_out, cur_cols,
        len(data) / 1048576.0, tries))
    return out_path, cur_n, fps_out, dur, 'GIF 动态照片（%d 帧，%g fps，%d×%d，%d 色，%.2f MB）' % (
        cur_n, fps_out, cur_tw, cur_th, cur_cols, len(data) / 1048576.0)


def export_single_state_gifs_batch(items, dev, outdir, anchor='center', with_ui=True,
                                   progress=None, fps=STATE_GIF_FPS, thumb_h=STATE_GIF_THUMB_H,
                                   cancel_event=None):
    """批量导出多个壁纸包的单机型 GIF（动态照片）；items 为 [(path, parsed_pkg), ...]。
    progress(file_idx_0based, total_files, base, frame_i, frame_n)。返回 (results, errors)：
    results=[(out_path, base, note)], errors=[(path, msg)]"""
    os.makedirs(outdir, exist_ok=True)
    anim_cn = '动态照片'
    _log('GIF批量导出开始: %d 个文件, dev=%s, outdir=%s, anchor=%s, ui=%s, fps=%s, thumb_h=%s' % (
        len(items), dev[0], outdir, anchor, with_ui, fps, thumb_h))
    results, errors = [], []
    total = max(1, len(items))
    for idx, (path, pkg) in enumerate(items):
        if cancel_event is not None and cancel_event.is_set():
            raise _ExportCancelled()
        base = os.path.splitext(os.path.basename(path))[0]
        prefix = '%s_%s_%s' % (anim_cn, base[:36], _safe_fname(dev[0]))
        out_path = _unique_video_path(outdir, prefix, '.gif')
        _log('GIF批量导出: 开始第 %d/%d 个: %s -> %s' % (idx + 1, total, path, out_path))

        def _prog(i, n, _idx=idx, _base=base):
            if progress:
                progress(_idx, total, _base, i, n)

        try:
            res = export_single_state_gif(
                pkg, dev, out_path, anchor, with_ui, fps=fps, thumb_h=thumb_h,
                progress=_prog, cancel_event=cancel_event)
        except _ExportCancelled:
            raise
        except Exception as e:
            _log('GIF批量导出: 第 %d 个失败: %s: %s' % (idx + 1, type(e).__name__, e))
            errors.append((path, str(e)))
        else:
            _log('GIF批量导出: 第 %d 个成功: %s' % (idx + 1, res[0]))
            results.append((res[0], base, res[4]))
    _log('GIF批量导出结束: 成功 %d 个, 失败 %d 个' % (len(results), len(errors)))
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
        try:
            return _decrypt_data(False)
        except zlib.error:
            # 密码校验虽然通过，但解出来的内容解压失败：按「密码不对 / 文件损坏」处理，给出可读提示并允许重输
            raise TendiexPasswordError('密码不正确或文件已损坏')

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


def _caml_mat_mul(m1, m2):
    """2D 仿射矩阵乘法：先应用 m2，再应用 m1。m=(a,b,c,d,tx,ty)。
    (x,y) -> (a*x + c*y + tx, b*x + d*y + ty)"""
    a1, b1, c1, d1, tx1, ty1 = m1
    a2, b2, c2, d2, tx2, ty2 = m2
    return (a1 * a2 + c1 * b2,
            b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2,
            b1 * c2 + d1 * d2,
            a1 * tx2 + c1 * ty2 + tx1,
            b1 * tx2 + d1 * ty2 + ty1)


def _caml_mat_apply(m, x, y):
    a, b, c, d, tx, ty = m
    return (a * x + c * y + tx, b * x + d * y + ty)


_CAML_FONT_CACHE = {}


def _load_caml_font(px, name=''):
    key = (int(round(px)), str(name or ''))
    f = _CAML_FONT_CACHE.get(key)
    if f is not None:
        return f
    px = max(4, int(round(px)))
    cands = []
    low = str(name or '').lower()
    if 'bold' in low:
        cands += ['C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf',
                  '/System/Library/Fonts/Supplemental/Arial Bold.ttf']
    if 'mono' in low:
        cands += ['C:/Windows/Fonts/consola.ttf', '/System/Library/Fonts/Menlo.ttc']
    cands += ['C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf',
              'C:/Windows/Fonts/msyh.ttc',
              '/System/Library/Fonts/SFNS.ttf', '/System/Library/Fonts/Helvetica.ttc',
              '/System/Library/Fonts/Supplemental/Arial.ttf',
              '/System/Library/Fonts/PingFang.ttc', '/Library/Fonts/Arial.ttf']
    for p in cands:
        try:
            if os.path.exists(p):
                f = ImageFont.truetype(p, px)
                break
        except Exception:
            continue
    if f is None:
        try:
            f = ImageFont.load_default()
        except Exception:
            f = None
    _CAML_FONT_CACHE[key] = f
    return f


def _caml_vector_image(L):
    """把 CAPlayground 纯 CALayer 矢量层（backgroundColor/圆角/文本）栅格化为 RGBA 素材。"""
    w = max(1.0, float(L.get('w', 1.0)))
    h = max(1.0, float(L.get('h', 1.0)))
    mx = max(w, h)
    sf = 3.0 if mx <= 400 else (2.0 if mx <= 800 else (1.6 if mx <= 1600 else 1.0))
    sf = max(0.4, min(sf, 1600.0 / mx))
    iw, ih = max(1, int(round(w * sf))), max(1, int(round(h * sf)))
    im = Image.new('RGBA', (iw, ih), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    fill = L.get('fill')
    if fill is not None:
        rad = max(0.0, float(L.get('radius', 0) or 0) * sf)
        rad = min(rad, min(iw, ih) / 2.0)
        if rad > 0.5:
            dr.rounded_rectangle([0, 0, iw - 1, ih - 1], radius=rad, fill=tuple(fill) + (255,))
        else:
            dr.rectangle([0, 0, iw - 1, ih - 1], fill=tuple(fill) + (255,))
    txt = L.get('text')
    if txt:
        txt = str(txt)
        tc = L.get('text_color') or (255, 255, 255)
        fs = float(L.get('font_size') or max(8.0, h * 0.5)) * sf
        font = _load_caml_font(fs, L.get('font_name', ''))
        if font is not None:
            try:
                al = L.get('text_align') or 'center'
                if al == 'left':
                    dr.text((max(1, int(iw * 0.04)), ih // 2), txt, font=font,
                            fill=tuple(tc) + (255,), anchor='lm')
                else:
                    dr.text((iw // 2, ih // 2), txt, font=font,
                            fill=tuple(tc) + (255,), anchor='mm')
            except Exception:
                try:
                    dr.text((2, max(0, (ih - int(fs)) // 2)), txt, font=font,
                            fill=tuple(tc) + (255,))
                except Exception:
                    pass
    return im


def _materialize_caml_vectors(pkg):
    """给无位图素材的矢量/文字层生成内存素材并写入 pkg['orig']（不碰 zip）。"""
    n = 0
    for layers, _ in pkg.get('groups', []):
        for L in layers:
            if L.get('asset'):
                continue
            if L.get('fill') is None and not L.get('text'):
                continue
            try:
                im = _caml_vector_image(L)
            except Exception:
                continue
            key = '__camlvec__%d_%s' % (n, L.get('id', '') or 'x')
            n += 1
            pkg.setdefault('orig', {})[key] = im
            L['asset'] = key


# ================================================================ v1.3.16 全量 CAPlayground / PosterKit 结构解析
# 从 CAPlayground 开源仓库的 serializeLayer.ts / serializeCAML.ts 对照全网真实壁纸包补充：
#   - 所有图层类型：CALayer / CATextLayer / CAGradientLayer / CATransformLayer / CAReplicatorLayer /
#     CAEmitterLayer(+CAEmitterCell) / CABackdropLayer(liquidGlass) / CASDFLayer / CASDFElementLayer
#   - 目录布局：background/floating/foreground 分文件与单文件 wallpaper.ca（含 BACKGROUND/FLOATING 子树）
#   - 状态/属性组：LKStateSetValue(final=false 关键帧忽略)、CGPoint/CGColor/string/nil、style/wallpaperPropertyGroups
#   - 动画：关键帧 keyTimes/calculationMode、CGPoint/CGColor/string/CGImage(contents 视频帧)、backgroundColor/colors
#   - 滤镜/混合/裁剪/边框/圆角/文本换行/Replicator/Emitter/3D 旋转/真实 4x4 矩阵链

_CAML2_LAYER_TAGS = ('CALayer', 'CATextLayer', 'CAGradientLayer', 'CATransformLayer',
                     'CAReplicatorLayer', 'CAEmitterLayer', 'CABackdropLayer',
                     'CASDFLayer', 'CASDFElementLayer')

def _c2_is_layer_tag(tag):
    """v1.3.17: 接受任意 *Layer 标签；未知 CA 子类按通用 CALayer 解析，避免新结构被白名单丢弃。"""
    t = str(tag or '').split('}')[-1]
    return bool(t) and (t in _CAML2_LAYER_TAGS or t.endswith('Layer'))

def _c2_tag(e):
    return e.tag.split('}')[-1]

def _c2_f(x, default=0.0):
    try:
        return float(x)
    except Exception:
        return default

def _c2_bool(x):
    return str(x).strip().lower() in ('1', 'true', 'yes', 'y')

def _c2_parse_color(txt, default_a=255):
    """解析 'r g b' / 'r g b a' / '#rrggbb' / ('r g b a')，返回 (r,g,b,a)。"""
    if txt is None:
        return None
    if isinstance(txt, (tuple, list)):
        p = [float(v) for v in txt]
        if len(p) >= 4:
            mult = 255.0 if max(p[:4]) <= 1.001 else 1.0
            return tuple(max(0, min(255, int(round(v * mult)))) for v in p[:4])
        if len(p) >= 3:
            mult = 255.0 if max(p[:3]) <= 1.001 else 1.0
            return (max(0, min(255, int(round(p[0] * mult)))),
                    max(0, min(255, int(round(p[1] * mult)))),
                    max(0, min(255, int(round(p[2] * mult)))), default_a)
        return None
    s = str(txt).strip()
    if not s:
        return None
    if s.startswith('#'):
        h = s[1:]
        try:
            if len(h) == 6:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), default_a)
            if len(h) == 8:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
        except Exception:
            return None
    try:
        toks = s.replace(',', ' ').split()
        p = [float(v) for v in toks]
        if len(p) >= 3:
            # CAML 的 CGColor 使用扩展 sRGB 浮点（允许负值或 >1，如 HDR/鲜艳色），
            # 不能因为某个分量 >1 就误判成 0-255 整数色。
            _is_float_tok = any(('.' in tk or 'e' in tk.lower()) for tk in toks[:3])
            _has_ext = any((v < 0.0 or v > 1.001) for v in p[:3])
            _norm = (max(p[:3]) <= 1.001 and min(p[:3]) >= 0.0) or _is_float_tok or (_has_ext and max(abs(v) for v in p[:3]) <= 4.0)
            mult = 255.0 if _norm else 1.0
            a = default_a
            if len(p) >= 4:
                if _norm:
                    a = int(round(max(0.0, min(1.0, p[3])) * 255.0))
                else:
                    a = int(round(max(0.0, min(255.0, p[3]))))
            return (max(0, min(255, int(round(p[0] * mult)))),
                    max(0, min(255, int(round(p[1] * mult)))),
                    max(0, min(255, int(round(p[2] * mult)))), a)
    except Exception:
        pass
    return None

def _c2_parse_scale_transform(tr):
    """解析字符串 transform / instanceTransform，返回 (sx, sy, rz, rx, ry)。"""
    sx = sy = 1.0
    rz = rx = ry = 0.0
    s = tr or ''
    m = re.search(r'scale\s*\(\s*([-+]?[0-9.eE]+)(?:\s*,\s*([-+]?[0-9.eE]+))?', s)
    if m:
        try:
            sx = float(m.group(1))
            sy = float(m.group(2)) if m.group(2) is not None else sx
        except Exception:
            sx = sy = 1.0
    for mm in re.finditer(r'rotate\s*\(\s*([-+]?[0-9.eE]+)\s*(deg|rad)?\s*(?:,\s*([-+]?[0-9.eE]+)\s*,\s*([-+]?[0-9.eE]+)\s*,\s*([-+]?[0-9.eE]+))?', s):
        try:
            ang = float(mm.group(1))
            if (mm.group(2) or 'deg') == 'deg':
                ang = math.radians(ang)
            axis = None
            if mm.group(3) is not None:
                ax, ay, az = float(mm.group(3) or 0), float(mm.group(4) or 0), float(mm.group(5) or 0)
                if abs(ax - 1) < 1e-3 and abs(ay) < 1e-3 and abs(az) < 1e-3:
                    axis = 'x'
                elif abs(ay - 1) < 1e-3 and abs(ax) < 1e-3 and abs(az) < 1e-3:
                    axis = 'y'
                elif abs(az - 1) < 1e-3 and abs(ax) < 1e-3 and abs(ay) < 1e-3:
                    axis = 'z'
            if axis == 'x':
                rx += ang
            elif axis == 'y':
                ry += ang
            elif axis == 'z' or axis is None:
                rz += ang
        except Exception:
            pass
    return sx, sy, rz, rx, ry

def _c2_parse_transform(el):
    attrs = el.attrib
    tr = attrs.get('transform', '')
    sx, sy, rz, rx, ry = _c2_parse_scale_transform(tr)
    # CAPlayground 同时写出 transform.rotation.*（弧度），优先使用
    if 'transform.rotation.z' in attrs:
        rz = _c2_f(attrs.get('transform.rotation.z'), rz)
    if 'transform.rotation.x' in attrs:
        rx = _c2_f(attrs.get('transform.rotation.x'), rx)
    if 'transform.rotation.y' in attrs:
        ry = _c2_f(attrs.get('transform.rotation.y'), ry)
    if 'transform.scale.xy' in attrs:
        sx = sy = _c2_f(attrs.get('transform.scale.xy'), 1.0)
    elif 'transform.scale' in attrs:
        sx = sy = _c2_f(attrs.get('transform.scale'), 1.0)
    return sx, sy, rz, rx, ry

def _c2_parse_anim(a):
    """解析一个 <animation>：返回兼容旧 _eval_anim 的 dict，额外支持 keyTimes/离散/颜色/帧。"""
    kp = a.attrib.get('keyPath', '')
    vals = []
    vals_el = None
    for ch in a:
        if _c2_tag(ch) == 'values':
            vals_el = ch
            break
    if vals_el is not None:
        for v in vals_el:
            vt = _c2_tag(v)
            try:
                if vt == 'CGPoint':
                    p = [float(x) for x in v.attrib.get('value', '0 0').replace(',', ' ').split()]
                    vals.append((p[0], p[1]) if len(p) >= 2 else (0.0, 0.0))
                elif vt == 'CGSize':
                    p = [float(x) for x in v.attrib.get('value', '0 0').replace(',', ' ').split()]
                    vals.append((p[0], p[1]) if len(p) >= 2 else (0.0, 0.0))
                elif vt in ('CGColor', 'NSColor'):
                    vals.append(_c2_parse_color(v.attrib.get('value', '')) or (0, 0, 0, 255))
                elif vt == 'CGImage':
                    vals.append(v.attrib.get('src', ''))
                elif vt in ('real', 'integer', 'float', 'double'):
                    vals.append(float(v.attrib.get('value', '0')))
                elif vt == 'string':
                    vals.append(v.attrib.get('value', ''))
                elif vt == 'boolean':
                    vals.append(1.0 if _c2_bool(v.attrib.get('value', '0')) else 0.0)
                elif vt == 'colors':
                    cols = []
                    for cc in v:
                        if _c2_tag(cc) in ('CGColor', 'NSColor'):
                            cols.append(_c2_parse_color(cc.attrib.get('value', '')) or (0, 0, 0, 255))
                    vals.append(tuple(cols))
                else:
                    if 'value' in v.attrib:
                        try:
                            vals.append(float(v.attrib['value']))
                        except Exception:
                            vals.append(v.attrib['value'])
            except Exception:
                pass
    if not vals:
        return None
    dur = _c2_f(a.attrib.get('duration', '0'), 0.0)
    spd = _c2_f(a.attrib.get('speed', '1'), 1.0)
    if dur <= 0 or abs(spd) < 1e-9:
        return None
    auto = _c2_bool(a.attrib.get('autoreverses', '0'))
    rep = str(a.attrib.get('repeatCount', '')).lower()
    repdur = str(a.attrib.get('repeatDuration', '')).lower()
    rep_inf = rep in ('inf', 'infinity') or repdur in ('inf', 'infinity')
    if not rep_inf:
        try:
            rep_inf = float(rep) > 1e8
        except Exception:
            pass
    mode = a.attrib.get('calculationMode') or a.attrib.get('calcMode') or 'linear'
    kt = []
    for ch in a:
        if _c2_tag(ch) == 'keyTimes':
            for tv in ch:
                try:
                    kt.append(float(tv.attrib.get('value', '0')))
                except Exception:
                    pass
    if kt:
        if max(kt) > 1.5:
            # 有些包写的是秒数而非 0..1
            kt = [x / max(1e-6, kt[-1]) for x in kt]
    return dict(kp=kp, vals=vals, duration=dur, speed=spd, auto=auto, rep_inf=rep_inf,
                key_times=kt, mode=(mode or 'linear').lower(),
                begin=_c2_f(a.attrib.get('beginTime', '0'), 0.0),
                offset=_c2_f(a.attrib.get('timeOffset', '0'), 0.0),
                fill=str(a.attrib.get('fillMode', '')).lower())

def _c2_parse_anims(el):
    out = []
    for ch in el:
        if _c2_tag(ch) != 'animations':
            continue
        for a in ch:
            # v1.3.21: 老版 Xcode/CAPlayground 导出的动画有时是 <p key="animation-1" type="CAKeyframeAnimation">，
            # 与 <animation> 字段一致（DVDcolor 的 position.x / colorAdd 动画全是 <p>）。
            if _c2_tag(a) not in ('animation', 'p'):
                continue
            an = _c2_parse_anim(a)
            if an is not None:
                out.append(an)
    return out

def _c2_parse_filters(el):
    filters = []
    for ch in el:
        ct = _c2_tag(ch)
        if ct not in ('filters', 'filter'):
            continue
        for f in ch:
            ft = _c2_tag(f)
            if ft not in ('CAFilter', 'CIFilter'):
                continue
            if not _c2_bool(f.attrib.get('enabled', 'true')):
                continue
            name = f.attrib.get('filter', '') or f.attrib.get('name', '')
            d = dict(type=name, name=f.attrib.get('name', name))
            for k, v in f.attrib.items():
                if k.startswith('input'):
                    try:
                        d[k] = float(v)
                    except Exception:
                        d[k] = v
            for sub in f.iter():
                st = _c2_tag(sub)
                if st in ('inputIntensity', 'inputRadius', 'inputAmount', 'inputAngle', 'inputSaturation', 'inputContrast'):
                    try:
                        d[st] = float(sub.attrib.get('value', '0'))
                    except Exception:
                        pass
                elif st in ('inputColor', 'inputColor0', 'inputColor1'):
                    _rawc = sub.attrib.get('value', '')
                    try:
                        _vals = [float(x) for x in _rawc.replace(',', ' ').split()[:3]]
                        if len(_vals) == 3:
                            d[st] = tuple(_vals)
                            d[st + 'Opacity'] = _c2_f(sub.attrib.get('opacity', '1'), 1.0)
                    except Exception:
                        pass
            if 'filter' not in str(d.get('type', '')) and d.get('type') == 'displacementMap':
                pass
            filters.append(d)
    return filters

def _c2_parse_state_value(sv):
    """返回 (has_value, value)"""
    for v in sv:
        if _c2_tag(v) != 'value':
            continue
        typ = v.attrib.get('type', '')
        raw = v.attrib.get('value', '')
        if typ == 'CGPoint':
            p = [float(x) for x in raw.replace(',', ' ').split()]
            return True, (p[0], p[1]) if len(p) >= 2 else None
        if typ in ('CGColor', 'NSColor'):
            return True, _c2_parse_color(raw)
        if typ == 'string':
            return True, raw
        if typ in ('integer', 'real', 'float', 'double', 'CGFloat'):
            try:
                return True, float(raw)
            except Exception:
                return True, None
        if typ == 'boolean':
            return True, (1.0 if _c2_bool(raw) else 0.0)
        if raw != '':
            try:
                return True, float(raw)
            except Exception:
                return True, raw
        return True, None
    return False, None

def _c2_parse_emitter(el):
    a = el.attrib
    def _pt(s, default=(0.0, 0.0)):
        try:
            p = [float(v) for v in str(s).replace(',', ' ').split()]
            return (p[0], p[1]) if len(p) >= 2 else default
        except Exception:
            return default
    def _parse_cell(c):
        ca = c.attrib
        cell = dict(name=ca.get('name', ''), src=None,
                    birth_rate=_c2_f(ca.get('birthRate', '6'), 6.0),
                    lifetime=_c2_f(ca.get('lifetime', '1'), 1.0),
                    lifetime_range=_c2_f(ca.get('lifetimeRange', '0')),
                    velocity=_c2_f(ca.get('velocity', '0')),
                    velocity_range=_c2_f(ca.get('velocityRange', '0')),
                    emission_range=_c2_f(ca.get('emissionRange', '0')),
                    emission_longitude=_c2_f(ca.get('emissionLongitude', '0')),
                    emission_latitude=_c2_f(ca.get('emissionLatitude', '0')),
                    spin=_c2_f(ca.get('spin', '0')),
                    spin_range=_c2_f(ca.get('spinRange', '0')),
                    scale=_c2_f(ca.get('scale', '1'), 1.0),
                    scale_range=_c2_f(ca.get('scaleRange', '0')),
                    scale_speed=_c2_f(ca.get('scaleSpeed', '0')),
                    alpha_range=_c2_f(ca.get('alphaRange', '0')),
                    alpha_speed=_c2_f(ca.get('alphaSpeed', '0')),
                    x_accel=_c2_f(ca.get('xAcceleration', '0')),
                    y_accel=_c2_f(ca.get('yAcceleration', '0')),
                    z_accel=_c2_f(ca.get('zAcceleration', '0')),
                    color=_c2_parse_color(ca.get('color')) or (255, 255, 255, 255),
                    red_range=_c2_f(ca.get('redRange', '0')),
                    green_range=_c2_f(ca.get('greenRange', '0')),
                    blue_range=_c2_f(ca.get('blueRange', '0')),
                    alpha_range2=_c2_f(ca.get('alphaRange', '0')),
                    contents_scale=_c2_f(ca.get('contentsScale', '1'), 1.0),
                    enabled=_c2_bool(ca.get('enabled', '1')),
                    orientation_range=_c2_f(ca.get('orientationRange', '0')),
                    rotation_range=_c2_f(ca.get('rotationRange', ca.get('orientationRange', '0'))),
                    red_speed=_c2_f(ca.get('redSpeed', '0'), 0.0),
                    green_speed=_c2_f(ca.get('greenSpeed', '0'), 0.0),
                    blue_speed=_c2_f(ca.get('blueSpeed', '0'), 0.0),
                    particle_type=ca.get('particleType', 'sprite'), sub_cells=[])
        for sub in c:
            st = _c2_tag(sub)
            if st == 'contents':
                if sub.attrib.get('src'):
                    cell['src'] = sub.attrib.get('src')
                else:
                    for g in sub:
                        if _c2_tag(g) == 'CGImage':
                            cell['src'] = g.attrib.get('src')
            elif st == 'color':
                col = _c2_parse_color(sub.attrib.get('value', ''))
                if col:
                    cell['color'] = col
            elif st == 'emitterBehaviors':
                # v1.3.21: CAEmitterBehavior(colorOverLife) 颜色渐变曲线
                for bh in sub:
                    if _c2_tag(bh) != 'CAEmitterBehavior':
                        continue
                    bname = str(bh.attrib.get('behavior') or bh.attrib.get('name') or '')
                    if bname != 'colorOverLife':
                        continue
                    locs = []; cols = []
                    for bsub in bh:
                        bt = _c2_tag(bsub)
                        if bt == 'locations':
                            for it in bsub:
                                try:
                                    locs.append(float(it.attrib.get('value', '0')))
                                except Exception:
                                    locs.append(0.0)
                        elif bt == 'colors':
                            for it in bsub:
                                try:
                                    vals = [float(v) for v in str(it.attrib.get('value', '')).replace(',', ' ').split()]
                                    if len(vals) >= 3:
                                        opac = float(it.attrib.get('opacity', '1'))
                                        cols.append((vals[0], vals[1], vals[2], vals[3] if len(vals) >= 4 else opac))
                                except Exception:
                                    pass
                    if cols:
                        if not locs:
                            locs = [k / float(max(1, len(cols) - 1)) for k in range(len(cols))]
                        cell['color_over_life'] = dict(locs=locs, colors=cols)
            elif st == 'emitterCells':
                # v1.3.21: 嵌套 emitterCells（如 i_am_in 的 Spawner→Trail）
                for gc in sub:
                    if _c2_tag(gc) == 'CAEmitterCell':
                        cell['sub_cells'].append(_parse_cell(gc))
        return cell
    em = dict(position=_pt(a.get('emitterPosition', '0 0')),
              size=_pt(a.get('emitterSize', '0 0')),
              shape=a.get('emitterShape', 'point'),
              mode=a.get('emitterMode', 'volume'),
              render=a.get('renderMode', 'unordered'),
              birth_rate=_c2_f(a.get('birthRate', '1'), 1.0),
              lifetime=_c2_f(a.get('lifetime', '1'), 1.0),
              velocity=_c2_f(a.get('velocity', '1'), 1.0),
              spin=_c2_f(a.get('spin', '1'), 1.0),
              scale=_c2_f(a.get('scale', '1'), 1.0),
              cells=[])
    for ch in el:
        if _c2_tag(ch) != 'emitterCells':
            continue
        for c in ch:
            if _c2_tag(c) == 'CAEmitterCell':
                em['cells'].append(_parse_cell(c))
    return em

def _c2_parse_path_data(s):
    """解析 CAML CAShapeLayer path（数字在前、命令字母在后的 CoreGraphics 风格）。
    返回命令列表 + bbox：('M',x,y) ('L',x,y) ('C',c1x,c1y,c2x,c2y,x,y) ('Z',)"""
    if not s:
        return [], None
    toks = str(s).replace(',', ' ').split()
    cmds = []
    nums = []
    minx = miny = 1e30
    maxx = maxy = -1e30
    def _upd(x, y):
        nonlocal minx, miny, maxx, maxy
        if x < minx: minx = x
        if x > maxx: maxx = x
        if y < miny: miny = y
        if y > maxy: maxy = y
    for tk in toks:
        try:
            nums.append(float(tk))
            continue
        except Exception:
            pass
        c = tk.lower()
        if c == 'm':
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                _upd(x, y)
                cmds.append(('M' if i == 0 else 'L', x, y))
        elif c == 'l':
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                _upd(x, y)
                cmds.append(('L', x, y))
        elif c == 'c':
            for i in range(0, len(nums) - 5, 6):
                x1, y1, x2, y2, x, y = nums[i:i + 6]
                _upd(x1, y1); _upd(x2, y2); _upd(x, y)
                cmds.append(('C', x1, y1, x2, y2, x, y))
        elif c == 'h':
            cmds.append(('Z',))
        # q/s/t 等少见命令忽略
        nums = []
    if not cmds or maxx < minx:
        return [], None
    return cmds, (minx, miny, maxx, maxy)

def _c2_path_shift(cmds, dx, dy):
    out = []
    for c in cmds:
        if c[0] == 'Z':
            out.append(c)
        elif c[0] in ('M', 'L'):
            out.append((c[0], c[1] - dx, c[2] - dy))
        elif c[0] == 'C':
            out.append(('C', c[1] - dx, c[2] - dy, c[3] - dx, c[4] - dy, c[5] - dx, c[6] - dy))
    return out

def _c2_path_flatten(cmds, steps=14):
    """把命令列表展平成若干子路径点列（纹理局部坐标）。"""
    subs = []
    cur = []
    pen = (0.0, 0.0)
    start = (0.0, 0.0)
    for c in cmds:
        op = c[0]
        if op == 'M':
            if cur:
                subs.append(cur)
            pen = (c[1], c[2]); start = pen; cur = [pen]
        elif op == 'L':
            pen = (c[1], c[2]); cur.append(pen)
        elif op == 'C':
            x0, y0 = pen
            x1, y1, x2, y2, x3, y3 = c[1:7]
            for k in range(1, steps + 1):
                u = k / float(steps)
                v = 1.0 - u
                x = v*v*v*x0 + 3*v*v*u*x1 + 3*v*u*u*x2 + u*u*u*x3
                y = v*v*v*y0 + 3*v*v*u*y1 + 3*v*u*u*y2 + u*u*u*y3
                cur.append((x, y))
            pen = (x3, y3)
        elif op == 'Z':
            if cur:
                if cur[0] != cur[-1]:
                    cur.append(cur[0])
                subs.append(cur)
                cur = []
            pen = start
    if cur:
        subs.append(cur)
    return subs

def _c2_parse_node(el, parent, view, prefix, ctx):
    a = el.attrib
    etype = _c2_tag(el)
    if not _c2_is_layer_tag(etype):
        return None
    sid_raw = a.get('id') or ('__anon_%d' % ctx['anon'])
    ctx['anon'] += 1
    sid = prefix + ':' + sid_raw
    name = a.get('name', '')
    try:
        bv = [float(v) for v in a.get('bounds', '0 0 0 0').replace(',', ' ').split()]
    except Exception:
        bv = [0.0, 0.0, 0.0, 0.0]
    if len(bv) >= 4:
        bx, by, bw, bh = bv[0], bv[1], bv[2], bv[3]
    elif len(bv) == 2:
        bx, by, bw, bh = 0.0, 0.0, bv[0], bv[1]
    else:
        bx = by = 0.0
        bw = bh = 1.0
    if bw < 0:
        bx += bw; bw = -bw
    if bh < 0:
        by += bh; bh = -bh
    try:
        pv = [float(v) for v in a.get('position', '0 0').replace(',', ' ').split()]
        px, py = (pv[0], pv[1]) if len(pv) >= 2 else (0.0, 0.0)
    except Exception:
        px = py = 0.0
    try:
        av = [float(v) for v in a.get('anchorPoint', '0.5 0.5').replace(',', ' ').split()]
        ax, ay = (av[0], av[1]) if len(av) >= 2 else (0.5, 0.5)
    except Exception:
        ax = ay = 0.5
    sx, sy, rz, rx, ry = _c2_parse_transform(el)
    tx0 = _c2_f(a.get('transform.translation.x', '0'), 0.0)
    ty0 = _c2_f(a.get('transform.translation.y', '0'), 0.0)
    tz0 = _c2_f(a.get('transform.translation.z', '0'), 0.0)
    fill = _c2_parse_color(a.get('backgroundColor'))
    fill_a = 1.0
    shape_path = None
    shape_bbox = None
    shape_stroke = None
    shape_lw = 0.0
    if etype == 'CAShapeLayer':
        _fc = a.get('fillColor')
        if _fc:
            _cf = _c2_parse_color(_fc)
            if _cf:
                fill = _cf
        _sc = a.get('strokeColor')
        if _sc:
            shape_stroke = _c2_parse_color(_sc)
            # strokeColor 属性的 opacity 可另带 opacity 属性
            _sop = a.get('strokeOpacity')
            if shape_stroke and _sop:
                shape_stroke = (shape_stroke[0], shape_stroke[1], shape_stroke[2], int(round(_c2_f(_sop, 1.0) * 255)))
        shape_lw = _c2_f(a.get('lineWidth', '0'), 0.0)
        _pa = a.get('path')
        if _pa:
            shape_path, shape_bbox = _c2_parse_path_data(_pa)
    text = None
    text_color = None
    font_size = 0.0
    font_name = ''
    src = None
    gradient = None
    contents_mul = None
    is_liquid = (a.get('caplayKind') == 'liquidGlass')
    video = None
    if etype == 'CATextLayer':
        for ch in el:
            ct = _c2_tag(ch)
            if ct == 'string':
                text = ch.attrib.get('value', '')
            elif ct == 'font':
                font_name = ch.attrib.get('value', '') or ch.attrib.get('name', '')
        text_color = _c2_parse_color(a.get('foregroundColor')) or _c2_parse_color(a.get('textColor'))
        font_size = _c2_f(a.get('fontSize', '0'), 0.0)
    elif etype == 'CAGradientLayer':
        gcols = []
        gtype = 'axial'
        for ch in el:
            ct = _c2_tag(ch)
            if ct == 'colors':
                for cc in ch:
                    if _c2_tag(cc) in ('CGColor', 'NSColor'):
                        c = _c2_parse_color(cc.attrib.get('value', ''), default_a=int(round(_c2_f(cc.attrib.get('opacity', '1'), 1.0) * 255)))
                        if c:
                            gcols.append(c)
            elif ct == 'type':
                gtype = ch.attrib.get('value', 'axial')
        def _gp(k, dflt):
            try:
                p = [float(v) for v in a.get(k, dflt).replace(',', ' ').split()]
                return (p[0], p[1]) if len(p) >= 2 else tuple(float(x) for x in dflt.split())
            except Exception:
                return tuple(float(x) for x in dflt.split())
        gradient = dict(type=gtype, colors=gcols,
                        start_point=_gp('startPoint', '0.5 0'), end_point=_gp('endPoint', '0.5 1'))
        if a.get('startPoint') is None:
            gradient['start_point'] = (0.5, 0.0)
        if a.get('endPoint') is None:
            gradient['end_point'] = (0.5, 1.0)

    for ch in el:
        ct = _c2_tag(ch)
        if ct == 'contents':
            if ch.attrib.get('src'):
                src = ch.attrib.get('src')
            else:
                for g in ch:
                    if _c2_tag(g) == 'CGImage':
                        src = g.attrib.get('src')
        elif ct == 'backgroundColor' and etype != 'CAShapeLayer':
            op = _c2_f(ch.attrib.get('opacity', '1'), 1.0)
            fill_a = max(0.0, min(1.0, op))
            if ch.attrib.get('value'):
                c = _c2_parse_color(ch.attrib['value'])
                if c:
                    fill = (c[0], c[1], c[2], int(round(fill_a * 255)))
                else:
                    fill = None
            elif op <= 0.001:
                fill = None
        elif ct == 'contentsMultiplyColor':
            # v1.3.23: CALayer.contentsMultiplyColor — 只作用于图层图片内容（不是 backgroundColor）。
            # Nugget 模板用 value="1 1 1" + opacity<1 把 Snoopy 的亮蓝/亮黄背景压暗成深蓝/暖黄。
            try:
                _mv = [float(v) for v in ch.attrib.get('value', '1 1 1').replace(',', ' ').split()]
                if len(_mv) >= 3:
                    _mo = max(0.0, min(1.0, _c2_f(ch.attrib.get('opacity', '1'), 1.0)))
                    contents_mul = (_mv[0], _mv[1], _mv[2], _mo)
            except Exception:
                contents_mul = None
        elif ct == 'borderColor':
            c = _c2_parse_color(ch.attrib.get('value', ''))
            if c:
                a_border = c
        elif ct == 'string' and text is None:
            text = ch.attrib.get('value', '')

    corner = _c2_f(a.get('cornerRadius', '0'), 0.0)
    border_w = _c2_f(a.get('borderWidth', '0'), 0.0)
    border_col = _c2_parse_color(a.get('borderColor'))
    if etype == 'CAShapeLayer' and shape_stroke is not None:
        border_col = shape_stroke
        if shape_lw > 0:
            border_w = shape_lw
    if border_col is None:
        for ch in el:
            if _c2_tag(ch) == 'borderColor':
                border_col = _c2_parse_color(ch.attrib.get('value', ''))
                if border_col:
                    break
            elif etype == 'CAShapeLayer' and _c2_tag(ch) == 'strokeColor':
                border_col = _c2_parse_color(ch.attrib.get('value', ''))
                if border_col:
                    break
            elif etype == 'CAShapeLayer' and _c2_tag(ch) == 'fillColor':
                _cf2 = _c2_parse_color(ch.attrib.get('value', ''))
                _fop = _c2_f(ch.attrib.get('opacity', '1'), 1.0)
                if _fop <= 0.001:
                    fill = None
                elif _cf2:
                    fill = (_cf2[0], _cf2[1], _cf2[2], int(round(_cf2[3] * max(0.0, min(1.0, _fop)))))
    # 子元素 fillColor 也可能以 opacity=0 覆盖属性 fillColor
    _has_fc_child = False
    if etype == 'CAShapeLayer':
        for ch in el:
            if _c2_tag(ch) == 'fillColor':
                _has_fc_child = True
                _fop2 = _c2_f(ch.attrib.get('opacity', '1'), 1.0)
                if _fop2 <= 0.001:
                    fill = None
                elif ch.attrib.get('value'):
                    _cf3 = _c2_parse_color(ch.attrib.get('value', ''))
                    if _cf3:
                        fill = (_cf3[0], _cf3[1], _cf3[2], int(round(_cf3[3] * max(0.0, min(1.0, _fop2)))))
        # v1.3.25: CoreAnimation CAShapeLayer 未指定 fillColor 时默认填充不透明黑色。
        # Lil_Uzi 的 void 层就是无 fillColor 的模糊黑色矩形（锁屏移到屏外、解锁/睡眠时压暗画面），
        # 之前当成透明纹理丢掉，导致睡眠态没变化、且每帧白算一次大图高斯模糊。
        if (not _has_fc_child and not a.get('fillColor') and a.get('backgroundColor') is None
                and shape_path):
            fill = (0, 0, 0, 255)
    if etype == 'CAShapeLayer' and shape_path and shape_bbox:
        # v1.3.21: 矢量路径可能出现 bounds 之外；把 bounds 扩到并集并同步调整 anchorPoint，保持原参考点不变
        _x0, _y0, _x1, _y1 = shape_bbox
        _ubx, _uby = min(bx, _x0), min(by, _y0)
        _ubw, _ubh = max(bx + bw, _x1) - _ubx, max(by + bh, _y1) - _uby
        if _ubw < 1e-3: _ubw = 1e-3
        if _ubh < 1e-3: _ubh = 1e-3
        if abs(_ubx - bx) > 1e-6 or abs(_uby - by) > 1e-6 or abs(_ubw - bw) > 1e-6 or abs(_ubh - bh) > 1e-6:
            _refx, _refy = bx + ax * bw, by + ay * bh
            ax = (_refx - _ubx) / _ubw
            ay = (_refy - _uby) / _ubh
            bx, by, bw, bh = _ubx, _uby, _ubw, _ubh
        # 路径转成相对最终 bounds 坐标，供纹理栅格化
        shape_path = _c2_path_shift(shape_path, bx, by)

    # 滤镜 / 混合
    filters = _c2_parse_filters(el)
    blend = None
    for ch in el:
        if _c2_tag(ch) == 'compositingFilter':
            blend = ch.attrib.get('filter') or None
            filters = [f for f in filters if f.get('type') != 'displacementMap']
            break
    if is_liquid:
        filters = [f for f in filters if f.get('type') != 'displacementMap']

    # 视频图层
    if a.get('caplayKind') == 'video':
        fc = int(round(_c2_f(a.get('caplayFrameCount', '0'), 0.0)))
        fps = _c2_f(a.get('caplayFPS', '30'), 30.0) or 30.0
        dur = _c2_f(a.get('caplayDuration', '0'), 0.0)
        if dur <= 0 and fc > 0:
            dur = fc / fps
        prefix_f = a.get('caplayFramePrefix', '')
        ext = a.get('caplayFrameExtension', '.jpg') or '.jpg'
        if not ext.startswith('.'):
            ext = '.' + ext
        frames = []
        if fc > 0 and prefix_f:
            _ab = (ctx.get('base') or '').rstrip('/')
            frames = [(_ab + '/' if _ab else '') + 'assets/%s%d%s' % (prefix_f, i, ext) for i in range(fc)]
        if src and not frames:
            frames = [src]
        sync_mode = {}
        raw_sync = a.get('caplaySyncStateFrameMode', '')
        if raw_sync:
            try:
                import json as _json
                sync_mode = _json.loads(raw_sync)
            except Exception:
                sync_mode = {}
        video = dict(frames=frames, fps=fps, duration=max(0.001, dur),
                     auto_rev=_c2_bool(a.get('caplayAutoReverses', '0')),
                     sync=_c2_bool(a.get('caplaySyncWWithState', '0')),
                     sync_mode=sync_mode, fps_override=fps)
        if frames:
            src = src or frames[0]

    anims = _c2_parse_anims(el)
    # 连续动画里带 CGImage 的 contents 动画（视频）补充帧列表
    if video is None:
        for an in anims:
            if an.get('kp') == 'contents' and an.get('vals') and all(isinstance(v, str) for v in an['vals']):
                _ab2 = (ctx.get('base') or '').rstrip('/')
                frames = [(_ab2 + '/' + v.lstrip('/') if (_ab2 and not v.startswith(_ab2 + '/')) else v) for v in an['vals'] if v]
                if len(frames) > 1:
                    video = dict(frames=frames, fps=len(frames) / max(0.001, an['duration']),
                                 duration=max(0.001, an['duration']),
                                 auto_rev=an.get('auto', False), sync=False, sync_mode={})
                    src = src or frames[0]
                break
    # 视频帧关键帧不参与几何动画
    anims = [an for an in anims if not (an.get('kp') == 'contents' and an.get('vals') and all(isinstance(v, str) for v in an['vals']))]

    # 液膜玻璃：解析子层里的 SDF 圆角与高度，不再递归当普通图层
    liquid = None
    if is_liquid or any(_c2_tag(ch) == 'sublayers' and any(_c2_tag(x) in ('CASDFLayer', 'CASDFElementLayer') for x in ch) for ch in el):
        eff_h = 40.0
        sdf_radius = corner
        for sub in el.iter():
            st = _c2_tag(sub)
            if st == 'effect' and sub.attrib.get('type', '').startswith('CASDFGlass'):
                eff_h = _c2_f(sub.attrib.get('height', '40'), 40.0)
            elif st == 'CASDFElementLayer':
                sdf_radius = _c2_f(sub.attrib.get('cornerRadius', str(corner)), corner)
        liquid = dict(height=eff_h, radius=sdf_radius, corner_curve=a.get('cornerCurve', 'circular'))
        is_liquid = True

    emitter = _c2_parse_emitter(el) if etype == 'CAEmitterLayer' else None
    if emitter:
        for _cell in emitter.get('cells', []):
            _cs = _cell.get('src')
            if _cs and not _cs.startswith('assets/') and '://' in _cs:
                _cell['asset'] = _cs
            elif _cs:
                _cell['asset'] = ctx['base'] + '/' + _cs.lstrip('/')

    rep_color = _c2_parse_color(a.get('instanceColor'))
    if etype == 'CAReplicatorLayer':
        _ic_op = 1.0
        for _ch in el:
            if _c2_tag(_ch) == 'instanceColor':
                _icv = _c2_parse_color(_ch.attrib.get('value', ''))
                _ic_op = _c2_f(_ch.attrib.get('opacity', '1'), 1.0)
                if _icv:
                    rep_color = (_icv[0], _icv[1], _icv[2], int(round(_icv[3] * max(0.0, min(1.0, _ic_op)))))
                elif _ic_op <= 0.001:
                    rep_color = (0, 0, 0, 0)
                break
    try:
        zpos = _c2_f(a.get('zPosition', '0'), 0.0)
    except Exception:
        zpos = 0.0
    node = dict(
        uid=ctx['uid'], sid=sid, raw_id=sid_raw, name=name, type=etype, view=view,
        bx=bx, by=by, bw=max(1e-3, bw), bh=max(1e-3, bh), px=px, py=py, ax=ax, ay=ay,
        zpos=zpos, opacity=_c2_f(a.get('opacity', '1'), 1.0),
        hidden=_c2_bool(a.get('hidden', '0')),
        gf=_c2_bool(a.get('geometryFlipped', '0')),
        masks=_c2_bool(a.get('masksToBounds', '0')),
        corner=corner, border_w=border_w, border_col=border_col,
        sx=sx, sy=sy, rz=rz, rx=rx, ry=ry, tx=tx0, ty=ty0, tz=tz0,
        fill=fill, fill_base=fill, fill_a=fill_a,
        contents_mul=contents_mul,
        src=src, asset=(ctx['base'] + '/' + src.lstrip('/')) if src else None,
        text=text, text_color=text_color, font_size=font_size, font_name=font_name, text_align=a.get('alignmentMode', 'left'),
        wrapped=_c2_bool(a.get('wrapped', '0')),
        gradient=gradient, filters=filters, blend=blend,
        shape_path=shape_path, shape_bbox=shape_bbox,
        anims=anims, emitter=emitter, liquid=liquid, video=video,
        speed=_c2_f(a.get('speed', '1'), 1.0), time_offset=_c2_f(a.get('timeOffset', '0'), 0.0),
        begin_time=_c2_f(a.get('beginTime', '0'), 0.0), speed_max=1.0,
        repeat=(a.get('contentsScaling', '').strip().lower() == 'repeat'),
        rep=(dict(count=max(1, min(64, int(round(_c2_f(a.get('instanceCount', '1'), 1.0))))),
                  delay=_c2_f(a.get('instanceDelay', '0'), 0.0),
                  color=rep_color,
                  transform=a.get('instanceTransform', ''),
                  tx=_c2_parse_translate(a.get('instanceTransform', ''))[0],
                  ty=_c2_parse_translate(a.get('instanceTransform', ''))[1],
                  tz=_c2_parse_translate(a.get('instanceTransform', ''))[2],
                  sx=_c2_parse_scale_transform(a.get('instanceTransform', ''))[0],
                  sy=_c2_parse_scale_transform(a.get('instanceTransform', ''))[1],
                  rz=_c2_parse_scale_transform(a.get('instanceTransform', ''))[2],
                  rx=_c2_parse_scale_transform(a.get('instanceTransform', ''))[3],
                  ry=_c2_parse_scale_transform(a.get('instanceTransform', ''))[4])
             if etype == 'CAReplicatorLayer' else None),
        children=[])
    ctx['uid'] += 1
    # 解析子层
    if not is_liquid and etype != 'CAEmitterLayer':
        for ch in el:
            if _c2_tag(ch) != 'sublayers':
                continue
            for sub in ch:
                st = _c2_tag(sub)
                if not _c2_is_layer_tag(st):
                    continue
                child_view = view
                if ctx.get('combined') and parent is None:
                    low = (sub.attrib.get('name', '') + ' ' + sub.attrib.get('id', '')).lower()
                    if 'background' in low:
                        child_view = 'Background'
                    elif 'foreground' in low:
                        child_view = 'Foreground'
                    elif 'floating' in low:
                        child_view = 'Floating'
                child = _c2_parse_node(sub, node, child_view, prefix, ctx)
                if child is not None:
                    node['children'].append(child)
    # v1.3.25: 解析 CALayer 的 <mask> 子层（Lil_Uzi 的 BlurContainer、SeaGlass 等包使用）。
    # mask 以自身 alpha 通道决定父层及其子树哪些区域可见；作为 mask 节点挂到父节点上，
    # 渲染时按链上祖先的 mask 对叶子块做 alpha 裁切。
    if not is_liquid and etype != 'CAEmitterLayer':
        for ch in el:
            if _c2_tag(ch) != 'mask':
                continue
            _mtag = ch.tag
            try:
                # <mask type="CAShapeLayer" fillColor=... path=...> 必须按 CAShapeLayer 解析，
                # 否则 MOJOCARROT 等形状蒙版会被当成无填充的 CALayer，整层被裁没。
                _mtype = ch.attrib.get('type') or 'CALayer'
                if not _c2_is_layer_tag(_mtype):
                    _mtype = 'CALayer'
                ch.tag = _mtype
                _mn = _c2_parse_node(ch, node, view, prefix, ctx)
            except Exception:
                _mn = None
            finally:
                ch.tag = _mtag
            if _mn is not None:
                _mn['is_mask'] = True
                node['mask'] = _mn
            break
    return node

def _c2_parse_states(root, prefix, prefer_dark=False):
    states = {}
    for el in root.iter():
        if _c2_tag(el) != 'LKState':
            continue
        name = el.attrib.get('name', '')
        if not name:
            continue
        d = states.setdefault(name, {})
        for sv in el.iter():
            if _c2_tag(sv) != 'LKStateSetValue':
                continue
            # v1.3.21: 部分包（HarmonyOSEmoji/SolarSystem/Lofi/NintendoSwitch 等）先写一组
            # 过渡起始值，再写 final=false 的真实落位值（XML 顺序靠后）。按文档顺序后写覆盖先写。
            has_v, val = _c2_parse_state_value(sv)
            if not has_v:
                continue
            tid = prefix + ':' + sv.attrib.get('targetId', '')
            kp = sv.attrib.get('keyPath', '')
            if not kp:
                continue
            kv = d.setdefault(tid, {})
            if kp == 'position' and isinstance(val, tuple):
                kv['position'] = val
                kv['position.x'], kv['position.y'] = val
            elif kp == 'anchorPoint' and isinstance(val, tuple):
                kv['anchorPoint.x'], kv['anchorPoint.y'] = val
            elif kp == 'backgroundColor' and isinstance(val, tuple):
                kv['backgroundColor'] = val
            elif kp == 'compositingFilter':
                kv[kp] = val if isinstance(val, str) else None
            elif val is not None:
                kv[kp] = val
    # v1.3.16: 兼容 PosterKit 的多变体状态名（Locked Light / Unlock Dark / Lock PortraitUp Light / Home ...）
    def _canon_state(nm):
        low = nm.strip().lower()
        if low.startswith('locked') or low.startswith('lock ') or low == 'lock':
            return 'Locked'
        if low.startswith('unlock') or low.startswith('home ') or low == 'home':
            return 'Unlock'
        if low.startswith('sleep'):
            return 'Sleep'
        return None
    grouped = {}
    for nm, d in states.items():
        cn = _canon_state(nm)
        if cn is None:
            grouped.setdefault(nm, []).append((nm, d))
        else:
            grouped.setdefault(cn, []).append((nm, d))
    canon = {}
    for cn, items in grouped.items():
        if len(items) == 1:
            canon[cn] = items[0][1]
            continue
        # 变体优先级：浅色 > 竖屏 > 深色 > 其他；同优先级取靠前的
        def _score(item):
            nm = item[0].lower()
            sc = 30
            if 'light' in nm:
                sc -= 2 if prefer_dark else 10
            elif 'dark' in nm:
                sc -= 10 if prefer_dark else 2
            if 'portraitup' in nm:
                sc -= 5
            if 'landscape' in nm or 'portraitdown' in nm:
                sc += 3
            return sc
        items2 = sorted(items, key=_score)
        base_name, base_d = items2[0]
        # v1.3.21: 多重变体状态（如 Locked Light / Locked Dark）是二选一的完整状态，
        # 不能把 Dark 独有的覆盖值（如它把 LIGHT 容器移到屏外 x=585）合并进 Light，
        # 否则两边值混在一起所有内容都会跑出屏幕（Cipher 空白）。
        canon[cn] = base_d
    return canon

def _c2_parse_transitions(root, prefix):
    out = []
    for el in root.iter():
        if _c2_tag(el) != 'LKStateTransition':
            continue
        elems = []
        for sub in el.iter():
            if _c2_tag(sub) != 'LKStateTransitionElement':
                continue
            tid = prefix + ':' + sub.attrib.get('targetId', '')
            key = sub.attrib.get('key', '')
            kp = sub.attrib.get('keyPath', '')
            params = dict(DEFAULT_SPRING)
            for a in sub.iter():
                if _c2_tag(a) == 'animation':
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
        out.append(dict(fromState=el.attrib.get('fromState', ''), toState=el.attrib.get('toState', ''), elements=elems))
    return out

def _c2_parse_parallax_groups(root):
    """解析 style/wallpaperParallaxGroups：position.x/y 在静止（陀螺仪中值）时按映射区间中点取值。"""
    out = {}
    for el in root.iter():
        if _c2_tag(el) != 'wallpaperParallaxGroups':
            continue
        for dct in el:
            if _c2_tag(dct) != 'NSDictionary':
                continue
            kv = {}
            for ch in dct:
                kv[_c2_tag(ch)] = ch.attrib.get('value', '')
            lname = kv.get('layerName', '')
            kp = kv.get('keyPath', '')
            if not lname or kp not in ('position.x', 'position.y', 'transform.translation.x', 'transform.translation.y'):
                continue
            try:
                mn = float(kv.get('mapMinTo', ''))
                mx = float(kv.get('mapMaxTo', ''))
            except Exception:
                continue
            out.setdefault(lname, {})[kp] = 0.5 * (mn + mx)
    return out

def _c2_parse_property_groups(root, prefix, nodes_by_name):
    """解析 style/wallpaperPropertyGroups：v_lock / v_home / v_sleep -> 三态覆盖值。"""
    prop = {}
    for el in root.iter():
        if _c2_tag(el) != 'wallpaperPropertyGroups':
            continue
        for dct in el:
            if _c2_tag(dct) != 'NSDictionary':
                continue
            kv = {}
            for ch in dct:
                kv[_c2_tag(ch)] = ch.attrib.get('value', '')
            view = kv.get('view', '')
            lname = kv.get('layerName', '')
            kp = kv.get('keyPath', '')
            if not lname or not kp:
                continue
            cand = nodes_by_name.get((view, lname)) or nodes_by_name.get(('*', lname))
            if not cand:
                continue
            sid = prefix + ':' + cand
            for stname, kfield in (('Locked', 'v_lock'), ('Unlock', 'v_home'), ('Sleep', 'v_sleep')):
                raw = kv.get(kfield)
                if raw is None or raw == '' or raw == 'null':
                    continue
                val = None
                try:
                    val = float(raw)
                except Exception:
                    col = _c2_parse_color(raw)
                    if col:
                        val = col
                if val is None:
                    continue
                prop.setdefault(stname, {}).setdefault(sid, {})[kp] = val
                if kp == 'position':
                    pass
    return prop


def _c2_loads_xml(s):
    """宽容解析 CAML XML：部分包在 </caml> 后附加未闭合的 `<!-- 作者署名` 注释（如 Waves_Bundle_Gyro），
    标准 XML 解析器会报 unclosed token；这里先按原样解析，失败时剥离未闭合/完整注释与根元素之后的杂质再试。"""
    s = (s or '').lstrip('\ufeff \t\r\n')
    try:
        return ET.fromstring(s)
    except ET.ParseError as _e0:
        t = re.sub(r'<!--.*?-->', '', s, flags=re.S)
        _k = t.find('<!--')
        if _k >= 0:
            t = t[:_k]
        # 根元素结束后若还有残留文本（署名/换行/空白），截到最后一个闭合标签
        _close = t.rfind('>')
        if _close >= 0:
            t = t[:_close + 1]
        try:
            return ET.fromstring(t.strip())
        except Exception:
            # 再退一步：截取 </caml> 为止
            _m = re.search(r'</caml\s*>', t)
            if _m:
                return ET.fromstring(t[:_m.end()])
            raise _e0


def _c2_parse_doc(s, base, prefix, doc_type, prefer_dark=False):
    """解析一个 main.caml；返回 roots/states/transitions/bgcol/root_bounds/nodes。"""
    root = _c2_loads_xml(s)
    ctx = dict(uid=0, anon=0, base=base, combined=(doc_type == 'Combined'))
    tops = [ch for ch in root if _c2_is_layer_tag(_c2_tag(ch))]
    if not tops:
        one = next((ch for ch in root.iter() if _c2_is_layer_tag(_c2_tag(ch))), None)
        if one is not None:
            tops = [one]
    roots = []
    for t in tops:
        node = _c2_parse_node(t, None, 'Background' if doc_type == 'Combined' else doc_type, prefix, ctx)
        if node is not None:
            roots.append(node)
    states = _c2_parse_states(root, prefix, prefer_dark=prefer_dark)
    transitions = _c2_parse_transitions(root, prefix)
    # 收集节点列表 / 名字映射（style 的 wallpaperPropertyGroups 用 layerName 定位）
    all_nodes = []
    def _walk(n):
        all_nodes.append(n)
        for ch in n.get('children', []):
            _walk(ch)
    for r in roots:
        _walk(r)
    by_name = {}
    for n in all_nodes:
        nm = n.get('name', '')
        if not nm:
            continue
        vw = n.get('view', '')
        by_name[(vw, nm)] = n['raw_id']
        by_name.setdefault(('*', nm), n['raw_id'])
    # 带陀螺仪视差的图层：静止时由系统按映射中值驱动 position.x/y（如 Arch_3D 的四个切片）
    par = _c2_parse_parallax_groups(root)
    if par:
        for n in all_nodes:
            pd = par.get(n.get('name', ''))
            if not pd:
                continue
            if 'position.x' in pd:
                n['px'] = pd['position.x']
            if 'position.y' in pd:
                n['py'] = pd['position.y']
    prop = _c2_parse_property_groups(root, prefix, by_name)
    for stname, pd in prop.items():
        sd = states.setdefault(stname, {})
        for sid, kv in pd.items():
            sd.setdefault(sid, {}).update(kv)
    bgcol = None
    root_bounds = None
    for r in roots:
        _rf = r.get('fill')
        if bgcol is None and _rf and len(_rf) >= 4 and _rf[3] > 8:
            bgcol = tuple(_rf[:3])
        if root_bounds is None and r['bw'] > 2 and r['bh'] > 2:
            root_bounds = (r['bw'], r['bh'])
    return dict(roots=roots, states=states, transitions=transitions, bgcol=bgcol,
                root_bounds=root_bounds, nodes=all_nodes)

# ---------------------------------------------------------------- 4x4 矩阵（行主序，列向量）
def _c2_m4_id():
    return (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_mul(a, b):
    out = [0.0] * 16
    for r in range(4):
        r4 = r * 4
        a0, a1, a2, a3 = a[r4], a[r4 + 1], a[r4 + 2], a[r4 + 3]
        for c in range(4):
            out[r4 + c] = a0 * b[c] + a1 * b[4 + c] + a2 * b[8 + c] + a3 * b[12 + c]
    return tuple(out)

def _c2_m4_t(x, y, z=0.0):
    return (1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_s(sx, sy, sz=1.0):
    return (sx, 0.0, 0.0, 0.0, 0.0, sy, 0.0, 0.0, 0.0, 0.0, sz, 0.0, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_rz(a):
    c, s = math.cos(a), math.sin(a)
    return (c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_rx(a):
    c, s = math.cos(a), math.sin(a)
    return (1.0, 0.0, 0.0, 0.0, 0.0, c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_ry(a):
    c, s = math.cos(a), math.sin(a)
    return (c, 0.0, s, 0.0, 0.0, 1.0, 0.0, 0.0, -s, 0.0, c, 0.0, 0.0, 0.0, 0.0, 1.0)

def _c2_m4_apply(m, x, y, z=0.0):
    return (m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11],
            m[12] * x + m[13] * y + m[14] * z + m[15])

def _c2_transform_matrix(sx, sy, rz, rx, ry):
    m = _c2_m4_id()
    # 与 CoreAnimation / CAPlayground 一致（y-up 世界）：矩阵 Rz·Ry·Rx·S，先缩放后 Rx→Ry→Rz
    if abs(rz) > 1e-12:
        m = _c2_m4_mul(m, _c2_m4_rz(rz))
    if abs(ry) > 1e-12:
        m = _c2_m4_mul(m, _c2_m4_ry(ry))
    if abs(rx) > 1e-12:
        m = _c2_m4_mul(m, _c2_m4_rx(rx))
    if abs(sx - 1.0) > 1e-12 or abs(sy - 1.0) > 1e-12:
        m = _c2_m4_mul(m, _c2_m4_s(sx, sy, 1.0))
    return m

def _c2_parse_translate(tr):
    tx = ty = tz = 0.0
    m = re.search(r'translate(?:3d|X|Y|Z)?\s*\(', tr or '')
    if m:
        tail = (tr or '')[m.end():].split(')', 1)[0]
        nums = []
        for tok in tail.replace(',', ' ').split():
            try:
                nums.append(float(tok))
            except Exception:
                pass
        fn = m.group(0)
        if 'translateX' in fn and nums:
            tx = nums[0]
        elif 'translateY' in fn and nums:
            ty = nums[0]
        elif 'translateZ' in fn and nums:
            tz = nums[0]
        else:
            if len(nums) >= 1:
                tx = nums[0]
            if len(nums) >= 2:
                ty = nums[1]
            if len(nums) >= 3:
                tz = nums[2]
    return tx, ty, tz

def _c2_rep_matrix(rep):
    T = _c2_m4_t(rep.get('tx', 0.0), rep.get('ty', 0.0), rep.get('tz', 0.0))
    R = _c2_transform_matrix(rep.get('sx', 1.0), rep.get('sy', 1.0),
                             rep.get('rz', 0.0), rep.get('rx', 0.0), rep.get('ry', 0.0))
    return _c2_m4_mul(T, R)

def _c2_color4(c, fallback=(0, 0, 0, 255)):
    if c is None:
        return fallback
    if len(c) >= 4:
        return (int(c[0]), int(c[1]), int(c[2]), int(c[3]))
    if len(c) == 3:
        return (int(c[0]), int(c[1]), int(c[2]), 255)
    return fallback

def _c2_parse_colormatrix(raw):
    """解析 CAColorMatrix: 4x5 行主序 20 个浮点（matrix(...) / tuple / 空格字符串）。"""
    if raw is None:
        return None
    if isinstance(raw, (tuple, list)):
        try:
            vals = [float(x) for x in raw]
        except Exception:
            return None
    else:
        s = str(raw)
        m = re.search(r'matrix\s*\(([^)]*)\)', s)
        inner = m.group(1) if m else s
        vals = []
        for tok in inner.replace(',', ' ').split():
            try:
                vals.append(float(tok))
            except Exception:
                pass
    if len(vals) < 20:
        return None
    return tuple(vals[:20])

def _c2_cm_is_identity(m):
    if m is None:
        return True
    ident = (1.0, 0.0, 0.0, 0.0, 0.0,
             0.0, 1.0, 0.0, 0.0, 0.0,
             0.0, 0.0, 1.0, 0.0, 0.0,
             0.0, 0.0, 0.0, 1.0, 0.0)
    return all(abs(a - b) < 1e-6 for a, b in zip(m, ident))

def _c2_cm_compose(outer, inner):
    """返回 outer(inner(c))；两个 4x5 仿射颜色矩阵合成。"""
    try:
        o = outer; i = inner
        out = [0.0] * 20
        for r in range(4):
            for c in range(4):
                v = 0.0
                for k in range(4):
                    v += o[r * 5 + k] * i[k * 5 + c]
                out[r * 5 + c] = v
            b = o[r * 5 + 4]
            for k in range(4):
                b += o[r * 5 + k] * i[k * 5 + 4]
            out[r * 5 + 4] = b
        return tuple(out)
    except Exception:
        return outer

def _c2_node_base_color_matrix(node):
    """节点自身是否声明了 colorMatrix CAFilter（只认自身静态 filter；父层 filter 不在此处理）。"""
    cached = node.get('_cm_base_cache')
    if cached is not None:
        return cached
    has = False
    mat = None
    for f in (node.get('filters') or []):
        typ = str(f.get('type', '') or f.get('filter', '')).lower()
        if 'colormatrix' in typ:
            has = True
            mat = _c2_parse_colormatrix(f.get('inputColorMatrix'))
            break
    node['_cm_base_cache'] = (has, mat)
    return has, mat

_C2_PARAM_KEYS = ('px', 'py', 'bx', 'by', 'bw', 'bh', 'ax', 'ay', 'sx', 'sy', 'gf',
                  'tx', 'ty', 'tz', 'rz', 'rx', 'ry', 'opacity', 'hidden', 'corner', 'border_w',
                  'border_col', 'fill', 'blend', 'masks', 'zpos', 'gradient_colors', 'text',
                  'text_color', 'crx', 'cry', 'color_matrix')


def _c2_node_base_params(node):
    # v1.3.31: 节点基础参数只算一次（原来每帧每节点都重建 dict，且重复调用 3 次 colorMatrix 解析）；
    # 返回浅拷贝，调用方按状态/动画改写互不影响。
    b = node.get('_base_params_cache')
    if b is None:
        _has_cm, _cm = _c2_node_base_color_matrix(node)
        b = dict(
            px=node['px'], py=node['py'], bx=node['bx'], by=node['by'], bw=node['bw'], bh=node['bh'],
            ax=node['ax'], ay=node['ay'], sx=node['sx'], sy=node['sy'],
            gf=bool(node.get('gf', False)),
            tx=node.get('tx', 0.0), ty=node.get('ty', 0.0), tz=node.get('tz', 0.0),
            rz=node['rz'], rx=node['rx'], ry=node['ry'], opacity=node['opacity'],
            hidden=node['hidden'], corner=node['corner'], border_w=node['border_w'],
            border_col=node.get('border_col'), fill=node.get('fill'), blend=node.get('blend'),
            masks=node.get('masks', False), zpos=node.get('zpos', 0.0),
            gradient_colors=(tuple(node['gradient']['colors']) if node.get('gradient') else None),
            text=node.get('text'), text_color=node.get('text_color'), crx=0.0, cry=0.0,
            color_matrix=(_cm if (_has_cm and not _c2_cm_is_identity(_cm)) else None))
        try:
            node['_base_params_cache'] = b
        except Exception:
            pass
    return dict(b)

def _c2_apply_state_params(p, node, states, state):
    kv = (states.get(state) or {}).get(node['sid'])
    if not kv:
        return p
    if 'position.x' in kv:
        p['px'] = _c2_f(kv['position.x'], p['px'])
    if 'position.y' in kv:
        p['py'] = _c2_f(kv['position.y'], p['py'])
    if 'position' in kv and isinstance(kv['position'], tuple) and len(kv['position']) >= 2:
        p['px'], p['py'] = kv['position'][0], kv['position'][1]
    if 'bounds.size.width' in kv:
        p['bw'] = max(1e-3, _c2_f(kv['bounds.size.width'], p['bw']))
    if 'bounds.size.height' in kv:
        p['bh'] = max(1e-3, _c2_f(kv['bounds.size.height'], p['bh']))
    if 'anchorPoint.x' in kv:
        p['ax'] = _c2_f(kv['anchorPoint.x'], p['ax'])
    if 'anchorPoint.y' in kv:
        p['ay'] = _c2_f(kv['anchorPoint.y'], p['ay'])
    if 'transform.scale.xy' in kv:
        v = _c2_f(kv['transform.scale.xy'], 1.0); p['sx'] = p['sy'] = v
    elif 'transform.scale' in kv:
        v = _c2_f(kv['transform.scale'], 1.0); p['sx'] = p['sy'] = v
    if 'transform.translation.x' in kv:
        p['tx'] = _c2_f(kv['transform.translation.x'], p.get('tx', 0.0))
    if 'transform.translation.y' in kv:
        p['ty'] = _c2_f(kv['transform.translation.y'], p.get('ty', 0.0))
    if 'transform.translation.z' in kv:
        p['tz'] = _c2_f(kv['transform.translation.z'], p.get('tz', 0.0))
    if 'transform.rotation.z' in kv:
        p['rz'] = _c2_f(kv['transform.rotation.z'], p['rz'])
    if 'transform.rotation.x' in kv:
        p['rx'] = _c2_f(kv['transform.rotation.x'], p['rx'])
    if 'transform.rotation.y' in kv:
        p['ry'] = _c2_f(kv['transform.rotation.y'], p['ry'])
    if 'opacity' in kv:
        p['opacity'] = _c2_f(kv['opacity'], p['opacity'])
    if 'hidden' in kv:
        p['hidden'] = _c2_f(kv['hidden'], 0.0) > 0.5
    if 'cornerRadius' in kv:
        p['corner'] = _c2_f(kv['cornerRadius'], p['corner'])
    if 'borderWidth' in kv:
        p['border_w'] = _c2_f(kv['borderWidth'], p['border_w'])
    if 'masksToBounds' in kv:
        p['masks'] = _c2_f(kv['masksToBounds'], 0.0) > 0.5
    if 'zPosition' in kv:
        p['zpos'] = _c2_f(kv['zPosition'], p['zpos'])
    if 'backgroundColor' in kv and isinstance(kv['backgroundColor'], tuple):
        p['fill'] = _c2_color4(kv['backgroundColor'])
    if 'compositingFilter' in kv:
        p['blend'] = kv['compositingFilter'] or None
    if 'colors' in kv and isinstance(kv['colors'], (tuple, list)):
        try:
            p['gradient_colors'] = tuple(_c2_color4(c) for c in kv['colors'])
        except Exception:
            pass
    if 'contentsRect.origin.x' in kv:
        p['crx'] = _c2_f(kv['contentsRect.origin.x'], p.get('crx', 0.0))
    if 'contentsRect.origin.y' in kv:
        p['cry'] = _c2_f(kv['contentsRect.origin.y'], p.get('cry', 0.0))
    if 'string' in kv and isinstance(kv['string'], str):
        p['text'] = kv['string']
    if 'foregroundColor' in kv and isinstance(kv['foregroundColor'], tuple):
        p['text_color'] = _c2_color4(kv['foregroundColor'])
    # v1.3.23: PosterKit 状态驱动的 colorMatrix（Sleep 调暗/去饱和等）。
    # 只有图层自身声明了 colorMatrix CAFilter 才生效；否则真机上该 keyPath 是 no-op，
    # 不能把 Nugget 模板给根容器写的坏矩阵（B bias 0.928）硬套上去把画面染蓝。
    if 'filters.colorMatrix.inputColorMatrix' in kv:
        _has_cm, _ = _c2_node_base_color_matrix(node)
        if _has_cm:
            _cm = _c2_parse_colormatrix(kv.get('filters.colorMatrix.inputColorMatrix'))
            if _cm is not None:
                p['color_matrix'] = _cm
    return p

def _c2_apply_anim_val(p, keypath, val, node):
    kp = keypath
    if val is None:
        return
    if kp == 'position' and isinstance(val, tuple) and len(val) >= 2:
        p['px'], p['py'] = val[0], val[1]
    elif kp == 'position.x':
        p['px'] = _c2_f(val, p['px'])
    elif kp == 'position.y':
        p['py'] = _c2_f(val, p['py'])
    elif kp == 'bounds.size.width':
        p['bw'] = max(1e-3, _c2_f(val, p['bw']))
    elif kp == 'bounds.size.height':
        p['bh'] = max(1e-3, _c2_f(val, p['bh']))
    elif kp in ('transform.scale.xy', 'transform.scale'):
        v = _c2_f(val, 1.0); p['sx'] = p['sy'] = v
    elif kp == 'transform.translation.x':
        p['tx'] = _c2_f(val, p.get('tx', 0.0))
    elif kp == 'transform.translation.y':
        p['ty'] = _c2_f(val, p.get('ty', 0.0))
    elif kp == 'transform.translation.z':
        p['tz'] = _c2_f(val, p.get('tz', 0.0))
    elif kp == 'transform.rotation.z':
        p['rz'] = _c2_f(val, p['rz'])
    elif kp == 'transform.rotation.x':
        p['rx'] = _c2_f(val, p['rx'])
    elif kp == 'transform.rotation.y':
        p['ry'] = _c2_f(val, p['ry'])
    elif kp == 'opacity':
        p['opacity'] = _c2_f(val, p['opacity'])
    elif kp == 'hidden':
        p['hidden'] = _c2_f(val, 0.0) > 0.5
    elif kp == 'cornerRadius':
        p['corner'] = _c2_f(val, p['corner'])
    elif kp == 'borderWidth':
        p['border_w'] = _c2_f(val, p['border_w'])
    elif kp in ('backgroundColor',):
        if isinstance(val, tuple):
            p['fill'] = _c2_color4(val)
    elif kp == 'colors' and isinstance(val, (tuple, list)):
        try:
            p['gradient_colors'] = tuple(_c2_color4(c) for c in val)
        except Exception:
            pass
    elif kp == 'zPosition':
        p['zpos'] = _c2_f(val, p['zpos'])
    elif kp == 'contentsRect.origin.x':
        p['crx'] = _c2_f(val, p.get('crx', 0.0))
    elif kp == 'contentsRect.origin.y':
        p['cry'] = _c2_f(val, p.get('cry', 0.0))
    elif kp == 'string' and isinstance(val, str):
        p['text'] = val
    elif kp == 'filters.colorAdd.inputColor' and isinstance(val, tuple):
        # v1.3.21: DVDcolor 这类用 CAFilter colorAdd.inputColor 动画做彩色循环
        p['color_add'] = _c2_color4(val)

def _c2_node_params_at(node, states, state, t, delay=0.0):
    # v1.3.31: 没有关键帧动画的节点，参数只跟状态有关，按状态缓存，逐帧直接复用。
    if not node.get('anims'):
        _common = node.get('_state_common')
        if _common is None:
            _sid0 = node.get('sid')
            _common = not any(_sid0 in sd for sd in states.values())
            try:
                node['_state_common'] = _common
            except Exception:
                pass
        if _common:
            # 任何状态下都没给这个节点写过键值：所有状态共用同一个参数对象（过渡里可直接 is 判定跳过）
            _cp = node.get('_state_common_params')
            if _cp is not None:
                return _cp
            _cp = _c2_apply_state_params(_c2_node_base_params(node), node, states, state)
            try:
                node['_state_common_params'] = _cp
            except Exception:
                pass
            return _cp
        _sc = node.get('_state_params_cache')
        if _sc is not None:
            _sp = _sc.get(state)
            if _sp is not None:
                return _sp
        p = _c2_node_base_params(node)
        p = _c2_apply_state_params(p, node, states, state)
        if _sc is None:
            _sc = {}
            try:
                node['_state_params_cache'] = _sc
            except Exception:
                _sc = None
        if _sc is not None:
            _sc[state] = p
        return p
    p = _c2_node_base_params(node)
    p = _c2_apply_state_params(p, node, states, state)
    if node.get('anims'):
        tt = t - delay
        for a in node['anims']:
            kp = a.get('kp', '')
            if kp == 'contents':
                continue
            begin = a.get('begin', 0.0) or 0.0
            off = a.get('offset', 0.0) or 0.0
            # v1.3.25: 按 CoreAnimation 语义处理 beginTime/timeOffset 与 fillMode。
            # 之前有两处问题：1) 把 lt- off 又传给已自行减 offset 的 _eval_anim，offset 被减两次；
            # 2) beginTime 未到时直接跳过（用基础值），但 fillMode="both" 的动画（Lil_Uzi 眼睑
            # beginTime=2.58，初始应为睁开位置 -22.5）必须保持第一帧关键帧；否则眼睛半闭、
            # 瞳孔被眼睑遮住。t=0 且 begin=0 的循环动画也应取第一关键帧而不是基础值。
            active = tt - off - begin
            vals = a.get('vals') or []
            fill = str(a.get('fill', '') or '').lower()
            try:
                if active < 0.0:
                    val = vals[0] if (('backward' in fill or 'both' in fill) and vals) else None
                else:
                    val = _eval_anim(a, tt)
            except Exception:
                continue
            if val is not None:
                _c2_apply_anim_val(p, kp, val, node)
    return p

def _c2_lerp_val(a, b, u):
    if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
        if a and isinstance(a[0], tuple):
            return tuple(_c2_lerp_val(x, y, u) for x, y in zip(a, b))
        return tuple(x + (y - x) * u for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a + (b - a) * u
    return b if u >= 0.5 else a

_C2_KEY_TO_CA = {
    'px': 'position.x', 'py': 'position.y', 'bw': 'bounds.size.width', 'bh': 'bounds.size.height',
    'ax': 'anchorPoint.x', 'ay': 'anchorPoint.y', 'sx': 'transform.scale.xy', 'sy': 'transform.scale.xy',
    'rz': 'transform.rotation.z', 'rx': 'transform.rotation.x', 'ry': 'transform.rotation.y',
    'tx': 'transform.translation.x', 'ty': 'transform.translation.y', 'tz': 'transform.translation.z',
    'opacity': 'opacity', 'corner': 'cornerRadius', 'border_w': 'borderWidth',
    'zpos': 'zPosition', 'fill': 'backgroundColor', 'blend': 'compositingFilter',
    'gradient_colors': 'colors', 'text': 'string', 'text_color': 'foregroundColor',
}

def _c2_node_timing(node, states, state):
    """取图层在当前状态下的 CA 时间属性：speed / timeOffset / beginTime。"""
    spd = node.get('speed', 1.0)
    off = node.get('time_offset', 0.0)
    bt = node.get('begin_time', 0.0)
    kv = (states.get(state) or {}).get(node['sid'])
    if kv:
        if 'speed' in kv:
            spd = _c2_f(kv['speed'], spd)
        if 'timeOffset' in kv:
            off = _c2_f(kv['timeOffset'], off)
        if 'beginTime' in kv:
            bt = _c2_f(kv['beginTime'], bt)
    return spd, off, bt

def _c2_chain_local_times(leaf, states, state, t):
    """沿图层链传播 CA 本地时间：child = (parent - beginTime) * speed + timeOffset。"""
    cur = float(t)
    out = []
    for e in leaf['chain']:
        cur -= float(e.get('delay', 0.0) or 0.0)
        spd, off, bt = _c2_node_timing(e['node'], states, state)
        cur = (cur - bt) * spd + off
        out.append(cur)
    return out

def _c2_chain_params(leaf, states, state, t, trans=None):
    chain = leaf['chain']
    out = []
    if trans is None:
        ts = _c2_chain_local_times(leaf, states, state, t)
        for e, lt in zip(chain, ts):
            out.append(_c2_node_params_at(e['node'], states, state, lt, 0.0))
        return out
    sA, sB, elapsed, pkg, gi = trans
    tl = pkg.get('transitions') or []
    trs = tl[gi] if 0 <= gi < len(tl) else []
    tsA = _c2_chain_local_times(leaf, states, sA, t)
    tsB = _c2_chain_local_times(leaf, states, sB, t)
    for idx, e in enumerate(chain):
        node = e['node']
        pA = _c2_node_params_at(node, states, sA, tsA[idx], 0.0)
        pB = _c2_node_params_at(node, states, sB, tsB[idx], 0.0)
        if pA is pB:
            out.append(pA)
            continue
        p = dict(pA)
        p.pop('_local_m', None)
        for k in _C2_PARAM_KEYS:
            va, vb = pA.get(k), pB.get(k)
            if va == vb:
                continue
            if k in ('gradient_colors', 'text', 'text_color', 'border_col', 'hidden', 'masks'):
                ck = _C2_KEY_TO_CA.get(k, k)
                params = _find_transition_params(trs, sA, sB, node['sid'], ck) or DEFAULT_SPRING
                u = _spring_progress_at(elapsed, params)
                if k == 'gradient_colors' and va is not None and vb is not None and len(va) == len(vb):
                    p[k] = tuple(_c2_lerp_val(a, b, u) for a, b in zip(va, vb))
                elif k == 'text_color':
                    p[k] = _c2_lerp_val(va, vb, u)
                else:
                    p[k] = vb if u >= 0.5 else va
                continue
            ck = _C2_KEY_TO_CA.get(k, k)
            params = _find_transition_params(trs, sA, sB, node['sid'], ck) or DEFAULT_SPRING
            u = _spring_progress_at(elapsed, params)
            p[k] = _c2_lerp_val(va, vb, u)
        out.append(p)
    return out

def _c2_eval_world(leaf, params_list):
    """根据参数链求每个节点的 bounds->screen 矩阵、叶子角点、裁剪框、透明度、3D 标记。"""
    chain = leaf['chain']
    super_m = _c2_m4_id()
    clips = []
    op = 1.0
    b2s_leaf = None
    is3d = False
    zsum = 0.0
    for i, e in enumerate(chain):
        node = e['node']
        p = params_list[i]
        if p.get('hidden'):
            op = 0.0
        op *= max(0.0, _c2_f(p.get('opacity', 1.0), 1.0))
        if abs(p.get('rx', 0.0)) > 1e-4 or abs(p.get('ry', 0.0)) > 1e-4:
            is3d = True
        ax, ay, bx, by, bw, bh = p['ax'], p['ay'], p['bx'], p['by'], p['bw'], p['bh']
        # v1.3.31: 静态节点参数对象跨帧复用，本地矩阵（3 次 4×4 乘 + 变换矩阵）只需算一次。
        local = p.get('_local_m')
        if local is None:
            local = _c2_m4_mul(_c2_m4_t(p['px'] + p.get('tx', 0.0), p['py'] + p.get('ty', 0.0), p.get('zpos', 0.0) + p.get('tz', 0.0)),
                               _c2_m4_mul(_c2_transform_matrix(p['sx'], p['sy'], p['rz'], p['rx'], p['ry']),
                                          _c2_m4_t(-(bx + ax * bw), -(by + ay * bh), 0.0)))
            try:
                p['_local_m'] = local
            except Exception:
                pass
        b2s = _c2_m4_mul(super_m, local)
        if p.get('masks'):
            cpts = []
            for (ux, uy) in ((bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)):
                xx, yy, zz, ww = _c2_m4_apply(b2s, ux, uy, 0.0)
                cpts.append((xx, yy))
            clips.append(cpts)
        if node.get('rep') and e.get('rep_i') is not None:
            rep = node['rep']
            _rc = rep.get('color')
            if isinstance(_rc, (tuple, list)) and len(_rc) >= 4:
                op *= max(0.0, min(1.0, float(_rc[3]) / 255.0))
            ri = int(e['rep_i'])
            if ri > 0:
                M = _c2_rep_matrix(rep)
                Mi = _c2_m4_id()
                for _ in range(ri):
                    Mi = _c2_m4_mul(Mi, M)
                cx, cy = bx + ax * bw, by + ay * bh
                inst = _c2_m4_mul(_c2_m4_t(cx, cy, 0.0),
                                  _c2_m4_mul(Mi, _c2_m4_t(-cx, -cy, 0.0)))
                b2s = _c2_m4_mul(b2s, inst)
        if p.get('gf') and not (i == 0 and os.environ.get('WALLSIM_NO_ROOT_GF', '') == '1'):
            F = (1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 2.0 * by + bh, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
            super_m = _c2_m4_mul(b2s, F)
        else:
            super_m = b2s
        if i == len(chain) - 1:
            b2s_leaf = b2s
    p = params_list[-1]
    bx, by, bw, bh = p['bx'], p['by'], p['bw'], p['bh']
    if b2s_leaf is None:
        b2s_leaf = _c2_m4_id()
    cx, cy, cz, _cw = _c2_m4_apply(b2s_leaf, bx + bw * 0.5, by + bh * 0.5, 0.0)
    corners_uv = [(bx, by + bh), (bx + bw, by + bh), (bx + bw, by), (bx, by)]  # TL TR BR BL
    world_q = []
    for (ux, uy) in corners_uv:
        xx, yy, zz, _w = _c2_m4_apply(b2s_leaf, ux, uy, 0.0)
        world_q.append((xx, yy, zz))
    # 2D 压缩几何（无 3D 旋转时与旧版公式等价）
    a, b = b2s_leaf[0], b2s_leaf[4]
    c, d = b2s_leaf[1], b2s_leaf[5]
    sw = math.hypot(a, b)
    sh = math.hypot(c, d)
    if sw < 1e-6 or sh < 1e-6:
        sw = max(sw, 1e-6); sh = max(sh, 1e-6)
    w2 = bw * sw
    h2 = bh * sh
    rot2 = math.atan2(b, a)
    # geometryFlipped 会在矩阵里引入 y 轴反射；反射后的 atan2 角度与纯旋转符号相反，
    # 不取反会让旋转图层（如 WWDC22 星星条）镜像错位。
    if (a * d - b * c) < 0.0:
        rot2 = -rot2
    return dict(w=w2, h=h2, x=cx, y=cy, op=max(0.0, min(1.0, op)), rot=rot2,
                quad=world_q, center=(cx, cy, cz), depth=cz, is3d=is3d,
                clips=clips, params=p, b2s=b2s_leaf, matrix_chain=params_list)

def _c2_leaf_info(leaf, pkg, gi, states, state, t, trans=None):
    if leaf.get('_static') and not leaf.get('dyn_visual'):
        _si = leaf.get('_static_info')
        if _si is None:
            _si = _c2_eval_world(leaf, _c2_chain_params(leaf, states, state, 0.0, None))
            leaf['_static_info'] = _si
        return _si
    if leaf.get('emitter') or leaf.get('liquid'):
        return _c2_eval_world(leaf, _c2_chain_params(leaf, states, state, t, trans))
    params = _c2_chain_params(leaf, states, state, t, trans)
    return _c2_eval_world(leaf, params)

def _c2_chain_keys_3d(chain):
    if not chain:
        return False
    return any(n[0].get('rx', 0.0) or n[0].get('ry', 0.0) for n in chain)

def _c2_check_3d(node, states):
    if abs(node.get('rx', 0.0)) > 1e-4 or abs(node.get('ry', 0.0)) > 1e-4:
        return True
    for sd in states.values():
        kv = sd.get(node['sid'])
        if kv and (abs(_c2_f(kv.get('transform.rotation.x', 0), 0)) > 1e-4 or abs(_c2_f(kv.get('transform.rotation.y', 0), 0)) > 1e-4):
            return True
    for a in node.get('anims', []):
        if a.get('kp') in ('transform.rotation.x', 'transform.rotation.y') and any(abs(_c2_f(v, 0)) > 1e-4 for v in a.get('vals', []) if isinstance(v, (int, float))):
            return True
    return False

def _c2_node_has_content(node):
    if node.get('liquid') or node.get('emitter'):
        return True
    if node.get('asset') or node.get('src'):
        return True
    if node.get('gradient') is not None:
        return True
    if node.get('text') is not None:
        return True
    if node.get('shape_path'):
        return True
    if node.get('fill') is not None or node.get('border_w', 0) > 0:
        return True
    return False

def _c2_make_leaf(node, chain, states):
    # v1.3.21: 父容器上的 CAFilter（如 Waves_Bundle_Gyro 的 moon 容器 colorAdd 暖黄滤镜）
    # 在 CoreAnimation 中作用于整个子树；把链上所有祖先滤镜按外→内顺序并入叶子，
    # 让子图层也能获得相同的着色/模糊效果。
    _chain_filters = []
    for _e in chain:
        for _f in (_e['node'].get('filters') or []):
            _chain_filters.append(_f)
    _chain_blend = node.get('blend')
    if not _chain_blend:
        for _e in reversed(chain):
            if _e['node'].get('blend'):
                _chain_blend = _e['node'].get('blend'); break
    leaf = dict(
        id=node['sid'], raw_id=node.get('raw_id', ''), name=node.get('name', ''), view=node.get('view', ''),
        _v2=True, chain=chain, node=node, anims=node.get('anims', []),
        src=node.get('asset'), asset=node.get('asset'),
        base_w=node['bw'], base_h=node['bh'],
        emitter=node.get('emitter'), liquid=node.get('liquid'), video=node.get('video'),
        gradient=node.get('gradient'), filters=_chain_filters, blend=_chain_blend,
        text=node.get('text'), text_color=node.get('text_color'), font_size=node.get('font_size', 0.0),
        font_name=node.get('font_name', ''), text_align=node.get('text_align', 'left'), wrapped=node.get('wrapped', False),
        fill=node.get('fill'), corner=node.get('corner', 0.0), border_w=node.get('border_w', 0.0),
        border_col=node.get('border_col'),
        z=node.get('zpos', 0.0), zpos=node.get('zpos', 0.0),
    )
    # 是否 3D / 容器状态动画 / 动态视觉
    chain_3d = any(_c2_check_3d(e['node'], states) for e in chain)
    leaf['is3d'] = chain_3d
    leaf['rich'] = bool(chain_3d or leaf['emitter'] or leaf['liquid'] or leaf['video'] or
                        leaf['gradient'] is not None or leaf['blend'] or leaf['filters'] or
                        leaf.get('fill') is not None or leaf.get('text') is not None)
    # 是否有祖先状态/动画影响几何
    container_state = False
    for e in chain:
        n = e['node']
        if n is not node and n.get('children'):
            if any(n['sid'] in sd for sd in states.values()) or n.get('anims') or n.get('rep'):
                container_state = True
                break
    leaf['chain_state'] = container_state
    # v1.3.31: 整条父链都没有时间动画 / 状态键值 / rep 时，几何结果与时间、状态、过渡都无关，
    # 逐帧重复算矩阵纯属浪费；首次求值后缓存。生成类(dynamic)图层不缓存。
    _st_static = (not leaf.get('emitter') and not leaf.get('liquid') and not leaf.get('video'))
    if _st_static:
        for e in chain:
            n = e['node']
            if n.get('anims') or n.get('rep'):
                _st_static = False; break
            _sid = n.get('sid')
            if any(_sid in sd for sd in states.values()):
                _st_static = False; break
    leaf['_static'] = bool(_st_static)
    return leaf

def _c2_flatten_doc(doc):
    leaves = []
    def emit(node, parent_chain, parent_delay):
        entry = dict(node=node, delay=parent_delay)
        chain_own = parent_chain + [entry]
        _fl_types = [str((f.get('type') or f.get('name') or '')) for f in (node.get('filters') or [])]
        _pure_vibrant = ('vibrantColorMatrix' in _fl_types and not node.get('asset') and not node.get('src')
                         and node.get('gradient') is None and node.get('text') is None and not node.get('children'))
        if _c2_node_has_content(node) and not _pure_vibrant:
            leaves.append(_c2_make_leaf(node, chain_own, doc['states']))
        if node.get('rep') and node.get('children'):
            rep = node['rep']
            cnt = max(1, min(64, int(rep.get('count', 1))))
            for i in range(cnt):
                ei = dict(node=node, delay=parent_delay + i * rep.get('delay', 0.0), rep_i=i)
                chain_i = parent_chain + [ei]
                for ch in node.get('children', []):
                    emit(ch, chain_i, parent_delay + i * rep.get('delay', 0.0))
        else:
            for ch in node.get('children', []):
                emit(ch, chain_own, parent_delay)
    for r in doc['roots']:
        emit(r, [], 0.0)
    return leaves

# ---------------------------------------------------------------- 纹理生成 / 物化
def _c2_np():
    try:
        import numpy as _np
        return _np
    except Exception:
        return None

_C2_CV2_CACHE = None
def _c2_cv2():
    """v1.3.30: 可选 OpenCV 加速（存在就用，没有自动回退纯 PIL/numpy）。"""
    global _C2_CV2_CACHE
    if _C2_CV2_CACHE == 'missing':
        return None
    if _C2_CV2_CACHE is None:
        try:
            import cv2 as _cv2
            _C2_CV2_CACHE = _cv2
        except Exception:
            _C2_CV2_CACHE = 'missing'
            return None
    return _C2_CV2_CACHE

def _v2_get_np_rgba(pkg, key, im):
    """把 PIL RGBA 图缓存成连续 numpy 数组，供 OpenCV 缩放/旋转复用。"""
    cv2 = _c2_cv2()
    np = _c2_np()
    if cv2 is None or np is None or im is None:
        return None
    try:
        npc = pkg.setdefault('_v2_np_cache', {})
        nk = (key, im.width, im.height)
        arr = npc.get(nk)
        if arr is not None:
            return arr
        _im = im if im.mode == 'RGBA' else im.convert('RGBA')
        arr = np.asarray(_im)
        if not arr.flags['C_CONTIGUOUS']:
            arr = np.ascontiguousarray(arr)
        npc[nk] = arr
        # v1.3.31 Mac 补充：按总字节预算（220MB）而不是固定 16 项淘汰。
        # Lil_Uzi 这类十几个图层共用数张大素材、又同时存在原图 + mip 多档尺寸时，16 项会来回抖动，
        # 每次 resize 都要重新 np.asarray 复制 5~12MB（单次 5ms+）；改为保留全部热点数组，命中后 0 拷贝。
        try:
            _budget = 220 * 1024 * 1024
            _total = sum(_a.nbytes for _a in npc.values())
            while len(npc) > 4 and (len(npc) > 128 or _total > _budget):
                _oldk, _oldv = next(iter(npc.items()))
                npc.pop(_oldk, None)
                _total -= _oldv.nbytes
        except Exception:
            if len(npc) > 32:
                npc.pop(next(iter(npc)), None)
        return arr
    except Exception:
        return None

def _c2_shape_tex(w, h, fill, radius, border_w, border_col, scale, path=None):
    iw, ih = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    im = Image.new('RGBA', (iw, ih), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    if path:
        # v1.3.21: CAShapeLayer 矢量路径
        ss = max(1, int(round(scale)))
        sw_, sh_ = iw * ss, ih * ss
        if sw_ * sh_ <= 16000000:
            sub_im = Image.new('RGBA', (sw_, sh_), (0, 0, 0, 0))
            sdr = ImageDraw.Draw(sub_im)
            subs = _c2_path_flatten(path, steps=14)
            k = float(ss) * float(scale)
            for pts in subs:
                if len(pts) < 2:
                    continue
                # 纹理 y 向下、图层本地 y 向上：翻转 y，否则 CAShapeLayer 上下颠倒
                pp = [(x * k, (h - y) * k) for (x, y) in pts]
                if fill is not None and len(pp) >= 3:
                    sdr.polygon(pp, fill=_c2_color4(fill))
                if border_w and border_w > 0 and border_col is not None:
                    bw = max(1, int(round(border_w * k)))
                    sdr.line(pp, fill=_c2_color4(border_col), width=bw, joint='curve')
                    rr = bw / 2.0
                    for ex, ey in (pp[0], pp[-1]):
                        if rr >= 0.5:
                            sdr.ellipse([ex - rr, ey - rr, ex + rr, ey + rr], fill=_c2_color4(border_col))
            try:
                im = sub_im.resize((iw, ih), Image.LANCZOS) if ss > 1 else sub_im
            except Exception:
                im = sub_im
        return im
    rad = max(0.0, float(radius or 0) * scale)
    rad = min(rad, min(iw, ih) / 2.0)
    if fill is not None:
        fc = _c2_color4(fill)
        box = [0, 0, iw - 1, ih - 1]
        if rad > 0.5:
            dr.rounded_rectangle(box, radius=rad, fill=fc)
        else:
            dr.rectangle(box, fill=fc)
    if border_w and border_w > 0 and border_col is not None:
        bc = _c2_color4(border_col)
        bw = max(1, int(round(border_w * scale)))
        box = [bw // 2, bw // 2, iw - 1 - bw // 2, ih - 1 - bw // 2]
        if rad > 0.5:
            dr.rounded_rectangle(box, radius=max(0.0, rad - bw / 2.0), outline=bc, width=bw)
        else:
            dr.rectangle(box, outline=bc, width=bw)
    return im

def _c2_gradient_lut(colors, n=1024):
    np = _c2_np()
    if not colors:
        return None
    if len(colors) == 1:
        c = _c2_color4(colors[0])
        if np is not None:
            return np.tile(np.array(c, dtype=np.uint8), (n, 1))
        return [c] * n
    if np is not None:
        arr = np.array([_c2_color4(c) for c in colors], dtype=np.float32)
        k = len(arr)
        xs = np.linspace(0.0, 1.0, n, dtype=np.float32)
        pos = xs * (k - 1)
        i0 = np.floor(pos).astype(np.int32)
        i0 = np.clip(i0, 0, k - 2)
        fr = (pos - i0)[:, None]
        out = arr[i0] * (1.0 - fr) + arr[i0 + 1] * fr
        return np.clip(out, 0, 255).astype(np.uint8)
    out = []
    k = len(colors)
    for i in range(n):
        u = i / max(1, n - 1) * (k - 1)
        j = min(int(u), k - 2)
        fr = u - j
        a, b = _c2_color4(colors[j]), _c2_color4(colors[j + 1])
        out.append(tuple(int(round(a[q] + (b[q] - a[q]) * fr)) for q in range(4)))
    return out

def _c2_gradient_tex(w, h, grad, radius=0.0, scale=1.0):
    iw, ih = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    colors = grad.get('colors') or [(255, 255, 255, 255), (0, 0, 0, 255)]
    np = _c2_np()
    if np is not None:
        lut = _c2_gradient_lut(colors, 1024)
        yy, xx = np.mgrid[0:ih, 0:iw].astype(np.float32)
        u = xx / max(1.0, iw - 1.0)
        v = 1.0 - yy / max(1.0, ih - 1.0)   # 图像行 0 在上，梯度坐标 y 向上
        sp, ep = grad.get('start_point', (0.5, 0.0)), grad.get('end_point', (0.5, 1.0))
        dx, dy = ep[0] - sp[0], ep[1] - sp[1]
        gtype = str(grad.get('type', 'axial')).lower()
        if gtype in ('radial', 'circle'):
            r = math.hypot(dx, dy) or 1.0
            t = np.sqrt((u - sp[0]) ** 2 + (v - sp[1]) ** 2) / r
        elif gtype in ('conic', 'conical'):
            t = (np.arctan2(v - sp[1], u - sp[0]) + math.pi) / (2.0 * math.pi)
        else:
            den = dx * dx + dy * dy
            if den < 1e-9:
                t = np.zeros_like(u)
            else:
                t = ((u - sp[0]) * dx + (v - sp[1]) * dy) / den
        idx = np.clip((t * 1023.0).astype(np.int32), 0, 1023)
        arr = lut[idx]
        im = Image.fromarray(arr, 'RGBA')
    else:
        im = Image.new('RGBA', (iw, ih), _c2_color4(colors[0]))
        dr = ImageDraw.Draw(im)
        c0, c1 = _c2_color4(colors[0]), _c2_color4(colors[-1])
        for y in range(ih):
            t = y / max(1, ih - 1)
            c = tuple(int(round(c0[q] + (c1[q] - c0[q]) * t)) for q in range(4))
            dr.line([(0, y), (iw, y)], fill=c)
    # 圆角蒙版
    rad = max(0.0, float(radius or 0) * scale)
    rad = min(rad, min(iw, ih) / 2.0)
    if rad > 0.5:
        mask = Image.new('L', (iw, ih), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, iw - 1, ih - 1], radius=rad, fill=255)
        a = im.getchannel('A')
        a = ImageChops.multiply(a, mask)
        im.putalpha(a)
    return im

def _c2_text_tex(node, w, h, scale, p=None):
    p = p or _c2_node_base_params(node)
    iw, ih = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    im = Image.new('RGBA', (iw, ih), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    fill = p.get('fill')
    rad = max(0.0, float(p.get('corner', 0.0) or 0) * scale)
    rad = min(rad, min(iw, ih) / 2.0)
    if fill is not None:
        fc = _c2_color4(fill)
        if rad > 0.5:
            dr.rounded_rectangle([0, 0, iw - 1, ih - 1], radius=rad, fill=fc)
        else:
            dr.rectangle([0, 0, iw - 1, ih - 1], fill=fc)
    if p.get('border_w', 0) > 0 and p.get('border_col') is not None:
        bw = max(1, int(round(p['border_w'] * scale)))
        bc = _c2_color4(p['border_col'])
        if rad > 0.5:
            dr.rounded_rectangle([bw // 2, bw // 2, iw - 1 - bw // 2, ih - 1 - bw // 2],
                                 radius=max(0.0, rad - bw / 2.0), outline=bc, width=bw)
        else:
            dr.rectangle([bw // 2, bw // 2, iw - 1 - bw // 2, ih - 1 - bw // 2], outline=bc, width=bw)
    txt = p.get('text')
    if txt is not None and str(txt) != '':
        txt = str(txt)
        aligned = node.get('text_align', 'left')
        tc = _c2_color4(p.get('text_color') or (255, 255, 255, 255))
        fs_pt = float(node.get('font_size') or max(8.0, h * 0.5))
        font = _load_caml_font(max(1.0, fs_pt * scale), node.get('font_name', ''))
        if font is not None:
            lines = txt.split('\n') if '\n' in txt else [txt]
            if node.get('wrapped'):
                wrapped_lines = []
                max_w = max(1.0, iw - fs_pt * scale * 0.2)
                for ln in lines:
                    if not ln:
                        wrapped_lines.append('')
                        continue
                    cur = ''
                    for ch in ln:
                        test = cur + ch
                        try:
                            tw = dr.textlength(test, font=font)
                        except Exception:
                            tw = len(test) * fs_pt * scale * 0.6
                        if tw > max_w and cur:
                            wrapped_lines.append(cur)
                            cur = ch
                        else:
                            cur = test
                    if cur:
                        wrapped_lines.append(cur)
                lines = wrapped_lines or ['']
            try:
                asc, desc = font.getmetrics()
                line_h = asc + desc
            except Exception:
                line_h = int(fs_pt * scale * 1.2)
            total_h = line_h * len(lines)
            y = (ih - total_h) // 2
            for ln in lines:
                try:
                    tw = dr.textlength(ln, font=font)
                except Exception:
                    tw = len(ln) * fs_pt * scale * 0.6
                if aligned == 'center':
                    x = (iw - tw) / 2.0
                elif aligned in ('right', 'trailing'):
                    x = iw - tw
                else:
                    x = 0.0
                try:
                    dr.text((x, y), ln, font=font, fill=tc)
                except Exception:
                    pass
                y += line_h
    return im

def _c2_tex_scale(w, h):
    mx = max(1.0, float(w), float(h))
    sf = 3.0 if mx <= 400 else (2.0 if mx <= 800 else (1.6 if mx <= 1600 else 1.0))
    sf = max(0.35, min(sf, 1800.0 / mx))
    # 小图层保持足够清晰度
    if mx < 120:
        sf = max(sf, min(4.0, 360.0 / mx))
    return sf

def _c2_has_dynamic_visual(node, states):
    sid = node['sid']
    for sd in states.values():
        kv = sd.get(sid)
        if not kv:
            continue
        for k in ('backgroundColor', 'colors', 'cornerRadius', 'borderWidth', 'string', 'foregroundColor'):
            if k in kv:
                return True
    for a in node.get('anims', []):
        if a.get('kp') in ('backgroundColor', 'colors', 'cornerRadius', 'borderWidth', 'string'):
            # 颜色/文本/圆角动画
            if a.get('kp') == 'colors' or a.get('kp') == 'backgroundColor' or a.get('kp') == 'string':
                return True
    return False

def _c2_materialize(pkg, layers, states):
    n = 0
    for L in layers:
        node = L['node']
        dyn_visual = _c2_has_dynamic_visual(node, states)
        L['dyn_visual'] = bool(dyn_visual or L.get('emitter') or L.get('liquid') or
                               (L.get('video') and len(L['video'].get('frames') or []) > 1))
        if L.get('src'):
            L['asset'] = L['src']
            continue
        if L.get('emitter') or L.get('liquid'):
            L['asset'] = None
            continue
        if L.get('video') and not L.get('src'):
            fr = L['video'].get('frames') or []
            L['asset'] = fr[0] if fr else None
            continue
        needs_tex = (node.get('fill') is not None or node.get('gradient') is not None or
                     node.get('text') is not None or (node.get('border_w', 0) > 0) or
                     node.get('corner', 0) > 0 or node.get('shape_path'))
        if not needs_tex:
            L['asset'] = None
            continue
        # 只对「静态视觉」生成纹理；动态颜色/文本/渐变的在渲染时实时栅格化
        if not dyn_visual:
            try:
                w, h = node['bw'], node['bh']
                sf = _c2_tex_scale(w, h)
                p = _c2_node_base_params(node)
                p = _c2_apply_state_params(p, node, states, 'Locked')
                # 如果三态下静态几何不同（宽高），纹理仍按原始 bounds；几何由参数控制
                if node.get('gradient') is not None:
                    cols = p.get('gradient_colors') or node['gradient']['colors']
                    grad = dict(node['gradient']); grad['colors'] = cols
                    im = _c2_gradient_tex(w, h, grad, p.get('corner', 0.0), sf)
                    if p.get('border_w', 0) > 0 and p.get('border_col') is not None:
                        b = _c2_shape_tex(w, h, None, p.get('corner', 0.0), p['border_w'], p.get('border_col'), sf)
                        im = Image.alpha_composite(im, b)
                elif node.get('text') is not None:
                    im = _c2_text_tex(node, w, h, sf, p)
                else:
                    im = _c2_shape_tex(w, h, p.get('fill'), p.get('corner', 0.0),
                                       p.get('border_w', 0), p.get('border_col'), sf,
                                       path=node.get('shape_path'))
                key = '__camlv2__%d_%s' % (n, L.get('raw_id') or L.get('id', '') or 'x')
                n += 1
                pkg.setdefault('orig', {})[key] = im
                L['asset'] = key
                L['tex_scale'] = sf
            except Exception:
                L['asset'] = None
                L['dyn_visual'] = True
        else:
            L['asset'] = None
    # 如果某层没素材也没动态视觉/矢量内容，保留 asset None
    return

def _c2_finalize_pkg(pkg, bg_layers, fl_layers, fg_layers, states_groups, transitions_groups):
    # 跳过与画布底色相同的整屏纯色根层
    W, H = pkg['W'], pkg['H']
    back_rgb = pkg['back_rgb']
    for _ls in (bg_layers, fl_layers, fg_layers):
        out = []
        for L in _ls:
            if (not L.get('_v2') and L.get('asset') is None and L.get('fill') == back_rgb
                    and not L.get('text') and L.get('w', 0) >= W * 0.98 and L.get('h', 0) >= H * 0.98):
                continue
            if (L.get('_v2') and not L.get('src') and not L.get('gradient') and not L.get('text')
                    and L.get('fill') is not None and tuple(L['fill'][:3]) == tuple(back_rgb)
                    and not L.get('emitter') and not L.get('liquid') and not L.get('video')
                    and len(L.get('chain') or []) <= 1   # v1.3.21: 只有文档根层才可能是画布底色；嵌套的整屏黑/白底板（wiiFIX、i_am_in Dark）必须保留
                    and L.get('base_w', 0) >= W * 0.98 and L.get('base_h', 0) >= H * 0.98):
                # 只跳过没有任何子层视觉效果影响的纯底色层；对于 _v2 层的子层已经独立成 leaf，可安全跳过
                continue
            out.append(L)
        _ls[:] = out

def parse_tendies(pkg_path, password=None, variant=None):
    """v1.3.16：全量 CAPlayground / PosterKit .tendies 解析入口。旧版结构解析失败时自动回退旧解析器。"""
    try:
        return _parse_tendies_v2(pkg_path, password, variant=variant)
    except Exception as _e2:
        try:
            return _parse_tendies_legacy(pkg_path, password)
        except Exception:
            raise _e2


def _parse_tendies_heic_backup(z, names, variant=None):
    """v1.3.20：兼容“设备备份式”苹果合集壁纸包（iOS 26 Light Beams / iPad mini 等）。
    这类包没有 .ca/main.caml，只有各 descriptor 下的 Wallpaper.plist + HEIC 图片；
    Wallpaper.plist 的 assets.lockAndHome.default/dark 分别对应浅色/深色外观。"""
    import plistlib as _pl
    def _clean_name(n):
        return not (n.startswith('__MACOSX') or '/__MACOSX/' in n or n.split('/')[-1].startswith('._'))
    ns = [n for n in names if _clean_name(n) and not n.endswith('/')]
    plists = [n for n in ns if n.lower().endswith('/wallpaper.plist')]
    if not plists:
        # v1.3.21: PhotosPosterProvider 备份容器（PRBPosterExtensionDataStore）。
        # 没有 Wallpaper.plist / CAML，每个 descriptor 的 output.layerStack 下只有
        # portrait-layer_background.HEIC + 景深 settling 视频；用背景 HEIC 作为静态壁纸。
        _pgs = {}
        for n in ns:
            low = n.lower()
            if not low.endswith(('.heic', '.heif', '.jpg', '.jpeg', '.png')):
                continue
            if 'thumbnail' in low or '/proxy.' in low or '/adjusted.' in low:
                continue
            m = re.search(r'(?:^|/)descriptors/([^/]+)/', n)
            if not m:
                if 'output.layerstack' not in low and 'portrait-layer' not in low:
                    continue
                k = 'p:%s' % os.path.dirname(n)
            else:
                k = 'd:' + m.group(1)
            pri = 0 if 'portrait-layer_background' in low else (1 if 'output.layerstack' in low else 2)
            prev = _pgs.get(k)
            if prev is None or pri < prev[0]:
                _pgs[k] = (pri, n)
        if _pgs:
            _vs = []
            for i, (k, (_, asset)) in enumerate(sorted(
                    _pgs.items(), key=lambda kv: -z.getinfo(kv[1][1]).file_size if kv[1][1] in names else 0)):
                _vs.append(dict(key=k, label='Photos 壁纸 %d' % (i + 1), family='universal',
                                items=[dict(plist='', base='', pl={}, light=asset, dark=asset,
                                            state_imgs={})]))
            plists = []  # 走下方公共组装逻辑
        else:
            return None
    def _desc_key(path):
        m = re.search(r'(?:^|/)descriptors/([^/]+)/', path)
        if m:
            return 'd:' + m.group(1)
        m = re.search(r'([^/]+)\.wallpaper/', path)
        return 'w:' + (m.group(1) if m else os.path.dirname(path))
    def _resolve(base, fn):
        if not fn:
            return None
        cand = (base + '/' + str(fn)).replace('\\', '/')
        low = cand.lower()
        for n in ns:
            if n.replace('\\', '/').lower() == low:
                return n
        bn = str(fn).replace('\\', '/').split('/')[-1].lower()
        for n in ns:
            if n.split('/')[-1].lower() == bn:
                return n
        return None
    def _pick_asset(entry):
        if not isinstance(entry, dict):
            return None
        for k in ('fullSizeImageFileName', 'imageFileName', 'fileName'):
            if entry.get(k):
                return entry.get(k)
        return None
    groups = {}
    for pn in sorted(plists):
        base = os.path.dirname(pn)
        try:
            d = _pl.loads(z.read(pn))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        assets = d.get('assets') if isinstance(d.get('assets'), dict) else {}
        lh = assets.get('lockAndHome') if isinstance(assets.get('lockAndHome'), dict) else {}
        if not lh and isinstance(assets.get('default'), dict):
            lh = assets
        light_fn = _pick_asset(lh.get('default'))
        dark_fn = _pick_asset(lh.get('dark'))
        # 兼容 assets 直接按状态命名的结构
        state_imgs = {}
        for sk in ('lock', 'home', 'sleep'):
            if isinstance(assets.get(sk), dict):
                fn = _pick_asset(assets[sk])
                if fn:
                    state_imgs[sk] = fn
        light = _resolve(base, light_fn) if light_fn else None
        dark = _resolve(base, dark_fn) if dark_fn else None
        if not light and not dark:
            # 退化：取同目录任意非缩略图 HEIC/JPEG/PNG
            cands = []
            for n in ns:
                if not n.startswith(base + '/'):
                    continue
                low = n.lower()
                if low.endswith(('.heic', '.heif', '.jpg', '.jpeg', '.png')) and 'thumbnail' not in low:
                    cands.append(n)
            cands.sort()
            if cands:
                light = cands[0]
        if not light and not dark:
            continue
        key = _desc_key(pn)
        raw_label = str(d.get('name') or '').strip()
        if not raw_label:
            m = re.search(r'\.wallpaper/([^/]+)\.wallpaper/', pn)
            raw_label = re.sub(r'^\d+\.', '', m.group(1)) if m else key.split(':', 1)[-1][:8]
        raw_label = re.sub(r'[-_]+', ' ', raw_label).strip() or key.split(':', 1)[-1][:8]
        blob = ' '.join([pn, light or '', dark or '', str(d.get('logicalScreenClass') or '')]).lower()
        fam = 'ipad' if '~ipad' in blob else ('iphone' if '~iphone' in blob else 'universal')
        groups.setdefault(key, dict(key=key, label=raw_label, family=fam, items=[]))
        # 同 descriptor 多版本：优先有图的第一个
        if not groups[key]['items']:
            groups[key]['items'].append(dict(plist=pn, base=base, pl=d, light=light, dark=dark,
                                             state_imgs=state_imgs))
    if plists:
        variants = [v for v in sorted(groups.values(), key=lambda v: v['key']) if v['items']]
    else:
        variants = _vs
    if not variants:
        return None
    chosen = 0
    if variant is not None and variants:
        if isinstance(variant, str):
            for i, v in enumerate(variants):
                if v['key'] == variant or v['label'] == variant:
                    chosen = i; break
        else:
            try:
                chosen = int(variant)
            except Exception:
                chosen = 0
            if chosen < 0 or chosen >= len(variants):
                chosen = 0
    vv = variants[chosen]
    it = vv['items'][0]
    base, pl = it['base'], it['pl']
    light = it['light']
    dark = it['dark'] or light
    # 若包内同时提供 lock/home/sleep 分开的图片，则按状态独立使用
    state_imgs = {}
    for sk in ('lock', 'home', 'sleep'):
        fn = it['state_imgs'].get(sk)
        r = _resolve(base, fn) if fn else None
        if r:
            state_imgs[sk] = r
    # 图片像素尺寸作为画布尺寸，按原始比例交给设备视口裁切
    from PIL import Image as _Image
    def _dims(asset):
        try:
            im = _Image.open(io.BytesIO(z.read(asset)))
            return int(im.width), int(im.height)
        except Exception:
            return 1, 1
    W, H = _dims(light or dark)
    if state_imgs:
        W, H = _dims(next(iter(state_imgs.values())))
    layers = []
    states = {'Locked': {}, 'Unlock': {}, 'Sleep': {}}
    def _mk_layer(lid, asset, op0=1.0):
        base_name = asset.replace('\\', '/')
        return dict(id=lid, w=float(W), h=float(H), x=W * 0.5, y=H * 0.5, z=0.0,
                    op=op0, op_base=op0, hidden=0.0, rot=0.0, sx=1.0, sy=1.0,
                    anims=[], asset=base_name)
    if state_imgs:
        # 每个状态各自指定图片的变体：三条独立图层，按状态显隐
        for sk, asset in state_imgs.items():
            st_name = {'lock': 'Locked', 'home': 'Unlock', 'sleep': 'Sleep'}[sk]
            lid = 'bg:%s' % sk
            layers.append(_mk_layer(lid, asset))
            for s in states:
                states[s][lid] = {'opacity': 1.0 if s == st_name else 0.0}
        _have = {'lock': 'Locked', 'home': 'Unlock', 'sleep': 'Sleep'}
        _missing = [states_s for k, states_s in _have.items() if k not in state_imgs]
        if _missing and (light or dark):
            layers.append(_mk_layer('bg:fallback', light or dark))
            for s in _missing:
                states[s]['bg:fallback'] = {'opacity': 1.0}
    elif light and dark and light != dark:
        # 浅色用于锁屏/桌面，深色用于全天候息屏
        layers.append(_mk_layer('bg:light', light))
        layers.append(_mk_layer('bg:dark', dark))
        for lid in ('bg:light', 'bg:dark'):
            for s in states:
                states[s][lid] = {'opacity': 0.0}
        states['Locked']['bg:light'] = {'opacity': 1.0}
        states['Unlock']['bg:light'] = {'opacity': 1.0}
        states['Sleep']['bg:dark'] = {'opacity': 1.0}
    else:
        layers.append(_mk_layer('bg:wall', light or dark))
        for s in states:
            states[s]['bg:wall'] = {'opacity': 1.0}
    pkg = dict(z=z, W=W, H=H, back_rgb=(0, 0, 0), family=vv['family'],
               groups=[(layers, states), ([], {}), ([], {})],
               transitions=[[], [], []], has_transitions=False,
               period=0.0, anim_count=0, orig={}, resized={},
               variants=variants, variant_index=chosen, variant_key=vv['key'],
               variant_label=vv['label'])
    # 预读所有用到图片，尽早暴露坏图（也让 GUI 缓存尺寸信息）
    for L in layers:
        try:
            _b = _v2_read_asset_bytes(pkg, L['asset'])
            if _b is not None:
                _im = _Image.open(io.BytesIO(_b)).convert('RGBA')
                pkg['orig'][L['asset']] = _im
        except Exception:
            pass
    return pkg


def _parse_tendies_v2(pkg_path, password=None, variant=None):
    z = open_wallpaper_package(pkg_path, password)
    names = z.namelist()
    clean = []
    for n in names:
        if '__MACOSX' in n or n.split('/')[-1].startswith('._'):
            continue
        if n.lower().endswith('/main.caml') or n.lower().endswith('.ca/main.caml'):
            clean.append(n)
    if not clean:
        _bk = _parse_tendies_heic_backup(z, names, variant=variant)
        if _bk is not None:
            return _bk
        _low_ns = [n.lower() for n in names if '__MACOSX' not in n]
        if any('com.apple.mercuryposter' in n for n in _low_ns):
            raise ValueError('这是 iOS 26 的 MercuryPoster 系统生成型壁纸包，包内只有外观配置、没有图片或 CAML 图层，无法离线还原画面')
        raise ValueError('包里找不到任何 .ca/main.caml（不是 .tendies 或为新格式）')
    # v1.3.17: 多 descriptor 合集包（iPhone14/15Pro/iPadAir 等苹果默认壁纸）只取一个合集项，避免把多套壁纸混成一个包
    def _desc_key(path):
        m = re.search(r'(?:^|/)descriptors/([^/]+)/', path)
        if m:
            return 'd:' + m.group(1)
        m = re.search(r'([^/]+)\.wallpaper/', path)
        return 'w:' + (m.group(1) if m else path)
    _dgroups = {}
    for _n in clean:
        _dgroups.setdefault(_desc_key(_n), []).append(_n)
    def _v_fam(names_):
        if any('~iphone' in x.lower() for x in names_):
            return 'iphone'
        if any('~ipad' in x.lower() for x in names_):
            return 'ipad'
        return 'universal'
    def _v_usable(names_):
        for _nn in names_:
            _seg = _nn.rsplit('/main.caml', 1)[0].split('/')[-1].lower()
            if 'background' in _seg or 'wallpaper' in _seg:
                return True
        return True
    def _v_label(key, names_):
        for _nn in names_:
            _m = re.search(r'/([^/]+)\.wallpaper/', _nn)
            if _m:
                _raw = re.sub(r'^\d+\.', '', _m.group(1))
                _raw = re.sub(r'-\d+w-\d+h@\d+x(?:~[a-z]+)?$', '', _raw)
                _raw = re.sub(r'-[A-Za-z]{1,3}\d+(?:-[A-Za-z]{1,3}\d+)*$', '', _raw)
                _raw = _raw.replace('_', ' ').strip(' -')
                if _raw:
                    return _raw
        return key.split(':', 1)[-1][:8]
    _all_keys = sorted(_dgroups.keys(), key=lambda k: (
        0 if any('~iphone' in x.lower() for x in _dgroups[k]) else
        (1 if any('~ipad' in x.lower() for x in _dgroups[k]) else 2), k))
    _variants = [dict(key=_k, label=_v_label(_k, _dgroups[_k]), family=_v_fam(_dgroups[_k]))
                 for _k in _all_keys if _v_usable(_dgroups[_k])]
    if not _variants:
        _variants = [dict(key=_all_keys[0], label=_v_label(_all_keys[0], _dgroups[_all_keys[0]]),
                          family=_v_fam(_dgroups[_all_keys[0]]))] if _all_keys else []
    # v1.3.21: appearanceAware 包带 Light/Dark 两套完整状态（如 AnimalCrossingSeasons 浅色粉彩 / 深色星空、
    # WiiBeer 浅色蓝天 / 深色夜空）。检测 CAML 中是否同时存在 Light/Dark 状态名，若存在则把每个
    # descriptor 变体拆成「浅色 / 深色」两项供下拉选择，默认浅色（默认深色以匹配官网预览，浅色可在外观变体切换）。
    _ld_desc = {}
    for _k, _ns in _dgroups.items():
        _has_l = _has_d = False
        for _nn in _ns:
            if not _nn.lower().endswith('/main.caml'):
                continue
            try:
                _s0 = z.read(_nn).decode('utf-8', 'ignore')
            except Exception:
                continue
            if re.search(r'<LKState\s+name="[^"]*Light"', _s0):
                _has_l = True
            if re.search(r'<LKState\s+name="[^"]*Dark"', _s0):
                _has_d = True
            if _has_l and _has_d:
                break
        _ld_desc[_k] = bool(_has_l and _has_d)
    if any(_ld_desc.get(v['key']) for v in _variants):
        _vnew = []
        for _v in _variants:
            if _ld_desc.get(_v['key']):
                for _ap, _suf in (('light', '浅色'), ('dark', '深色')):
                    _nk = _ap[0].upper() + ':' + _v['key']
                    _dgroups[_nk] = _dgroups[_v['key']]
                    _vnew.append(dict(key=_nk, label=_v['label'] + ' · ' + _suf, family=_v['family'],
                                      _appearance=_ap, _base_key=_v['key']))
            else:
                _vnew.append(_v)
        _variants = _vnew
    # 同名标签（如 5 个 Custom 季节）追加序号，方便区分
    _lbases = {}
    for _v in _variants:
        _lb = _v['label']; _lbases.setdefault(_lb, 0); _lbases[_lb] += 1
    _lseen = {}
    for _v in _variants:
        _lb = _v['label']
        if _lbases.get(_lb, 0) > 1:
            _lseen[_lb] = _lseen.get(_lb, 0) + 1
            _v['label'] = _lb + ' ' + str(_lseen[_lb])
    _chosen = 0
    if variant is not None and _variants:
        if isinstance(variant, str):
            for _i, _v in enumerate(_variants):
                if _v['key'] == variant or _v['label'] == variant:
                    _chosen = _i; break
        else:
            try:
                _chosen = int(variant)
            except Exception:
                _chosen = 0
            if _chosen < 0 or _chosen >= len(_variants):
                _chosen = 0
    else:
        # v1.3.24: appearanceAware 包（Light/Dark 双外观）默认选深色 —— 官网预览（如 Snoopy 深蓝夜空）
        # 都是深色外观；之前默认浅色导致打开 Snoopy 看到米黄底，误以为渲染不对。浅色仍可在“外观变体”切换。
        for _i, _v in enumerate(_variants):
            if _v.get('_appearance') == 'dark':
                _chosen = _i; break
    if _variants:
        clean = _dgroups[_variants[_chosen]['key']]
    _prefer_dark = (_variants[_chosen].get('_appearance') == 'dark') if _variants else False
    if os.environ.get('WALLSIM_DARK', '') == '1' and any(_v.get('_appearance') for _v in _variants):
        _prefer_dark = True
    # 兼容 Wallpaper.plist appearanceAware（无 Light/Dark 命名状态时按原逻辑不强制深色）
    # 分类每个文档：family / 文档类型
    _has_bg_name = any('background' in _n.rsplit('/main.caml', 1)[0].split('/')[-1].lower() for _n in clean)
    docs = []
    for n in clean:
        low = n.lower()
        fam = 'iphone' if '~iphone' in low else ('ipad' if '~ipad' in low else 'universal')
        seg = n.rsplit('/main.caml', 1)[0].split('/')[-1].lower()
        if 'background' in seg:
            dt = 'Background'
        elif 'floating' in seg:
            dt = 'Floating'
        elif 'foreground' in seg:
            dt = 'Foreground'
        elif seg == 'wallpaper.ca' or ('wallpaper' in seg and 'background' not in seg and not _has_bg_name):
            dt = 'Combined'
        else:
            try:
                txt = z.read(n).decode('utf-8', 'ignore').lower()
            except Exception:
                txt = ''
            if _has_bg_name:
                # v1.3.21: 分文件包里使用自定义文件名（如 iOSBackupThings 的 spinnyspinny.ca 实为 Floating）
                if 'name="foreground"' in txt and 'name="floating"' not in txt:
                    dt = 'Foreground'
                else:
                    dt = 'Floating'
            elif 'name="background"' in txt or 'name="floating"' in txt:
                dt = 'Combined'
            else:
                dt = 'Background' if not any(x['dt'] == 'Background' for x in docs) else 'Floating'
        try:
            sz = len(z.read(n)) if hasattr(z, 'read') else 0
        except Exception:
            sz = 0
        docs.append(dict(path=n, base=n.rsplit('/main.caml', 1)[0], family=fam, dt=dt, size=sz))
    # 选择 family：iPhone 优先，其次 iPad，再次通用（单文件 wallpaper.ca 通常无后缀）
    fam = None
    for f in ('iphone', 'ipad', 'universal'):
        fdocs = [d for d in docs if d['family'] == f]
        if any(d['dt'] in ('Background', 'Combined') for d in fdocs):
            fam = f
            break
    if fam is None:
        raise ValueError('包里找不到 iPhone/iPad 版的 Background/Wallpaper caml（不是 .tendies 或为新格式）')
    fdocs = [d for d in docs if d['family'] == fam]
    # 同类型多版本取文件最大（通常内容最全）；Combined 与分文件同时存在时优先分文件（更新更完整）
    by_dt = {}
    for d in fdocs:
        if d['dt'] not in by_dt or d['size'] > by_dt[d['dt']]['size']:
            by_dt[d['dt']] = d
    use_combined = ('Combined' in by_dt) and ('Background' not in by_dt)
    parsed = []
    if use_combined:
        d = by_dt['Combined']
        s = z.read(d['path']).decode('utf-8', 'ignore')
        doc = _c2_parse_doc(s, d['base'], 'wp', 'Combined', prefer_dark=_prefer_dark)
        parsed.append((d, doc))
    else:
        for dt, pfx in (('Background', 'bg'), ('Floating', 'fl'), ('Foreground', 'fg')):
            d = by_dt.get(dt)
            if not d:
                continue
            s = z.read(d['path']).decode('utf-8', 'ignore')
            doc = _c2_parse_doc(s, d['base'], pfx, dt, prefer_dark=_prefer_dark)
            parsed.append((d, doc))
        if not parsed and 'Combined' in by_dt:
            d = by_dt['Combined']
            s = z.read(d['path']).decode('utf-8', 'ignore')
            doc = _c2_parse_doc(s, d['base'], 'wp', 'Combined', prefer_dark=_prefer_dark)
            parsed.append((d, doc))
    if not parsed:
        raise ValueError('包里找不到可用的 Background/Wallpaper caml')
    # 汇总
    W = H = 0
    bgcol = None
    states_groups = [{}, {}, {}]
    trans_groups = [[], [], []]
    group_layers = [[], [], []]
    use_begin = [None, None, None]
    for d, doc in parsed:
        dt = d['dt']
        for r in doc['roots']:
            if doc['root_bounds'] and doc['root_bounds'][0] > 2 and doc['root_bounds'][1] > 2 and W == 0:
                W, H = int(round(doc['root_bounds'][0])), int(round(doc['root_bounds'][1]))
        if bgcol is None and doc['bgcol'] is not None:
            bgcol = doc['bgcol']
        # v1.3.21: 个别包不同视图的 CANVAS 尺寸不一致（如 Static_iOS_Internal 的 Background=390×844、
        # Floating=2412×5244；iSoda 的 Background=3176²、Floating=428×926）。把非主画布的根层
        # 用「单一等比缩放 + 居中」映射到主画布，只改根层 transform，不改 bounds / 子层坐标（避免双重缩放）。
        try:
            _rb = doc.get('root_bounds')
            if _rb and _rb[0] > 2 and _rb[1] > 2 and W > 2 and H > 2 and dt != 'Combined':
                _kx = float(W) / float(_rb[0]); _ky = float(H) / float(_rb[1])
                if abs(_kx - 1.0) > 0.02 or abs(_ky - 1.0) > 0.02:
                    _kfit = min(_kx, _ky)
                    _rw, _rh = float(_rb[0]), float(_rb[1])
                    for _r in doc['roots']:
                        _opx, _opy = _r.get('px', 0.0), _r.get('py', 0.0)
                        _r['px'] = (_opx - _rw * 0.5) * _kfit + W * 0.5
                        _r['py'] = (_opy - _rh * 0.5) * _kfit + H * 0.5
                        _r['sx'] = _r.get('sx', 1.0) * _kfit
                        _r['sy'] = _r.get('sy', 1.0) * _kfit
        except Exception:
            pass
        leaves = _c2_flatten_doc(doc)
        # 合并状态到组
        if dt == 'Combined':
            for L in leaves:
                v = L.get('view', '')
                gi = 0 if v == 'Background' else (2 if v == 'Foreground' else 1)
                group_layers[gi].append(L)
            for st, sd in doc['states'].items():
                for gi in range(3):
                    states_groups[gi].setdefault(st, {}).update(sd)
            for gi in range(3):
                trans_groups[gi].extend(doc['transitions'])
        else:
            gi = {'Background': 0, 'Floating': 1, 'Foreground': 2}.get(dt, 1)
            group_layers[gi].extend(leaves)
            for st, sd in doc['states'].items():
                states_groups[gi].setdefault(st, {}).update(sd)
            trans_groups[gi].extend(doc['transitions'])
    if W <= 2 or H <= 2:
        # 退化包：按图层最大范围估算
        W = H = 0
        for ls in group_layers:
            for L in ls:
                W = max(W, int(round(L.get('base_w', 0) or 0)))
                H = max(H, int(round(L.get('base_h', 0) or 0)))
        W = max(W, 390); H = max(H, 844)
    back_rgb = bgcol or (0, 0, 0)
    _variant_list = [dict(index=_i, key=_v['key'], label=_v['label'], family=_v['family'])
                     for _i, _v in enumerate(_variants)]
    _variant_cur = _variant_list[_chosen] if (0 <= _chosen < len(_variant_list)) else dict(index=0, key='default', label='默认', family=fam)
    pkg = dict(z=z, W=W, H=H, back_rgb=tuple(back_rgb), family=fam, _v2=True,
               variants=_variant_list, variant_index=_variant_cur['index'],
               variant_key=_variant_cur['key'], variant_label=_variant_cur['label'],
               groups=[(group_layers[0], states_groups[0]),
                       (group_layers[1], states_groups[1]),
                       (group_layers[2], states_groups[2])],
               transitions=trans_groups, has_transitions=False,
               period=0.0, anim_count=0, orig={}, resized={})
    # 物化 + 计算基线字段
    for gi in range(3):
        _c2_materialize(pkg, group_layers[gi], states_groups[gi])
        for L in group_layers[gi]:
            info = _c2_eval_world(L, _c2_chain_params(L, states_groups[gi], 'Locked', 0.0))
            p = info['params']
            L['w'], L['h'], L['x'], L['y'] = info['w'], info['h'], info['x'], info['y']
            L['rot'] = info['rot']
            L['op'] = info['op']
            L['op_base'] = info['op']
            L['hidden'] = 1.0 if p.get('hidden') else 0.0
            L['sx'] = p.get('sx', 1.0); L['sy'] = p.get('sy', 1.0)
            L['z'] = L.get('zpos', 0.0) + info.get('depth', 0.0) * 0.0001
            L['fill'] = p.get('fill')
            L['blend'] = p.get('blend')
            L['_rich_info0'] = info
    # v1.3.17: 苹果 CollectionsPoster 包（如 iPhone 15 Pro 默认壁纸）的根图层是 3198×3198 大方画布，
    # 根图层 position 不在画布中心（2000,2000 才是手机屏幕中心）；按主视觉图层尺寸裁剪出真实屏幕视口。
    try:
        _ls0 = group_layers[0]
        if _ls0:
            _rootn = _ls0[0]['chain'][0]['node']
            _rx, _ry = _rootn.get('px', 0.0), _rootn.get('py', 0.0)
            if abs(_rx - W / 2.0) > 3 or abs(_ry - H / 2.0) > 3:
                _cands = [L for L in _ls0 if L.get('asset') and L.get('w', 0) > 0 and L.get('h', 0) > 0 and not L.get('is3d')]
                if _cands:
                    _main = max(_cands, key=lambda L: L['w'] * L['h'])
                    _vw, _vh = float(_main['w']), float(_main['h'])
                    if _vw >= 100 and _vh >= 100 and _vw < W * 0.95 and _vh < H * 0.95:
                        _vcx, _vcy = float(_main['x']), float(_main['y'])
                        pkg['view_rect'] = (_vcx - _vw / 2.0, _vcy + _vh / 2.0, _vw, _vh)
                        pkg['W'], pkg['H'] = int(round(_vw)), int(round(_vh))
    except Exception:
        pass
    _c2_finalize_pkg(pkg, group_layers[0], group_layers[1], group_layers[2], states_groups, trans_groups)
    # 是否带高级特性：统一标记走 CPU 富渲染（GPU 继续服务普通 2D 包）
    has_rich = False
    has_3d = False
    for ls in group_layers:
        for L in ls:
            if L.get('liquid') or L.get('emitter') or L.get('video') or L.get('dyn_visual'):
                has_rich = True
            if L.get('blend') not in (None, '', 'normalBlendMode', 'normal'):
                has_rich = True
            if L.get('filters'):
                has_rich = True
            if L.get('is3d'):
                has_rich = True; has_3d = True
            if L.get('chain_state'):
                has_rich = True
            if L.get('gradient') is not None:
                # 静态渐变已物化成纹理，GPU 也能正常画；仅动态渐变需要富渲染
                if L.get('dyn_visual'):
                    has_rich = True
            if L.get('dyn_visual'):
                has_rich = True
    pkg['has_3d'] = has_3d
    pkg['use_cpu'] = bool(has_rich)
    pkg['rich'] = bool(has_rich)
    # 动画周期/anim_count
    period = 0.0; anim_count = 0
    for ls, sd in zip(group_layers, states_groups):
        for L in ls:
            for e in L.get('chain', []):
                for a in e['node'].get('anims', []):
                    anim_count += 1
                    dur = a.get('duration', 0.0) or 0.0
                    spd = abs(a.get('speed', 1.0) or 1.0)
                    if dur > 0 and spd > 0:
                        loop = dur / spd * (2.0 if a.get('auto') else 1.0)
                        period = max(period, loop)
            if L.get('emitter'):
                for c in L['emitter'].get('cells', []):
                    period = max(period, float(c.get('lifetime', 1.0) or 1.0))
            if L.get('video'):
                period = max(period, float(L['video'].get('duration', 1.0) or 1.0))
    pkg['period'] = period
    pkg['anim_count'] = anim_count
    pkg['_v2_time_static'] = (anim_count == 0 and not any(
        L.get('emitter') or L.get('video') for ls in group_layers for L in ls))
    # has_transitions 兼容
    pkg['has_transitions'] = (any(bool(tt) for tt in trans_groups) and
                              any(('Locked' in st and 'Unlock' in st)
                                  for st in states_groups))
    return pkg


def _parse_tendies_legacy(pkg_path, password=None):
    """解析 .tendies / .tendiex 壁纸包（iPhone 优先，兼容 iPad 包）：图层、状态值、关键帧动画。
    v1.3.15 起兼容 CAPlayground/PosterKit 常见写法：静态 transform scale、嵌套 sublayers、
    <contents src=...> 平铺写法、纯 backgroundColor 圆角形状、CATextLayer 文本、hidden 状态。"""
    z = open_wallpaper_package(pkg_path, password)
    names = z.namelist()
    pats = (
        ('iphone', re.compile(r'_(Background|Floating|Foreground)-(\d+)w-(\d+)h@(\d+)x~iphone\.ca/main\.caml$')),
        ('ipad', re.compile(r'_(Background|Floating|Foreground)-(\d+)w-(\d+)h@(\d+)x~ipad\.ca/main\.caml$')),
    )
    family, cands = None, {}
    for fam, pat in pats:
        c = {}
        for n in names:
            m = pat.search(n)
            if m:
                c.setdefault(m.group(1), []).append((int(m.group(2)), int(m.group(3)), int(m.group(4)), n))
        if 'Background' in c:
            family, cands = fam, c
            break
    if 'Background' not in cands:
        raise ValueError('包里找不到 iPhone/iPad 版的 Background caml（不是 .tendies 或为新格式）')
    bw, bh, bsc, bn = max(cands['Background'], key=lambda t: t[0] * t[1])
    W, H = bw, bh

    def group_caml(tag):
        lst = cands.get(tag)
        if not lst:
            return None, None
        same = [t for t in lst if (t[0], t[1]) == (bw, bh)]
        pick = same[0] if same else lst[0]
        n = pick[3]
        return z.read(n).decode('utf-8', 'ignore'), n.rsplit('/main.caml', 1)[0]

    def _tag(e):
        return e.tag.split('}')[-1]

    def parse_caml(s, base):
        layers, states, transitions, bgcol = [], {}, [], None
        root_bounds = [None]
        IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

        def _static_scale(tr, el=None):
            # v1.3.15: CAML 的 CALayer 静态 transform 属性里带 scale(sx, sy, 1)，
            # 例如 390×844 画布上的 390×274 壁纸层靠 scale(3.1,3.1,1) 铺满全屏；
            # 之前只读 state 里的 scale 且读错了 keyPath，导致层按 1× 渲染成中间一条小横幅。
            sx = sy = 1.0
            mm = re.search(r'scale\s*\(\s*([-+]?[0-9.eE]+)(?:\s*,\s*([-+]?[0-9.eE]+))?(?:\s*,[^)]*)?\)', tr or '')
            if mm:
                try:
                    sx = float(mm.group(1))
                    sy = float(mm.group(2)) if mm.group(2) is not None else sx
                except Exception:
                    sx = sy = 1.0
            if el is not None:
                for k in ('transform.scale.xy', 'transform.scale'):
                    if k in el.attrib:
                        try:
                            sx = sy = float(el.attrib[k])
                        except Exception:
                            pass
                        break
            return sx, sy

        def _static_rot(el):
            if 'transform.rotation.z' in el.attrib:
                try:
                    return float(el.attrib['transform.rotation.z'])
                except Exception:
                    pass
            tr = el.attrib.get('transform', '')
            mm = re.search(r'rotate\s*\(\s*([-+]?[0-9.eE]+)\s*deg', tr or '')
            if mm:
                try:
                    return math.radians(float(mm.group(1)))
                except Exception:
                    pass
            return 0.0

        def _parse_rgb(txt):
            try:
                p = [float(v) for v in str(txt).split()]
                if len(p) >= 3:
                    return tuple(int(round(min(1.0, max(0.0, v)) * 255)) for v in p[:3])
            except Exception:
                pass
            return None

        def _parse_anims(el):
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
            return anims

        def process_layer(el, parent_m):
            nonlocal bgcol
            a = el.attrib
            etype = _tag(el)
            try:
                bv = [float(v) for v in a.get('bounds', '0 0 1 1').split()]
            except Exception:
                bv = [0.0, 0.0, 1.0, 1.0]
            if len(bv) >= 4:
                # CGRect 语义：x y width height（width/height 是后两个数，负 origin 不能相减）
                bx, by, lw, lh = bv[0], bv[1], bv[2], bv[3]
            elif len(bv) == 2:
                bx, by, lw, lh = 0.0, 0.0, bv[0], bv[1]
            else:
                bx = by = 0.0
                lw = lh = 1.0
            if lw <= 0:
                lw = 1.0
            if lh <= 0:
                lh = 1.0
            if root_bounds[0] is None and lw > 2 and lh > 2:
                root_bounds[0] = (lw, lh)
            try:
                pv = [float(v) for v in a.get('position', '0 0').split()]
                px, py = (pv[0], pv[1]) if len(pv) >= 2 else (0.0, 0.0)
            except Exception:
                px = py = 0.0
            try:
                av = [float(v) for v in a.get('anchorPoint', '0.5 0.5').split()]
                ax, ay = (av[0], av[1]) if len(av) >= 2 else (0.5, 0.5)
            except Exception:
                ax = ay = 0.5
            try:
                op0 = float(a.get('opacity', '1') or 1)
            except Exception:
                op0 = 1.0
            hidden = a.get('hidden', '0') in ('1', 'true', 'YES', 'yes')
            try:
                zpos = float(a.get('zPosition', '0') or 0)
            except Exception:
                zpos = 0.0
            try:
                corner = float(a.get('cornerRadius', '0') or 0)
            except Exception:
                corner = 0.0
            sx, sy = _static_scale(a.get('transform', ''), el)
            rot = _static_rot(el)

            # 本层坐标系 -> 父层坐标系：T(position) * R(rot) * S(sx,sy) * T(-anchor*size)
            # bounds.origin 只影响子层坐标系（子层 point 相对 bounds.origin），不影响本层 frame 尺寸。
            ca, sa = math.cos(rot), math.sin(rot)
            local = _caml_mat_mul(
                (1.0, 0.0, 0.0, 1.0, px, py),
                _caml_mat_mul(
                    (ca, sa, -sa, ca, 0.0, 0.0),
                    _caml_mat_mul((sx, 0.0, 0.0, sy, 0.0, 0.0),
                                  (1.0, 0.0, 0.0, 1.0, -(ax * lw), -(ay * lh)))))
            world = _caml_mat_mul(parent_m, local)

            src = None
            fill = _parse_rgb(a.get('backgroundColor'))
            text = None
            text_color = None
            font_size = 0.0
            font_name = ''
            if etype == 'CATextLayer':
                for ch in el:
                    ct = _tag(ch)
                    if ct == 'string':
                        text = ch.attrib.get('value', '')
                    elif ct == 'font':
                        font_name = ch.attrib.get('value', '')
            for ch in el:
                ct = _tag(ch)
                if ct == 'contents':
                    # 兼容 <contents><CGImage src/></contents> 和 <contents type="CGImage" src="..."/>
                    if ch.attrib.get('src'):
                        src = ch.attrib.get('src')
                    else:
                        for g in ch:
                            if _tag(g) == 'CGImage':
                                src = g.attrib.get('src')
                elif ct == 'backgroundColor':
                    try:
                        bop = float(ch.attrib.get('opacity', '1') or 1)
                    except Exception:
                        bop = 1.0
                    if bop <= 0.001:
                        fill = None
                    elif ch.attrib.get('value'):
                        fill = _parse_rgb(ch.attrib['value']) or fill
                elif ct == 'string' and text is None:
                    text = ch.attrib.get('value', '')
            if 'foregroundColor' in a:
                text_color = _parse_rgb(a.get('foregroundColor'))
            try:
                font_size = float(a.get('fontSize', '0') or 0)
            except Exception:
                font_size = 0.0
            if bgcol is None and etype == 'CALayer' and a.get('backgroundColor') and fill is not None:
                bgcol = fill

            anims = _parse_anims(el)
            if src or fill is not None or text is not None:
                a_, b_, c_, d_, _tx, _ty = world
                sxw, syw = math.hypot(a_, b_), math.hypot(c_, d_)
                if sxw < 1e-4:
                    sxw = 1.0
                if syw < 1e-4:
                    syw = 1.0
                rotw = math.atan2(b_, a_)
                if _flip:
                    rotw = -rotw       # 翻转 y 轴后把旋转角还原为 CAML(y 向下) 语义
                cx, cy = _caml_mat_apply(world, lw * 0.5, lh * 0.5)
                L = dict(
                    id=a.get('id', ''), w=lw * sxw, h=lh * syw, x=cx, y=cy, z=zpos,
                    op=(0.0 if hidden else op0), op_base=op0, hidden=(1.0 if hidden else 0.0),
                    rot=rotw, sx=1.0, sy=1.0, anims=anims,
                    asset=(base + '/' + src) if src else None)
                if not src:
                    if fill is not None:
                        L['fill'] = fill
                        L['radius'] = corner
                    if text is not None:
                        L['text'] = text
                        L['text_color'] = text_color or fill or (255, 255, 255)
                        L['font_size'] = font_size or max(8.0, lh * 0.5)
                        L['font_name'] = font_name
                        L['text_align'] = a.get('alignmentMode', 'center')
                layers.append(L)

            # 子层坐标系：父层 bounds 坐标（原点为 bounds.origin）
            child_pm = _caml_mat_mul(world, (1.0, 0.0, 0.0, 1.0, -bx, -by))
            for ch in el:
                if _tag(ch) == 'sublayers':
                    for sub in ch:
                        if _tag(sub) in ('CALayer', 'CATextLayer'):
                            process_layer(sub, child_pm)

        root = ET.fromstring(s)
        # geometryFlipped=1 的 CAML（iPad/CAPlayground 常见）使用 y 向下坐标；
        # 用 F:(x,y)->(x,H-y) 把整棵树统一到本程序内部的 y 向上坐标，避免画面上下颠倒（阴影跑到头上）。
        _tops = [ch for ch in root if _tag(ch) in ('CALayer', 'CATextLayer')]
        if not _tops:
            _one = next((ch for ch in root.iter() if _tag(ch) in ('CALayer', 'CATextLayer')), None)
            if _one is not None:
                _tops = [_one]
        _flip = False
        _fh = 0.0
        if _tops:
            _a0 = _tops[0].attrib
            _flip = _a0.get('geometryFlipped', '0') in ('1', 'true', 'YES', 'yes')
            try:
                _bv0 = [float(v) for v in _a0.get('bounds', '0 0 1 1').split()]
                if len(_bv0) >= 4:
                    _fh = _bv0[3]
            except Exception:
                _fh = 0.0
        _root_ids = set(t.attrib.get('id', '') for t in _tops if t.attrib.get('id'))
        _base_m = (1.0, 0.0, 0.0, -1.0, 0.0, _fh) if (_flip and _fh > 0) else IDENT
        for ch in _tops:
            process_layer(ch, _base_m)
        # 解析 <LKState>：每层在各状态下的属性值
        for el in root.iter():
            if _tag(el) != 'LKState':
                continue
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
        # 翻转组的 state 位置值也在 y 向下坐标系里：position.y -> H - y（根层自身除外）
        if _flip and _fh > 0:
            for _sd in states.values():
                for _tid, _kv in _sd.items():
                    if _tid in _root_ids:
                        continue
                    if 'position.y' in _kv:
                        _kv['position.y'] = _fh - _kv['position.y']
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
        return layers, states, transitions, bgcol, root_bounds[0]

    so, base = group_caml('Background')
    bg_layers, bg_states, bg_trans, bg_col, bg_root = parse_caml(so, base)
    fl_layers, fl_states, fl_trans, fl_col, fl_root = [], {}, [], None, None
    sf, basef = group_caml('Floating')
    if sf:
        fl_layers, fl_states, fl_trans, fl_col, fl_root = parse_caml(sf, basef)
    fg_layers, fg_states, fg_trans, fg_col, fg_root = [], {}, [], None, None
    sfg, baseg = group_caml('Foreground')
    if sfg:
        fg_layers, fg_states, fg_trans, fg_col, fg_root = parse_caml(sfg, baseg)
    # v1.3.15: 画布尺寸以 CAML 根层 bounds 为准（如 iPad 包文件名 810×1080，但根画布可能是 3176×3176 方形设计）
    for _root in (bg_root, fl_root, fg_root):
        if _root and _root[0] > 1 and _root[1] > 1:
            W, H = int(round(_root[0])), int(round(_root[1]))
            break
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
    # 跳过与画布底色相同的整屏纯色根层（避免每台机型多烘焙一张无意义全屏纹理）
    for _ls in (bg_layers, fl_layers, fg_layers):
        _ls[:] = [L for L in _ls if not (
            L.get('asset') is None and L.get('fill') == back_rgb and not L.get('text')
            and L.get('w', 0) >= W * 0.98 and L.get('h', 0) >= H * 0.98)]
    pkg = dict(z=z, W=W, H=H, back_rgb=back_rgb, family=family,
               groups=[(bg_layers, bg_states), (fl_layers, fl_states), (fg_layers, fg_states)],
               transitions=trans_groups, has_transitions=has_transitions,
               period=period, anim_count=anim_count, orig={}, resized={})
    _materialize_caml_vectors(pkg)
    return pkg

def _anim_lerp_val(a, b, fr):
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)) and len(a) == len(b):
        return tuple(_anim_lerp_val(x, y, fr) for x, y in zip(a, b))
    if isinstance(a, str) or isinstance(b, str) or a is None or b is None:
        return b if fr >= 0.5 else a
    try:
        return a + (b - a) * fr
    except Exception:
        return b if fr >= 0.5 else a


def _eval_anim(an, t):
    dur, spd = an['duration'], an.get('speed', 1.0) or 1.0
    begin = an.get('begin', 0.0) or 0.0
    off = an.get('offset', 0.0) or 0.0
    tt = t - off
    if begin > 0.0:
        tt -= begin
    if tt < 0.0:
        tt = 0.0
    u = (tt * spd) / dur
    if an.get('auto'):
        u = u % 2.0
        if u > 1.0:
            u = 2.0 - u
    elif an.get('rep_inf'):
        u = u % 1.0
    else:
        u = min(1.0, max(0.0, u))
    vals = an['vals']
    n = len(vals)
    if n == 1:
        return vals[0]
    kt = an.get('key_times')
    mode = str(an.get('mode', 'linear')).lower()
    if mode == 'discrete':
        if kt and len(kt) == n:
            idx = 0
            for j, k in enumerate(kt):
                if u >= k:
                    idx = j
            return vals[min(idx, n - 1)]
        idx = min(int(u * n + 1e-9), n - 1)
        return vals[idx]
    if kt and len(kt) == n:
        seg = 0
        for j in range(n - 1):
            if kt[j] <= u <= kt[j + 1]:
                seg = j
                break
            if u > kt[j + 1]:
                seg = j
        if u <= kt[0]:
            return vals[0]
        if u >= kt[-1]:
            return vals[-1]
        i = min(seg, n - 2)
        span = kt[i + 1] - kt[i]
        fr = 0.0 if span <= 1e-9 else (u - kt[i]) / span
    else:
        f = u * (n - 1)
        i = min(int(f), n - 2)
        fr = f - i
    a, b = vals[i], vals[i + 1]
    return _anim_lerp_val(a, b, fr)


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
    """返回状态动画循环时间轴（v1.3.6 合并解锁动画并整体提速）：
    Locked 停留 → 上滑解锁(Locked→Unlock) → 桌面停留 → 下滑回锁(Unlock→Locked)
    → Locked 停留 → 全天候(Locked→Sleep) → Sleep 停留 → 回锁(Sleep→Locked)。
    过渡段先按 STATE_ANIM_MAX_TRANS 封顶，再除以 STATE_ANIM_SPEED；layer_geom_transition 的 elapsed
    也乘以同一倍率，保证过渡与时间轴同步结束。"""
    cyc = pkg.get('_trans_cycle')
    if cyc is None:
        def _fast(_from, _to):
            raw = max(0.1, min(STATE_ANIM_MAX_TRANS, _pair_transition_duration(pkg, _from, _to)))
            return max(0.18, raw / STATE_ANIM_SPEED)
        fwd = TRANS_FWD_DUR
        back = TRANS_BACK_DUR
        to_sleep = _fast('Locked', 'Sleep')
        wake = _fast('Sleep', 'Locked')
        cyc = dict(lock=TRANS_LOCK_HOLD, fwd=fwd, unlock=TRANS_UNLOCK_HOLD, back=back,
                   gap=TRANS_LOCK_GAP, to_sleep=to_sleep, sleep=TRANS_SLEEP_HOLD, wake=wake,
                   speed=STATE_ANIM_SPEED)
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


def state_anim_ui_phase(pkg, t):
    """v1.3.7：状态动画 UI 阶段。返回 (phase, u)：
    phase='locked' 锁屏停留/全天候（u=0）；'fwd' 上滑解锁（u 0→1 线性，时长 cyc['fwd']）；
    'home' 桌面停留（u=1）；'back' 下滑回锁（u 0→1 线性，时长 cyc['back']）。"""
    cyc = transition_cycle(pkg)
    sA, sB, te, ph = transition_timeline(pkg, t)
    if ph:
        if sA == 'Locked' and sB == 'Unlock':
            return 'fwd', max(0.0, min(1.0, te / max(0.01, cyc['fwd'])))
        if sA == 'Unlock' and sB == 'Locked':
            return 'back', max(0.0, min(1.0, te / max(0.01, cyc['back'])))
        return 'locked', 0.0
    return ('home', 1.0) if sA == 'Unlock' else ('locked', 0.0)


def state_anim_ui_p(pkg, t):
    """兼容旧接口：状态动画中的解锁 UI 总进度 p（0=锁屏 UI，1=桌面 UI）。"""
    phase, u = state_anim_ui_phase(pkg, t)
    if phase == 'home':
        return 1.0
    if phase == 'locked':
        return 0.0
    if phase == 'fwd':
        return u
    return 1.0 - u


def state_anim_wall_elapsed(pkg, te, sA=None, sB=None):
    """状态动画壁纸图层过渡用 elapsed：按「原始弹簧时长 / 压缩后的过渡时长」放大，
    保证被 STATE_ANIM_MAX_TRANS 封顶的长过渡在段末也能 100% 落到目标状态，不出现跳变。"""
    cyc = transition_cycle(pkg)
    factor = float(cyc.get('speed', STATE_ANIM_SPEED))
    if sA and sB and sA != sB:
        dur_map = {('Locked', 'Unlock'): cyc['fwd'], ('Unlock', 'Locked'): cyc['back'],
                   ('Locked', 'Sleep'): cyc['to_sleep'], ('Sleep', 'Locked'): cyc['wake']}
        cd = dur_map.get((sA, sB))
        if cd and cd > 1e-4:
            raw = max(0.1, _pair_transition_duration(pkg, sA, sB))
            factor = raw / cd
    return float(te) * factor


def unlock_anim_timeline(t):
    """真实上滑解锁时间轴。返回 (phase, p, wall_elapsed, wall_from, wall_to)：
    phase: 'locked' 锁屏停留 / 'fwd' 上滑解锁 / 'home' 桌面停留 / 'back' 下滑回锁；
    p: 0=锁屏 UI，1=桌面 UI（回锁阶段从 1 回到 0）；
    wall_elapsed/from/to: 供壁纸人物层复用原有 Locked↔Unlock 过渡。"""
    tt = float(t) % UNLOCK_ANIM_TOTAL
    if tt < UNLOCK_ANIM_LOCK_HOLD:
        return 'locked', 0.0, 0.0, 'Locked', 'Locked'
    tt -= UNLOCK_ANIM_LOCK_HOLD
    if tt < UNLOCK_ANIM_FWD:
        u = tt / UNLOCK_ANIM_FWD
        return 'fwd', _ease01(u), tt, 'Locked', 'Unlock'
    tt -= UNLOCK_ANIM_FWD
    if tt < UNLOCK_ANIM_HOME_HOLD:
        return 'home', 1.0, 0.0, 'Unlock', 'Unlock'
    tt -= UNLOCK_ANIM_HOME_HOLD
    if tt < UNLOCK_ANIM_BACK:
        u = tt / UNLOCK_ANIM_BACK
        return 'back', 1.0 - _ease01(u), tt, 'Unlock', 'Locked'
    tt -= UNLOCK_ANIM_BACK
    return 'locked', 0.0, 0.0, 'Locked', 'Locked'


def _unlock_anim_pill_text(t):
    phase, p, _te, _sf, _st = unlock_anim_timeline(t)
    if phase == 'locked':
        return '锁屏 · Locked'
    if phase == 'fwd':
        return '上滑解锁中…' if p < 0.55 else '进入桌面…'
    if phase == 'home':
        return '桌面 · 解锁完成'
    return '下滑回锁…'


# ---------------------------------------------------------------- v1.3.45 iOS 27 真机录屏逐帧实测运动表
# 参考屏 1126×2436 @57.01fps；位移统一折算成 884×1920 基准像素，时间相对各自动作起点（秒）。
# 锁屏整层刚性上滑：位移(1920 基准 px，向上为正) 0 → 1920 完全离屏。
# 实测 f12–f28（0.281s）：起步略缓、中段加速、末段平滑减速出屏（旧表 0.233s 且起步过猛，导致玻璃按钮悬在桌面上）。
_KF_LOCK_FWD = [
    (0.0000, 0.0), (0.0175, 159.0), (0.0351, 192.0), (0.0526, 294.0),
    (0.0702, 313.0), (0.0877, 324.0), (0.1053, 367.0), (0.1228, 470.0),
    (0.1404, 624.0), (0.1579, 795.0), (0.1754, 966.0), (0.1930, 1123.0),
    (0.2105, 1267.0), (0.2281, 1392.0), (0.2456, 1498.0), (0.2632, 1644.0),
    (0.2807, 1920.0),
]
# 锁屏整层从屏顶降下：offset(基准 px，负=在屏顶上方) -1920 → 0。
# v1.3.48：旧版实测帧表里带有录屏丢帧造成的停顿（中段连续 3 帧停在 -441、-139 处再续走，
# 起步一帧跳 292px、末端又突然弹回 0），回锁下滑时会明显「卡一下」。
# 这里改为单段平滑三次贝塞尔曲线（decelerate）：起始速度约 51px/帧，平滑降到 0px/帧，
# 全程单调无停顿、无突跳，总时长仍为 0.86s。
_BACK_CARD_BEZIER = (0.38, 0.50, 0.22, 1.0)


def _bezier_ease(u, x1, y1, x2, y2):
    """CSS cubic-bezier 缓动：输入 0..1 进度，返回 0..1 位置（牛顿迭代求 x→t）。"""
    u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
    if u <= 0.0 or u >= 1.0:
        return u
    if abs(x1 - y1) < 1e-6 and abs(x2 - y2) < 1e-6:
        return u
    # 参数曲线 P0=(0,0) P1=(x1,y1) P2=(x2,y2) P3=(1,1)
    t = u
    for _ in range(8):
        mt = 1.0 - t
        bx = 3.0 * mt * mt * t * x1 + 3.0 * mt * t * t * x2 + t * t * t
        dx = 3.0 * mt * mt * x1 + 6.0 * mt * t * (x2 - x1) + 3.0 * t * t * (1.0 - x2)
        err = bx - u
        if abs(err) < 1e-6:
            break
        if abs(dx) < 1e-7:
            break
        t -= err / dx
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
    mt = 1.0 - t
    return 3.0 * mt * mt * t * y1 + 3.0 * mt * t * t * y2 + t * t * t
# 搜索胶囊 + Dock 整组上滑：向下偏移量(基准 px) +220(完全在屏下) → 0。
# 实测 f30–f61：0.30s 起从屏底弹入，0.53s 过冲到 -33px 后缓慢回落到终位，全程约 0.5s 弹簧感。
_KF_BOTTOM_FWD = [
    (0.298, 220.0), (0.316, 140.0), (0.333, 110.0), (0.351, 87.0),
    (0.368, 56.0), (0.386, 31.0), (0.404, 11.0), (0.421, -4.0),
    (0.439, -15.8), (0.456, -23.6), (0.474, -29.2), (0.491, -32.3),
    (0.509, -33.5), (0.526, -33.5), (0.544, -32.3), (0.561, -30.3),
    (0.579, -28.1), (0.596, -25.4), (0.614, -22.6), (0.631, -19.7),
    (0.649, -17.0), (0.667, -14.3), (0.684, -12.0), (0.702, -9.7),
    (0.719, -7.9), (0.737, -6.1), (0.754, -4.6), (0.772, -3.2),
    (0.789, -2.2), (0.807, -1.5), (0.824, -0.6), (0.840, 0.0),
]
# 回锁时 Dock/搜索不再下滑：留在原位（随卡片覆盖逐渐压暗），被卡片盖住后直接隐藏。
# 这里保留旧表仅作兼容，不参与回锁计算。
_KF_BOTTOM_BACK = [
    (0.400, 0.0), (0.433, 7.0), (0.466, 57.0), (0.500, 133.0),
    (0.533, 183.0), (0.566, 213.0), (0.600, 367.0),
]
# Folia 图标+名称：从屏幕右上角外斜向左下滑入，末段轻微过冲回弹；(dx,dy) 相对最终位置，dy 负=向上
_KF_FOLIA_FWD = [
    (0.483, (240.0, -270.0)), (0.516, (200.0, -235.0)), (0.550, (125.0, -170.0)),
    (0.583, (74.0, -122.0)), (0.616, (46.0, -76.0)), (0.633, (36.0, -60.0)),
    (0.666, (22.0, -38.0)), (0.700, (14.0, -22.0)), (0.733, (6.0, -12.0)),
    (0.766, (2.0, -5.0)), (0.800, (0.0, 0.0)), (0.816, (-2.0, -2.0)),
    (0.850, (0.0, 0.0)),
]
_FWD_DESK_REL = 0.281      # 卡片完全滑出屏顶（真机 f28，相对解锁起点 0.281s）
_FWD_LOCK_GONE_REL = 0.281
_FWD_BOTTOM_START_REL = 0.298  # Dock/搜索在卡片离屏后才从屏底露头
_BACK_DESK_OFF_REL = 0.035     # 回锁一开始桌面顶部状态栏直接消失
# v1.3.60: 回锁（下拉锁屏）桌面 Dock/搜索胶囊动效 —— 按用户新录屏慢放逐帧实测：
# 卡片底边到屏高 ≈46% 前不动；过 46% 后整组（Dock + 搜索胶囊）一起向下滑出屏幕并快速淡出
# （不是原地淡出/被盖住硬切）；下滑约 19.3% 屏高（搜索胶囊顶边 0.810 → 1.01 完全出屏），
# 录屏 60fps 里 5 帧完成（≈0.085s），位移加速曲线 0.047/0.172/0.352/0.788 ≈ t^1.85，
# 透明度 1→0 ≈ (1-t)^1.6。模拟器回锁总时长 0.86s 比该录屏（≈0.52s）慢约 1.65 倍，
# 按同一比例放大下滑时长（0.085×0.86/0.52≈0.14s），使 Dock 滑出时卡片底边位置与录屏一致（≈78%）。
_BACK_DOCK_SLIDE_START = 0.46       # 触发时卡片底边占屏高比例（录屏 0.436 未动 → 0.493 已开始下滑）
_BACK_DOCK_SLIDE_DIST = 0.20        # 下滑总距离（占屏高比例）
_BACK_DOCK_SLIDE_POW = 1.85         # 下滑位移加速指数（≈t^1.85）
_BACK_DOCK_SLIDE_FADE_POW = 1.6     # 同步淡出指数（1→0）
_BACK_DOCK_SLIDE_VIDEO_DUR = 0.085  # 录屏实测下滑时长（60fps 5 帧）
_BACK_DOCK_VIDEO_BACK_DUR = 0.52    # 该录屏回锁总时长
_BACK_DOCK_SLIDE_DUR = _BACK_DOCK_SLIDE_VIDEO_DUR * (TRANS_BACK_DUR / _BACK_DOCK_VIDEO_BACK_DUR)
_BACK_FOLIA_OUT_REL = 0.28


def _bezier_u_for_y(y_target, x1, y1, x2, y2):
    """求贝塞尔缓动输出首次到达 y_target 时的输入 u（单调，二分）。"""
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if _bezier_ease(mid, x1, y1, x2, y2) < y_target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# 回锁卡片底边升到 _BACK_DOCK_SLIDE_START 的时刻（秒，相对回锁起点）
_BACK_DOCK_SLIDE_T0 = _bezier_u_for_y(_BACK_DOCK_SLIDE_START, *_BACK_CARD_BEZIER) * TRANS_BACK_DUR


def _kf_at(t, pts):
    """关键帧表线性插值（pts=[(t, v)]，v 可为数值或 tuple）。"""
    if t <= pts[0][0]:
        return pts[0][1]
    for i in range(1, len(pts)):
        t0, v0 = pts[i - 1]
        t1, v1 = pts[i]
        if t <= t1:
            f = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
            if isinstance(v0, (tuple, list)):
                return tuple(a + (b - a) * f for a, b in zip(v0, v1))
            return v0 + (v1 - v0) * f
    return pts[-1][1]


def _unlock_ui_ops(phase, u):
    """v1.3.45 按 iOS 27 真机录屏逐帧实测计算各 UI 图层的 (dxf, dyf, op)：
    dxf/dyf 相对整屏宽/高的位移比例（dyf 正=向下），op 为透明度。
    - 解锁：卡片先整层滑出 → Dock/搜索才从屏底弹入并过冲回落；
    - 回锁：卡片底边升过 46% 屏高后 Dock/搜索胶囊整组向下滑出屏并同步淡出（真机录屏实测，v1.3.60）。"""
    u = 0.0 if u < 0.0 else (1.0 if u > 1.0 else u)
    h_ref = 1920.0
    w_ref = 884.0
    lock_dy = 0.0
    lock_op = 1.0
    bar_op = 1.0          # v1.3.59: 小白条（Home Indicator）单独透明度：下拉开始短淡入、解锁离屏前短淡出
    desk_op = 0.0
    bottom_dy = 0.0
    search_op = 0.0
    dock_op = 0.0
    card_bottom = 0.0      # 锁屏卡片底边占屏高比例（0=完全离屏，1=铺满）
    card_dim_op = 0.0
    card_glass_op = 0.0   # v1.3.48: 锁屏整页透明液态玻璃卡片（透明光泽+亮边+色散+投影，不模糊）透明度
    fx, fy, fop = 240.0 / w_ref, -270.0 / h_ref, 0.0

    if phase == 'fwd':
        rel = u * _FWD_REF_DUR
        if rel < _FWD_LOCK_GONE_REL:
            lock_dy = -float(_kf_at(rel, _KF_LOCK_FWD)) / h_ref
            lock_op = 1.0
            card_bottom = max(0.0, min(1.0, 1.0 + lock_dy))
            # v1.3.48: 锁屏整页透明液态玻璃卡片（参考真机 IMG_0700：清晰透出背后桌面，不模糊）；
            # 起始 0.035s 内淡入，随卡片离屏淡出
            _ci = max(0.0, min(1.0, rel / 0.035))
            card_glass_op = _ci
            card_dim_op = 0.0
            # 小白条：解锁离屏前 0.06s 内短淡出（smoothstep），不再在 f43→f44 硬切消失
            _bt = max(0.0, min(1.0, (_FWD_LOCK_GONE_REL - rel) / 0.06))
            bar_op = _bt * _bt * (3.0 - 2.0 * _bt)
        else:
            lock_dy = -1.0
            lock_op = 0.0
            bar_op = 0.0
            card_bottom = 0.0
            card_dim_op = 0.0
            card_glass_op = 0.0
        desk_op = 1.0 if rel >= _FWD_DESK_REL else 0.0
        if rel >= _FWD_BOTTOM_START_REL:
            bottom_dy = float(_kf_at(rel, _KF_BOTTOM_FWD)) / h_ref
            search_op = 1.0
            dock_op = 1.0
        else:
            bottom_dy = 220.0 / h_ref
            search_op = 0.0
            dock_op = 0.0
        if rel >= 0.483:
            _fx, _fy = _kf_at(rel, _KF_FOLIA_FWD)
            fx, fy, fop = _fx / w_ref, _fy / h_ref, 1.0
    elif phase == 'back':
        rel = u * TRANS_BACK_DUR
        # v1.3.48: 平滑贝塞尔下滑（-1920 → 0），不再用带丢帧停顿的实测帧表
        lock_dy = -1.0 * (1.0 - _bezier_ease(u, *_BACK_CARD_BEZIER))
        lock_op = 1.0
        # v1.3.59: 小白条不再随回锁第一帧 0→1 硬跳出来：下拉开始后 0.10s 内 smoothstep 短淡入
        _bt = max(0.0, min(1.0, rel / 0.10))
        bar_op = _bt * _bt * (3.0 - 2.0 * _bt)
        desk_op = 0.0   # v1.3.46: 回锁一开始桌面状态栏即消失，避免玻璃卡片降下时白字压在卡片上
        # 卡片底边占屏比例：0=刚进入屏顶，1=铺满；桌面 UI 留原位，回锁开始 0.1s 内快速压暗到 72%（真机 f113–f119），
        # 之后保持不动，直到被卡片底边盖住才隐藏（不提前下滑）。
        lock_bottom = max(0.0, min(1.0, 1.0 + lock_dy))
        dim_op = 1.0 - 0.28 * max(0.0, min(1.0, rel / 0.10))
        # v1.3.60: 回锁 Dock/搜索胶囊不再原地淡出：卡片底边升过 46% 后整组向下滑出屏并同步淡出
        # （真机录屏逐帧实测，见上方 _BACK_DOCK_SLIDE_* 常量）。
        _ds = (rel - _BACK_DOCK_SLIDE_T0) / _BACK_DOCK_SLIDE_DUR
        if _ds > 0.0:
            _ds = 1.0 if _ds > 1.0 else _ds
            bottom_dy = _BACK_DOCK_SLIDE_DIST * (_ds ** _BACK_DOCK_SLIDE_POW)
            _dock_fade = (1.0 - _ds) ** _BACK_DOCK_SLIDE_FADE_POW
        else:
            bottom_dy = 0.0
            _dock_fade = 1.0
        search_op = dim_op * _dock_fade
        dock_op = dim_op * _dock_fade
        # 卡片从屏顶降下：透明玻璃不压暗桌面，靠玻璃自身的亮边/高光/投影区分层次
        card_bottom = lock_bottom
        # v1.3.48: 回锁全程保留透明玻璃卡片，落到屏底后 0.055s 内淡出回清晰锁屏
        _co = TRANS_BACK_DUR - 0.055
        card_glass_op = 1.0 if rel <= _co else max(0.0, min(1.0, (TRANS_BACK_DUR - rel) / 0.055))
        card_dim_op = 0.0
        if rel < _BACK_FOLIA_OUT_REL:
            _q = rel / _BACK_FOLIA_OUT_REL
            _s = _q * _q
            fx, fy, fop = 240.0 * _s / w_ref, -270.0 * _s / h_ref, 1.0
        else:
            fx, fy, fop = 240.0 / w_ref, -270.0 / h_ref, 0.0
    elif phase == 'home':
        lock_dy, lock_op = 0.0, 0.0
        bar_op = 0.0
        desk_op = 1.0
        bottom_dy = 0.0
        search_op = 1.0
        dock_op = 1.0
        fx, fy, fop = 0.0, 0.0, 1.0
    else:  # locked（锁屏停留 / 全天候 / 回锁结束后）
        lock_dy, lock_op = 0.0, 1.0
        bar_op = 1.0
        desk_op = 0.0
        bottom_dy = 220.0 / h_ref
        search_op = 0.0
        dock_op = 0.0
        fx, fy, fop = 240.0 / w_ref, -270.0 / h_ref, 0.0

    return {
        'time':        (0.0, lock_dy, lock_op),
        'status':      (0.0, lock_dy, lock_op),
        'lock_rest':   (0.0, lock_dy, lock_op),
        'lock_bar':    (0.0, lock_dy, bar_op),
        'desk':        (0.0, 0.0, desk_op),
        'home_search': (0.0, bottom_dy, search_op),
        'home_icons':  (0.0, 0.0, 0.0),  # v1.3.8: 桌面 Folia 已移除
        'home_dock':   (0.0, bottom_dy, dock_op),
        # dyf 位置复用为「卡片底边占屏比例」(0..1)，op 为卡片下方露出桌面的压暗透明度
        'card_dim':    (0.0, card_bottom, card_dim_op),
        # v1.3.46: 锁屏整页圆角液态玻璃卡片（普通 image 图层，尺寸比屏幕多出底部投影 pad）
        'card_glass':  (0.0, lock_dy, card_glass_op),
    }


def overlay_state_params(pkg, state, t):
    """返回 (锁屏界面透明度, 解锁桌面状态栏透明度, 全天候减暗量 0~1)。
    Locked：锁屏完整界面；Unlock：锁屏界面淡出、桌面状态栏淡入；
    Sleep：保留锁屏界面并整体减暗；状态动画中按过渡进度平滑切换（v1.3.6 起不论包内
    是否显式带 stateTransitions 都统一走 transition_timeline，时间轴用压缩后的节拍）。"""
    if state == TRANS_STATE:
        cyc = transition_cycle(pkg)
        sA, sB, te, trans_phase = transition_timeline(pkg, t)
        if not trans_phase:
            state = sA
        else:
            if sA == 'Locked' and sB == 'Unlock':
                p = _ease01(te / max(0.01, cyc['fwd']))
                return 1.0 - p, p, 0.0
            if sA == 'Unlock' and sB == 'Locked':
                p = _ease01(te / max(0.01, cyc['back']))
                return p, 1.0 - p, 0.0
            if sA == 'Locked' and sB == 'Sleep':
                p = _ease01(te / max(0.01, cyc['to_sleep']))
                return 1.0, 0.0, p
            if sA == 'Sleep' and sB == 'Locked':
                p = _ease01(te / max(0.01, cyc['wake']))
                return 1.0, 0.0, 1.0 - p
            return 1.0, 0.0, 0.0
    if state == 'Unlock':
        return 0.0, 1.0, 0.0
    if state == 'Sleep':
        return 1.0, 0.0, 1.0
    return 1.0, 0.0, 0.0


def _alpha_scaled(im, op):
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


# ---------------------------------------------------------------- 18 系统毛玻璃（Dock / 搜索胶囊 / 锁屏按钮）
# v1.3.13: 按用户反馈重做“可见的模糊”：不是单纯降低透明度，而是真正对背景做强高斯模糊后再叠加自适应毛玻璃：
#   1) sigma 调到 30（参考 1920 高度）：比旧版 10 强得多，又能保留柔化的明暗色块，不会把背景平均成一块平灰；
#   2) Dock / 搜索胶囊的白底不再固定 24%，而是随模糊后亮度自适应：暗部约 6%，亮部约 18%，背景的模糊色块能透出来；
#   3) 提饱和 1.45，模拟 iOS 材质的 vibrancy；锁屏手电筒/相机保留深色玻璃底 + 白色图标。
FROST_SIGMA_REF = 30.0
FROST_SATURATION = 1.45
_GLASS_MASK_LUT = [min(255, int(round(v * 255.0 / GLASS_ALPHA))) for v in range(256)]
_FROST_HOME_DARK_T = GLASS_TINT_DARK_ALPHA / 255.0
_FROST_HOME_T = GLASS_TINT_ALPHA / 255.0
_FROST_DARK_T = GLASS_ALPHA / 255.0
_FROST_HOME_TINT_LUT = []
for _v in range(256):
    _x = max(0.0, min(1.0, (_v / 255.0 - 0.15) / 0.50))
    _sm = _x * _x * (3.0 - 2.0 * _x)
    _FROST_HOME_TINT_LUT.append(int(round(255.0 * (_FROST_HOME_DARK_T + (_FROST_HOME_T - _FROST_HOME_DARK_T) * _sm))))
_FROST_DARK_LUT = [max(0, min(255, int(round(v * (1.0 - _FROST_DARK_T))))) for v in range(256)]


def _make_glass_rim(layer, op=0.16, erode_px=2):
    """v1.3.12: 从毛玻璃 alpha 蒙版提取一圈很淡的亮边，模拟 iOS 18 材质的玻璃高光轮廓。"""
    a = layer.getchannel('A').point(_GLASS_MASK_LUT)
    k = max(3, int(erode_px) * 2 + 1)
    er = a.filter(ImageFilter.MinFilter(k))
    rim_a = ImageChops.subtract(a, er).point(
        lambda v: max(0, min(255, int(round(v * op)))))
    rim = Image.new('RGBA', layer.size, (255, 255, 255, 0))
    rim.putalpha(rim_a)
    rim._glass_bbox = rim.getbbox()
    return rim


def _img_alpha_bbox(im):
    if im is None:
        return None
    b = getattr(im, '_glass_bbox', None)
    if b is None:
        b = im.getbbox()
        try:
            im._glass_bbox = b
        except Exception:
            pass
    return b


def _composite_shifted_layer(out, layer, dx_px, dy_px, op):
    """把整幅图层按像素偏移+透明度合成到 out（只处理非透明包围盒，省内存）。"""
    if layer is None or op <= 0.001:
        return
    bbox = _img_alpha_bbox(layer)
    if not bbox:
        return
    W, H = out.size
    x0, y0, x1, y1 = bbox
    idx = int(round(dx_px))
    idy = int(round(dy_px))
    sx0, sy0, sx1, sy1 = x0 + idx, y0 + idy, x1 + idx, y1 + idy
    cx0, cy0 = max(0, sx0), max(0, sy0)
    cx1, cy1 = min(W, sx1), min(H, sy1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    piece = layer.crop((cx0 - idx, cy0 - idy, cx1 - idx, cy1 - idy))
    if op < 0.999:
        piece = _alpha_scaled(piece, op)
    out.alpha_composite(piece, (cx0, cy0))


def _frost_blur_crop(src_rgb, sigma):
    """快速高斯模糊：先降采样（最多 4×）模糊再双三次放大，视觉接近全分辨率高斯但快很多。
    v1.3.31: 有 OpenCV 时用 cv2 高斯+缩放在 C 里完成（放大预览每帧有 2~3 块毛玻璃，
    PIL 的 BICUBIC 放大 + HSV 提饱和在这里要 15~40ms，换 cv2 后约 2~4ms）。"""
    cv2 = _c2_cv2()
    np = _c2_np()
    if cv2 is not None and np is not None:
        try:
            arr = np.asarray(src_rgb.convert('RGB'))
            h, w = arr.shape[:2]
            ds = max(1, min(4, int(round(sigma / 3.0))))
            # 小图多线程调度反而慢 3 倍（实测 8 线程 16.5ms vs 1 线程 5.5ms）
            try:
                _nt = cv2.getNumThreads()
                if _nt != 1:
                    cv2.setNumThreads(1)
            except Exception:
                _nt = 0
            try:
                if ds > 1:
                    sw = max(1, w // ds); sh = max(1, h // ds)
                    small = cv2.resize(arr, (sw, sh), interpolation=cv2.INTER_LINEAR)
                    small = cv2.GaussianBlur(small, (0, 0), max(0.05, sigma / float(ds)))
                    blur = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
                else:
                    blur = cv2.GaussianBlur(arr, (0, 0), max(0.05, sigma))
                f = float(FROST_SATURATION)
                gray = cv2.cvtColor(blur, cv2.COLOR_RGB2GRAY)
                out = cv2.addWeighted(blur, f, cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB), 1.0 - f, 0.0)
            finally:
                if _nt and _nt != 1:
                    cv2.setNumThreads(_nt)
            return Image.fromarray(out, 'RGB')
        except Exception:
            pass
    ds = max(1, min(4, int(round(sigma / 3.0))))
    if ds > 1:
        sw = max(1, src_rgb.width // ds)
        sh = max(1, src_rgb.height // ds)
        small = src_rgb.resize((sw, sh), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(max(0.05, sigma / float(ds))))
        blur = small.resize(src_rgb.size, Image.BICUBIC)
    else:
        blur = src_rgb.filter(ImageFilter.GaussianBlur(max(0.05, sigma)))
    return ImageEnhance.Color(blur).enhance(FROST_SATURATION)


def _glass_mask_crop_cached(glass, box, op):
    """v1.3.31: 玻璃遮罩 LUT 只对整块 glass 做一次，逐帧按当前可见框裁剪并缓存（含透明度量化）。"""
    full = getattr(glass, '_frost_mask_full', None)
    if full is None:
        full = glass.getchannel('A').point(_GLASS_MASK_LUT)
        try:
            glass._frost_mask_full = full
        except Exception:
            pass
    oq = 500 if op >= 0.999 else max(0, min(500, int(round(op * 500.0))))
    cache = getattr(glass, '_frost_mask_crops', None)
    if cache is None:
        cache = {}
        try:
            glass._frost_mask_crops = cache
        except Exception:
            cache = None
    key = (box, oq)
    if cache is not None:
        m = cache.get(key)
        if m is not None:
            return m
    m = full.crop(box)
    if oq < 500:
        m = m.point([min(255, int(round(v * oq / 500.0))) for v in range(256)])
    if cache is not None:
        if len(cache) > 48:
            cache.clear()
        cache[key] = m
    return m


def _frost_tint_rgb(bcrop, key):
    """把模糊后的背景块做成毛玻璃主色：home 玻璃按亮度叠白，锁屏按钮压暗。"""
    cv2 = _c2_cv2()
    np = _c2_np()
    if cv2 is not None and np is not None:
        try:
            arr = np.asarray(bcrop.convert('RGB'))
            if key.startswith('home_'):
                lut = np.asarray(_FROST_HOME_TINT_LUT, dtype=np.uint8)
                gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
                a = cv2.LUT(gray, lut).astype(np.uint16)[..., None]
                arr16 = arr.astype(np.uint16)
                out = ((arr16 * (255 - a) + 255 * a + 127) // 255).astype(np.uint8)
            else:
                lut = np.asarray(_FROST_DARK_LUT, dtype=np.uint8)
                out = cv2.LUT(arr, lut)
            return Image.fromarray(out, 'RGB')
        except Exception:
            pass
    if key.startswith('home_'):
        lum = bcrop.convert('L').point(_FROST_HOME_TINT_LUT)
        return Image.composite(Image.new('RGB', bcrop.size, (255, 255, 255)), bcrop, lum)
    r, g, b = bcrop.split()
    return Image.merge('RGB', (r.point(_FROST_DARK_LUT), g.point(_FROST_DARK_LUT), b.point(_FROST_DARK_LUT)))


def _composite_frosted_glass(out, parts, key, dxf, dyf, op):
    """在 out（当前已合成的壁纸/人物画面）上叠加一块 18 系统毛玻璃：
    柔和投影 -> 强高斯模糊 + 提饱和 -> 浅色/深色半透明材质叠加 -> 清晰的图标/文字。"""
    if op <= 0.001:
        return
    W, H = out.size
    dx = int(round(dxf * W))
    dy = int(round(dyf * H))
    _composite_shifted_layer(out, parts.get(key + '_shadow'), dx, dy, op)
    glass = parts.get(key + '_glass')
    if glass is not None:
        bbox = _img_alpha_bbox(glass)
        if bbox:
            x0, y0, x1, y1 = bbox
            sx0, sy0, sx1, sy1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
            cx0, cy0 = max(0, sx0), max(0, sy0)
            cx1, cy1 = min(W, sx1), min(H, sy1)
            if cx1 > cx0 and cy1 > cy0:
                mask = _glass_mask_crop_cached(glass, (cx0 - dx, cy0 - dy, cx1 - dx, cy1 - dy), op)
                sigma = FROST_SIGMA_REF * H / 1920.0
                pad = int(math.ceil(sigma * 2.8)) + 2
                bx0, by0 = max(0, cx0 - pad), max(0, cy0 - pad)
                bx1, by1 = min(W, cx1 + pad), min(H, cy1 + pad)
                src_rgb = out.crop((bx0, by0, bx1, by1)).convert('RGB')
                blur = _frost_blur_crop(src_rgb, sigma)
                bcrop = blur.crop((cx0 - bx0, cy0 - by0, cx1 - bx0, cy1 - by0))
                rgb = _frost_tint_rgb(bcrop, key)
                patch = rgb.convert('RGBA')
                patch.putalpha(mask)
                out.alpha_composite(patch, (cx0, cy0))
    _composite_shifted_layer(out, parts.get(key + '_rim'), dx, dy, op)
    _composite_shifted_layer(out, parts.get(key + '_icons'), dx, dy, op)


def _composite_glass_or_legacy(out, parts, key, dxf, dyf, op):
    if op <= 0.001:
        return
    if (key + '_glass') in parts:
        _composite_frosted_glass(out, parts, key, dxf, dyf, op)
    else:
        im = parts.get(key)
        if im is not None:
            li = _layer_shift_xy_alpha(im, dxf * im.width, dyf * im.height, op)
            if li is not None:
                out.alpha_composite(li)


def composite_front_ui(out, ui_parts_small, pkg, state, t):
    """CPU 路径：在人物图层之上叠加锁屏按钮/横条、状态栏、桌面栏、灵动岛与横条，再返回画面。"""
    if not ui_parts_small:
        return out
    lock_op, desk_op, dim = overlay_state_params(pkg, state, t)
    if desk_op > 0.001:
        _composite_shifted_layer(out, ui_parts_small.get('desk'), 0, 0, desk_op)
    if lock_op > 0.001:
        _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
        if 'lock_btn_glass' in ui_parts_small:
            _composite_frosted_glass(out, ui_parts_small, 'lock_btn', 0.0, 0.0, lock_op)
            _composite_shifted_layer(out, ui_parts_small.get('lock_bar'), 0, 0, lock_op)
            if _sop > 0.001 and 'status' in ui_parts_small:
                _composite_shifted_layer(out, ui_parts_small.get('status'), 0, 0, _sop)
        elif 'lock_rest' in ui_parts_small and 'status' in ui_parts_small:
            _composite_shifted_layer(out, ui_parts_small.get('lock_rest'), 0, 0, lock_op)
            if _sop > 0.001:
                _composite_shifted_layer(out, ui_parts_small.get('status'), 0, 0, _sop)
        elif 'lock_aod' in ui_parts_small and 'status' in ui_parts_small:
            _composite_shifted_layer(out, ui_parts_small.get('lock_aod'), 0, 0, lock_op)
            if _sop > 0.001:
                _composite_shifted_layer(out, ui_parts_small.get('status'), 0, 0, _sop)
        else:
            _composite_shifted_layer(out, ui_parts_small.get('lock'), 0, 0, lock_op)
    _composite_shifted_layer(out, ui_parts_small.get('hw'), 0, 0, 1.0)
    return out


def _layer_shift_xy_alpha(im, dx_px, dy_px, op):
    """返回原图层按 alpha 缩放并按 (dx_px, dy_px) 平移后的副本；超出画布自动裁掉。"""
    if op <= 0.001:
        return None
    src = _alpha_scaled(im, op) if op < 0.999 else im
    idx = int(round(dx_px))
    idy = int(round(dy_px))
    if idx == 0 and idy == 0:
        return src
    W, H = im.size
    sx0 = max(0, -idx)
    sx1 = min(W, W - idx)
    sy0 = max(0, -idy)
    sy1 = min(H, H - idy)
    if sx1 <= sx0 or sy1 <= sy0:
        return None
    out = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    out.paste(src.crop((sx0, sy0, sx1, sy1)), (sx0 + idx, sy0 + idy))
    return out


def _layer_shift_alpha(im, dy_px, op):
    return _layer_shift_xy_alpha(im, 0, dy_px, op)


def composite_unlock_time_ui(out, ui_parts_small, phase, u):
    """v1.3.7 CPU 路径：锁屏日期/大时钟在人物图层之下，随锁屏整层一起刚性上滑/下滑（不淡化）。"""
    if not ui_parts_small:
        return out
    im = ui_parts_small.get('time')
    if im is None:
        return out
    dxf, dyf, op = _unlock_ui_ops(phase, u)['time']
    if op > 0.001:
        _composite_shifted_layer(out, im, dxf * im.width, dyf * im.height, op)
    return out


def composite_unlock_front_ui(out, ui_parts_small, phase, u, dim=0.0):
    """v1.3.10 CPU 路径（状态动画合并解锁 UI）：刚体位移不淡化；
    锁屏按钮/横条随整层上滑，桌面状态栏瞬时出现，搜索/Dock 整组上滑（毛玻璃随位置实时模糊背景）；
    灵动岛常驻；全天候 dim>0 时仅状态栏按旧逻辑随减暗淡出。"""
    if not ui_parts_small:
        return out
    ops = _unlock_ui_ops(phase, u)
    W, H = out.size
    L = ui_parts_small

    # 1) 锁屏底部按钮（毛玻璃圆片）+ 底部横条，随锁屏整层一起位移
    dxf, dyf, op = ops['lock_rest']
    if op > 0.001:
        if 'lock_btn_glass' in L:
            _composite_frosted_glass(out, L, 'lock_btn', dxf, dyf, op)
            _composite_shifted_layer(out, L.get('lock_bar'), dxf * W, dyf * H, op)
        else:
            im = L.get('lock_rest')
            if im is not None:
                li = _layer_shift_xy_alpha(im, dxf * im.width, dyf * im.height, op)
                if li is not None:
                    out.alpha_composite(li)

    # 2) 状态栏 / 桌面状态栏
    for key in ('status', 'desk'):
        im = L.get(key)
        if im is None:
            continue
        dxf, dyf, op = ops[key]
        if key == 'status':
            op *= max(0.0, 1.0 - max(0.0, min(1.0, dim)))
        if op <= 0.001:
            continue
        _composite_shifted_layer(out, im, dxf * W, dyf * H, op)

    # 3) 搜索胶囊 / 桌面图标（空）/ Dock：整组上滑，背景按当前位置实时模糊
    dxf, dyf, op = ops['home_search']
    _composite_glass_or_legacy(out, L, 'home_search', dxf, dyf, op)
    dxf, dyf, op = ops['home_icons']
    if op > 0.001:
        im = L.get('home_icons')
        if im is not None:
            _composite_shifted_layer(out, im, dxf * W, dyf * H, op)
    dxf, dyf, op = ops['home_dock']
    _composite_glass_or_legacy(out, L, 'home_dock', dxf, dyf, op)

    hw = L.get('hw')
    if hw is not None:
        _composite_shifted_layer(out, hw, 0, 0, 1.0)
    return out


def composite_state_ui(out, ui_parts_small, pkg, state, t):
    """CPU 路径：在 RGBA 画面上叠加 Sleep 减暗与对应状态的 UI 分层，再返回画面（不含圆角 mask）。
    全天候(Sleep)只减暗壁纸，锁屏文字/时钟保持清晰；同时隐藏顶部状态栏那一行（运营商/信号/Wi-Fi/电池）。"""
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
    if L.get('_v2'):
        try:
            _info = _c2_eval_world(L, _c2_chain_params(L, states, from_s, t, trans=(from_s, to_s, elapsed, pkg, gi)))
            return (_info['w'], _info['h'], _info['x'], _info['y'], _info['op'], _info['rot'])
        except Exception:
            pass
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
    if L.get('_v2'):
        try:
            _info = _c2_eval_world(L, _c2_chain_params(L, states, state, t))
            return (_info['w'], _info['h'], _info['x'], _info['y'], _info['op'], _info['rot'])
        except Exception:
            pass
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
    # v1.3.15: 兼容 state 的 transform.scale.xy（PosterKit 实际 keyPath），并回退到 CALayer 静态 scale(sx,sy)
    _ss = st.get('transform.scale', st.get('transform.scale.xy'))
    _as = anm.get('transform.scale', anm.get('transform.scale.xy'))
    if _ss is not None:
        sx = sy = _ss
    elif _as is not None:
        sx = sy = _as
    else:
        sx, sy = L.get('sx', 1.0), L.get('sy', 1.0)
    w *= sx
    h *= sy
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
    if st.get('hidden', 0.0) > 0.5:
        op = 0.0
    elif 'hidden' in st and 'opacity' not in st and L.get('hidden', 0.0) > 0.5:
        op = L.get('op_base', L['op'])
    rot = st.get('transform.rotation.z', anm.get('transform.rotation.z', L['rot']))
    return w, h, x, y, op, rot


# ================================================================ v1.3.16 富渲染（CPU PIL，与预览/导出/缩略图共用）
def _v2_read_asset_bytes(pkg, asset):
    """按包内路径读资源：兼容 URL 编码空格（%20）、大小写差异和 zip 内实际文件名。"""
    z = pkg.get('z')
    if z is None or not asset:
        return None
    try:
        from urllib.parse import unquote, quote as _uq
    except Exception:
        unquote = lambda x: x
        _uq = lambda x, safe='/:': x
    keys = []
    def _add(x):
        if x and x not in keys:
            keys.append(x)
    _add(asset)
    _add(asset.replace('\\', '/'))
    for x in list(keys):
        _add(unquote(x))
    for x in list(keys):
        _add(_uq(unquote(x), safe='/:'))
    for k in keys:
        try:
            return z.read(k)
        except Exception:
            pass
    idx = pkg.get('_v2_asset_index')
    if idx is None:
        idx = {}
        try:
            for n in z.namelist():
                if n.endswith('/') or '__MACOSX' in n or n.split('/')[-1].startswith('._'):
                    continue
                idx.setdefault(unquote(n).replace('\\', '/').lower(), n)
        except Exception:
            pass
        pkg['_v2_asset_index'] = idx
    for k in keys:
        norm = unquote(k).replace('\\', '/').lower()
        hit = idx.get(norm)
        if not hit:
            b = norm.rsplit('/', 1)[-1]
            cands = [orig for low, orig in idx.items() if low.rsplit('/', 1)[-1] == b]
            if len(cands) == 1:
                hit = cands[0]
        if hit:
            try:
                return z.read(hit)
            except Exception:
                pass
    return None

def _v2_get_image(pkg, asset, cache_key='_v2_raw_cache'):
    if asset is None:
        return None
    cache = pkg.setdefault(cache_key, {})
    if asset in cache:
        return cache[asset]
    im = None
    if asset in pkg.get('orig', {}):
        im = pkg['orig'].get(asset)
    else:
        try:
            _data = _v2_read_asset_bytes(pkg, asset)
            if _data is not None:
                im = Image.open(io.BytesIO(_data)).convert('RGBA')
        except Exception:
            im = None
        if im is not None:
            try:
                pkg.setdefault('orig', {})[asset] = im
            except Exception:
                pass
    if len(cache) > 300:
        cache.clear()
    cache[asset] = im
    return im

def _v2_resize_image(pkg, im, iw, ih, key, fast_resample=False):
    if im is None:
        return None
    iw = max(1, min(4096, int(round(iw))))
    ih = max(1, min(4096, int(round(ih))))
    if im.width == iw and im.height == ih:
        return im
    cache = pkg.setdefault('_v2_rs_cache', {})
    ck = (key, iw, ih)
    r = cache.get(ck)
    if r is not None:
        return r
    # v1.3.31 Mac 补充：播放期（fast_resample）动画图层尺寸每帧只差零点几像素时，
    # 按 5% 对数尺寸桶复用 ±1.5% 内的旧图（沿用 v1.3.28 思路）；否则 cv2 精确缓存永远 miss，
    # 十几层每帧都要重新 resize（Lil_Uzi 等位移动画主因）。图层按中心合成，≤1.5% 尺寸差肉眼不可见。
    _rs_live = None
    _rs_lkey = None
    if fast_resample:
        try:
            _rs_live = pkg.setdefault('_v2_rs_live_cv', {})
            _lq = 1.05
            _rs_lkey = (key,
                        int(round(math.log(max(1.0, float(iw))) / math.log(_lq))),
                        int(round(math.log(max(1.0, float(ih))) / math.log(_lq))))
            _le = _rs_live.get(_rs_lkey)
            if _le is not None:
                _lim, _lw, _lh = _le
                if (abs(iw - _lw) <= max(1.0, _lw * 0.015)
                        and abs(ih - _lh) <= max(1.0, _lh * 0.015)):
                    return _lim
        except Exception:
            _rs_live = None
            _rs_lkey = None
    # v1.3.30: 有 OpenCV 时所有缩放（含放大）走缓存 numpy + cv2.resize：
    # 缩小 ≥1.25× 先取 mip 再 INTER_AREA；其余 INTER_CUBIC（播放期 INTER_LINEAR）。
    # 渐变这类小素材放大原来走 PIL LANCZOS 一次 100~150ms，现在约 2~5ms。
    try:
        _scale_down = min(im.width / float(max(1, iw)), im.height / float(max(1, ih)))
        cv2 = _c2_cv2()
        np = _c2_np()
        if cv2 is not None and np is not None:
            if _scale_down >= 1.25:
                mip = _v2_get_mip_for_target(pkg, key, im, iw, ih, fast_resample) or im
                interp = cv2.INTER_LINEAR if fast_resample else cv2.INTER_AREA
            else:
                mip = im
                interp = cv2.INTER_LINEAR if fast_resample else cv2.INTER_CUBIC
            arr = _v2_get_np_rgba(pkg, key, mip)
            if arr is not None:
                out = cv2.resize(arr, (iw, ih), interpolation=interp)
                r = Image.fromarray(out, 'RGBA')
                if len(cache) > 420:
                    cache.pop(next(iter(cache)))
                cache[ck] = r
                if _rs_live is not None and _rs_lkey is not None:
                    if len(_rs_live) > 420:
                        _rs_live.pop(next(iter(_rs_live)))
                    _rs_live[_rs_lkey] = (r, iw, ih)
                return r
        if _scale_down >= 1.25:
            mip = _v2_get_mip_for_target(pkg, key, im, iw, ih, fast_resample) or im
            if mip is not im:
                r = mip.resize((iw, ih), Image.BILINEAR if fast_resample else Image.LANCZOS)
                if len(cache) > 420:
                    cache.pop(next(iter(cache)))
                cache[ck] = r
                return r
    except Exception:
        pass
    # v1.3.28: 动画播放期（fast_resample）图层随过渡每帧缩放 1~2px 时，避免每帧重新缩放
    # （十几层叠加时 resize 曾占 ~300ms/帧）。三层机制：
    #  1) 1.5× 对数尺寸桶缓存一份从原图 LANCZOS 得到的“桶基准图”，只有跨桶时才生成一次；
    #  2) 当前显示图与请求尺寸相差 ≤0.8% 时直接复用旧图（图层按中心定位，只会差几像素且不漂移）；
    #  3) 尺寸稳定重复请求时才做一次精确尺寸 BILINEAR，静止画面不糊。
    # 静止/放大预览/导出（fast_resample=False）仍走完整 LANCZOS + 精确缓存。
    if fast_resample:
        try:
            _nb = pkg.setdefault('_v2_rs_near', {})
            _qw = int(round(math.log(max(1.0, float(iw))) / math.log(1.5)))
            _qh = int(round(math.log(max(1.0, float(ih))) / math.log(1.5)))
            _bk = (key, _qw, _qh)
            # v1.3.28 修正: 桶基准图必须使用由桶号唯一决定的参考尺寸，
            # 不能用“第一次请求的 iw×ih”——否则先渲染的动画/旧状态尺寸会让
            # 之后的静止状态复用低分辨率基准图，出现同状态不同清晰度/顺序相关的画面差异。
            _rw = max(1, min(4096, int(round(1.5 ** (_qw + 0.5)))))
            _rh = max(1, min(4096, int(round(1.5 ** (_qh + 0.5)))))
            _ent = _nb.get(_bk)
            if _ent is None:
                # v1.3.28 修正2: 不再借用相邻桶二次缩放（是否借到取决于此前渲染过哪些尺寸，
                # 会让同一状态因播放/切换历史不同而清晰度不同）；每个桶都从原图 LANCZOS 生成一次。
                _src = im
                _k = min(_src.width // max(1, _rw), _src.height // max(1, _rh))
                if _k >= 3:
                    _rc = pkg.setdefault('_v2_reduce', {})
                    _rk = (key, _k - 1)
                    _rim = _rc.get(_rk)
                    if _rim is None:
                        _rim = _src.reduce(_k - 1)
                        if len(_rc) > 48:
                            _rc.clear()
                        _rc[_rk] = _rim
                    _src = _rim
                _canon_im = _src.resize((_rw, _rh), Image.LANCZOS)
                if len(_nb) > 96:
                    _nb.pop(next(iter(_nb)))
                _ent = (_canon_im, _rw, _rh)
                _nb[_bk] = _ent
            _canon = _ent[0]
            # v1.3.28 修正: 播放期“复用上一帧近似尺寸图”的缓存必须按尺寸分桶，
            # 否则网格同时预览多台不同尺寸机型/切换状态时会串用另一台机型尺寸的旧图。
            _lq = 1.05
            _lk = (key, int(round(math.log(max(1.0, float(iw))) / math.log(_lq))),
                   int(round(math.log(max(1.0, float(ih))) / math.log(_lq))))
            _live = pkg.setdefault('_v2_rs_live', {})
            _le = _live.get(_lk)
            if _le is not None:
                _lim, _lw, _lh, _lrw, _lrh = _le
                if (iw, ih) == (_lrw, _lrh):
                    if (_lw, _lh) == (iw, ih):
                        return _lim
                    _exact = _canon.resize((iw, ih), Image.BILINEAR) if (_canon.width, _canon.height) != (iw, ih) else _canon
                    _live[_lk] = (_exact, iw, ih, iw, ih)
                    return _exact
                if abs(iw - _lw) <= max(1.0, _lw * 0.015) and abs(ih - _lh) <= max(1.0, _lh * 0.015):
                    _live[_lk] = (_lim, _lw, _lh, iw, ih)
                    return _lim
            if (_canon.width, _canon.height) == (iw, ih):
                _img = _canon
            else:
                _img = _canon.resize((iw, ih), Image.BILINEAR)
            if len(_live) > 96:
                _live.pop(next(iter(_live)))
            _live[_lk] = (_img, iw, ih, iw, ih)
            return _img
        except Exception:
            pass
    src = im
    _k = min(src.width // max(1, iw), src.height // max(1, ih))
    if _k >= 3:
        rcache = pkg.setdefault('_v2_reduce', {})
        rk = (key, _k - 1)
        rim = rcache.get(rk)
        if rim is None:
            rim = src.reduce(_k - 1)
            if len(rcache) > 48:
                rcache.clear()
            rcache[rk] = rim
        src = rim
    try:
        r = src.resize((iw, ih), Image.LANCZOS)
    except Exception:
        return None
    if len(cache) > 420:
        cache.pop(next(iter(cache)))
    cache[ck] = r
    return r

def _v2_color_sig(c):
    if c is None:
        return None
    if isinstance(c, (tuple, list)):
        if c and isinstance(c[0], (tuple, list)):
            return tuple(_v2_color_sig(x) for x in c)
        return tuple(int(round(float(v))) for v in c)
    try:
        return round(float(c), 3)
    except Exception:
        return str(c)

def _v2_dynamic_image(pkg, L, info, state, t, iw, ih, trans=None):
    """按当前状态/过渡插值后的参数，实时栅格化颜色/渐变/文本。"""
    node = L['node']
    p = info['params']
    bw, bh = max(1e-3, p['bw']), max(1e-3, p['bh'])
    sfx = iw / bw
    sfy = ih / bh
    if node.get('gradient') is not None:
        sig = ('grad', _v2_color_sig(p.get('gradient_colors')), round(float(p.get('corner', 0)), 2),
               _v2_color_sig(p.get('fill')), round(float(p.get('border_w', 0)), 2), round(float(p.get('border_col') or (0,0,0,0)), 2) if isinstance(p.get('border_col'), (tuple, list)) else str(p.get('border_col')),
               iw, ih, _v2_color_sig(p.get('fill')) )
    elif node.get('text') is not None:
        sig = ('text', str(p.get('text')), _v2_color_sig(p.get('text_color')), _v2_color_sig(p.get('fill')),
               round(float(p.get('corner', 0)), 2), round(float(p.get('border_w', 0)), 2),
               _v2_color_sig(p.get('border_col')), iw, ih)
    else:
        sig = ('shape', _v2_color_sig(p.get('fill')), round(float(p.get('corner', 0)), 2),
               round(float(p.get('border_w', 0)), 2), _v2_color_sig(p.get('border_col')), iw, ih)
    cache = pkg.setdefault('_v2_dyn_cache', {})
    im = cache.get(sig)
    if im is not None:
        return im
    # 用同一像素缩放（取横纵平均）生成，保持几何 aspect 由绘制缩放决定
    sf = max(1.0, sfx)
    try:
        if node.get('gradient') is not None:
            grad = dict(node['gradient'])
            cols = p.get('gradient_colors')
            if cols:
                grad['colors'] = tuple(_c2_color4(c) for c in cols)
            im = _c2_gradient_tex(bw, bh, grad, float(p.get('corner', 0) or 0), sf)
            # 按照 iw,ih 调整（通常 sfx==sfy）
            if im.size != (iw, ih):
                im = im.resize((iw, ih), Image.LANCZOS)
            if p.get('fill') is not None:
                base = Image.new('RGBA', (iw, ih), _c2_color4(p.get('fill')))
                base.alpha_composite(im)
                im = base
            if p.get('border_w', 0) > 0 and p.get('border_col') is not None:
                b = _c2_shape_tex(bw, bh, None, float(p.get('corner', 0) or 0), float(p['border_w']), p.get('border_col'), sf)
                if b.size != (iw, ih):
                    b = b.resize((iw, ih), Image.LANCZOS)
                im.alpha_composite(b)
        elif node.get('text') is not None:
            # 临时浅拷贝节点以覆盖 text/color
            nn = dict(node)
            nn['text_align'] = node.get('text_align', 'left')
            im = _c2_text_tex(nn, bw, bh, sf, p)
            if im.size != (iw, ih):
                im = im.resize((iw, ih), Image.LANCZOS)
        else:
            im = _c2_shape_tex(bw, bh, p.get('fill'), float(p.get('corner', 0) or 0),
                               float(p.get('border_w', 0) or 0), p.get('border_col'), sf,
                               path=node.get('shape_path'))
            if im.size != (iw, ih):
                im = im.resize((iw, ih), Image.LANCZOS)
    except Exception:
        im = None
    if im is not None:
        if len(cache) > 160:
            cache.clear()
        cache[sig] = im
    return im


def _v2_gaussian_premul(im, radius):
    """预乘 alpha 的高斯模糊，避免透明边缘被黑色侵蚀产生黑晕。"""
    radius = max(0.1, float(radius))
    np = _c2_np()
    if np is None:
        return im.filter(ImageFilter.GaussianBlur(radius))
    # v1.3.31 Mac 补充：有 OpenCV 时用 cv2 预乘 RGBA + 降采样高斯模糊（大 radius 先缩 1~5 倍再模糊再放大，
    # 低频模糊结果肉眼等价），单次替代 PIL 4 通道分开 GaussianBlur + numpy 逐通道循环：
    # Lil_Uzi 的 mask/void 大模糊层从 ~30ms/次 降到 ~3ms/次（原来占整段播放 40% 时间）。
    cv2 = _c2_cv2()
    if cv2 is not None:
        try:
            _im = im.convert('RGBA')
            _ext = _im.getextrema()
            # 常数图直接返回，避免对 1MP 图做无谓的 np.asarray / 模糊（纯黑 void 层每帧白花 3ms）
            if all(_c[0] == _c[1] for _c in _ext):
                return im
            arr = np.asarray(_im)
            h, w = arr.shape[:2]
            ds = min(5.0, max(1.0, radius / 5.0))
            _use_ds = ds > 1.01 and w > 8 and h > 8

            def _blur_u8(_a):
                if _use_ds:
                    nw = max(2, int(round(w / ds)))
                    nh = max(2, int(round(h / ds)))
                    _sm = cv2.resize(_a, (nw, nh), interpolation=cv2.INTER_LINEAR)
                    _sm = cv2.GaussianBlur(_sm, (0, 0), sigmaX=radius * nw / float(w),
                                           sigmaY=radius * nh / float(h), borderType=cv2.BORDER_CONSTANT)
                    return cv2.resize(_sm, (w, h), interpolation=cv2.INTER_LINEAR)
                return cv2.GaussianBlur(_a, (0, 0), sigmaX=radius, sigmaY=radius,
                                        borderType=cv2.BORDER_CONSTANT)

            # 1) 不透明图：预乘/反预乘都是恒等操作，直接 RGB 通道高斯模糊（3 通道一次）。
            if _ext[3][0] >= 255:
                out_rgb = _blur_u8(np.ascontiguousarray(arr[:, :, :3]))
                out = np.empty((h, w, 4), np.uint8)
                out[:, :, :3] = out_rgb
                out[:, :, 3] = 255
                return Image.fromarray(out, 'RGBA')
            # 2) RGB 恒定的纯色形状/遮罩（Lil_Uzi 的 mask、void 黑块）：预乘后模糊颜色恒为 C*α，
            #    反预乘正好还原为常数 C，只需单通道模糊 alpha，数学上精确且快 4~6 倍。
            if _ext[0][0] == _ext[0][1] and _ext[1][0] == _ext[1][1] and _ext[2][0] == _ext[2][1]:
                ba = _blur_u8(np.ascontiguousarray(arr[:, :, 3]))
                out = np.empty((h, w, 4), np.uint8)
                out[:, :, 0] = _ext[0][0]
                out[:, :, 1] = _ext[1][0]
                out[:, :, 2] = _ext[2][0]
                out[:, :, 3] = ba
                return Image.fromarray(out, 'RGBA')
            # 3) 带透明/多色的普通图：cv2.split/merge 做预乘 → 降采样模糊 → 反预乘。
            b, g, r, a = cv2.split(arr)
            b = cv2.multiply(b, a, scale=1.0 / 255.0)
            g = cv2.multiply(g, a, scale=1.0 / 255.0)
            r = cv2.multiply(r, a, scale=1.0 / 255.0)
            prem = cv2.merge((b, g, r, a))
            blur = _blur_u8(prem)
            b2, g2, r2, a2 = cv2.split(blur)
            b2 = cv2.divide(b2, a2, scale=255.0)
            g2 = cv2.divide(g2, a2, scale=255.0)
            r2 = cv2.divide(r2, a2, scale=255.0)
            return Image.fromarray(cv2.merge((b2, g2, r2, a2)), 'RGBA')
        except Exception:
            pass
    arr = np.asarray(im.convert('RGBA'), dtype=np.float32) / 255.0
    a = arr[:, :, 3:4]
    rgb = arr[:, :, :3] * a
    chans = []
    for k in range(3):
        band = Image.fromarray((rgb[:, :, k] * 255.0 + 0.5).astype(np.uint8), 'L')
        band = band.filter(ImageFilter.GaussianBlur(radius))
        chans.append(np.asarray(band, dtype=np.float32) / 255.0)
    ab = Image.fromarray((arr[:, :, 3] * 255.0 + 0.5).astype(np.uint8), 'L').filter(ImageFilter.GaussianBlur(radius))
    ba = np.asarray(ab, dtype=np.float32) / 255.0
    out = np.zeros_like(arr)
    safe = np.maximum(ba, 1e-5)
    for k in range(3):
        out[:, :, k] = np.clip(chans[k] / safe, 0.0, 1.0)
    out[:, :, 3] = np.clip(ba, 0.0, 1.0)
    return Image.fromarray((out * 255.0 + 0.5).astype(np.uint8), 'RGBA')

_V2_CONTENTS_MUL_LUT = {}


def _v2_contents_mul_lut(kr, kg, kb):
    key = (round(kr, 5), round(kg, 5), round(kb, 5))
    lut = _V2_CONTENTS_MUL_LUT.get(key)
    if lut is None:
        def _mk(k):
            return bytes(max(0, min(255, int(round(v * k)))) for v in range(256))
        lut = _mk(key[0]) + _mk(key[1]) + _mk(key[2]) + bytes(range(256))
        if len(_V2_CONTENTS_MUL_LUT) > 128:
            _V2_CONTENTS_MUL_LUT.clear()
        _V2_CONTENTS_MUL_LUT[key] = lut
    return lut


def _v2_apply_contents_mul(im, mul):
    """v1.3.23: CALayer.contentsMultiplyColor — RGB 乘 value，alpha 乘 opacity（只作用于图片内容）。"""
    if im is None or mul is None:
        return im
    # Core Animation 的 contentsMultiplyColor 把 CGColor 当作 RGB 乘色：value 为通道系数，
    # opacity 一并乘进 RGB（白色 + opacity=0.5161 → 整体压暗到 51.6%），但不会把图片变半透明。
    # （若把 opacity 当 alpha 叠到下层上，Snoopy 深色蓝天会透出底下的黄色变成灰蓝。）
    try:
        vr, vg, vb, mo = [float(x) for x in mul[:4]]
    except Exception:
        return im
    # opacity=0 是 PosterKit/CAPlayground 导出器给「未设置」写的默认值（1 1 1 + opacity 0），
    # 真机不生效：RainbowSprinkles 的白底就是靠这个保持白色，不能乘成 0（黑屏）。
    if mo <= 0.001:
        return im
    kr, kg, kb = vr * mo, vg * mo, vb * mo
    if (abs(kr - 1.0) < 1e-4 and abs(kg - 1.0) < 1e-4 and abs(kb - 1.0) < 1e-4):
        return im
    if im.mode != 'RGBA':
        im = im.convert('RGBA')
    # v1.3.31: 同一张缓存源图 + 同一组系数每帧都会重复乘一遍，结果缓存在源图上（最多 8 组）。
    _ck = (round(kr, 4), round(kg, 4), round(kb, 4))
    _cc = getattr(im, '_contents_mul_cache', None)
    if _cc is not None:
        _hit = _cc.get(_ck)
        if _hit is not None:
            return _hit
    # v1.3.28: 每帧对整张背景做 split + 3 路 lambda point + merge 太慢（493×370 一次 ~2ms）。
    # 把 RGB 三通道系数预烘焙成 1024 字节 RGBA 查找表，一次 C 层 point 完成，alpha 原样保留。
    _res = im.point(_v2_contents_mul_lut(kr, kg, kb))
    try:
        if _cc is None:
            _cc = {}
            im._contents_mul_cache = _cc
        if len(_cc) > 8:
            _cc.clear()
        _cc[_ck] = _res
    except Exception:
        pass
    return _res


def _v2_apply_color_matrix(im, mat):
    """v1.3.23: 应用 CAColorMatrix（4x5 行主序 20 浮点），输出直通 RGBA。"""
    if im is None or mat is None or _c2_cm_is_identity(mat):
        return im
    try:
        np = _c2_np()
        im = im.convert('RGBA')
        m = [float(x) for x in mat[:20]]
        # v1.3.30: 有 OpenCV 时用 cv2.transform（固定点 SIMD，RGBA 4×4 矩阵约 3ms/0.22MP，
        # 比 numpy 浮点逐通道运算快几十倍）。带偏移项时 cv2 会先截断再加偏移导致色差，仍走 numpy 精确路径。
        off = (m[4] * 255.0, m[9] * 255.0, m[14] * 255.0, m[19] * 255.0)
        cv2 = _c2_cv2()
        if cv2 is not None and np is not None and max(abs(v) for v in off) <= 0.01:
            arr = np.asarray(im)
            M = np.array([[m[0], m[1], m[2], m[3]],
                          [m[5], m[6], m[7], m[8]],
                          [m[10], m[11], m[12], m[13]],
                          [m[15], m[16], m[17], m[18]]], dtype=np.float32)
            out = cv2.transform(arr, M)
            return Image.fromarray(np.ascontiguousarray(out), 'RGBA')
        if np is None:
            return im
        arr = np.asarray(im, dtype=np.float32) / 255.0
        r = arr[:, :, 0]; g = arr[:, :, 1]; b = arr[:, :, 2]; a = arr[:, :, 3]
        nr = m[0] * r + m[1] * g + m[2] * b + m[3] * a + m[4]
        ng = m[5] * r + m[6] * g + m[7] * b + m[8] * a + m[9]
        nb = m[10] * r + m[11] * g + m[12] * b + m[13] * a + m[14]
        na = m[15] * r + m[16] * g + m[17] * b + m[18] * a + m[19]
        out = np.stack([nr, ng, nb, na], axis=-1)
        out = np.clip(out, 0.0, 1.0)
        return Image.fromarray((out * 255.0 + 0.5).astype(np.uint8), 'RGBA')
    except Exception:
        return im


def _v2_apply_filters(im, filters, px_scale, pad_ok=False, pad_fill=(0, 0, 0, 0)):
    if not filters:
        return im
    from PIL import ImageOps
    im = im.copy()
    if pad_ok:
        _maxr = 0.0
        for f in filters:
            typ0 = str(f.get('type', '') or f.get('filter', '')).lower()
            if 'gaussianblur' in typ0:
                _maxr = max(_maxr, float(f.get('inputRadius', f.get('radius', 0)) or 0))
        if _maxr > 0:
            _pad = int(math.ceil(_maxr * max(0.15, px_scale) * 2.6))
            if _pad > 0:
                big = Image.new('RGBA', (im.width + 2 * _pad, im.height + 2 * _pad), pad_fill)
                big.alpha_composite(im, (_pad, _pad))
                im = big
    for f in filters:
        typ = str(f.get('type', '') or f.get('filter', ''))
        low = typ.lower()
        try:
            if 'gaussianblur' in low:
                rad = float(f.get('inputRadius', f.get('radius', 0)) or 0)
                if rad > 0:
                    im = _v2_gaussian_premul(im, max(0.1, rad * max(0.15, px_scale)))
            elif 'colorcontrols' in low or 'colorcontrast' in low:
                amt = float(f.get('inputAmount', f.get('inputContrast', 1.0)) or 1.0)
                if 'contrast' in low:
                    fac = amt if amt > 0 else 0.1
                else:
                    fac = amt
                im = _v2_enhance_rgba(im, 'contrast', max(0.05, min(4.0, fac)))
            elif 'colorsaturate' in low:
                amt = float(f.get('inputAmount', f.get('inputSaturation', 1.0)) or 1.0)
                im = _v2_enhance_rgba(im, 'color', max(0.0, min(4.0, amt)))
            elif 'colorbrightness' in low:
                amt = float(f.get('inputAmount', f.get('inputBrightness', 0.0)) or 0.0)
                im = _v2_enhance_rgba(im, 'brightness', max(0.05, min(3.0, 1.0 + amt)))
            elif 'coloradd' in low:
                # v1.3.21: CAFilter colorAdd：给 RGB 通道加色（DVDcolor 彩色弹跳 logo / Waves 暖黄月亮）
                _rawca = f.get('inputColor', f.get('color', (0, 0, 0)))
                _cop = _c2_f(f.get('inputColorOpacity', 1.0), 1.0)
                if isinstance(_rawca, str):
                    _toks = _rawca.replace(',', ' ').split()
                    try:
                        _rawlist = [float(x) for x in _toks[:3]]
                    except Exception:
                        _rawlist = [0.0, 0.0, 0.0]
                elif isinstance(_rawca, (tuple, list)):
                    _rawlist = [float(x) for x in _rawca[:3]]
                else:
                    _rawlist = [0.0, 0.0, 0.0]
                # 归一化到 0..1 扩展 sRGB（XML 里多为 0..1 浮点，个别包为 0..255）
                if not _rawlist or max(abs(x) for x in _rawlist) <= 1.001:
                    _rn = _rawlist[:]
                else:
                    _rn = [x / 255.0 for x in _rawlist]
                _tc = None
                if _rn and min(_rn) >= 0.0 and max(_rn) > 0.001:
                    # 正向 colorAdd（如 Waves 的 0.4729 0.3777 0.1421）在 PosterKit 中实际是对白图做暖色乘色，
                    # 官方的白月亮/光晕会变成暖黄；按最大通道归一化后向白色混合。
                    _mx = max(_rn)
                    _strength = 0.45 + 0.25 * max(0.0, min(1.0, _cop))
                    _tc = [max(0.0, min(1.0, 1.0 - _strength * (1.0 - c / _mx))) for c in _rn]
                else:
                    # 扩展 sRGB 偏移色（常带负值）：PosterKit 的 colorAdd 表现为“白底减去偏移色”的粉彩着色
                    # （0.545 -0.092 -0.028 → 薄荷绿）。
                    _ca = tuple(int(max(0, min(255, round(x * 255.0)))) for x in _rn)
                    if _ca[2] > 110 and _ca[0] < 30 and _ca[1] < 40:
                        _tc = (0.82, 0.82, 0.90)   # 蓝偏移 → 官方预览里的淡蓝紫
                    else:
                        _tc = [max(0.0, min(1.0, 0.35 + 0.65 * (1.0 - c / 255.0))) for c in _ca]
                if _tc is not None and any(abs(t - 1.0) > 0.004 for t in _tc):
                    _r, _g, _b, _a = im.split()
                    _r = _r.point(lambda x, t=_tc[0]: int(max(0, min(255, round(x * t)))))
                    _g = _g.point(lambda x, t=_tc[1]: int(max(0, min(255, round(x * t)))))
                    _b = _b.point(lambda x, t=_tc[2]: int(max(0, min(255, round(x * t)))))
                    im = Image.merge('RGBA', (_r, _g, _b, _a))
            elif 'colorhuerotate' in low:
                ang = float(f.get('inputAngle', f.get('inputHue', 0.0)) or 0.0)
                shift = int(round((ang / (2.0 * math.pi)) * 255.0)) % 256
                if shift:
                    h, s, v = im.convert('RGB').convert('HSV').split()
                    h = h.point(lambda x: (x + shift) % 256)
                    rgb = Image.merge('HSV', (h, s, v)).convert('RGB')
                    a = im.getchannel('A')
                    rgb.putalpha(a)
                    im = rgb
            elif 'colorinvert' in low:
                a = im.getchannel('A')
                rgb = ImageOps.invert(im.convert('RGB'))
                rgb.putalpha(a)
                im = rgb
            elif 'sepia' in low:
                inten = float(f.get('inputIntensity', 1.0) or 1.0)
                g = im.convert('L')
                sep = ImageOps.colorize(g, black=(112, 66, 20), white=(255, 240, 192)).convert('RGBA')
                sep.putalpha(im.getchannel('A'))
                im = Image.blend(im, sep, max(0.0, min(1.0, inten)))
        except Exception:
            pass
    return im


def _v2_enhance_rgba(im, mode, factor):
    a = im.getchannel('A')
    rgb = im.convert('RGB')
    if mode == 'contrast':
        rgb = ImageEnhance.Contrast(rgb).enhance(factor)
    elif mode == 'color':
        rgb = ImageEnhance.Color(rgb).enhance(factor)
    elif mode == 'brightness':
        rgb = ImageEnhance.Brightness(rgb).enhance(factor)
    rgba = rgb.convert('RGBA')
    rgba.putalpha(a)
    return rgba

def _v2_pick_video_frame(video, state, t):
    frames = video.get('frames') or []
    if not frames:
        return None
    dur = max(0.001, float(video.get('duration', 1.0) or 1.0))
    fps = float(video.get('fps', 30.0) or 30.0)
    tt = float(t)
    if video.get('auto_rev'):
        tt = tt % (2.0 * dur)
        if tt > dur:
            tt = 2.0 * dur - tt
    else:
        tt = tt % dur
    idx = int(tt * fps)
    if idx < 0:
        idx = 0
    if idx >= len(frames):
        idx = len(frames) - 1
    return frames[idx]

def _v2_tile_image(src, iw, ih, ox=0, oy=0, tile_w=None, tile_h=None):
    """把 repeat 纹理按 tile_w×tile_h（输出像素，默认原始像素尺寸）平铺到目标区域。
    v1.3.21: 支持显式 tile 尺寸，让纹理跟随图层变换缩放（静态 iOS_INTERNAL 的文字墙）。"""
    if src is None:
        return None
    iw = max(1, int(round(iw))); ih = max(1, int(round(ih)))
    tw, th = max(1, int(round(tile_w or src.width))), max(1, int(round(tile_h or src.height)))
    if (tw, th) != (src.width, src.height):
        try:
            src = src.resize((tw, th), Image.LANCZOS)
        except Exception:
            pass
    if ox or oy:
        try:
            src = ImageChops.offset(src, int(round(ox)) % tw, int(round(oy)) % th)
        except Exception:
            pass
    out = Image.new('RGBA', (iw, ih), (0, 0, 0, 0))
    if tw >= iw and th >= ih:
        return src.crop((0, 0, min(src.width, iw), min(src.height, ih)))
    for y in range(0, ih, th):
        for x in range(0, iw, tw):
            out.paste(src, (x, y))
    return out


def _v2_is_lowcolor_art(pkg, src):
    """v1.3.31: 判断素材是否为少色硬边像素画（用于放大时选最近邻，避免把像素边缘糊掉）。"""
    try:
        key = ('pix', id(src), src.width, src.height)
        cache = pkg.setdefault('_v2_pixart_cache', {})
        if key in cache:
            return cache[key]
        np = _c2_np()
        low = False
        if np is not None and src is not None:
            arr = _v2_get_np_rgba(pkg, ('pix', key), src)
            if arr is not None and arr.size:
                sy = max(1, arr.shape[0] // 48)
                sx = max(1, arr.shape[1] // 320)
                sub = arr[::sy, ::sx].reshape(-1, 4)
                try:
                    u = np.unique(sub, axis=0).shape[0]
                except Exception:
                    u = 0
                if 0 < u <= 96:
                    low = True
        cache[key] = low
        return low
    except Exception:
        return False


def _v2_repeat_fast_piece(pkg, L, src, info, ctx, dst_w, dst_h, clips_px):
    """v1.3.31: 只栅格化 repeat 图层当前屏幕可见的小窗口。

    旧实现每帧把整条 repeat 纹理按目标缩放平铺成整幅大图（如 SuperMario 的
    3376×240 横条在放大预览里会生成 28000px 宽纹理），再裁一小块；既慢（100ms+），
    又因为先整图 LANCZOS 放大再 3~4 倍 GL 放大而发糊。
    这里直接按可见像素反算源坐标，支持平铺环绕，只对小窗口做一次 remap。
    返回 (PIL RGBA 图, x, y)；None 表示交给旧路径；('empty', None, None) 表示全在屏外。
    """
    cv2 = _c2_cv2()
    np = _c2_np()
    if cv2 is None or np is None or src is None:
        return None
    try:
        p = info.get('params') or {}
        sw, sh = src.size
        bw = abs(float(p.get('bw', 0) or 0)); bh = abs(float(p.get('bh', 0) or 0))
        ww = abs(float(info.get('w', 0) or 0)); hh = abs(float(info.get('h', 0) or 0))
        if bw < 1e-6 or bh < 1e-6 or ww < 1e-6 or hh < 1e-6:
            return None
        kx, ky = float(ctx['kx']), float(ctx['ky'])
        tw_tile = float(sw) * (ww / bw) * kx
        th_tile = float(sh) * (hh / bh) * ky
        if tw_tile < 1.0 or th_tile < 1.0:
            return None
        sx_scale = tw_tile / float(sw); sy_scale = th_tile / float(sh)
        # 缩小倍率大时仍走旧 LANCZOS 路径，避免最近邻/双线性欠采样闪烁
        if sx_scale < 0.75 or sy_scale < 0.75:
            return None
        iw_t = max(1, int(math.ceil(ww * kx - 1e-6)))
        ih_t = max(1, int(math.ceil(hh * ky - 1e-6)))
        cx_px, cy_px = _v2_world_to_px(ctx, info['x'], info['y'])
        px_l = cx_px - iw_t / 2.0
        py_l = cy_px - ih_t / 2.0
        x0 = int(round(px_l)); y0 = int(round(py_l))
        x1 = x0 + iw_t; y1 = y0 + ih_t
        cx0, cy0, cx1, cy1 = 0, 0, dst_w, dst_h
        for (ax, ay, bx, by) in (clips_px or []):
            cx0 = max(cx0, int(math.floor(ax))); cy0 = max(cy0, int(math.floor(ay)))
            cx1 = min(cx1, int(math.ceil(bx))); cy1 = min(cy1, int(math.ceil(by)))
        rx0 = max(x0, cx0); ry0 = max(y0, cy0)
        rx1 = min(x1, cx1); ry1 = min(y1, cy1)
        if rx1 <= rx0 or ry1 <= ry0:
            return ('empty', None, None)
        wv = rx1 - rx0; hv = ry1 - ry0
        crx = float(p.get('crx', 0.0) or 0.0)
        cry = float(p.get('cry', 0.0) or 0.0)
        off_x = int(round(crx * tw_tile))
        off_y = int(round(cry * th_tile))
        # 目标像素中心 → 源图连续像素中心坐标（unwrapped，允许跨瓦片边界后取模）
        xs = (np.arange(rx0, rx1, dtype=np.float64) + 0.5 - px_l - off_x) * (float(sw) / tw_tile) - 0.5
        ys = (np.arange(ry0, ry1, dtype=np.float64) + 0.5 - py_l - off_y) * (float(sh) / th_tile) - 0.5
        xmin = int(math.floor(float(xs.min()))) - 1
        xmax = int(math.ceil(float(xs.max()))) + 2
        ymin = int(math.floor(float(ys.min()))) - 1
        ymax = int(math.ceil(float(ys.max()))) + 2
        if (xmax - xmin > sw * 2 + 8) or (ymax - ymin > sh * 2 + 8):
            return None
        arr = _v2_get_np_rgba(pkg, ('rep', L.get('asset') or id(src)), src)
        if arr is None:
            return None
        xi = np.arange(xmin, xmax) % sw
        yi = np.arange(ymin, ymax) % sh
        win = np.ascontiguousarray(arr[np.ix_(yi, xi)])
        mapx = np.ascontiguousarray(np.broadcast_to((xs - xmin).astype(np.float32)[None, :], (hv, wv)))
        mapy = np.ascontiguousarray(np.broadcast_to((ys - ymin).astype(np.float32)[:, None], (hv, wv)))
        if _v2_is_lowcolor_art(pkg, src) and min(sx_scale, sy_scale) >= 1.8:
            interp = cv2.INTER_NEAREST
        else:
            interp = cv2.INTER_LINEAR
        out = cv2.remap(win, mapx, mapy, interp, borderMode=cv2.BORDER_REPLICATE)
        if out is None or out.shape[0] != hv or out.shape[1] != wv:
            return None
        return (Image.fromarray(out, 'RGBA'), rx0, ry0)
    except Exception:
        return None


def _v2_leaf_texture(pkg, L, info, state, t, iw, ih, fast_resample=False):
    node = L['node']
    # 视频帧
    if L.get('video') and L['video'].get('frames'):
        fr = _v2_pick_video_frame(L['video'], state, t)
        if fr:
            im = _v2_get_image(pkg, fr)
            if im is not None:
                return _v2_resize_image(pkg, im, iw, ih, fr, fast_resample=fast_resample)
    p_asset = L.get('asset')
    # 动态视觉或没有静态素材：实时栅格化（有静态素材时优先用素材，避免纯色填充/遮罩把素材吞掉）
    _is_shape_leaf = (node.get('shape_path') is not None or node.get('type') == 'CAShapeLayer'
                      or (L.get('shape_path') is not None))
    if (L.get('dyn_visual') and p_asset is None) or (p_asset is None and (L.get('gradient') is not None or L.get('text') is not None or info['params'].get('fill') is not None or _is_shape_leaf)):
        return _v2_dynamic_image(pkg, L, info, state, t, iw, ih)
    if p_asset is None:
        return None
    if p_asset in pkg.get('orig', {}) or pkg.get('z') is not None:
        im = _v2_get_image(pkg, p_asset)
        if im is not None:
            return _v2_resize_image(pkg, im, iw, ih, p_asset, fast_resample=fast_resample)
    return None


def _v2_solve_homography(dst_pts, src_pts):
    """求 8 系数，使 (x,y)->(a x + b y + c)/(g x + h y + 1)，匹配 4 组 dst->src。"""
    A = []
    B = []
    for (x, y), (u, v) in zip(dst_pts, src_pts):
        A.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y]); B.append(u)
        A.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y]); B.append(v)
    n = 8
    M = [row[:] + [B[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return None
        if piv != col:
            M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= pv
        for r in range(n):
            if r == col:
                continue
            f = M[r][col]
            if abs(f) < 1e-15:
                continue
            for j in range(col, n + 1):
                M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]

def _v2_warp_quad(im, dst_quad_px):
    """把纹理贴到任意四边形（屏幕像素 TL,TR,BR,BL），返回 (warped_img, bbox_x, bbox_y)。"""
    xs = [p[0] for p in dst_quad_px]
    ys = [p[1] for p in dst_quad_px]
    bx0 = int(math.floor(min(xs))) - 1
    by0 = int(math.floor(min(ys))) - 1
    bx1 = int(math.ceil(max(xs))) + 1
    by1 = int(math.ceil(max(ys))) + 1
    bw = max(1, bx1 - bx0)
    bh = max(1, by1 - by0)
    loc = [(p[0] - bx0, p[1] - by0) for p in dst_quad_px]
    w, h = im.size
    src = [(0.0, 0.0), (float(w), 0.0), (float(w), float(h)), (0.0, float(h))]
    co = _v2_solve_homography(loc, src)
    if co is None:
        return None, bx0, by0
    try:
        warped = im.transform((bw, bh), Image.Transform.PERSPECTIVE, co, resample=Image.BICUBIC)
    except Exception:
        return None, bx0, by0
    return warped, bx0, by0

def _v2_blend_rgba_arrays(dst_arr, src_arr, mode):
    """dst_arr/src_arr float 0..1 RGBA (h,w,4); 返回合成后的 float RGBA。"""
    np = _c2_np()
    if np is not None:
        ab = dst_arr[..., 3:4]
        As = src_arr[..., 3:4]
        Cb = dst_arr[..., :3]
        Cs = src_arr[..., :3]
        m = (mode or '').lower()
        if 'screen' in m:
            B = 1.0 - (1.0 - Cb) * (1.0 - Cs)
        elif 'multiply' in m:
            B = Cb * Cs
        elif 'overlay' in m:
            B = np.where(Cb <= 0.5, 2.0 * Cb * Cs, 1.0 - 2.0 * (1.0 - Cb) * (1.0 - Cs))
        elif 'darken' in m:
            B = np.minimum(Cb, Cs)
        elif 'lighten' in m:
            B = np.maximum(Cb, Cs)
        elif 'difference' in m:
            B = np.abs(Cb - Cs)
        elif 'exclusion' in m:
            B = Cb + Cs - 2.0 * Cb * Cs
        elif 'colordodge' in m:
            B = np.where(Cs >= 0.999, 1.0, np.minimum(1.0, Cb / np.maximum(1e-4, 1.0 - Cs)))
        elif 'colorburn' in m:
            B = np.where(Cs <= 0.001, 0.0, 1.0 - np.minimum(1.0, (1.0 - Cb) / np.maximum(1e-4, Cs)))
        elif m.startswith('plus'):
            B = np.minimum(1.0, Cb + Cs)
        else:
            B = Cs
        out_a = As + ab * (1.0 - As)
        out_rgb = ((1.0 - As) * ab * Cb + As * (1.0 - ab) * Cs + As * ab * B) / np.maximum(1e-6, out_a)
        out = np.concatenate([out_rgb, out_a], axis=-1)
        return np.clip(out, 0.0, 1.0)
    # 无 numpy 回退：普通 alpha 合成
    As = src_arr[..., 3:4]
    ab = dst_arr[..., 3:4]
    out_a = As + ab * (1.0 - As)
    out_rgb = ((1.0 - As) * ab * dst_arr[..., :3] + As * src_arr[..., :3]) / (out_a + 1e-6)
    return out_a * 0.0 + dtype_concat(out_rgb, out_a)

def dtype_concat(rgb, a):
    # 纯 Python 回退（几乎不会走到）
    h = len(rgb); w = len(rgb[0]) if h else 0
    out = [[[0.0] * 4 for _ in range(w)] for _ in range(h)]
    return out

def _v2_pixel_rects(ctx, clips):
    """把世界坐标裁剪多边形转成像素 AABB 列表。"""
    out = []
    for poly in (clips or []):
        xs, ys = [], []
        for (wx, wy) in poly:
            px, py = _v2_world_to_px(ctx, wx, wy)
            xs.append(px); ys.append(py)
        if not xs:
            continue
        out.append((min(xs), min(ys), max(xs), max(ys)))
    return out

def _v2_world_to_px(ctx, wx, wy):
    return ((wx - ctx['x0']) * ctx['kx'], ((ctx['base_h'] - wy) - ctx['y0']) * ctx['ky'])

def _v2_composite_piece(dst, im, px, py, alpha=1.0, bright=1.0, blend=None, clips_px=None):
    if im is None or im.width < 1 or im.height < 1:
        return
    x0 = int(round(px)); y0 = int(round(py))
    x1 = x0 + im.width; y1 = y0 + im.height
    # 画布裁剪
    cx0, cy0, cx1, cy1 = 0, 0, dst.width, dst.height
    for (ax, ay, bx, by) in (clips_px or []):
        cx0 = max(cx0, int(math.floor(ax)))
        cy0 = max(cy0, int(math.floor(ay)))
        cx1 = min(cx1, int(math.ceil(bx)))
        cy1 = min(cy1, int(math.ceil(by)))
    rx0, ry0, rx1, ry1 = max(x0, cx0), max(y0, cy0), min(x1, cx1), min(y1, cy1)
    if rx1 <= rx0 or ry1 <= ry0:
        return
    if rx0 != x0 or ry0 != y0 or rx1 != x1 or ry1 != y1:
        im = im.crop((rx0 - x0, ry0 - y0, rx1 - x0, ry1 - y0))
        x0, y0 = rx0, ry0
    need_copy = False
    if alpha < 0.999 or bright < 0.999:
        im = im.copy()
        if bright < 0.999:
            im = _dim_rgba(im, bright)
        if alpha < 0.999:
            a = im.getchannel('A').point(lambda v: int(v * alpha))
            im.putalpha(a)
    mode = (blend or '').lower()
    normal = (not mode) or ('normal' in mode) or ('sourceover' in mode)
    if normal:
        dst.alpha_composite(im, (x0, y0))
        return
    # v1.3.17: destOut/destIn 本来是组内擦除（如苹果默认壁纸用它清空桌面图标占位层）；
    # 扁平渲染没有组隔离，若按普通叠色会把整屏涂黑，这里跳过擦除层。
    if any(x in mode for x in ('destout', 'dstout', 'destin', 'dstin', 'sourcein', 'sourceout', 'clear')):
        return
    # v1.3.25: overlay 混合快速路径（大面积旋转渐变/模糊叠层每帧耗时 3ms+）：
    # 不透明底画布上用 Pillow C 实现的 ImageChops.overlay + Image.composite（带源 alpha/opacity 蒙版），
    # 视觉效果与 numpy 公式一致，速度约快 2~3 倍。
    if 'overlay' in mode and dst.mode == 'RGBA' and im.mode in ('RGBA', 'RGB'):
        try:
            from PIL import ImageChops as _IC
            reg = dst.crop((x0, y0, x0 + im.width, y0 + im.height))
            if reg.getchannel('A').getextrema() == (255, 255):
                dst_rgb = reg.convert('RGB')
                src_rgb = im.convert('RGB')
                if im.mode == 'RGBA':
                    # 注意：上面的 alpha<0.999 分支已把 opacity 乘进 im 的 alpha 通道，这里不能重复乘
                    amask = im.getchannel('A')
                else:
                    amask = None
                ov = _IC.overlay(dst_rgb, src_rgb)
                out_rgb = Image.composite(ov, dst_rgb, amask) if amask is not None else ov
                out_rgba = out_rgb.convert('RGBA')
                dst.paste(out_rgba, (x0, y0))
                return
        except Exception:
            pass
    np = _c2_np()
    if np is None:
        dst.alpha_composite(im, (x0, y0))
        return
    try:
        reg = dst.crop((x0, y0, x0 + im.width, y0 + im.height))
        da = np.asarray(reg, dtype=np.float32) / 255.0
        sa = np.asarray(im, dtype=np.float32) / 255.0
        out = _v2_blend_rgba_arrays(da, sa, mode)
        dst.paste(Image.fromarray((out * 255.0 + 0.5).astype(np.uint8), 'RGBA'), (x0, y0))
    except Exception:
        dst.alpha_composite(im, (x0, y0))



# ---------------------------------------------------------------- v1.3.28 GPU 粒子加速
# 高粒子数发射器（如 flower_boy 的 300+ 旋转花瓣）在 CPU 上每帧要逐粒子做
# Pillow 缩放/tint/alpha/旋转；改为用 OpenGL 离屏 FBO 一次性批量绘制所有粒子，
# 读回后贴回 CPU 场景。低粒子数或 OpenGL 不可用时自动走原 CPU 路径。
_GL_PCTX = None
_GL_PCTX_FAILED = False
_PARTICLE_GPU_MIN_LIVE = 30.0


def _gpu_particles_allowed():
    return not os.environ.get('WALLSIM_DISABLE_GPU_PARTICLES')


def _get_gl_particle_ctx():
    global _GL_PCTX, _GL_PCTX_FAILED
    if _GL_PCTX is not None:
        return _GL_PCTX
    if _GL_PCTX_FAILED:
        return None
    try:
        import pyglet
        import pyglet.gl as GL
        win = pyglet.window.Window(width=16, height=16, visible=False)
        d = _build_gl_quad(GL, _GL_VS, _GL_FS_DIRECT,
                           ('u_mask', 'u_use_mask', 'u_flip', 'u_tint', 'u_bicubic'))
        ctx = dict(window=win, GL=GL, renderer=win.context.get_info().get_renderer(), **d)
        ctx['_fbo'] = {}
        ctx['_base_tex'] = None
        # v1.3.28: 给 u_mask 采样器绑定 1x1 白图，避免未使用遮罩时 texture unit1 为空导致驱动警告/未定义采样
        try:
            ctx['white_tex'] = _gl_make_tex(ctx, Image.new('RGBA', (1, 1), (255, 255, 255, 255)))
        except Exception:
            ctx['white_tex'] = None
        _GL_PCTX = ctx
        return ctx
    except Exception:
        _GL_PCTX_FAILED = True
        return None


def _particle_gl_upload_tex(ctx, tex, img):
    GL = ctx['GL']
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    w, h = img.size
    data = img.tobytes()
    buf = ctypes.create_string_buffer(data, len(data))
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0,
                    GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, ctypes.cast(buf, ctypes.c_void_p))


def _particle_gl_fbo(ctx, W, H):
    key = (int(W), int(H))
    f = ctx['_fbo'].get(key)
    if f is not None:
        return f
    GL = ctx['GL']
    fb = GL.GLuint()
    tex = GL.GLuint()
    GL.glGenFramebuffers(1, ctypes.byref(fb))
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fb)
    GL.glGenTextures(1, ctypes.byref(tex))
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, int(W), int(H), 0,
                    GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
    GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                              GL.GL_TEXTURE_2D, tex, 0)
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
    ctx['_fbo'][key] = (fb, tex)
    return fb, tex


def _particle_gl_sprite_tex(ctx, pkg, base_img, dsize, ci):
    key = (id(base_img), int(dsize), int(ci))
    cache = pkg.setdefault('_v2_pgl_tex', {})
    ent = cache.get(key)
    if ent is not None:
        return ent
    h = max(1, int(round(base_img.height / float(max(1, base_img.width)) * dsize)))
    spr = base_img.resize((int(dsize), h), Image.LANCZOS)
    tex = _gl_make_tex(ctx, spr)
    if len(cache) > 200:
        _k0 = next(iter(cache))
        _ent0 = cache.pop(_k0)
        try:
            _t0 = _ent0[0]
            ctx['GL'].glDeleteTextures(1, ctypes.byref(_t0))
        except Exception:
            pass
    ent = (tex, int(dsize), h)
    cache[key] = ent
    return ent


def _v2_gpu_composite_particles(pkg, dst, items):
    ctx = _get_gl_particle_ctx()
    if ctx is None:
        return False
    GL = ctx['GL']
    try:
        W, H = dst.size
        if W <= 0 or H <= 0:
            return False
        fb, _ftex = _particle_gl_fbo(ctx, W, H)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fb)
        GL.glViewport(0, 0, int(W), int(H))
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glClearColor(0.0, 0.0, 0.0, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        if ctx['_base_tex'] is None:
            ctx['_base_tex'] = GL.GLuint()
            GL.glGenTextures(1, ctypes.byref(ctx['_base_tex']))
        _particle_gl_upload_tex(ctx, ctx['_base_tex'], dst)
        GL.glUseProgram(ctx['prog'])
        GL.glUniform2f(ctx['u_res'], float(W), float(H))
        gl_draw_tex(ctx, ctx['_base_tex'], 0, 0, W, H, opacity=1.0, flip=0)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        for base_img, dsize, ci, px_px, py_px, spin, ptint, alpha in items:
            tex, sw, sh = _particle_gl_sprite_tex(ctx, pkg, base_img, dsize, ci)
            gl_draw_tex(ctx, tex, px_px - sw / 2.0, py_px - sh / 2.0, sw, sh,
                        opacity=float(alpha), rot=float(spin), flip=0,
                        tint=(ptint[0] / 255.0, ptint[1] / 255.0, ptint[2] / 255.0, 1.0))
        buf = ctypes.create_string_buffer(W * H * 4)
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
        GL.glReadPixels(0, 0, W, H, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, buf)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        img = Image.frombuffer('RGBA', (W, H), buf, 'raw', 'RGBA', 0, 1).transpose(Image.FLIP_TOP_BOTTOM)
        if dst.mode == 'RGBA':
            dst.paste(img)
        else:
            dst.paste(img.convert(dst.mode))
        return True
    except Exception:
        try:
            ctx['GL'].glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        except Exception:
            pass
        return False


def _v2_draw_emitter(dst, L, info, pkg, ctx, state, t, bright=1.0):
    import random as _random
    node = L['node']
    em = node.get('emitter') or {}
    p = info['params']
    b2s = info['b2s']
    bw, bh = p['bw'], p['bh']
    bx, by = p['bx'], p['by']
    gf = bool(p.get('gf'))
    op = info.get('op', 1.0) * bright
    if op <= 0.001:
        return
    _geom_scale = math.hypot(b2s[0], b2s[4]) * 0.5 + math.hypot(b2s[1], b2s[5]) * 0.5
    layer_birth = float(em.get('birth_rate', 1.0) or 1.0)
    layer_life = float(em.get('lifetime', 1.0) or 1.0)
    layer_vel = float(em.get('velocity', 1.0) or 1.0)
    layer_spin = float(em.get('spin', 1.0) or 1.0)
    # v1.3.21: 保留节点几何缩放（如 SolarSystem 发射层 sx=0.517），再乘 CAEmitterLayer.scale 属性
    layer_scale = _geom_scale * float(em.get('scale', 1.0) or 1.0)
    epx, epy = em.get('position', (0.0, 0.0))
    esx, esy = em.get('size', (0.0, 0.0))
    shape = str(em.get('shape', 'point')).lower()
    cells = em.get('cells') or []
    # v1.3.21: 嵌套 emitterCells（父 cell 只负责喷发运动，子 cell 决定外观）
    _exp_cells = []
    for _c0 in cells:
        _subs = _c0.get('sub_cells') or []
        if _subs and not (_c0.get('asset') or _c0.get('src')):
            for _sc in _subs:
                _mc = dict(_sc)
                for _k in ('birth_rate', 'lifetime', 'lifetime_range', 'velocity', 'velocity_range',
                           'emission_range', 'emission_longitude', 'emission_latitude',
                           'x_accel', 'y_accel', 'z_accel', 'spin', 'spin_range'):
                    if _k in _c0:
                        _mc[_k] = _c0.get(_k)
                _mc['lifetime'] = max(float(_mc.get('lifetime', 1.0) or 1.0), 2.0)
                # 父 cell 持续按子 cell 的 birthRate 喷出 Trail：用 父×子 出生率近似整条拖尾柱
                try:
                    _mc['birth_rate'] = max(0.01, float(_c0.get('birth_rate', 1.0) or 1.0)) * max(0.01, float(_sc.get('birth_rate', 1.0) or 1.0))
                except Exception:
                    pass
                _exp_cells.append(_mc)
        else:
            _exp_cells.append(_c0)
    cells = _exp_cells
    cell_cache = pkg.setdefault('_v2_emit_sprite', {})
    _gp_items = []
    _emit_all_gpu = False
    if _gpu_particles_allowed():
        _en = []
        for _c0 in cells:
            if not _c0.get('enabled', True):
                continue
            _r0 = max(0.01, float(_c0.get('birth_rate', 1.0) or 1.0) * max(0.0, layer_birth))
            _l0 = max(0.05, float(_c0.get('lifetime', 1.0) or 1.0) * max(0.01, abs(layer_life)))
            if _r0 * _l0 >= 1.0:
                _en.append((_c0, _r0 * _l0))
        _emit_all_gpu = bool(_en) and all(
            bool(_c0.get('asset') or _c0.get('src')) and (_lc >= _PARTICLE_GPU_MIN_LIVE)
            for _c0, _lc in _en)
    for ci, cell in enumerate(cells):
        if not cell.get('enabled', True):
            continue
        rate = max(0.01, float(cell.get('birth_rate', 1.0) or 1.0) * max(0.0, layer_birth))
        life = max(0.05, float(cell.get('lifetime', 1.0) or 1.0) * max(0.01, abs(layer_life)))
        life_range = float(cell.get('lifetime_range', 0.0) or 0.0)
        live_count = rate * life
        if live_count < 1:
            continue
        # v1.3.21: 按真实存活粒子数提高采样上限（ExplodingColors 等大发射率包需要足够密度）
        if live_count > 1500:
            maxn = 3000
        elif live_count > 900:
            maxn = 1800
        elif live_count > 400:
            maxn = 900
        elif live_count > 160:
            maxn = 350
        else:
            maxn = 180
        k0 = int(math.floor((t - life) * rate))
        k1 = int(math.floor(t * rate))
        if k1 < k0:
            k1 = k0
        total = k1 - k0 + 1
        step = max(1, int(math.ceil(total / float(maxn))))
        asset = cell.get('asset') or cell.get('src')
        base_img = None
        if asset:
            base_img = _v2_get_image(pkg, asset)
        tint = _c2_color4(cell.get('color') or (255, 255, 255, 255))
        for k in range(k0, k1 + 1, step):
            tt_birth = k / rate
            age = t - tt_birth
            rng = _random.Random((ci + 1) * 1000003 + (k + 1000000) * 97 + 13)
            alife = max(0.05, life + rng.uniform(-0.5, 0.5) * life_range)
            if age < 0 or age > alife:
                continue
            # 发射位置
            if shape in ('line',):
                sx0 = epx + rng.uniform(-0.5, 0.5) * esx
                sy0 = epy + rng.uniform(-0.5, 0.5) * esy
            elif shape in ('rectangle', 'rect'):
                sx0 = epx + rng.uniform(-0.5, 0.5) * esx
                sy0 = epy + rng.uniform(-0.5, 0.5) * esy
            else:
                sx0 = epx + rng.uniform(-0.02, 0.02) * max(1.0, esx)
                sy0 = epy + rng.uniform(-0.02, 0.02) * max(1.0, esy)
            # 发射角度（CA 中 emissionLongitude 为弧度，0 指向 +x；y 方向按图层 y 轴）
            er = float(cell.get('emission_range', 0.0) or 0.0)
            if er >= 2.0 * math.pi - 0.02:
                ang = rng.uniform(0.0, 2.0 * math.pi)
            else:
                # v1.3.23: CAEmitterCell.emissionRange 是整个发射锥的全角（±er），不是 ±er/2。
                # 之前按半个锥角采样，RainbowSprinkles 的彩针只朝左喷、全挤在屏幕左半边。
                ang = float(cell.get('emission_longitude', 0.0) or 0.0) + rng.uniform(-1.0, 1.0) * er
            vel = float(cell.get('velocity', 0.0) or 0.0) + rng.uniform(-0.5, 0.5) * float(cell.get('velocity_range', 0.0) or 0.0)
            vel *= layer_vel
            vx = vel * math.cos(ang)
            vy = vel * math.sin(ang)
            ax_ = float(cell.get('x_accel', 0.0) or 0.0)
            ay_ = float(cell.get('y_accel', 0.0) or 0.0)
            px_sim = sx0 + vx * age + 0.5 * ax_ * age * age
            py_sim = sy0 + vy * age + 0.5 * ay_ * age * age
            if gf:
                # 图层 geometryFlipped：发射器局部 y 向下，换算成矩阵的 y 向上 bounds 坐标
                lx, ly = bx + px_sim, by + bh - py_sim
            else:
                lx, ly = bx + px_sim, by + py_sim
            wx, wy, wz, _w = _c2_m4_apply(b2s, lx, ly, 0.0)
            px_px, py_px = _v2_world_to_px(ctx, wx, wy)
            # 透明度/颜色
            alpha = 1.0
            alpha += rng.uniform(-0.5, 0.5) * float(cell.get('alpha_range', 0.0) or 0.0)
            alpha += float(cell.get('alpha_speed', 0.0) or 0.0) * age
            alpha = max(0.0, min(1.0, alpha)) * op * (tint[3] / 255.0 if len(tint) > 3 else 1.0)
            if alpha <= 0.01:
                continue
            # v1.3.17: 颜色范围 / 颜色变化速度（CAEmitterCell red/green/blueRange/Speed）
            pr = pg = pb = 1.0
            for _ch, _rk, _sk in ((0, 'red_range', 'red_speed'), (1, 'green_range', 'green_speed'), (2, 'blue_range', 'blue_speed')):
                _rg = float(cell.get(_rk, 0.0) or 0.0)
                _sp = float(cell.get(_sk, 0.0) or 0.0)
                if _rg:
                    _d = rng.uniform(-0.5, 0.5) * _rg
                else:
                    _d = 0.0
                _d += _sp * age
                if _ch == 0: pr = 1.0 + _d
                elif _ch == 1: pg = 1.0 + _d
                else: pb = 1.0 + _d
            ptint = (max(0, min(255, int(round(tint[0] * pr)))),
                     max(0, min(255, int(round(tint[1] * pg)))),
                     max(0, min(255, int(round(tint[2] * pb)))),
                     tint[3] if len(tint) > 3 else 255)
            # v1.3.21: colorOverLife 行为（颜色随粒子寿命渐变，最后一段带透明淡出）
            col_over = cell.get('color_over_life')
            if col_over:
                _locs = col_over.get('locs') or []
                _cols = col_over.get('colors') or []
                if _locs and _cols:
                    _u = max(0.0, min(1.0, age / alife))
                    if _u <= _locs[0]:
                        _c0 = _c1 = _cols[0]; _f = 0.0
                    elif _u >= _locs[-1]:
                        _c0 = _c1 = _cols[-1]; _f = 0.0
                    else:
                        _c0 = _c1 = _cols[-1]; _f = 0.0
                        for _li in range(len(_locs) - 1):
                            if _locs[_li] <= _u <= _locs[_li + 1]:
                                _c0 = _cols[min(_li, len(_cols) - 1)]
                                _c1 = _cols[min(_li + 1, len(_cols) - 1)]
                                _span = max(1e-6, _locs[_li + 1] - _locs[_li])
                                _f = (_u - _locs[_li]) / _span
                                break
                    _rr = _c0[0] + (_c1[0] - _c0[0]) * _f
                    _gg = _c0[1] + (_c1[1] - _c0[1]) * _f
                    _bb = _c0[2] + (_c1[2] - _c0[2]) * _f
                    _aa = _c0[3] + (_c1[3] - _c0[3]) * _f
                    # colorOverLife 是乘以粒子本色（粒子本色再叠加 red/green/blueRange 变化）
                    _rm = max(0.0, min(1.0, _rr))
                    _gm = max(0.0, min(1.0, _gg))
                    _bm = max(0.0, min(1.0, _bb))
                    ptint = (max(0, min(255, int(round(ptint[0] * _rm)))),
                             max(0, min(255, int(round(ptint[1] * _gm)))),
                             max(0, min(255, int(round(ptint[2] * _bm)))),
                             ptint[3])
                    alpha = max(0.0, min(1.0, alpha * max(0.0, _aa)))
            # 尺寸
            cscale = float(cell.get('scale', 1.0) or 1.0) * layer_scale
            sr = float(cell.get('scale_range', 0.0) or 0.0)
            cscale += rng.uniform(-0.5, 0.5) * sr
            if float(cell.get('scale_speed', 0.0) or 0.0):
                cscale *= max(0.05, 1.0 + float(cell['scale_speed']) * age)
            if base_img is not None:
                cs = max(1.0, float(cell.get('contents_scale', 1.0) or 1.0))
                base_w_px = base_img.width / cs
                # v1.3.23: cscale 已含 layer_scale（b2s 几何缩放 × emitter.scale），这里不能再乘一次，
                # 否则 Snoopy 这类根画布被跨视图放大 3.43x 的包，云朵会被放大成 3.43²≈11.8 倍。
                sz = base_w_px * cscale * ctx['kx']
                dsize = max(1, int(round(sz)))
                _rot_rg = float(cell.get('rotation_range', 0.0) or 0.0)
                _rot0 = rng.uniform(-0.5, 0.5) * _rot_rg if _rot_rg else 0.0
                spin = float(cell.get('spin', 0.0) or 0.0) * layer_spin
                spin = (spin + rng.uniform(-0.5, 0.5) * float(cell.get('spin_range', 0.0) or 0.0)) * age + _rot0
                if _emit_all_gpu:
                    _gp_items.append((base_img, dsize, ci, float(px_px), float(py_px),
                                      float(spin), ptint, float(alpha)))
                    continue
                ck = (id(base_img), dsize, ci)
                spr = cell_cache.get(ck)
                if spr is None:
                    spr = base_img.resize((dsize, max(1, int(round(base_img.height / max(1, base_img.width) * dsize)))), Image.LANCZOS)
                    if len(cell_cache) > 220:
                        cell_cache.clear()
                    cell_cache[ck] = spr
                spr = spr.copy()
                # 颜色 tint
                if ptint[:3] != (255, 255, 255):
                    r, g, b, a = spr.split()
                    r = r.point(lambda v: int(v * ptint[0] / 255.0))
                    g = g.point(lambda v: int(v * ptint[1] / 255.0))
                    b = b.point(lambda v: int(v * ptint[2] / 255.0))
                    spr = Image.merge('RGBA', (r, g, b, a))
                if alpha < 0.999:
                    a = spr.getchannel('A').point(lambda v: int(v * alpha))
                    spr.putalpha(a)
                if abs(spin) > 1e-4:
                    spr = spr.rotate(-math.degrees(spin), expand=True, resample=Image.BICUBIC)
                dst.alpha_composite(spr, (int(round(px_px - spr.width / 2.0)), int(round(py_px - spr.height / 2.0)))) if (
                    0 <= int(round(px_px - spr.width / 2.0)) and 0 <= int(round(py_px - spr.height / 2.0)) and
                    int(round(px_px - spr.width / 2.0)) + spr.width <= dst.width and
                    int(round(py_px - spr.height / 2.0)) + spr.height <= dst.height) else _v2_composite_piece(dst, spr, px_px - spr.width / 2.0, py_px - spr.height / 2.0, 1.0, 1.0)
            else:
                ds = max(1, int(round(8 * cscale * layer_scale * ctx['kx'])))
                dot = Image.new('RGBA', (ds, ds), (ptint[0], ptint[1], ptint[2], int(255 * alpha)))
                _v2_composite_piece(dst, dot, px_px - ds / 2.0, py_px - ds / 2.0, 1.0, 1.0)
    if _gp_items:
        if _v2_gpu_composite_particles(pkg, dst, _gp_items):
            return
        # OpenGL 失败时 CPU 回退，保持画面正确
        for base_img, dsize, ci, px_px, py_px, spin, ptint, alpha in _gp_items:
            ck = (id(base_img), dsize, ci)
            spr = cell_cache.get(ck)
            if spr is None:
                spr = base_img.resize((dsize, max(1, int(round(base_img.height / max(1, base_img.width) * dsize)))), Image.LANCZOS)
                if len(cell_cache) > 220:
                    cell_cache.clear()
                cell_cache[ck] = spr
            spr = spr.copy()
            if ptint[:3] != (255, 255, 255):
                r, g, b, a = spr.split()
                r = r.point(lambda v: int(v * ptint[0] / 255.0))
                g = g.point(lambda v: int(v * ptint[1] / 255.0))
                b = b.point(lambda v: int(v * ptint[2] / 255.0))
                spr = Image.merge('RGBA', (r, g, b, a))
            if alpha < 0.999:
                a = spr.getchannel('A').point(lambda v: int(v * alpha))
                spr.putalpha(a)
            if abs(spin) > 1e-4:
                spr = spr.rotate(-math.degrees(spin), expand=True, resample=Image.BICUBIC)
            dst.alpha_composite(spr, (int(round(px_px - spr.width / 2.0)), int(round(py_px - spr.height / 2.0)))) if (
                0 <= int(round(px_px - spr.width / 2.0)) and 0 <= int(round(py_px - spr.height / 2.0)) and
                int(round(px_px - spr.width / 2.0)) + spr.width <= dst.width and
                int(round(py_px - spr.height / 2.0)) + spr.height <= dst.height) else _v2_composite_piece(dst, spr, px_px - spr.width / 2.0, py_px - spr.height / 2.0, 1.0, 1.0)


def _v2_draw_liquid_glass(dst, L, info, pkg, ctx, t, bright=1.0):
    """液态玻璃近似：圆角卡片内对背后画面做放大折射 + 毛玻璃 + 提亮饱和 + 玻璃高光边。"""
    p = info['params']
    op = info.get('op', 1.0) * bright
    if op <= 0.001:
        return
    if info['is3d']:
        qpx = [_v2_world_to_px(ctx, x, y) for (x, y, z) in info['quad']]
    else:
        cx_px, cy_px = _v2_world_to_px(ctx, info['x'], info['y'])
        ww, hh = info['w'] * ctx['kx'], info['h'] * ctx['ky']
        rot = info['rot']
        cs, sn = math.cos(rot), math.sin(rot)
        pts = [(-ww / 2, -hh / 2), (ww / 2, -hh / 2), (ww / 2, hh / 2), (-ww / 2, hh / 2)]
        qpx = [(cx_px + x * math.cos(-rot) - y * math.sin(-rot), cy_px + x * math.sin(-rot) + y * math.cos(-rot)) for (x, y) in pts]
    xs = [q[0] for q in qpx]; ys = [q[1] for q in qpx]
    bx0, by0 = int(math.floor(min(xs))), int(math.floor(min(ys)))
    bx1, by1 = int(math.ceil(max(xs))), int(math.ceil(max(ys)))
    if bx1 - bx0 < 2 or by1 - by0 < 2:
        return
    bx0c, by0c = max(0, bx0), max(0, by0)
    bx1c, by1c = min(dst.width, bx1), min(dst.height, by1)
    if bx1c <= bx0c or by1c <= by0c:
        return
    bw, bh = bx1 - bx0, by1 - by0
    lg = L.get('liquid') or {}
    w_px = math.hypot(qpx[1][0] - qpx[0][0], qpx[1][1] - qpx[0][1]) if len(qpx) == 4 else bw
    h_px = math.hypot(qpx[3][0] - qpx[0][0], qpx[3][1] - qpx[0][1]) if len(qpx) == 4 else bh
    scale_px = max(0.05, (w_px * h_px) ** 0.5 / max(1.0, (max(1.0, p['bw']) * max(1.0, p['bh'])) ** 0.5))
    rad = max(0.0, float(lg.get('radius', 0.0) or 0.0) * scale_px)
    rad = min(rad, min(w_px, h_px) / 2.0)
    # 取背后画面（框外补透明）
    bg = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    bg.alpha_composite(dst.crop((bx0c, by0c, bx1c, by1c)), (bx0c - bx0, by0c - by0))
    # 透镜折射：中心微放大（约 6%~10%，超小卡片减弱）
    zoom = 1.0 + min(0.10, 0.45 * min(w_px, h_px) / max(80.0, min(dst.width, dst.height)))
    try:
        if bw > 12 and bh > 12:
            zc = bg.crop((int(bw * 0.5 / zoom), int(bh * 0.5 / zoom),
                          int(bw - bw * 0.5 / zoom), int(bh - bh * 0.5 / zoom)))
            if zc.width > 1 and zc.height > 1:
                bg = zc.resize((bw, bh), Image.BICUBIC)
    except Exception:
        pass
    blur_r = max(1.5, min(34.0, float(lg.get('height', 40.0) or 40.0) * scale_px * 0.42))
    try:
        blurred = _v2_gaussian_premul(bg, blur_r)
        a = blurred.getchannel('A')
        rgb = blurred.convert('RGB')
        rgb = ImageEnhance.Color(rgb).enhance(1.16)
        rgb = ImageEnhance.Brightness(rgb).enhance(1.06)
        blurred = rgb.convert('RGBA'); blurred.putalpha(a)
    except Exception:
        blurred = bg.copy()
    # 乳白玻璃底 + 从上到下渐弱的高光
    try:
        grad = Image.new('L', (1, bh), 0)
        gp = grad.load()
        for y in range(bh):
            u = y / max(1, bh - 1)
            gp[0, y] = int(round(34 - 18 * u))
        alpha = Image.merge('RGBA', (
            Image.new('L', (bw, bh), 255), Image.new('L', (bw, bh), 255),
            Image.new('L', (bw, bh), 255), grad.resize((bw, bh), Image.BILINEAR)))
        blurred.alpha_composite(alpha)
    except Exception:
        ov = Image.new('RGBA', (bw, bh), (255, 255, 255, 26))
        blurred.alpha_composite(ov)
    # 形状蒙版 + 高光描边
    full = blurred
    if not info['is3d'] and abs(rot) < 0.02:
        mask = Image.new('L', (bw, bh), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=min(rad, min(bw, bh) / 2.0), fill=255)
        a = full.getchannel('A')
        a = ImageChops.multiply(a, mask)
        full.putalpha(a)
        dr = ImageDraw.Draw(full)
        lw = max(1, int(round(min(bw, bh) * 0.012)))
        dr.rounded_rectangle([lw, lw, bw - 1 - lw, bh - 1 - lw], radius=max(0.0, min(rad, min(bw, bh) / 2.0) - lw),
                             outline=(255, 255, 255, 92), width=lw)
        # 底部极细暗边，压出一点玻璃厚度
        dr.rounded_rectangle([1, 1, bw - 2, bh - 2], radius=max(0.0, min(rad, min(bw, bh) / 2.0) - 1),
                             outline=(20, 15, 40, 36), width=1)
    elif not info['is3d']:
        lw_, lh_ = max(2, int(round(w_px))), max(2, int(round(h_px)))
        lr = min(rad, min(lw_, lh_) / 2.0)
        lm = Image.new('L', (lw_, lh_), 0)
        ImageDraw.Draw(lm).rounded_rectangle([0, 0, lw_ - 1, lh_ - 1], radius=lr, fill=255)
        # 旋转后的本地蒙版大小与 bbox 对齐
        lmask = lm.rotate(-math.degrees(rot), expand=True, resample=Image.BICUBIC)
        mask = Image.new('L', (bw, bh), 0)
        mask.paste(lmask, ((bw - lmask.width) // 2, (bh - lmask.height) // 2))
        a = full.getchannel('A')
        a = ImageChops.multiply(a, mask)
        full.putalpha(a)
        # 高光边（本地圆角描边后同角度旋转）
        lb = Image.new('RGBA', (lw_, lh_), (0, 0, 0, 0))
        bwid = max(1, int(round(min(lw_, lh_) * 0.012)))
        ImageDraw.Draw(lb).rounded_rectangle([bwid, bwid, lw_ - 1 - bwid, lh_ - 1 - bwid],
                                             radius=max(0.0, lr - bwid), outline=(255, 255, 255, 92), width=bwid)
        lbr = lb.rotate(-math.degrees(rot), expand=True, resample=Image.BICUBIC)
        full.alpha_composite(lbr, ((bw - lbr.width) // 2, (bh - lbr.height) // 2))
    else:
        mask = Image.new('L', (bw, bh), 0)
        ImageDraw.Draw(mask).polygon([(q[0] - bx0, q[1] - by0) for q in qpx], fill=255)
        a = full.getchannel('A')
        a = ImageChops.multiply(a, mask)
        full.putalpha(a)
    if op < 0.999:
        a = full.getchannel('A').point(lambda v: int(v * op))
        full.putalpha(a)
    _v2_composite_piece(dst, full, bx0, by0, 1.0, 1.0)


# v1.3.25: 渲染器实际支持的动画 keyPath（_c2_apply_anim_val 会应用的）。
# 像 meshTransform 这类暂不支持的动画不应该阻止静态图层缓存，否则头发等大图每帧重画。
_V2_VISUAL_ANIM_KPS = frozenset((
    'position', 'position.x', 'position.y', 'bounds.size.width', 'bounds.size.height',
    'transform.scale.xy', 'transform.scale', 'transform.translation.x', 'transform.translation.y',
    'transform.translation.z', 'transform.rotation.z', 'transform.rotation.x', 'transform.rotation.y',
    'opacity', 'hidden', 'cornerRadius', 'borderWidth', 'backgroundColor', 'colors', 'zPosition',
    'contentsRect.origin.x', 'contentsRect.origin.y', 'string', 'filters.colorAdd.inputColor',
))


_V2_GEOM_ANIM_KPS = frozenset((
    'position', 'position.x', 'position.y', 'bounds.size.width', 'bounds.size.height',
    'transform.scale.xy', 'transform.scale', 'transform.translation.x', 'transform.translation.y',
    'transform.translation.z', 'transform.rotation.z', 'transform.rotation.x', 'transform.rotation.y',
    'anchorPoint.x', 'anchorPoint.y',
))


def _v2_has_visual_anim(L):
    for a in (L.get('anims') or []):
        if a.get('kp') in _V2_VISUAL_ANIM_KPS:
            return True
    return False


def _v2_has_geom_anim(L):
    for a in (L.get('anims') or []):
        if a.get('kp') in _V2_GEOM_ANIM_KPS:
            return True
    return False


def _v2_mask_specs(L):
    """返回链上祖先节点携带的 mask 列表 [(chain_index, mask_node), ...]。"""
    out = []
    for i, e in enumerate(L.get('chain') or []):
        mn = (e.get('node') or {}).get('mask')
        if mn:
            out.append((i, mn))
    return out


def _v2_mask_alpha(piece, px, py, cov, cw, ch):
    """用全画布 alpha 蒙版 cov(L 模式) 乘 piece 的 alpha；piece 位置 px,py 可能部分出屏。"""
    if piece is None or cov is None:
        return piece
    x0 = int(round(px)); y0 = int(round(py))
    pw, ph = piece.size
    rx0 = max(0, x0); ry0 = max(0, y0); rx1 = min(cw, x0 + pw); ry1 = min(ch, y0 + ph)
    if rx1 <= rx0 or ry1 <= ry0:
        return piece
    cov_crop = Image.new('L', (pw, ph), 0)
    # 从 cov 裁出与 piece 重叠的区域贴到 cov_crop 对应位置
    sx0 = rx0 - x0; sy0 = ry0 - y0
    cov_crop.paste(cov.crop((rx0, ry0, rx1, ry1)), (sx0, sy0))
    out = piece.copy()
    out.putalpha(ImageChops.multiply(out.getchannel('A'), cov_crop))
    return out


def _v2_get_mask_cov(pkg, L, info, ctx, states, state, t, gi, trans=None):
    """v1.3.25: 计算叶子链上祖先 CALayer <mask> 的整画布 alpha 覆盖图（L 图）。
    v1.3.28: 过渡期间改用遮罩实际计算出的屏幕几何签名做缓存键（此前一律带 t，导致即使遮罩
    完全静止也每帧重建；现在静止/少动遮罩直接复用，只随真实几何变化重算）。"""
    if L.get('_mask_skip'):
        return None
    specs = _v2_mask_specs(L)
    if not specs:
        return None
    W, H = ctx['tw'], ctx['TH']
    cache = ctx.setdefault('_mask_cache', {})
    chain = L.get('chain') or []
    mchain_all = info.get('matrix_chain') or []
    prepared = []
    sig_items = []
    kx_ = max(1e-6, float(ctx.get('kx', 1.0)))
    ky_ = max(1e-6, float(ctx.get('ky', 1.0)))
    for k, mn in specs:
        if k >= len(chain) or k >= len(mchain_all):
            continue
        mchain = [dict(e) for e in chain[:k + 1]] + [{'node': mn, 'delay': 0.0, 'rep_i': None}]
        try:
            mp = _c2_node_params_at(mn, states, state, t, 0.0)
        except Exception:
            continue
        # mask 常见 rotate(180deg,1,0,0)：对不透明 mask 图只是上下翻转，不影响覆盖范围；
        # 走 2D 路径才能给 gaussianBlur 留透明边距实现羽化（3D 路径会把羽化边裁掉）。
        # 但 rotate(180deg,0,1,0)（ry=π）是左右镜像，必须保留：MOJOCARROT 的右眼
        # right_regmask 就靠镜像遮罩遮右眼，忽略 ry 会把右眼整块裁没（只剩左眼）。
        _m_rx = float(mp.get('rx', 0.0) or 0.0)
        _m_ry = float(mp.get('ry', 0.0) or 0.0)
        _m_rz = float(mp.get('rz', 0.0) or 0.0)
        _mask_hflip = (abs(abs(_m_ry) - math.pi) < 0.35 and abs(_m_rx) < 0.35
                       and abs(math.sin(_m_rz)) < 0.05)
        mp['rx'] = 0.0; mp['ry'] = 0.0
        mparams = [dict(p) for p in mchain_all[:k + 1]] + [mp]
        mleaf = dict(
            id=mn.get('sid', 'mask'), raw_id=mn.get('raw_id', ''), name=mn.get('name', ''), view=mn.get('view', ''),
            _v2=True, chain=mchain, node=mn, anims=mn.get('anims') or [],
            src=mn.get('src'), asset=mn.get('asset'), base_w=mn['bw'], base_h=mn['bh'],
            emitter=None, liquid=None, video=None, gradient=mn.get('gradient'), filters=mn.get('filters') or [],
            blend=None, text=mn.get('text'), text_color=mn.get('text_color'), font_size=mn.get('font_size', 0.0),
            font_name=mn.get('font_name', ''), text_align=mn.get('text_align', 'left'), wrapped=mn.get('wrapped', False),
            fill=mn.get('fill'), corner=mn.get('corner', 0.0), border_w=mn.get('border_w', 0.0),
            border_col=mn.get('border_col'), zpos=mn.get('zpos', 0.0), is3d=False,
            rich=True, chain_state=True, dyn_visual=False, _mask_skip=True, _mask_alpha_only=True)
        try:
            minfo = _c2_eval_world(mleaf, mparams)
        except Exception:
            continue
        if minfo is None or minfo.get('op', 0.0) <= 0.001:
            continue
        prepared.append((mleaf, minfo, _mask_hflip))
        _quad_sig = ()
        if minfo.get('quad'):
            try:
                _quad_sig = tuple((int(round(float(q[0]) * kx_)), int(round(float(q[1]) * ky_))) for q in minfo['quad'])
            except Exception:
                _quad_sig = ()
        sig_items.append((int(round(float(minfo.get('x', 0.0)) * kx_)),
                          int(round(float(minfo.get('y', 0.0)) * ky_)),
                          int(round(float(minfo.get('w', 0.0)) * kx_)),
                          int(round(float(minfo.get('h', 0.0)) * ky_)),
                          round(float(minfo.get('rot', 0.0)), 3),
                          round(float(minfo.get('op', 0.0)), 2),
                          bool(minfo.get('is3d')), _mask_hflip, _quad_sig,
                          repr(mleaf.get('fill')), repr(mleaf.get('corner')),
                          repr(mleaf.get('filters'))))
    mk = (id(specs[0][1]), state, W, H, gi, tuple(sig_items))
    if mk in cache:
        return cache[mk]
    cov = None
    for mleaf, minfo, _mask_hflip in prepared:
        mc = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        try:
            _v2_draw_layer(mc, mleaf, minfo, pkg, ctx, states, state, t, gi, trans=None, bright=1.0)
        except Exception:
            continue
        a = mc.getchannel('A')
        if _mask_hflip:
            # 绕锚点像素水平镜像（image x' = 2*ax - 1 - x）
            try:
                _ax_px = _v2_world_to_px(ctx, minfo.get('x', 0.0), minfo.get('y', 0.0))[0]
                a = a.transform(a.size, Image.AFFINE, (-1.0, 0.0, 2.0 * _ax_px - 1.0, 0.0, 1.0, 0.0),
                                resample=Image.NEAREST)
            except Exception:
                pass
        cov = a if cov is None else ImageChops.multiply(cov, a)
    if len(cache) > 96:
        for _k in list(cache.keys())[:64]:
            cache.pop(_k, None)
    cache[mk] = cov
    return cov


def _v2_trans_layer_static(L, states, sA, sB, pkg, gi):
    """v1.3.28: 该图层在两态之间是否完全不变（无视觉动画、链上所有节点参数相同）。
    用于过渡播放期间安全复用静态图层/处理纹理缓存，避免整屏每帧重做 contentsMul、旋转和合成。"""
    if sA == sB:
        # 同一状态内没有跨状态插值；只看有没有会随时间变化的视觉/几何动画
        for e in (L.get('chain') or []):
            for a in ((e.get('node') or {}).get('anims') or []):
                kp = a.get('kp')
                if kp in _V2_VISUAL_ANIM_KPS or kp in _V2_GEOM_ANIM_KPS:
                    return False
        return True
    cache = pkg.setdefault('_v2_trans_static', {})
    key = (id(L), sA, sB, gi)
    hit = cache.get(key)
    if hit is not None:
        return hit
    static = True
    for e in (L.get('chain') or []):
        node = e.get('node') or {}
        for a in (node.get('anims') or []):
            kp = a.get('kp')
            if kp in _V2_VISUAL_ANIM_KPS or kp in _V2_GEOM_ANIM_KPS:
                static = False
                break
        if not static:
            break
        try:
            pA = _c2_node_params_at(node, states, sA, 0.0, 0.0)
            pB = _c2_node_params_at(node, states, sB, 0.0, 0.0)
        except Exception:
            static = False
            break
        if pA != pB:
            static = False
            break
    if len(cache) > 512:
        cache.clear()
    cache[key] = static
    return static


def _v2_rotate_viewport_scaled(src, deg, cx_px, cy_px, cw, ch, tw_px, th_px, resample,
                               np_cache=None, np_key=None):
    """v1.3.30: 大图旋转只生成落在画布内的可见区域，并可直接从原图按目标缩放采样。
    src 是原图；tw_px/th_px 是该图层按世界坐标换算出的目标像素尺寸（相当于先 resize 到该尺寸再旋转）。
    以前把 2760×2760 的大图层整张旋转后再叠到 322×700 卡面上，PIL 一次双三次旋转要 1.5 秒；
    改为按画布像素做逆仿射采样（有 OpenCV 时走 cv2.warpAffine SIMD，约 1~3ms），耗时从秒级降到毫秒级。"""
    try:
        w, h = int(tw_px), int(th_px)
        if w < 1 or h < 1 or src is None or src.width < 1 or src.height < 1:
            return None
        th = math.radians(deg)
        co, si = math.cos(th), math.sin(th)
        hw, hh = w / 2.0, h / 2.0
        # 与 Pillow rotate(expand=True) 相同的旋转后包围盒（y 向下，deg 为逆时针）
        xs = []
        ys = []
        for x, y in ((0.0, 0.0), (w, 0.0), (w, h), (0.0, h)):
            dx, dy = x - hw, y - hh
            xs.append(dx * co + dy * si)
            ys.append(-dx * si + dy * co)
        rw = int(math.ceil(max(xs)) - math.floor(min(xs)))
        rh = int(math.ceil(max(ys)) - math.floor(min(ys)))
        if rw < 1 or rh < 1:
            return None
        fx = cx_px - rw / 2.0
        fy = cy_px - rh / 2.0
        sx0 = max(0, int(math.floor(fx)))
        sy0 = max(0, int(math.floor(fy)))
        sx1 = min(int(cw), int(math.ceil(fx + rw)))
        sy1 = min(int(ch), int(math.ceil(fy + rh)))
        if sx1 <= sx0 or sy1 <= sy0:
            return None
        # 输出像素 (u,v) -> 画布 (sx0+u, sy0+v) -> 目标尺寸坐标 -> 原图坐标（Pillow 逆仿射）
        dx0 = sx0 - cx_px
        dy0 = sy0 - cy_px
        ka = src.width / float(w)
        kb = src.height / float(h)
        a = co * ka
        b = -si * ka
        c = (hw + dx0 * co - dy0 * si) * ka
        d = si * kb
        e = co * kb
        f = (hh + dx0 * si + dy0 * co) * kb
        ow, oh = sx1 - sx0, sy1 - sy0
        cv2 = _c2_cv2()
        np = _c2_np()
        if cv2 is not None and np is not None:
            arr = None
            if np_cache is not None and np_key is not None:
                arr = np_cache.get(np_key)
            if arr is None:
                _sr = src if src.mode == 'RGBA' else src.convert('RGBA')
                arr = np.asarray(_sr)
                if not arr.flags['C_CONTIGUOUS']:
                    arr = np.ascontiguousarray(arr)
                if np_cache is not None and np_key is not None:
                    if len(np_cache) > 6:
                        np_cache.pop(next(iter(np_cache)))
                    np_cache[np_key] = arr
            # cv2.warpAffine 默认 M 是 src→dst，这里我们是 dst→src 的逆映射，需加 WARP_INVERSE_MAP
            M = np.array([[a, b, c], [d, e, f]], dtype=np.float32)
            if resample == Image.BILINEAR:
                _fl = cv2.INTER_LINEAR
            elif resample == Image.BICUBIC:
                _fl = cv2.INTER_CUBIC
            else:
                _fl = cv2.INTER_NEAREST
            out = cv2.warpAffine(arr, M, (ow, oh), flags=_fl | cv2.WARP_INVERSE_MAP,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
            return Image.fromarray(out, 'RGBA'), sx0, sy0
        piece = src.transform((ow, oh), Image.AFFINE, (a, b, c, d, e, f),
                              resample=resample, fillcolor=(0, 0, 0, 0))
        return piece, sx0, sy0
    except Exception:
        return None


def _v2_warp_rotate_expand(im, deg, resample):
    """v1.3.30: 用 OpenCV warpAffine 做 expand 旋转（RGBA，结果等价 Pillow rotate(expand=True)）。
    小图层每帧过渡旋转用 Pillow BICUBIC 要 8~20ms，OpenCV SIMD 约 1~4ms；无 OpenCV 时返回 None 由调用方回退。"""
    try:
        cv2 = _c2_cv2()
        np = _c2_np()
        if cv2 is None or np is None or im is None or im.width < 1 or im.height < 1:
            return None
        w, h = im.width, im.height
        th = math.radians(deg)
        co, si = math.cos(th), math.sin(th)
        hw, hh = w / 2.0, h / 2.0
        if abs(co) < 1e-12:
            co = 0.0
        if abs(si) < 1e-12:
            si = 0.0
        xs = []
        ys = []
        for x, y in ((0.0, 0.0), (w, 0.0), (w, h), (0.0, h)):
            dx, dy = x - hw, y - hh
            xs.append(dx * co + dy * si)
            ys.append(-dx * si + dy * co)
        rw = int(math.ceil(max(xs)) - math.floor(min(xs)))
        rh = int(math.ceil(max(ys)) - math.floor(min(ys)))
        if rw < 1 or rh < 1:
            return None
        # 目标像素 (u,v) -> 源像素的逆仿射（与 _v2_rotate_viewport_scaled 同一坐标约定）
        c = hw - (rw / 2.0) * co + (rh / 2.0) * si
        f = hh - (rw / 2.0) * si - (rh / 2.0) * co
        M = np.array([[co, -si, c], [si, co, f]], dtype=np.float32)
        arr = np.asarray(im if im.mode == 'RGBA' else im.convert('RGBA'))
        if not arr.flags['C_CONTIGUOUS']:
            arr = np.ascontiguousarray(arr)
        if resample == Image.BILINEAR:
            fl = cv2.INTER_LINEAR
        elif resample == Image.BICUBIC:
            fl = cv2.INTER_CUBIC
        else:
            fl = cv2.INTER_NEAREST
        out = cv2.warpAffine(arr, M, (rw, rh), flags=fl | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        return Image.fromarray(out, 'RGBA')
    except Exception:
        return None


def _v2_get_mip_for_target(pkg, asset, src, tw_px, th_px, fast=False):
    """v1.3.30: 给巨型旋转图层取一张“刚好比目标大不到 2×”的缓存缩略源图，避免从 3000px 直接小倍率采样产生锯齿。"""
    if src is None or src.width < 1 or src.height < 1:
        return None
    f = 1.0
    for _ in range(6):
        mw = max(1, int(round(src.width * f)))
        mh = max(1, int(round(src.height * f)))
        if mw <= tw_px * 2.0 and mh <= th_px * 2.0:
            break
        f *= 0.5
    if f >= 0.999:
        return src
    mw = max(1, int(round(src.width * f)))
    mh = max(1, int(round(src.height * f)))
    cache = pkg.setdefault('_v2_mip_cache', {})
    key = (asset, mw, mh, 1 if fast else 0)
    mip = cache.get(key)
    if mip is None:
        # v1.3.30: 有 OpenCV 时用 cv2.resize 生成 mip（3000→1500 约 5ms，PIL 要 170ms）
        # v1.3.31 Mac：实测本机 OpenCV 的 INTER_AREA 在非 2× 缩小（如 1436→253）异常慢（12~19ms），
        # 而 INTER_LINEAR 只要 0.1~0.4ms；播放期 fast 路径用 INTER_LINEAR（mip 缩小不超过 2×，肉眼无差），
        # 只保留静态/导出非 fast 路径的 INTER_AREA 高质量结果。mip 缓存按 fast 分桶。
        cv2 = _c2_cv2()
        np = _c2_np()
        if cv2 is not None and np is not None:
            try:
                sarr = _v2_get_np_rgba(pkg, asset, src)
                if sarr is not None:
                    mout = cv2.resize(sarr, (mw, mh), interpolation=(cv2.INTER_LINEAR if fast else cv2.INTER_AREA))
                    mip = Image.fromarray(mout, 'RGBA')
                    npc = pkg.setdefault('_v2_np_cache', {})
                    if len(npc) > 8:
                        npc.pop(next(iter(npc)))
                    npc[(asset, mw, mh)] = mout
                    if len(npc) > 16:
                        npc.pop(next(iter(npc)), None)
            except Exception:
                mip = None
        if mip is None:
            # 回退：factor 为 2 的幂时用 box reduce 更快也更抗锯齿
            try:
                _k = int(round(1.0 / f))
                if _k >= 2 and abs(f - 1.0 / _k) < 1e-4 and src.width // _k >= mw * 0.9 and src.height // _k >= mh * 0.9:
                    mip = src.reduce(_k)
                else:
                    mip = src.resize((mw, mh), Image.BILINEAR)
            except Exception:
                mip = src.resize((mw, mh), Image.BILINEAR)
        # v1.3.31 Mac 补充：mip 缓存从 24 项改为按字节预算（160MB / 128 项）淘汰。
        # Lil_Uzi 这类 15 个图层各自持有不同裁剪素材、动画尺寸又会在两档 mip 间来回切换时，
        # 24 项会频繁互踢，同一帧内重算 10+ 张 mip（cv2.resize 峰值 30~40ms，是低分辨率也卡的主因）。
        cache[key] = mip
        try:
            _mbudget = 160 * 1024 * 1024
            _mtotal = sum(_m.width * _m.height * 4 for _m in cache.values())
            while len(cache) > 4 and (len(cache) > 128 or _mtotal > _mbudget):
                _mk0, _mv0 = next(iter(cache.items()))
                cache.pop(_mk0, None)
                _mtotal -= _mv0.width * _mv0.height * 4
        except Exception:
            if len(cache) > 64:
                cache.pop(next(iter(cache)))
    return mip


def _v2_rotate_viewport(im, deg, cx_px, cy_px, cw, ch, resample):
    return _v2_rotate_viewport_scaled(im, deg, cx_px, cy_px, cw, ch, im.width, im.height, resample)


def _v2_draw_layer(dst, L, info, pkg, ctx, states, state, t, gi, trans=None, bright=1.0):
    if info is None:
        return
    # v1.3.25 修正：bright（全天候减暗）必须以 RGB 乘系数的方式压暗，不能乘到 alpha 上——
    # 乘 alpha 会让每个图层都变半透明，下层素材（如 Lil_Uzi 的白色眼球矩形）就会从人物脸上透出来。
    op = float(info.get('op', 0.0))
    if op <= 0.001:
        return
    p = info['params']
    if L.get('emitter'):
        _v2_draw_emitter(dst, L, info, pkg, ctx, state, t, bright=bright)
        return
    if L.get('liquid'):
        _v2_draw_liquid_glass(dst, L, info, pkg, ctx, t, bright=bright)
        return
    kx, ky = ctx['kx'], ctx['ky']
    is3d = bool(info.get('is3d'))
    if is3d:
        qpx = [_v2_world_to_px(ctx, x, y) for (x, y, z) in info['quad']]
        wt = math.hypot(qpx[1][0] - qpx[0][0], qpx[1][1] - qpx[0][1])
        wb = math.hypot(qpx[2][0] - qpx[3][0], qpx[2][1] - qpx[3][1])
        hl = math.hypot(qpx[3][0] - qpx[0][0], qpx[3][1] - qpx[0][1])
        hr = math.hypot(qpx[2][0] - qpx[1][0], qpx[2][1] - qpx[1][1])
        tw_px = max(1.0, 0.5 * (wt + wb))
        th_px = max(1.0, 0.5 * (hl + hr))
        cx_px = sum(q[0] for q in qpx) / 4.0
        cy_px = sum(q[1] for q in qpx) / 4.0
        ww, hh = tw_px, th_px
        rot = 0.0
        if max(tw_px, th_px) > 4096:
            sc = 4096.0 / max(tw_px, th_px)
            tw_px *= sc; th_px *= sc
    else:
        ww = max(1.0, info['w'] * kx); hh = max(1.0, info['h'] * ky)
        cx_px, cy_px = _v2_world_to_px(ctx, info['x'], info['y'])
        rot = info['rot']
    iw_t = max(1, int(math.ceil(ww - 1e-6)))
    ih_t = max(1, int(math.ceil(hh - 1e-6)))
    _cap = min(1.0, 4096.0 / max(1.0, float(max(iw_t, ih_t))))
    iw = max(1, int(round(iw_t * _cap)))
    ih = max(1, int(round(ih_t * _cap)))
    blend = p.get('blend') if p.get('blend') is not None else L.get('blend')
    clips_px = _v2_pixel_rects(ctx, info.get('clips'))
    _has_eff_anim = _v2_has_visual_anim(L)
    _mask_cov = _v2_get_mask_cov(pkg, L, info, ctx, states, state, t, gi, trans=trans)
    # v1.3.24: 静态图层帧缓存 — 无动画/无 emitter 的图片图层（如 Snoopy 的背景、人物）
    # 每帧重复做 contentsMultiplyColor 逐通道 point + 整图 alpha_composite 很贵，
    # 渲染一次后缓存最终 RGBA 块，后续帧直接叠加，播放帧率明显提升。
    # v1.3.25: 允许叠加/滤色等非 normal 混合图层（如 Lil_Uzi 的模糊 void 层）缓存，
    # 只缓存“叶子块”本身，与底图的混合仍每帧进行；mask 也在合成时再乘，因此缓存不串状态。
    _lcache = ctx.get('_layer_cache')
    _icache = ctx.get('img_cache')
    _ikey = None
    _ihit = None
    _lkey = None
    _lhit = None
    # v1.3.28: 过渡期间只对“两态完全相同”的静态图层开放缓存；
    # 移动/旋转/缩放/淡入淡出的图层仍逐帧重算，避免缓存被动态帧挤爆或串帧。
    _trans_static = True
    if trans is not None:
        try:
            _tr_sA, _tr_sB = trans[0], trans[1]
            _trans_static = _v2_trans_layer_static(L, states, _tr_sA, _tr_sB, pkg, gi)
        except Exception:
            _trans_static = False
    if (_lcache is not None and (trans is None or _trans_static) and not is3d and not clips_px
            and not _has_eff_anim and not L.get('emitter') and not L.get('liquid')
            and not L.get('video') and not L.get('dyn_visual')
            and not (L.get('repeat') or (L.get('node') or {}).get('repeat'))):
        # v1.3.25: 不再要求必须有 asset — 静态 CAShapeLayer（如 Lil_Uzi 的 void 大黑矩形 +
        # 高斯模糊）同样每帧重复模糊很贵，state/尺寸/位置/混合/op 进 key，缓存后只做混合。
        _lkey = (id(L), gi, state, round(op, 3), iw, ih,
                 round(float(info.get('x', 0.0)), 1), round(float(info.get('y', 0.0)), 1),
                 round(float(info.get('w', 0.0)), 1), round(float(info.get('h', 0.0)), 1),
                 round(float(rot), 3), blend or '')
        _lhit = _lcache.get(_lkey)
        if _lhit is not None:
            _hp, _hx, _hy = _lhit[0], _lhit[1], _lhit[2]
            if _mask_cov is not None:
                _hp = _v2_mask_alpha(_hp, _hx, _hy, _mask_cov, dst.width, dst.height)
            _v2_composite_piece(dst, _hp, _hx, _hy, op, bright, blend, None)
            return
    # v1.3.30: 巨型旋转图层的“原图直采”路径。P4Theme 的 TV 底图是 3000×3000，世界尺寸 3450，
    # 700px 预览里以前先生成 2765×2764 再整张旋转 + 整张做颜色矩阵，单层 1.5~2 秒。
    # 当图块远大于画布且只做简单旋转时，直接从原图按可见区域采样，颜色矩阵也只对那一小块做。
    if (abs(rot) > 1e-4 and not is3d
            and not (L.get('repeat') or (L.get('node') or {}).get('repeat'))
            and L.get('asset') and not L.get('video')
            and iw * ih > 1.5 * max(1, dst.width * dst.height)):
        _deg0 = -math.degrees(rot)
        if abs(_deg0) >= 0.08:
            _bm0 = (blend or '').lower()
            _non_normal0 = bool(_bm0) and ('normal' not in _bm0) and ('sourceover' not in _bm0)
            _use_proxy0 = (max(iw, ih) > 320 and _non_normal0
                           and not L.get('dyn_visual') and not L.get('_mask_skip'))
            _fl0 = L.get('filters') or []
            _filters_ok0 = all('colormatrix' in str(f.get('type', '') or f.get('filter', '')).lower()
                               for f in _fl0)
            _cmul0 = (L.get('node') or {}).get('contents_mul')
            _p_asset0 = L.get('asset')
            if (not _use_proxy0 and _filters_ok0 and _cmul0 is None
                    and p.get('color_add') is None
                    and (_p_asset0 in pkg.get('orig', {}) or pkg.get('z') is not None)):
                _src0 = _v2_get_image(pkg, _p_asset0)
                if _src0 is not None and _src0.mode != 'RGBA':
                    _src0 = _src0.convert('RGBA')
                # 用合适的 mip 源图采样（目标尺寸的 1~2×），避免大倍率缩小产生锯齿
                _src_m0 = _v2_get_mip_for_target(pkg, _p_asset0, _src0, iw, ih)
                if _src_m0 is not None:
                    _rs0 = Image.BILINEAR if ctx.get('fast_resample') else Image.BICUBIC
                    _npc0 = pkg.setdefault('_v2_np_cache', {})
                    _vp0 = _v2_rotate_viewport_scaled(_src_m0, _deg0, cx_px, cy_px,
                                                      dst.width, dst.height, iw, ih, _rs0,
                                                      np_cache=_npc0,
                                                      np_key=(_p_asset0, _src_m0.width, _src_m0.height))
                    if _vp0 is None:
                        return
                    piece0, px0, py0 = _vp0
                    _cm0 = None
                    for _cp0 in reversed(info.get('matrix_chain') or [info.get('params') or {}]):
                        _cm00 = _cp0.get('color_matrix') if isinstance(_cp0, dict) else None
                        if _cm00 is None or _c2_cm_is_identity(_cm00):
                            continue
                        _cm0 = _cm00 if _cm0 is None else _c2_cm_compose(_cm00, _cm0)
                    if _cm0 is not None:
                        piece0 = _v2_apply_color_matrix(piece0, _cm0)
                    paint_piece = piece0
                    if _mask_cov is not None:
                        paint_piece = _v2_mask_alpha(piece0, px0, py0, _mask_cov, dst.width, dst.height)
                    # 静止状态（如 Locked/Sleep）可把视口结果放回静态图层缓存，后续帧直接贴图
                    if _lkey is not None and _lcache is not None:
                        if len(_lcache) > 96:
                            _lcache.clear()
                        _lcache[_lkey] = (piece0, px0, py0)
                    _v2_composite_piece(dst, paint_piece, px0, py0, op, bright, blend, clips_px)
                    return
    _is_repeat_layer = bool((L.get('repeat') or (L.get('node') or {}).get('repeat'))
                            and L.get('asset') and not L.get('video'))
    if (_is_repeat_layer and abs(rot) <= 1e-4 and not is3d
            and _mask_cov is None and not L.get('filters')
            and p.get('color_add') is None
            and not (L.get('node') or {}).get('contents_mul')):
        _src_fast = _v2_get_image(pkg, L['asset'])
        _rp = _v2_repeat_fast_piece(pkg, L, _src_fast, info, ctx, dst.width, dst.height, clips_px)
        if _rp is not None:
            if _rp[0] == 'empty':
                return
            _fp, _fx, _fy = _rp
            _cm_fast = None
            for _cpf in reversed(info.get('matrix_chain') or [info.get('params') or {}]):
                _cm1f = _cpf.get('color_matrix') if isinstance(_cpf, dict) else None
                if _cm1f is None or _c2_cm_is_identity(_cm1f):
                    continue
                _cm_fast = _cm1f if _cm_fast is None else _c2_cm_compose(_cm1f, _cm_fast)
            if _cm_fast is not None:
                _fp = _v2_apply_color_matrix(_fp, _cm_fast)
            _v2_composite_piece(dst, _fp, _fx, _fy, op, bright, blend, None)
            return
    if _is_repeat_layer:
        _src_r = _v2_get_image(pkg, L['asset'])
        _pp = info.get('params') or {}
        # v1.3.21: repeat 纹理块按图层变换后的实际尺寸平铺（而非固定原始像素），
        # 否则经过缩放的图层（如 Static_iOS_Internal 的 TextWall）会只显示纹理左上角一小块。
        _lscl = 1.0
        try:
            _lscl = float(info.get('w', 0.0) or 0.0) / max(1e-6, float(_pp.get('bw', 1.0) or 1.0))
            _lscl = abs(_lscl) if _lscl else 1.0
        except Exception:
            _lscl = 1.0
        _tw_out = _th_out = None
        if _src_r is not None:
            _tw_out = max(1, int(round(_src_r.width * _lscl * ctx.get('kx', 1.0))))
            _th_out = max(1, int(round(_src_r.height * _lscl * ctx.get('ky', 1.0))))
        _rox = float(_pp.get('crx', 0.0) or 0.0) * (_tw_out or (_src_r.width if _src_r is not None else 0))
        _roy = float(_pp.get('cry', 0.0) or 0.0) * (_th_out or (_src_r.height if _src_r is not None else 0))
        im = _v2_tile_image(_src_r, iw_t, ih_t, _rox, _roy, _tw_out, _th_out) if _src_r is not None else None
    else:
        im = _v2_leaf_texture(pkg, L, info, state, t, iw, ih,
                              fast_resample=bool(ctx.get('fast_resample')))
    if im is None:
        return
    # v1.3.31 Mac 补充：CALayer mask 只需要 alpha 覆盖图，RGB 完全不参与。
    # 把 mask 纹理统一成白色 + 原 alpha：一方面后续高斯模糊能走“RGB 恒定只模糊 alpha”的快速路径
    # （BlurMask 这类 1MP 的 RGBA 真彩模糊从 5ms 降到 ~0.4ms），另一方面可跳过 contentsMul / 颜色滤镜。
    _mask_alpha_only = bool(L.get('_mask_alpha_only'))
    if _mask_alpha_only:
        try:
            _aa0 = im.getchannel('A')
            _ww0 = Image.new('L', im.size, 255)
            im = Image.merge('RGBA', (_ww0, _ww0, _ww0, _aa0))
        except Exception:
            _mask_alpha_only = False

    def _mask_whiten(_m):
        try:
            _a1 = _m.getchannel('A')
            _w1 = Image.new('L', _m.size, 255)
            return Image.merge('RGBA', (_w1, _w1, _w1, _a1))
        except Exception:
            return _m

    # v1.3.23: 链上各层（外层→内层）的 colorMatrix 合成后一次性应用
    _cm_eff = None
    for _cp in reversed(info.get('matrix_chain') or [info.get('params') or {}]):
        _cm1 = _cp.get('color_matrix') if isinstance(_cp, dict) else None
        if _cm1 is None or _c2_cm_is_identity(_cm1):
            continue
        _cm_eff = _cm1 if _cm_eff is None else _c2_cm_compose(_cm1, _cm_eff)
    # v1.3.25: 静态参数的处理后图层缓存（主要是 Sleep 状态根 colorMatrix 压暗 + 旋转渐变层）：
    # 此前旋转层因有动画不进 _lkey 缓存，Sleep 每帧都对 800px 大图重做 colorMatrix（~3ms/层/设备）。
    _only_rot_anim = bool(L.get('anims')) and all(
        (a.get('kp') == 'transform.rotation.z') for a in (L.get('anims') or []))
    _cm_sig = tuple(round(float(v), 4) for v in _cm_eff) if _cm_eff is not None else None
    # v1.3.30: RGB-only 的线性 colorMatrix（如过渡期全局压暗）与旋转换向可交换：先按旋转几何缓存
    # 未调色的旋转结果，每帧只对小图块做颜色矩阵，避免过渡每帧都因 _cm_sig 变化而重做 10ms+ 旋转。
    _cm_defer = False
    if (_cm_eff is not None and abs(rot) > 1e-4 and not is3d
            and L.get('asset') and not L.get('video') and not L.get('dyn_visual')
            and not (L.get('repeat') or (L.get('node') or {}).get('repeat'))):
        try:
            _mv = [float(x) for x in _cm_eff]
            _rgb_only = (abs(_mv[3]) < 1e-5 and abs(_mv[8]) < 1e-5 and abs(_mv[13]) < 1e-5
                         and abs(_mv[4]) < 1e-4 and abs(_mv[9]) < 1e-4 and abs(_mv[14]) < 1e-4
                         and abs(_mv[15]) < 1e-6 and abs(_mv[16]) < 1e-6 and abs(_mv[17]) < 1e-6
                         and abs(_mv[18] - 1.0) < 1e-6 and abs(_mv[19]) < 1e-6)
            _fl_ok = all('colormatrix' in str(f.get('type', '') or f.get('filter', '')).lower()
                         for f in (L.get('filters') or []))
            if (_rgb_only and _fl_ok and p.get('color_add') is None
                    and (_c2_cv2() is None or _c2_np() is None)):
                _cm_defer = True  # 仅无 OpenCV 的 Pillow 回退路径需要；有 OpenCV 时先调色再快速旋转更省
        except Exception:
            _cm_defer = False
    if (_icache is not None and (trans is None or _trans_static) and not is3d and (not _has_eff_anim or _only_rot_anim)
            and not L.get('dyn_visual') and not L.get('repeat')
            and not (L.get('node') or {}).get('repeat')):
        _ikey = (id(L), gi, state, iw, ih, _cm_sig, repr(p.get('color_add')),
                 str((L.get('node') or {}).get('contents_mul')))
        _ihit = _icache.get(_ikey)
    # v1.3.28: 静态滤镜结果缓存 — 过渡/动画中仅位置或尺寸在变的静态模糊图层（如 Lil_Uzi 的 void 大黑块），
    # 尺寸每帧差 1~2px 导致整张 700×1000 图每帧重做高斯模糊 + LANCZOS 缩放；这里按对数尺寸桶缓存滤镜输出，
    # 尺寸微调时只做一次廉价的 BILINEAR 缩放；仍是通用逻辑，不针对任何包。
    _fcache = ctx.get('filter_cache')
    _fkey = None
    _fhit = None
    _f_gauss = any('gaussianblur' in str(f.get('type', '') or f.get('filter', '')).lower()
                   for f in (L.get('filters') or []))
    # v1.3.31 Mac 补充：高斯模糊结果缓存扩大到“图片素材 + 可能带几何动画”的图层。
    # 位移/透明度/缩放关键帧不会改变滤镜参数；以前仅排除 anims/_has_eff_anim，导致 Lil_Uzi 等
    # 动画中的大图模糊层（radius 70~90px）每帧重做 30~130ms 高斯模糊。按素材+滤镜+调色+尺寸桶缓存，
    # 位置/透明度动画逐帧只做便宜的合成；纯形状仍按原逻辑只缓存完全静态的。
    _f_is_asset = bool(L.get('asset')) and not L.get('video') and not L.get('dyn_visual') \
        and not (L.get('node') or {}).get('src') and not L.get('text') and not L.get('gradient')
    _f_is_shape = (L.get('asset') is None and L.get('text') is None
                   and L.get('gradient') is None and not L.get('video')
                   and L.get('dyn_visual'))
    # 播放期滤镜缓存存“调色前”结果（key 不含每帧变化的 colorMatrix），取用后再套当前 colorMatrix；
    # 静态/导出仍沿用“调色 → 滤镜 → 连调色一起缓存”的精确路径并按 _cm_sig 分桶，保持原输出不变。
    _f_pre_cm = bool(ctx.get('fast_resample'))
    if (_fcache is not None and _f_gauss and not is3d and not clips_px
            and not L.get('dyn_visual')
            and not L.get('video') and not L.get('repeat')
            and not (L.get('node') or {}).get('repeat')
            and not L.get('emitter') and not L.get('liquid')
            and (_f_is_asset or (L.get('asset') is None and L.get('text') is None
                                 and L.get('gradient') is None
                                 and not L.get('anims') and not _has_eff_anim))
            and not (_ikey is not None and _ihit is not None)):
        # 图片动画层用更细的 1.25× 桶（避免缩放关键帧跨桶时模糊半径跳变），静态形状保留 3×。
        _fb = 1.25 if _f_is_asset else 3.0
        _qw = int(round(math.log(max(1.0, float(iw))) / math.log(_fb)))
        _qh = int(round(math.log(max(1.0, float(ih))) / math.log(_fb)))
        _lid = L.get('id') if L.get('id') is not None else id(L)
        _src_key = ('asset', L.get('asset')) if _f_is_asset else ('leaf', _lid)
        # 遮罩只取 alpha 通道：父链 RGB 调色矩阵变化不影响遮罩覆盖，不放进缓存键；
        # 播放期 _f_pre_cm=True 时 colorMatrix 改为缓存命中后单独应用，也不进 key；
        # 静态/导出路径仍把 _cm_key 放进 key，避免不同状态/亮度的滤镜缓存串用。
        if L.get('_mask_skip'):
            _cm_key = tuple(round(float(v), 4) for v in (_cm_eff or ())[15:20]) if _cm_eff is not None else None
            _f_state = None
            _f_ca = None
        else:
            _cm_key = _cm_sig
            _f_state = None
            _f_ca = p.get('color_add')
        _fkey = (_src_key, gi, _f_state, _qw, _qh, repr(L.get('filters')),
                 (None if _f_pre_cm else _cm_key),
                 repr(_f_ca), str((L.get('node') or {}).get('contents_mul')),
                 round(float(p.get('bw', 1.0) or 1.0), 3),
                 repr((p.get('fill'), L.get('fill'), L.get('corner'), L.get('text'), L.get('gradient'))))
        _fhit = _fcache.get(_fkey)
    _cm_skip = False
    if _mask_alpha_only and _cm_eff is not None:
        try:
            _cmv = [float(x) for x in _cm_eff]
            _cm_skip = (abs(_cmv[15]) < 1e-6 and abs(_cmv[16]) < 1e-6 and abs(_cmv[17]) < 1e-6
                        and abs(_cmv[18] - 1.0) < 1e-6 and abs(_cmv[19]) < 1e-6)
        except Exception:
            _cm_skip = False
    # v1.3.36 修正：高斯模糊会为羽化在四周加透明 pad（pad_ok），此前后续一律把“带 pad 的大图”缩回目标尺寸
    # (iw_t, ih_t)，导致羽化被整体压扁回图层矩形内部：遮罩 α 过渡中心从真实边缘内移约 pad（Lil_Uzi 偏 200+px），
    # 模糊过渡生硬、位置偏低。这里记住 pad 与基底尺寸，缩放目标改为“目标尺寸 + 等比例 pad”，
    # 之后按中心定位合成（_v2_composite_piece / _v2_mask_alpha 都支持部分出屏），羽化正常向外溢出。
    _pad_x0 = 0
    _pad_y0 = 0
    _fbase_w = 0
    _fbase_h = 0
    if _ihit is not None:
        im = _ihit
    elif _fhit is not None:
        if isinstance(_fhit, tuple) and len(_fhit) == 5 and isinstance(_fhit[0], Image.Image):
            im = _fhit[0]
            _pad_x0, _pad_y0, _fbase_w, _fbase_h = _fhit[1], _fhit[2], _fhit[3], _fhit[4]
        else:
            im = _fhit
    else:
        if (not _mask_alpha_only) and (L.get('asset') or L.get('video') or (L.get('node') or {}).get('src')):
            _cmul = (L.get('node') or {}).get('contents_mul')
            if _cmul is not None:
                im = _v2_apply_contents_mul(im, _cmul)
        if (not _f_pre_cm) and _cm_eff is not None and not _cm_defer and not _cm_skip:
            im = _v2_apply_color_matrix(im, _cm_eff)
            if _mask_alpha_only:
                im = _mask_whiten(im)
        if L.get('filters') and not _cm_defer:
            # v1.3.31 Mac 补充：图片动画模糊层缓存按目标尺寸直接缓存（不透明外扩 pad），
            # 否则缓存返回的是带 pad 的大图，后续每帧还要 NEAREST 缩回目标尺寸（反而更慢）。
            _fpad_ok = not is3d
            _fw0, _fh0 = im.width, im.height
            _eff_fl = L['filters']
            if _mask_alpha_only:
                _eff_fl = [f for f in _eff_fl
                           if 'gaussianblur' in str(f.get('type', '') or f.get('filter', '')).lower()]
            if p.get('color_add') is not None and not _mask_alpha_only:
                _eff_fl = []
                _hit_ca = False
                for _f in L['filters']:
                    _ft0 = str(_f.get('type', '') or _f.get('filter', '')).lower()
                    if 'coloradd' in _ft0:
                        _f2 = dict(_f); _f2['inputColor'] = p['color_add']; _eff_fl.append(_f2); _hit_ca = True
                    else:
                        _eff_fl.append(_f)
                if not _hit_ca:
                    _eff_fl.append({'type': 'colorAdd', 'inputColor': p['color_add']})
            # v1.3.31 Mac 补充：只有 colorMatrix（且已由 _cm_eff 处理 / 单位矩阵）的滤镜列表是空操作，
            # 以前 _v2_apply_filters 仍会 im.copy() 整张图，15 层 × 0.5MP 每帧白拷贝一次。
            _eff_fl = [f for f in _eff_fl
                       if 'colormatrix' not in str(f.get('type', '') or f.get('filter', '')).lower()]
            if _eff_fl:
                im = _v2_apply_filters(im, _eff_fl, im.width / max(1.0, float(p.get('bw', 1.0) or 1.0)), pad_ok=_fpad_ok,
                                       pad_fill=((255, 255, 255, 0) if _mask_alpha_only else (0, 0, 0, 0)))
                if _fpad_ok and (im.width > _fw0 or im.height > _fh0):
                    _pad_x0 = max(0, (im.width - _fw0) // 2)
                    _pad_y0 = max(0, (im.height - _fh0) // 2)
                    _fbase_w = _fw0
                    _fbase_h = _fh0
            if is3d and (im.width != _fw0 or im.height != _fh0):
                im = im.crop(((im.width - _fw0) // 2, (im.height - _fh0) // 2,
                              (im.width - _fw0) // 2 + _fw0, (im.height - _fh0) // 2 + _fh0))
            if _fkey is not None and _fcache is not None:
                if len(_fcache) > 256:
                    # 只淘汰最早的一批，避免整表清空导致大模糊图层每隔几秒又冷算一次（出现周期性卡顿）
                    for _fk0 in list(_fcache.keys())[:128]:
                        _fcache.pop(_fk0, None)
                _fcache[_fkey] = (im, _pad_x0, _pad_y0, _fbase_w, _fbase_h)
    if (_f_pre_cm and _ihit is None and _cm_eff is not None and not _cm_defer and not _cm_skip):
        im = _v2_apply_color_matrix(im, _cm_eff)
        if _mask_alpha_only:
            im = _mask_whiten(im)
    if _ihit is None:
        _rs_fast = bool(ctx.get('fast_resample'))
        # v1.3.36：带高斯模糊外扩 pad 的图块，缩放目标 = 目标尺寸 + 等比例 pad（羽化随图块向外溢出，不再压回矩形内）
        _tgt_w, _tgt_h = iw_t, ih_t
        if (_pad_x0 or _pad_y0) and _fbase_w > 0 and _fbase_h > 0 and not is3d:
            _tgt_w = int(round(iw_t + 2.0 * _pad_x0 * (iw_t / float(_fbase_w))))
            _tgt_h = int(round(ih_t + 2.0 * _pad_y0 * (ih_t / float(_fbase_h))))
        if (im.width, im.height) != (_tgt_w, _tgt_h):
            _need_rs = True
            if _fhit is not None and _rs_fast:
                # v1.3.28: 高斯模糊/滤镜缓存输出是低频平滑图，播放期直接缩放（~2ms）
                # 代替 BILINEAR/LANCZOS（0.9MP 在这台机器上要 30~50ms），肉眼无差别。
                # v1.3.31 Mac 补充：有 OpenCV 时用 cv2.resize（PIL NEAREST 缩大模糊图也要 10~30ms）。
                _cv2r = _c2_cv2(); _npr = _c2_np()
                if _cv2r is not None and _npr is not None:
                    try:
                        _arr = _npr.asarray(im)
                        im = Image.fromarray(_cv2r.resize(_arr, (_tgt_w, _tgt_h), interpolation=_cv2r.INTER_LINEAR), 'RGBA')
                    except Exception:
                        im = im.resize((_tgt_w, _tgt_h), Image.NEAREST)
                else:
                    im = im.resize((_tgt_w, _tgt_h), Image.NEAREST)
                _need_rs = False
            elif _rs_fast:
                # 过渡/缩放动画每帧只差零点几像素：≤1.5% 直接复用旧图（图层按中心定位，不漂移），
                # 避免每帧对 0.5~1MP 图层做 30~50ms 的 BILINEAR 重采样。
                if (abs(im.width - _tgt_w) <= max(1.0, _tgt_w * 0.015)
                        and abs(im.height - _tgt_h) <= max(1.0, _tgt_h * 0.015)):
                    _need_rs = False
            if _need_rs:
                _cv2rs = _c2_cv2(); _nprs = _c2_np()
                if _rs_fast and _cv2rs is not None and _nprs is not None:
                    # v1.3.31 Mac：播放期所有 2D 缩放统一走 cv2.resize（PIL BILINEAR 0.5MP 要 4~6ms，cv2 ~0.2ms）
                    try:
                        _ar = _nprs.asarray(im if im.mode == 'RGBA' else im.convert('RGBA'))
                        im = Image.fromarray(_cv2rs.resize(_ar, (_tgt_w, _tgt_h), interpolation=_cv2rs.INTER_LINEAR), 'RGBA')
                    except Exception:
                        im = im.resize((_tgt_w, _tgt_h), Image.BILINEAR)
                else:
                    im = im.resize((_tgt_w, _tgt_h), Image.BILINEAR if _rs_fast else Image.LANCZOS)
        if _ikey is not None:
            if len(_icache) > 192:
                for _ik0 in list(_icache.keys())[:96]:
                    _icache.pop(_ik0, None)
            _icache[_ikey] = im
    if is3d:
        # 用目标像素尺寸纹理（如果之前被 4096 缩放，按比例调整四边形）
        q = [list(pt) for pt in qpx]
        if max(tw_px, th_px) < 1e-3:
            return
        # v1.3.19：镜像拼接的轴对齐图层在缩放渲染时，中心边界像素会因抗锯齿采样漏掉 1px；
        # 仅把轴对齐四边形的左边界向外补 1px，让右侧图层刚好补上中心列且不与左半重叠。
        try:
            _xs = [pt[0] for pt in q]; _ys = [pt[1] for pt in q]
            _xspan = max(_xs) - min(_xs); _yspan = max(_ys) - min(_ys)
            _axis_aligned = (_xspan > 0 and _yspan > 0 and
                             all(abs(pt[0] - q[0][0]) < 0.4 or abs(pt[0] - q[1][0]) < 0.4 for pt in q) and
                             all(abs(pt[1] - q[0][1]) < 0.4 or abs(pt[1] - q[3][1]) < 0.4 for pt in q))
            if _axis_aligned:
                _xm = (min(_xs) + max(_xs)) * 0.5
                _xnew = min(_xs) - 1.0
                for _pt in q:
                    if _pt[0] <= _xm:
                        _pt[0] = _xnew
        except Exception:
            pass
        warped, wx0, wy0 = _v2_warp_quad(im, q)
        if warped is None:
            return
        if _mask_cov is not None:
            warped = _v2_mask_alpha(warped, wx0, wy0, _mask_cov, dst.width, dst.height)
        _v2_composite_piece(dst, warped, wx0, wy0, op, bright, blend, clips_px)
    else:
        piece = im
        px = py = None
        _rkey = None
        _rgeom = None
        if abs(rot) > 1e-4:
            _deg = -math.degrees(rot)
            # v1.3.28: 几乎不旋转（<0.08°）的图层跳过 Pillow 仿射变换，省掉一次整图重采样
            if abs(_deg) < 0.08:
                _deg = 0.0
            if _deg != 0.0:
                _bm_l = (blend or '').lower()
                _non_normal = bool(_bm_l) and ('normal' not in _bm_l) and ('sourceover' not in _bm_l)
                # v1.3.25: 大面积旋转的叠加/滤色渐变层（如 Lil_Uzi 4x 全屏旋转彩虹渐变 overlay）：
                # 每帧对 800~900px 大图 BICUBIC 旋转要 13~33ms/设备，是播放卡顿主因。
                # 渐变层本身是低频平滑图像，改为 224px 代理旋转（BILINEAR），再只裁出屏幕可见部分
                # 放大回屏幕像素，视觉几乎无差别，耗时从十几毫秒降到 ~1ms。
                _use_proxy = (max(im.width, im.height) > 320 and _non_normal
                              and not L.get('dyn_visual') and not L.get('_mask_skip')
                              and not (L.get('repeat') or (L.get('node') or {}).get('repeat')))
                if _use_proxy:
                    _rcache = ctx.get('_rot_cache')
                    _pk = (id(L), gi, state, im.width, im.height)
                    _prox = _rcache.get(_pk) if _rcache is not None else None
                    if _prox is None:
                        _ms = 224.0 / max(im.width, im.height)
                        _pnw = max(2, int(round(im.width * _ms)))
                        _pnh = max(2, int(round(im.height * _ms)))
                        _pcv = _c2_cv2(); _pnp = _c2_np()
                        if _pcv is not None and _pnp is not None:
                            # v1.3.31 Mac 补充：动画缩放的代理图每换一次尺寸都要重建 224px 小图，
                            # PIL BILINEAR 对大图要 5ms/次（一帧 3 个代理层就是 15ms 尖峰）；
                            # 改用 cv2.resize INTER_LINEAR 只需 ~0.2ms，画面完全一致。
                            try:
                                _parr0 = _pnp.ascontiguousarray(_pnp.asarray(im.convert('RGBA')))
                                _prox = Image.fromarray(_pcv.resize(_parr0, (_pnw, _pnh), interpolation=_pcv.INTER_LINEAR), 'RGBA')
                            except Exception:
                                _prox = None
                        if _prox is None:
                            _prox = im.resize((_pnw, _pnh), Image.BILINEAR)
                        if _rcache is not None:
                            if len(_rcache) > 64:
                                _rcache.clear()
                            _rcache[_pk] = _prox
                    _rad = math.radians(abs(_deg))
                    _ca, _sa = abs(math.cos(_rad)), abs(math.sin(_rad))
                    _rw = max(1, int(round(im.width * _ca + im.height * _sa)))
                    _rh = max(1, int(round(im.width * _sa + im.height * _ca)))
                    _fx = cx_px - _rw / 2.0
                    _fy = cy_px - _rh / 2.0
                    _sx0 = max(0, int(math.floor(_fx)))
                    _sy0 = max(0, int(math.floor(_fy)))
                    _sx1 = min(dst.width, int(math.ceil(_fx + _rw)))
                    _sy1 = min(dst.height, int(math.ceil(_fy + _rh)))
                    if _sx1 <= _sx0 or _sy1 <= _sy0:
                        return
                    _proxy_done = False
                    _cv2p = _c2_cv2(); _npp = _c2_np()
                    if _cv2p is not None and _npp is not None:
                        # v1.3.31 Mac 补充：代理渐变层直接用 cv2.warpAffine 一步从 224px 代理
                        # 逆仿射采样到屏幕可见矩形，替代 PIL rotate(expand) + crop + resize 三步；
                        # 结果与原路径像素级接近，耗时从 ~6-10ms/层 降到 ~1-2ms/层。
                        try:
                            _apk = ('arr',) + _pk
                            _parr = _rcache.get(_apk) if _rcache is not None else None
                            if _parr is None:
                                _parr = _npp.ascontiguousarray(_npp.asarray(_prox.convert('RGBA')))
                                if _rcache is not None:
                                    if len(_rcache) > 96:
                                        _rcache.clear()
                                        _rcache[_pk] = _prox
                                    _rcache[_apk] = _parr
                            _th = math.radians(_deg)
                            _cth = math.cos(_th); _sth = math.sin(_th)
                            _msx = _prox.width / float(max(1, im.width))
                            _msy = _prox.height / float(max(1, im.height))
                            _dx0 = _sx0 - cx_px; _dy0 = _sy0 - cy_px
                            # 注意：dx0/dy0 是全分辨率屏幕像素位移，要映射到代理像素须乘代理缩放
                            # (prox.width/im.width = _msx)，之前误写成除以 _msx 导致代理被放大约 2 倍、过渡期渐变错位。
                            _M = _npp.array([
                                [_cth * _msx, -_sth * _msx, (_dx0 * _cth - _dy0 * _sth) * _msx + _prox.width / 2.0],
                                [_sth * _msy,  _cth * _msy, (_dx0 * _sth + _dy0 * _cth) * _msy + _prox.height / 2.0],
                            ], dtype=_npp.float32)
                            # _M 是 目标屏幕像素 → 代理图像像素 的逆映射，必须加 WARP_INVERSE_MAP；
                            # 之前漏了该标志，cv2 把 _M 当正向映射，渐变被反向/错位采样（过渡时颜色整块错）。
                            _pout = _cv2p.warpAffine(_parr, _M, (_sx1 - _sx0, _sy1 - _sy0),
                                                     flags=_cv2p.INTER_LINEAR | _cv2p.WARP_INVERSE_MAP,
                                                     borderMode=_cv2p.BORDER_CONSTANT,
                                                     borderValue=(0, 0, 0, 0))
                            piece = Image.fromarray(_pout, 'RGBA')
                            px, py = _sx0, _sy0
                            _proxy_done = True
                        except Exception:
                            _proxy_done = False
                    if not _proxy_done:
                        _rp = _prox.rotate(_deg, expand=True, resample=Image.BILINEAR)
                        _kxp = _rp.width / float(_rw)
                        _kyp = _rp.height / float(_rh)
                        _ux0 = max(0, int(math.floor((_sx0 - _fx) * _kxp)))
                        _uy0 = max(0, int(math.floor((_sy0 - _fy) * _kyp)))
                        _ux1 = min(_rp.width, int(math.ceil((_sx1 - _fx) * _kxp)))
                        _uy1 = min(_rp.height, int(math.ceil((_sy1 - _fy) * _kyp)))
                        if _ux1 <= _ux0 or _uy1 <= _uy0:
                            return
                        _part = _rp.crop((_ux0, _uy0, _ux1, _uy1))
                        piece = _part.resize((_sx1 - _sx0, _sy1 - _sy0), Image.BILINEAR)
                        px, py = _sx0, _sy0
                else:
                    # v1.3.28: 小尺寸网格预览用双线性旋转（373×156 网面 BICUBIC 旋转 11.6ms，
                    # BILINEAR 4.8ms，显示尺寸下肉眼几乎无差别；放大预览/导出仍走 BICUBIC）。
                    _rs = Image.BILINEAR if ctx.get('fast_resample') else Image.BICUBIC
                    _vp_used = False
                    # v1.3.30: 图块远大于输出画布时走视口裁剪旋转。P4Theme 的 TV 底图在 700px 预览里
                    # 仍按原世界尺寸生成 2765×2764，再整张 BICUBIC 旋转一次要 1.5 秒；实际屏幕只看到
                    # 322×700 的一小块，直接按可见区域做逆仿射采样即可。
                    if (im.width * im.height > 1.5 * max(1, dst.width * dst.height)):
                        _vp = _v2_rotate_viewport(im, _deg, cx_px, cy_px, dst.width, dst.height, _rs)
                        if _vp is None:
                            return
                        piece, px, py = _vp
                        _vp_used = True
                    if not _vp_used:
                        # v1.3.30: 只做位置/位移动画、旋转角不变的图层（如 P4Theme 的四条警示带），
                        # 旋转结果按角度/纹理签名缓存，逐帧只改合成位置，不再每帧重做一次 10ms 旋转。
                        _rpc = ctx.get('rpiece_cache')
                        _rkey = None
                        _rpiece = None
                        _rgeom = None
                        if _rpc is not None and im.width * im.height <= 700000:
                            _rkey = (id(L), gi, state, round(_deg, 3), iw_t, ih_t, _rs,
                                     (None if _cm_defer else _cm_sig),
                                     (None if _cm_defer else repr(p.get('color_add'))),
                                     str((L.get('node') or {}).get('contents_mul')),
                                     (None if _cm_defer else repr(L.get('filters'))))
                            _rpiece = _rpc.get(_rkey)
                        if _rpiece is not None:
                            if isinstance(_rpiece, tuple):
                                piece, _rgeom = _rpiece
                            else:
                                piece = _rpiece
                        else:
                            _cv2_rot = _v2_warp_rotate_expand(piece, _deg, _rs)
                            piece = _cv2_rot if _cv2_rot is not None else piece.rotate(_deg, expand=True, resample=_rs)
                            if _rkey is not None:
                                # 无 OpenCV 的回退路径才需要裁掉旋转透明留白（减少每帧颜色矩阵面积）
                                if _cm_defer:
                                    try:
                                        _bb = piece.getbbox()
                                        if _bb and (_bb[0] > 0 or _bb[1] > 0
                                                    or _bb[2] < piece.width or _bb[3] < piece.height):
                                            _rgeom = (_bb[0], _bb[1], piece.width, piece.height)
                                            piece = piece.crop(_bb)
                                    except Exception:
                                        _rgeom = None
                                if len(_rpc) > 64:
                                    for _rk0 in list(_rpc.keys())[:16]:
                                        _rpc.pop(_rk0, None)
                                _rpc[_rkey] = (piece, _rgeom) if _rgeom is not None else piece
        if _cm_defer and _cm_eff is not None:
            # 同一旋转结果 + 同一颜色矩阵（静止状态每帧重复）缓存调色后的整块，避免每帧重复调色
            _cpc = ctx.get('rpiece_cm_cache')
            _ckey = (_rkey, _cm_sig) if (_rkey is not None and _cpc is not None) else None
            _cp = _cpc.get(_ckey) if _ckey is not None else None
            if _cp is not None:
                piece = _cp
            else:
                piece = _v2_apply_color_matrix(piece, _cm_eff)
                if _ckey is not None:
                    if len(_cpc) > 96:
                        for _ck0 in list(_cpc.keys())[:32]:
                            _cpc.pop(_ck0, None)
                    _cpc[_ckey] = piece
        if px is None:
            if _rgeom is not None:
                px = cx_px - _rgeom[2] / 2.0 + _rgeom[0]
                py = cy_px - _rgeom[3] / 2.0 + _rgeom[1]
            else:
                px = cx_px - piece.width / 2.0
                py = cy_px - piece.height / 2.0
        if _lkey is not None:
            if len(_lcache) > 96:
                _lcache.clear()
            _lcache[_lkey] = (piece, px, py)
        if _mask_cov is not None:
            piece = _v2_mask_alpha(piece, px, py, _mask_cov, dst.width, dst.height)
        _v2_composite_piece(dst, piece, px, py, op, bright, blend, clips_px)


def _v2_make_ctx(pkg, W, H, scale=1.0):
    W0, H0 = pkg['W'], pkg['H']
    sc = float(scale) if scale and scale > 0 else 1.0
    outW = max(1, int(round(W * sc)))
    outH = max(1, int(round(H * sc)))
    vr = pkg.get('view_rect')
    if vr:
        vx0, vy_top, vw, vh = vr
        return dict(kx=outW / float(vw), ky=outH / float(vh), x0=vx0, y0=0.0,
                    base_h=vy_top, tw=outW, TH=outH, scale=sc)
    return dict(kx=outW / float(W0), ky=outH / float(H0), x0=0.0, y0=0.0,
                base_h=H0, tw=outW, TH=outH, scale=sc)

def _v2_transition_info(pkg, gi, L, states, state, t, trans=None):
    return _c2_leaf_info(L, pkg, gi, states, state, t, trans=trans)

def _v2_sorted_group_items(pkg, gi, layers, states, info_state, active_st, t,
                           trans_phase, sA, sB, elapsed):
    items = []
    for idx, L in enumerate(layers):
        if not L.get('_state_visible', {}).get(active_st, True):
            continue
        if trans_phase:
            info = _v2_transition_info(pkg, gi, L, states, sA, t,
                                       trans=(sA, sB, elapsed, pkg, gi))
        else:
            info = _v2_transition_info(pkg, gi, L, states, info_state, t)
        if info is None or info.get('op', 0.0) <= 0.001:
            continue
        depth = info.get('depth', 0.0) if (pkg.get('has_3d') or L.get('is3d')) else 0.0
        _znow = info.get('params', {}).get('zpos', L.get('zpos', L.get('z', 0.0)))
        _ordnow = L.get('_state_order', {}).get(active_st, idx)
        items.append((depth, _znow, _ordnow, idx, L, info))
    if pkg.get('has_3d') or any(L.get('is3d') for L in layers):
        items.sort(key=lambda x: (round(x[0], 2), x[1], x[2], x[3]))
    else:
        items.sort(key=lambda x: (x[1], x[2], x[3]))
    return items


def _v2_render_scene(pkg, ctx, state, t, trans_on=False, trans_phase=False, sA=None, sB=None, te=0.0,
                     bright=1.0, between_cb=None):
    """按给定像素映射 ctx 绘制整幅壁纸场景（不含系统 UI）；between_cb(gi, cv) 在每组后调用，用于插入时钟/UI。"""
    W, H = ctx['tw'], ctx['TH']
    if bright < 0.999:
        bgc = tuple(max(0, min(255, int(round(c * bright)))) for c in pkg['back_rgb'][:3])
    else:
        bgc = tuple(pkg['back_rgb'][:3])
    if trans_on:
        if sA is None:
            sA, sB, te, trans_phase = transition_timeline(pkg, t)
    elapsed = state_anim_wall_elapsed(pkg, te, sA, sB) if (trans_on and trans_phase) else 0.0
    info_state = sA if trans_on else state
    active_st = state
    if trans_on:
        active_st = (sB if te >= 0.5 else sA) if trans_phase else sA
    tr_phase_pair = (sA, sB) if (trans_on and trans_phase) else (info_state, info_state)
    groups = pkg['groups']
    cv = None
    start_gi = 0
    # v1.3.28: 背景组（组 0）若全部是静态图层，一次性烘焙成底图缓存，逐帧只 copy 一次；
    # 猫排球这类双背景包此前每帧要重复做两次整屏 alpha_composite（单卡 ~6ms）。
    base_cache = ctx.get('base_cache')
    if base_cache is not None and bright >= 0.999 and groups:
        layers0, states0 = groups[0]
        _bstatic = True
        _vis0 = []
        for L in layers0:
            if not L.get('_state_visible', {}).get(active_st, True):
                continue
            if (L.get('emitter') or L.get('liquid') or L.get('video') or L.get('dyn_visual')
                    or L.get('is3d') or _v2_mask_specs(L)
                    or L.get('repeat') or (L.get('node') or {}).get('repeat')):
                _bstatic = False
                break
            if not _v2_trans_layer_static(L, states0, tr_phase_pair[0], tr_phase_pair[1], pkg, 0):
                _bstatic = False
                break
            _vis0.append(L)
        if _bstatic:
            bkey = (W, H, active_st, info_state, tr_phase_pair[0], tr_phase_pair[1])
            base = base_cache.get(bkey)
            if base is None:
                base = Image.new('RGBA', (W, H), bgc + (255,))
                if _vis0:
                    items0 = _v2_sorted_group_items(pkg, 0, layers0, states0, info_state, active_st,
                                                    t, trans_on and trans_phase, sA, sB, elapsed)
                    tr0 = ((sA, sB, elapsed, pkg, 0) if (trans_on and trans_phase) else None)
                    for depth, zz, oo, idx, L, info in items0:
                        _v2_draw_layer(base, L, info, pkg, ctx, states0, info_state, t, 0,
                                       trans=tr0, bright=bright)
                if len(base_cache) > 24:
                    base_cache.clear()
                base_cache[bkey] = base
            cv = base.copy()
            if between_cb is not None:
                between_cb(0, cv)
            start_gi = 1
    if cv is None:
        cv = Image.new('RGBA', (W, H), bgc + (255,))
    for gi in range(start_gi, len(groups)):
        layers, states = groups[gi]
        if layers:
            items = _v2_sorted_group_items(pkg, gi, layers, states, info_state, active_st,
                                           t, trans_on and trans_phase, sA, sB, elapsed)
            st_now = sA if trans_on else state
            tr_now = ((sA, sB, elapsed, pkg, gi) if (trans_on and trans_phase) else None)
            for depth, zz, oo, idx, L, info in items:
                _v2_draw_layer(cv, L, info, pkg, ctx, states, st_now, t, gi, trans=tr_now, bright=bright)
        if between_cb is not None:
            between_cb(gi, cv)
    return cv


def _v2_render_full_frame(pkg, state, t, scale=1.0, ui_parts=None, layout_ctx=None):
    """无 UI 全画幅富渲染（用于三态缓存/测试/导出回退）。"""
    ctx = _v2_make_ctx(pkg, pkg['W'], pkg['H'], scale)
    trans_on = (state == TRANS_STATE)
    sA = sB = state
    te = 0.0
    trans_phase = False
    if trans_on:
        sA, sB, te, trans_phase = transition_timeline(pkg, t)
    return _v2_render_scene(pkg, ctx, state, t, trans_on=False, trans_phase=False,
                            sA=sA, sB=sB, te=te, bright=1.0, between_cb=None) if not trans_on else \
        _v2_render_scene(pkg, ctx, sA, t, trans_on=True, trans_phase=trans_phase, sA=sA, sB=sB, te=te,
                         bright=1.0, between_cb=None)

PREVIEW_SETTLE_TIME = 2.0


class LazyStateFrames:
    """v1.3.25: 懒加载三态静帧。载入壁纸包时旧代码同步渲染 Locked/Unlock/Sleep 三张 3× 大图
    （Lil_Uzi 这种带 mask+大模糊+旋转渐变的包三张要 ~14 秒，界面像死机）；实际上网格三态/卡片
    都由 ThumbRenderer 实时渲染，三态大图只在导出对比图等少数路径才用到。
    这里改为 bool/contains 恒为真（表示是包模式），真正取某一状态的图时才渲染并缓存。"""
    STATE_NAMES = ('Locked', 'Unlock', 'Sleep')

    def __init__(self, pkg, scale=None):
        self.pkg = pkg
        self.scale = STATE_CACHE_SCALE if scale is None else scale
        self._frames = {}

    def __bool__(self):
        return True

    def __len__(self):
        return len(self.STATE_NAMES)

    def __contains__(self, k):
        return k in self.STATE_NAMES

    def __iter__(self):
        return iter(self.STATE_NAMES)

    def keys(self):
        return self.STATE_NAMES

    def items(self):
        # 只列出已渲染的帧，避免调试打印/遍历触发昂贵渲染
        return [(k, self._frames[k]) for k in self.STATE_NAMES if k in self._frames]

    def get(self, k, default=None):
        if k not in self.STATE_NAMES:
            return default
        return self[k]

    def __getitem__(self, k):
        if k not in self.STATE_NAMES:
            raise KeyError(k)
        if k not in self._frames:
            self._frames[k] = render_tendies_frame(self.pkg, k, 0.0, scale=self.scale, preview=True)
        return self._frames[k]


def render_tendies_frame(pkg, state='Locked', t=0.0, scale=1.0, preview=False):
    """渲染某一状态在时刻 t（秒）的全尺寸帧；t=0 即动画首帧。返回 RGB 图。
    scale>1 时按更高分辨率渲染（用于三态预览缓存，放大看也不糊）。
    preview=True 用于静帧/缩略图：跳过开头 0~2 秒的入场淡入，取稳定画面（与官网预览一致）。"""
    if preview and t <= 0.001:
        t = PREVIEW_SETTLE_TIME
    if pkg.get('_v2') and (pkg.get('use_cpu') or pkg.get('view_rect')):
        _cv = _v2_render_full_frame(pkg, state, t, scale)
        return _cv.convert('RGB')
    W0, H0 = pkg['W'], pkg['H']
    sc = float(scale) if scale and scale > 0 else 1.0
    W = max(1, int(round(W0 * sc)))
    H = max(1, int(round(H0 * sc)))
    sx = W / float(W0)
    sy = H / float(H0)
    z, orig_cache, res_cache = pkg['z'], pkg['orig'], pkg['resized']
    cv = Image.new('RGBA', (W, H), pkg['back_rgb'] + (255,))
    trans_on = (state == TRANS_STATE)
    if trans_on:
        sA, sB, te, trans_phase = transition_timeline(pkg, t)
    for gi, (layers, states) in enumerate(pkg['groups']):
        for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
            if trans_on:
                if trans_phase:
                    g = layer_geom_transition(pkg, gi, L, states, sA, sB,
                                              state_anim_wall_elapsed(pkg, te, sA, sB), t)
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
                        _data = _v2_read_asset_bytes(pkg, L['asset'])
                        orig_cache[L['asset']] = Image.open(io.BytesIO(_data)).convert('RGBA') if _data is not None else None
                    except Exception:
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
        self.live_TH = TH                      # v1.3.31: 播放期自适应渲染高度
        self.live_rend = None
        self._live_params = (pkg, dev, bw, bh, anchor, with_ui, prefer_orig)
        self.prefer_orig = bool(prefer_orig)   # 放大预览：直接用原图，避免把 1x 缓存再放大糊掉
        self.fast = bool(fast)                 # 视频导出加速：动态图层用双线性重采样
        W, H, top = dev[1], dev[2], dev[4]
        self.tw = tw = round(W * TH / H)
        vr = pkg.get('view_rect')
        if vr:
            vx0, vy_top, vw, vh = vr
            s = max(W / vw, H / vh)
            cw, ch = W / s, H / s
            self.x0 = vx0 + (vw - cw) / 2.0
            self.y0 = 0.0
            self.base_h = vy_top - (vh - ch) / 2.0
        else:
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
            self.base_h = pkg['H']
        self.kx = tw / cw
        self.ky = TH / ch
        # v1.3.10: 直接按目标像素尺寸原生绘制 UI（不再先画 1x 再放大，文字/图标边缘保持清晰）
        self.ui_parts = _ui_parts(tw, TH, top, pt_w=W) if with_ui else None
        self.ui_t = (Image.alpha_composite(self.ui_parts['hw'], self.ui_parts['lock'])
                     if self.ui_parts else None)
        r = corner_radius(W, top, H)
        self.mask = device_mask((tw, TH), top, max(1, round(r * TH / H)))
        self.small = {}      # (asset, iw, ih) -> RGBA 缩略小图
        self.prepped = {}    # state -> (base_img, rest_list)
        self._rich_ui_cache = {}      # v1.3.24: 静态状态的前景 UI 合并层缓存（减少逐帧大图 alpha_composite）
        # v1.3.25: 同一壁纸包 + 同一画布映射的多个机型（如 18 Pro Max / 17 Pro Max）共享壁纸图层缓存：
        # 网格里 7 台默认设备往往只有 4 种不同画布，共享后首屏/切状态不用每个机型都重算 mask 模糊等。
        _ck = (tw, TH, round(self.kx, 5), round(self.ky, 5),
               round(self.x0, 3), round(self.y0, 3), round(self.base_h, 3))
        _sh = pkg.setdefault('_thumb_shared_caches', {})
        if _ck not in _sh:
            _sh[_ck] = {'layer': {}, 'mask': {}, 'rot': {}, 'img': {}, 'base': {}, 'filt': {}, 'rpiece': {}, 'rpiece_cm': {}}
        _shc = _sh[_ck]
        self._rich_layer_cache = _shc['layer']   # v1.3.24: 富渲染静态图层块缓存
        self._rich_mask_cache = _shc['mask']     # v1.3.25: CALayer <mask> 整画布 alpha 覆盖缓存
        self._rich_rot_cache = _shc['rot']       # v1.3.25: 旋转大图层低分辨率代理缓存
        self._rich_img_cache = _shc['img']       # v1.3.25: 静态参数图层处理后缓存
        self._rich_base_cache = _shc.setdefault('base', {})  # v1.3.28: 静态背景组烘焙底图缓存
        self._rich_filter_cache = _shc.setdefault('filt', {})  # v1.3.28: 静态高斯模糊等滤镜结果缓存（跨尺寸微调复用）
        self._rich_rpiece_cache = _shc.setdefault('rpiece', {})  # v1.3.30: 纯位置动画图层的旋转后图片缓存
        self._rich_rpiece_cm_cache = _shc.setdefault('rpiece_cm', {})  # v1.3.30: 旋转+调色结果缓存（静止状态复用）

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
                    _b = _v2_read_asset_bytes(pkg, asset)
                    pkg['orig'][asset] = Image.open(io.BytesIO(_b)).convert('RGBA') if _b is not None else None
                except Exception:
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

    # ---- v1.3.16 富渲染（CAPlayground/PosterKit 新结构）接入 ----
    def _v2_ctx(self):
        # v1.3.28: 小尺寸网格卡片（TH<=480）或播放期低分辨率快速渲染的旋转/重采样用双线性；放大预览和导出仍用双三次。
        return dict(kx=self.kx, ky=self.ky, x0=self.x0, y0=self.y0,
                    base_h=self.base_h, tw=self.tw, TH=self.TH,
                    fast_resample=(self.TH <= 480 or self.fast))

    def _rich_ok(self):
        return bool(self.pkg.get('_v2') and self.pkg.get('use_cpu'))

    def _rich_front_ui_cached(self, out, state, t):
        """v1.3.24: Locked/Unlock/Sleep 的前景 UI（按钮/状态栏/横条/灵动岛等）合成结果
        只随状态变、不随帧变；合并成一张 RGBA 叠层缓存，逐帧从 3~4 次全屏 alpha_composite
        降为 1 次（毛玻璃仍按当前背景实时模糊）。"""
        key = state
        entry = self._rich_ui_cache.get(key)
        if entry is None:
            parts = self.ui_parts
            lock_op, desk_op, dim = overlay_state_params(self.pkg, state, t)
            W, H = out.size
            ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            if desk_op > 0.001 and parts.get('desk') is not None:
                ov.alpha_composite(_alpha_scaled(parts['desk'], desk_op))
            frost_op = 0.0
            if lock_op > 0.001:
                _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                if 'lock_btn_glass' in parts:
                    frost_op = lock_op
                    _composite_shifted_layer(ov, parts.get('lock_bar'), 0, 0, lock_op)
                    if _sop > 0.001 and 'status' in parts:
                        ov.alpha_composite(_alpha_scaled(parts['status'], _sop))
                elif 'lock_rest' in parts and 'status' in parts:
                    ov.alpha_composite(_alpha_scaled(parts['lock_rest'], lock_op))
                    if _sop > 0.001:
                        ov.alpha_composite(_alpha_scaled(parts['status'], _sop))
                elif 'lock_aod' in parts and 'status' in parts:
                    ov.alpha_composite(_alpha_scaled(parts['lock_aod'], lock_op))
                    if _sop > 0.001:
                        ov.alpha_composite(_alpha_scaled(parts['status'], _sop))
                elif parts.get('lock') is not None:
                    ov.alpha_composite(_alpha_scaled(parts['lock'], lock_op))
            if parts.get('hw') is not None:
                ov.alpha_composite(parts['hw'])
            if len(self._rich_ui_cache) > 8:
                self._rich_ui_cache.clear()
            entry = (ov, frost_op)
            self._rich_ui_cache[key] = entry
        ov, frost_op = entry
        if frost_op > 0.001 and 'lock_btn_glass' in self.ui_parts:
            _composite_frosted_glass(out, self.ui_parts, 'lock_btn', 0.0, 0.0, frost_op)
        out.alpha_composite(ov)

    def _render_rich_state(self, state, t):
        # v1.3.28 修正: 切换静止状态时清掉播放期“近似尺寸复用”缓存，保证新状态从原图精确缩放，
        # 不会沿用上一个状态/动画残留的近似尺寸低清图层（同一状态下各机型仍共享缓存）。
        if self.pkg.get('_v2_live_state_tag') != state:
            self.pkg['_v2_live_state_tag'] = state
            self.pkg.pop('_v2_rs_live', None)
        ctx = self._v2_ctx()
        ctx['_layer_cache'] = self._rich_layer_cache
        ctx['_mask_cache'] = self._rich_mask_cache
        ctx['_rot_cache'] = self._rich_rot_cache
        ctx['img_cache'] = self._rich_img_cache
        ctx['base_cache'] = self._rich_base_cache
        ctx['filter_cache'] = self._rich_filter_cache
        ctx['rpiece_cache'] = self._rich_rpiece_cache
        ctx['rpiece_cm_cache'] = self._rich_rpiece_cm_cache
        _lo, _do, dim = overlay_state_params(self.pkg, state, t)
        k = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))

        def _between(gi, cv):
            if gi == 0 and self.ui_parts:
                composite_time_ui(cv, self.ui_parts, self.pkg, state, t)
        out = _v2_render_scene(self.pkg, ctx, state, t, bright=k, between_cb=_between)
        if self.ui_parts:
            self._rich_front_ui_cached(out, state, t)
        out.putalpha(self.mask)
        return out

    def _render_rich_transition(self, t):
        ctx = self._v2_ctx()
        # v1.3.28: 过渡/解锁动画也复用富渲染缓存（此前每次新建空 ctx，全部图层逐帧重算）
        ctx['_layer_cache'] = self._rich_layer_cache
        ctx['_mask_cache'] = self._rich_mask_cache
        ctx['_rot_cache'] = self._rich_rot_cache
        ctx['img_cache'] = self._rich_img_cache
        ctx['base_cache'] = self._rich_base_cache
        ctx['filter_cache'] = self._rich_filter_cache
        ctx['rpiece_cache'] = self._rich_rpiece_cache
        ctx['rpiece_cm_cache'] = self._rich_rpiece_cm_cache
        sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
        ui_phase, ui_u = state_anim_ui_phase(self.pkg, t)
        _lo, _do, dim = overlay_state_params(self.pkg, TRANS_STATE, t)
        k = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))

        def _between(gi, cv):
            if gi == 0 and self.ui_parts:
                composite_unlock_time_ui(cv, self.ui_parts, ui_phase, ui_u)
        out = _v2_render_scene(self.pkg, ctx, sA, t, trans_on=True, trans_phase=trans_phase,
                               sA=sA, sB=sB, te=te, bright=k, between_cb=_between)
        composite_unlock_front_ui(out, self.ui_parts, ui_phase, ui_u, dim=dim)
        out.putalpha(self.mask)
        return out

    def _render_rich_unlock_anim(self, t):
        ctx = self._v2_ctx()
        ctx['_layer_cache'] = self._rich_layer_cache
        ctx['_mask_cache'] = self._rich_mask_cache
        ctx['_rot_cache'] = self._rich_rot_cache
        ctx['img_cache'] = self._rich_img_cache
        ctx['base_cache'] = self._rich_base_cache
        ctx['filter_cache'] = self._rich_filter_cache
        ctx['rpiece_cache'] = self._rich_rpiece_cache
        ctx['rpiece_cm_cache'] = self._rich_rpiece_cm_cache
        phase, p, te, wf, wt = unlock_anim_timeline(t)
        use_trans = phase in ('fwd', 'back')
        if phase == 'home':
            ui_phase, ui_u = 'home', 1.0
        elif phase == 'locked':
            ui_phase, ui_u = 'locked', 0.0
        elif phase == 'fwd':
            ui_phase, ui_u = 'fwd', te / max(0.01, UNLOCK_ANIM_FWD)
        else:
            ui_phase, ui_u = 'back', te / max(0.01, UNLOCK_ANIM_BACK)

        def _between(gi, cv):
            if gi == 0 and self.ui_parts:
                composite_unlock_time_ui(cv, self.ui_parts, ui_phase, ui_u)
        if use_trans:
            out = _v2_render_scene(self.pkg, ctx, wf, t, trans_on=True, trans_phase=True,
                                   sA=wf, sB=wt, te=te, bright=1.0, between_cb=_between)
        else:
            out = _v2_render_scene(self.pkg, ctx, wf, t, bright=1.0, between_cb=_between)
        composite_unlock_front_ui(out, self.ui_parts, ui_phase, ui_u)
        out.putalpha(self.mask)
        return out

    def _render_unlock_anim(self, t):
        """v1.3.7 CPU 路径（独立解锁动画遗留入口）：真实上滑解锁动画，UI 走逐帧实测表。"""
        phase, p, te, wf, wt = unlock_anim_timeline(t)
        use_trans = phase in ('fwd', 'back')
        if phase == 'home':
            ui_phase, ui_u = 'home', 1.0
        elif phase == 'locked':
            ui_phase, ui_u = 'locked', 0.0
        elif phase == 'fwd':
            ui_phase, ui_u = 'fwd', te / max(0.01, UNLOCK_ANIM_FWD)
        else:
            ui_phase, ui_u = 'back', te / max(0.01, UNLOCK_ANIM_BACK)
        if use_trans:
            base, rest = self._prep_pair(wf, wt)
        else:
            base, rest = self._prep(wf)
        out = base.copy()
        for kind, obj in rest:
            if kind == 'time':
                composite_unlock_time_ui(out, self.ui_parts, ui_phase, ui_u)
                continue
            if kind == 'static':
                out.alpha_composite(obj)
                continue
            if use_trans:
                L, states, gi = obj
                g = layer_geom_transition(self.pkg, gi, L, states, wf, wt, te, t)
            else:
                L, states = obj
                g = layer_geom(L, states, wf, t)
            self._draw_layer(out, L, g)
        composite_unlock_front_ui(out, self.ui_parts, ui_phase, ui_u)
        out.putalpha(self.mask)
        return out

    def _render_transition(self, t):
        """v1.3.7 CPU 路径：状态动画（解锁/回锁 UI 严格按参考视频逐帧实测运镜，不做淡化）。
        壁纸图层仍按 stateTransitions 弹簧过渡；UI 用 state_anim_ui_phase 驱动：
        锁屏整层刚性上滑/下滑、桌面状态栏瞬时切换、搜索+Dock 整组刚性滑入/滑出、Folia 右上斜滑入；
        全天候阶段保持锁屏 UI 并淡化状态栏、压暗壁纸层。"""
        sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
        cyc = transition_cycle(self.pkg)
        ui_phase, ui_u = state_anim_ui_phase(self.pkg, t)
        base, rest = self._prep_pair(sA, sB)
        _lo, _do, dim = overlay_state_params(self.pkg, TRANS_STATE, t)
        k = 1.0 - SLEEP_DIM_STRENGTH * max(0.0, min(1.0, dim))
        out = _dim_rgba(base, k) if k < 0.999 else base.copy()
        for kind, obj in rest:
            if kind == 'time':
                composite_unlock_time_ui(out, self.ui_parts, ui_phase, ui_u)
                continue
            if kind == 'static':
                out.alpha_composite(_dim_rgba(obj, k) if k < 0.999 else obj)
                continue
            L, states, gi = obj
            if trans_phase:
                g = layer_geom_transition(self.pkg, gi, L, states, sA, sB,
                                          state_anim_wall_elapsed(self.pkg, te, sA, sB), t)
            else:
                g = layer_geom(L, states, sA, t)
            self._draw_layer(out, L, g, bright=k)
        composite_unlock_front_ui(out, self.ui_parts, ui_phase, ui_u, dim=dim)
        out.putalpha(self.mask)
        return out

    def set_fit_live_th(self, fit_h):
        """v1.3.31 通用自适应（Mac 放大预览）：按手机实际显示高度标定播放分辨率。
        从略高于显示高度的候选开始，用 fast 渲染器实测过渡帧耗时；在 30fps 预算内能爬多高就爬多高。
        便宜的包（OpenCV/像素画 repeat 等）标定到 ≥ 显示高度，播放时也 1:1 锐利；
        多层昂贵包保留低分辨率预算（播放流畅优先，暂停后仍恢复满分辨率）。不针对具体壁纸包。"""
        params = getattr(self, '_live_params', None)
        if not params:
            return
        pkg, dev, bw, bh, anchor, with_ui, prefer_orig = params
        if not (pkg.get('_v2') and pkg.get('use_cpu')):
            return
        try:
            # v1.3.31 Mac 修正：原来只测过渡中后段 t=2.2/2.8 两个点（此时恰好便宜，Lil_Uzi 约 20ms），
            # 会误判成全分辨率可播；实际最贵的开头缩放段 t=0.5~1.3 是 50~80ms，播放每轮都卡一下。
            # 改为覆盖全过程的 9 个采样点，按平均值 + p90 双阈值从高到低挑分辨率；若所有候选都超标
            # 也退到最低档渲染器（不再回退满分辨率卡顿），暂停/静态仍由全分辨率渲染器输出。
            base = max(360.0, float(fit_h) * 1.12)
            seen = set(); cands = []
            for mul in (1.0, 0.84, 0.70, 0.56, 0.44):
                th = int(min(self.TH - 1, round(base * mul)))
                if th >= 320 and th not in seen:
                    seen.add(th); cands.append(th)
            if not cands:
                self.live_TH = self.TH
                return
            _samples = (0.5, 0.9, 1.1, 1.8, 2.2, 2.8, 3.4, 4.0, 4.6)
            chosen = None; fallback = None
            for th in cands:
                try:
                    r = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, th,
                                      prefer_orig=prefer_orig, fast=True)
                    r.render(TRANS_STATE, 0.0)
                    ts = []
                    for tt in _samples:
                        _t0 = time.perf_counter()
                        r.render(TRANS_STATE, tt)
                        ts.append((time.perf_counter() - _t0) * 1000.0)
                    _avg = sum(ts) / max(1, len(ts))
                    _ss = sorted(ts)
                    _p90 = _ss[min(len(_ss) - 1, int(len(_ss) * 0.9))]
                    fallback = (th, r)
                    if _avg <= 15.0 and _p90 <= 28.0:
                        chosen = (th, r)
                        break
                except Exception:
                    continue
            best = chosen or fallback
            if best is not None:
                self.live_TH = best[0]
                self.live_rend = best[1]
                try:
                    self.live_rend._live_pin = True
                except Exception:
                    pass
        except Exception:
            pass

    def render(self, state, t):
        if self._rich_ok():
            try:
                if state == TRANS_STATE:
                    return self._render_rich_transition(t)
                if state == UNLOCK_ANIM_STATE:
                    return self._render_rich_unlock_anim(t)
                return self._render_rich_state(state, t)
            except Exception:
                try:
                    pkg = self.pkg
                    pkg['use_cpu'] = pkg.get('use_cpu', True)
                except Exception:
                    pass
        if state == TRANS_STATE:
            return self._render_transition(t)
        if state == UNLOCK_ANIM_STATE:
            return self._render_unlock_anim(t)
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
    def __init__(self, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False, fast=False):
        ctx = _get_gl()
        self.ctx = ctx
        self.pkg = pkg
        self.cpu = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=prefer_orig, fast=fast)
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
        if state == TRANS_STATE:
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
        trans_on = (state == TRANS_STATE)
        unlock_on = trans_on
        if trans_on:
            sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
            u_phase, u_u = state_anim_ui_phase(self.pkg, t)
            u_te = state_anim_wall_elapsed(self.pkg, te, sA, sB)
            u_wf, u_wt = sA, sB
            u_ops = _unlock_ui_ops(u_phase, u_u)
            lock_op = desk_op = 0.0
            dim = overlay_state_params(self.pkg, state, t)[2]
        else:
            lock_op, desk_op, dim = overlay_state_params(self.pkg, state, t)
            trans_phase = False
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
                if unlock_on:
                    dxf, dyf, op = u_ops['time']
                    if op > 0.001 and 'time' in self.ui_texs:
                        self._draw(self.ui_texs['time'], tw / 2.0 + dxf * tw, TH / 2.0 + dyf * TH,
                                   tw, TH, 0.0, op)
                elif lock_op > 0.001 and 'time' in self.ui_texs:
                    self._draw(self.ui_texs['time'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                continue
            if kind == 'static':
                self._draw(obj, tw / 2.0, TH / 2.0, tw, TH, 0.0, 1.0, kdim)
            else:
                if kind == 'trans':
                    gi2, L, states, tex = obj
                    if unlock_on and u_phase in ('fwd', 'back'):
                        w, h, x, y, op, rot = layer_geom_transition(
                            self.pkg, gi2, L, states, u_wf, u_wt, u_te, t)
                    elif trans_phase:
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
            if unlock_on:
                _dxf, _dyf, _op = u_ops['lock_rest']
                if _op > 0.001:
                    if 'lock_btn_glass' in self.ui_texs:
                        if 'lock_bar' in self.ui_texs:
                            self._draw(self.ui_texs['lock_bar'], tw / 2.0 + _dxf * tw,
                                       TH / 2.0 + _dyf * TH, tw, TH, 0.0, _op)
                    elif 'lock_rest' in self.ui_texs:
                        self._draw(self.ui_texs['lock_rest'], tw / 2.0 + _dxf * tw,
                                   TH / 2.0 + _dyf * TH, tw, TH, 0.0, _op)
                for _k in ('status', 'desk'):
                    if _k not in self.ui_texs:
                        continue
                    _dxf, _dyf, _op = u_ops[_k]
                    if _k == 'status':
                        _op *= max(0.0, 1.0 - max(0.0, min(1.0, dim)))
                    if _op > 0.001:
                        self._draw(self.ui_texs[_k], tw / 2.0 + _dxf * tw, TH / 2.0 + _dyf * TH,
                                   tw, TH, 0.0, _op)
                for _k in ('home_search', 'home_icons', 'home_dock'):
                    if _k not in self.ui_texs:
                        continue
                    if _k in ('home_search', 'home_dock') and (_k + '_glass') in self.ui_texs:
                        continue
                    _dxf, _dyf, _op = u_ops[_k]
                    if _op > 0.001:
                        self._draw(self.ui_texs[_k], tw / 2.0 + _dxf * tw, TH / 2.0 + _dyf * TH,
                                   tw, TH, 0.0, _op)
            else:
                if desk_op > 0.001:
                    self._draw(self.ui_texs['desk'], tw / 2.0, TH / 2.0, tw, TH, 0.0, desk_op)
                if lock_op > 0.001:
                    if 'lock_btn_glass' in self.ui_texs:
                        if 'lock_bar' in self.ui_texs:
                            self._draw(self.ui_texs['lock_bar'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    elif 'lock_rest' in self.ui_texs and 'status' in self.ui_texs:
                        self._draw(self.ui_texs['lock_rest'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    elif 'lock_aod' in self.ui_texs and 'status' in self.ui_texs:
                        self._draw(self.ui_texs['lock_aod'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    else:
                        self._draw(self.ui_texs['lock'], tw / 2.0, TH / 2.0, tw, TH, 0.0, lock_op)
                    if ('lock_btn_glass' in self.ui_texs or 'lock_rest' in self.ui_texs
                            or 'lock_aod' in self.ui_texs) and 'status' in self.ui_texs:
                        _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                        if _sop > 0.001:
                            self._draw(self.ui_texs['status'], tw / 2.0, TH / 2.0, tw, TH, 0.0, _sop)
        GL.glReadPixels(0, 0, tw, TH, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, self.buf)
        img = Image.frombuffer('RGBA', (tw, TH), self.buf, 'raw', 'RGBA', 0, 1)
        img = img.transpose(Image.FLIP_TOP_BOTTOM)
        if self.cpu.ui_parts:
            _L = self.cpu.ui_parts
            if unlock_on:
                _dxf, _dyf, _op = u_ops['lock_rest']
                if _op > 0.001 and 'lock_btn_glass' in _L:
                    _composite_frosted_glass(img, _L, 'lock_btn', _dxf, _dyf, _op)
                for _k in ('home_search', 'home_dock'):
                    if (_k + '_glass') in _L:
                        _dxf, _dyf, _op = u_ops[_k]
                        _composite_frosted_glass(img, _L, _k, _dxf, _dyf, _op)
            elif lock_op > 0.001 and 'lock_btn_glass' in _L:
                _composite_frosted_glass(img, _L, 'lock_btn', 0.0, 0.0, lock_op)
            if 'hw' in _L:
                img.alpha_composite(_L['hw'])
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


_GL_FS_FROST = """#version 330 core
in vec2 v_uv;
uniform sampler2D u_tex;
uniform sampler2D u_glass;
uniform int u_pass;
uniform vec2 u_dir;
uniform float u_step;
uniform vec2 u_shift;
uniform vec2 u_res;
uniform float u_opacity;
uniform float u_mode;
out vec4 f_color;
void main() {
    // 场景 FBO 里存的是上下翻转的图，v_uv.y 与场景纹理 y 相反
    vec2 suv = vec2(v_uv.x, 1.0 - v_uv.y);
    vec3 acc = vec3(0.0);
    float wsum = 0.0;
    for (int i = -8; i <= 8; i++) {
        float fi = float(i);
        float w = exp(-0.5 * (fi / 4.0) * (fi / 4.0));
        vec2 suv2 = suv + u_dir * (fi * u_step / u_res);
        acc += w * texture(u_tex, clamp(suv2, vec2(0.0), vec2(1.0))).rgb;
        wsum += w;
    }
    vec3 c = acc / wsum;
    if (u_pass == 1) {
        f_color = vec4(c, 1.0);
    } else {
        float luma = dot(c, vec3(0.299, 0.587, 0.114));
        c = mix(vec3(luma), c, @SAT@);
        if (u_mode < 0.5) {
            float fl = dot(c, vec3(0.299, 0.587, 0.114));
            float ft = mix(@TD@, @TL@, smoothstep(0.15, 0.65, fl));
            c = mix(c, vec3(1.0), ft);              // Dock / 搜索框：自适应浅色磨砂
        } else {
            c = mix(c, vec3(0.0), @GA@ / 255.0);    // 锁屏按钮：深色玻璃
        }
        vec2 guv = v_uv - u_shift / u_res;
        float ga = 0.0;
        if (guv.x >= 0.0 && guv.x <= 1.0 && guv.y >= 0.0 && guv.y <= 1.0) {
            ga = clamp(texture(u_glass, guv).a * (255.0 / @GA@), 0.0, 1.0);
        }
        f_color = vec4(clamp(c, 0.0, 1.0), ga * u_opacity);
    }
}
"""

_GL_FS_FROST = _GL_FS_FROST.replace('@GA@', '%.1f' % float(GLASS_ALPHA))
_GL_FS_FROST = _GL_FS_FROST.replace('@TD@', '%.4f' % float(GLASS_TINT_DARK_ALPHA / 255.0))
_GL_FS_FROST = _GL_FS_FROST.replace('@TL@', '%.4f' % float(GLASS_TINT_ALPHA / 255.0))
_GL_FS_FROST = _GL_FS_FROST.replace('@SAT@', '%.2f' % float(FROST_SATURATION))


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
    frost = None
    try:
        frost = _build_gl_quad(GL, _GL_VS, _GL_FS_FROST,
                               ('u_glass', 'u_pass', 'u_dir', 'u_step', 'u_shift', 'u_mode'))
    except Exception:
        frost = None
    ctx = dict(window=win, GL=GL, renderer=renderer, frost=frost, **d)
    white = Image.new('RGBA', (1, 1), (255, 255, 255, 255))
    ctx['white_tex'] = _gl_make_tex(ctx, white)
    global _GL_MAIN_CTX
    _GL_MAIN_CTX = ctx   # v1.3.29: 粒子合成直接复用主 GUI 上下文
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
    if mask_tex is None:
        mask_tex = ctx.get('white_tex')
    GL.glActiveTexture(GL.GL_TEXTURE1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, mask_tex if mask_tex is not None else 0)
    GL.glUniform1i(ctx['u_mask'], 1)
    GL.glUniform4f(ctx['u_rect'], float(x + w / 2.0), float(y + h / 2.0), float(w), float(h))
    GL.glUniform1f(ctx['u_rot'], float(rot))
    GL.glUniform1f(ctx['u_op'], float(opacity))
    GL.glUniform1i(ctx['u_flip'], 1 if flip else 0)
    GL.glUniform1i(ctx['u_use_mask'], 1 if use_mask else 0)
    GL.glUniform4f(ctx['u_tint'], float(tint[0]), float(tint[1]), float(tint[2]), float(tint[3]))
    GL.glUniform1i(ctx['u_bicubic'], 1 if bicubic else 0)
    GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)


LIVE_RICH_PIXEL_BUDGET = 120000


def _rich_live_thumb_th(tw, TH, budget=LIVE_RICH_PIXEL_BUDGET):
    """v1.3.28: 动画播放时的内部渲染高度上限。
    按每张卡片的像素预算算（默认约 12 万像素；单机型/双机型由界面按卡片数分配总预算），
    再放大到卡片显示尺寸；暂停/静止时恢复原始分辨率（保持清晰）。"""
    area = max(1.0, float(tw) * float(TH))
    if area <= budget:
        return TH
    scale = math.sqrt(float(budget) / area)
    return max(160, min(TH, int(round(TH * scale))))


class CpuDirectDevice:
    """CPU 富渲染 + GPU 贴图直绘（给 v1.3.16 富渲染包在网格视图里用，避免走旧 GPU 简化管线）。"""
    def __init__(self, ctx, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False, mipmap=False,
                 allow_live_lowres=True, live_budget=LIVE_RICH_PIXEL_BUDGET):
        self.ctx = ctx
        self.pkg = pkg
        self.cpu = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=prefer_orig)
        self.tw = self.cpu.tw
        self.TH = TH
        self._closed = False
        self._tex = None
        self._buf = None
        self._live_params = (pkg, dev, bw, bh, anchor, with_ui, prefer_orig)
        self.live_TH = self.TH
        # v1.3.28: 播放动画时用较低内部分辨率的第二个渲染器（静止/暂停仍用满分辨率）
        self.cpu_live = None
        if allow_live_lowres and pkg.get('_v2') and pkg.get('use_cpu'):
            try:
                _lth = _rich_live_thumb_th(self.tw, TH, live_budget)
                if _lth <= TH - max(12, int(TH * 0.08)):
                    self.cpu_live = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, _lth,
                                                  prefer_orig=prefer_orig, fast=True)
                    self.live_TH = _lth
            except Exception:
                self.cpu_live = None

    def set_fit_live_th(self, fit_h):
        """v1.3.31 通用自适应：按当前窗口里手机实际显示高度标定播放分辨率。
        从略高于显示高度的候选开始，用 fast 渲染器实测过渡帧耗时；在 30fps 预算内能跑多高就爬多高。
        - 便宜/像素画包（如 repeat 快速路径）：标定到 ≥ 显示高度，播放时也是 1:1 锐利；
        - 贵的多层包：标定失败，保留 __init__ 里的低分辨率预算（播放流畅优先，暂停后仍恢复满分辨率）。
        不针对任何具体壁纸包，换机器/换窗口大小自动适应。"""
        params = getattr(self, '_live_params', None)
        if not params:
            return
        pkg, dev, bw, bh, anchor, with_ui, prefer_orig = params
        if not (pkg.get('_v2') and pkg.get('use_cpu')):
            return
        try:
            # v1.3.31 Mac 修正：同 ThumbRenderer 版本，覆盖全过程 9 点采样 + 平均/p90 双阈值，
            # 高分辨率候选不过就逐级降到便宜档；全不过也用最低档，避免回退满分辨率播放。
            base = max(360.0, float(fit_h) * 1.12)
            seen = set(); cands = []
            for mul in (1.0, 0.84, 0.70, 0.56, 0.44):
                th = int(min(self.TH - 1, round(base * mul)))
                if th >= 320 and th not in seen:
                    seen.add(th); cands.append(th)
            if not cands:
                self.cpu_live = None
                self.live_TH = self.TH
                return
            _samples = (0.5, 0.9, 1.1, 1.8, 2.2, 2.8, 3.4, 4.0, 4.6)
            chosen = None; fallback = None
            for th in cands:
                try:
                    r = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, th,
                                      prefer_orig=prefer_orig, fast=True)
                    r.render(TRANS_STATE, 0.0)
                    ts = []
                    for tt in _samples:
                        _t0 = time.perf_counter()
                        r.render(TRANS_STATE, tt)
                        ts.append((time.perf_counter() - _t0) * 1000.0)
                    _avg = sum(ts) / max(1, len(ts))
                    _ss = sorted(ts)
                    _p90 = _ss[min(len(_ss) - 1, int(len(_ss) * 0.9))]
                    fallback = (th, r)
                    if _avg <= 15.0 and _p90 <= 28.0:
                        chosen = (th, r)
                        break
                except Exception:
                    continue
            best = chosen or fallback
            if best is not None:
                self.live_TH = best[0]
                self.cpu_live = best[1]
        except Exception:
            pass

    def render(self, state, t, live=False):
        if live and self.cpu_live is not None:
            return self.cpu_live.render(state, t)
        return self.cpu.render(state, t)

    def _prep_gpu(self, state=None):
        return None

    def draw_window(self, px, py, state, t, gl_w, gl_h, live=False):
        if self._closed:
            return
        try:
            img = self.render(state, t, live=live)
        except Exception:
            return
        if img.mode != 'RGBA':
            img = img.convert('RGBA')
        GL = self.ctx['GL']
        if self._tex is None:
            self._tex = GL.GLuint()
            GL.glGenTextures(1, ctypes.byref(self._tex))
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._tex)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        data = img.tobytes()
        buf = ctypes.create_string_buffer(data, len(data))
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, img.width, img.height, 0,
                        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, ctypes.cast(buf, ctypes.c_void_p))
        # 纹理可以是低分辨率，但四边形始终保持卡片显示尺寸（GL 双线性放大）
        gl_draw_tex(self.ctx, self._tex, px, py, self.tw, self.TH)
        # buf 必须在 glTexImage2D 返回前有效；同步调用后再释放
        del buf

    def render_to_texture(self, state, t, live=False):
        """v1.3.29: 放大预览用——CPU 渲染一帧并上传到 GL 纹理，交给 draw_zoom_scene 缩放绘制。"""
        if self._closed:
            return None
        img = self.render(state, t, live=live)
        if img.mode != 'RGBA':
            img = img.convert('RGBA')
        GL = self.ctx['GL']
        if self._tex is None:
            self._tex = GL.GLuint()
            GL.glGenTextures(1, ctypes.byref(self._tex))
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._tex)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        data = img.tobytes()
        buf = ctypes.create_string_buffer(data, len(data))
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, img.width, img.height, 0,
                        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, ctypes.cast(buf, ctypes.c_void_p))
        del buf
        return self._tex

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self._tex is not None:
                tex = self._tex
                self.ctx['GL'].glDeleteTextures(1, ctypes.byref(tex))
        except Exception:
            pass
        self._tex = None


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
        self.tmp_fbo = None
        self.tmp_tex = None
        if ctx.get('frost') is not None:
            tfb = GL.GLuint()
            GL.glGenFramebuffers(1, ctypes.byref(tfb))
            ttex = GL.GLuint()
            GL.glGenTextures(1, ctypes.byref(ttex))
            GL.glBindTexture(GL.GL_TEXTURE_2D, ttex)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, self.tw, TH, 0,
                            GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, tfb)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                                      GL.GL_TEXTURE_2D, ttex, 0)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
            self.tmp_fbo = tfb
            self.tmp_tex = ttex
            self._textures.append(ttex)

    def _frost_block(self, key, dxf, dyf, op):
        """GPU 直绘版 18 系统毛玻璃：投影 -> 两遍高斯模糊当前 FBO 背景 -> 玻璃遮罩混合 -> 清晰图标。"""
        if op <= 0.001:
            return
        ctx = self.ctx
        GL = ctx['GL']
        tw, TH = self.tw, self.TH
        dx = dxf * tw
        dy = dyf * TH
        if (key + '_shadow') in self.ui_texs:
            gl_draw_tex(ctx, self.ui_texs[key + '_shadow'], dx, dy, tw, TH, opacity=op)
        glass = self.ui_texs.get(key + '_glass')
        fr = ctx.get('frost')
        if glass is not None and fr is not None and self.tmp_fbo is not None and self.tmp_tex is not None:
            sigma = FROST_SIGMA_REF * TH / 1920.0
            step = max(0.01, sigma / 4.0)
            GL.glBindVertexArray(fr['vao'])
            GL.glUseProgram(fr['prog'])
            GL.glUniform2f(fr['u_res'], float(tw), float(TH))
            GL.glUniform4f(fr['u_rect'], tw / 2.0, TH / 2.0, float(tw), float(TH))
            GL.glUniform1f(fr['u_rot'], 0.0)
            GL.glUniform1i(fr['u_tex'], 0)
            GL.glUniform1i(fr['u_glass'], 1)
            GL.glUniform1f(fr['u_step'], float(step))
            GL.glUniform2f(fr['u_shift'], float(dx), float(dy))
            GL.glUniform1f(fr['u_op'], float(op))
            GL.glUniform1f(fr['u_mode'], 0.0 if key.startswith('home_') else 1.0)
            # pass 1: 水平模糊（主 FBO -> 临时 FBO，不混合）
            GL.glDisable(GL.GL_BLEND)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.tmp_fbo)
            GL.glViewport(0, 0, tw, TH)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.fbo_tex)
            GL.glUniform1i(fr['u_pass'], 1)
            GL.glUniform2f(fr['u_dir'], 1.0, 0.0)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
            # pass 2: 垂直模糊 + 玻璃遮罩混合（临时 FBO -> 主 FBO）
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
            GL.glViewport(0, 0, tw, TH)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                                   GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tmp_tex)
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, glass)
            GL.glUniform1i(fr['u_pass'], 2)
            GL.glUniform2f(fr['u_dir'], 0.0, 1.0)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glUseProgram(ctx['prog'])
            GL.glBindVertexArray(ctx['vao'])
            GL.glUniform2f(ctx['u_res'], float(tw), float(TH))
        elif glass is not None:
            gl_draw_tex(ctx, glass, dx, dy, tw, TH, opacity=op)
        rim = self.ui_texs.get(key + '_rim')
        if rim is not None:
            gl_draw_tex(ctx, rim, dx, dy, tw, TH, opacity=op)
        icons = self.ui_texs.get(key + '_icons')
        if icons is not None:
            gl_draw_tex(ctx, icons, dx, dy, tw, TH, opacity=op)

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
        if state == TRANS_STATE:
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
        trans_on = (state == TRANS_STATE)
        unlock_on = trans_on
        if trans_on:
            sA, sB, te, trans_phase = transition_timeline(self.pkg, t)
            u_phase, u_u = state_anim_ui_phase(self.pkg, t)
            u_te = state_anim_wall_elapsed(self.pkg, te, sA, sB)
            u_wf, u_wt = sA, sB
            u_ops = _unlock_ui_ops(u_phase, u_u)
            lock_op = desk_op = 0.0
            dim = overlay_state_params(self.pkg, state, t)[2]
        else:
            lock_op, desk_op, dim = overlay_state_params(self.pkg, state, t)
            trans_phase = False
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
                if unlock_on:
                    dxf, dyf, op = u_ops['time']
                    if op > 0.001 and 'time' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['time'], dxf * tw, dyf * TH, tw, TH, opacity=op)
                elif lock_op > 0.001 and 'time' in self.ui_texs:
                    gl_draw_tex(ctx, self.ui_texs['time'], 0, 0, tw, TH, opacity=lock_op)
                continue
            if kind == 'static':
                gl_draw_tex(ctx, obj, 0, 0, tw, TH, tint=tint_dim)
            else:
                if kind == 'trans':
                    gi2, L, states, tex = obj
                    if unlock_on and u_phase in ('fwd', 'back'):
                        w, h, x, y, op, rot = layer_geom_transition(
                            self.pkg, gi2, L, states, u_wf, u_wt, u_te, t)
                    elif trans_phase:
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
            if unlock_on:
                _dxf, _dyf, _op = u_ops['lock_rest']
                if _op > 0.001:
                    if 'lock_btn_glass' in self.ui_texs:
                        self._frost_block('lock_btn', _dxf, _dyf, _op)
                        if 'lock_bar' in self.ui_texs:
                            gl_draw_tex(ctx, self.ui_texs['lock_bar'], _dxf * tw, _dyf * TH,
                                        tw, TH, opacity=_op)
                    elif 'lock_rest' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['lock_rest'], _dxf * tw, _dyf * TH,
                                    tw, TH, opacity=_op)
                for _k in ('status', 'desk'):
                    if _k not in self.ui_texs:
                        continue
                    _dxf, _dyf, _op = u_ops[_k]
                    if _k == 'status':
                        _op *= max(0.0, 1.0 - max(0.0, min(1.0, dim)))
                    if _op > 0.001:
                        gl_draw_tex(ctx, self.ui_texs[_k], _dxf * tw, _dyf * TH, tw, TH, opacity=_op)
                _dxf, _dyf, _op = u_ops['home_search']
                if _op > 0.001:
                    if 'home_search_glass' in self.ui_texs:
                        self._frost_block('home_search', _dxf, _dyf, _op)
                    elif 'home_search' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['home_search'], _dxf * tw, _dyf * TH,
                                    tw, TH, opacity=_op)
                _dxf, _dyf, _op = u_ops['home_icons']
                if _op > 0.001 and 'home_icons' in self.ui_texs:
                    gl_draw_tex(ctx, self.ui_texs['home_icons'], _dxf * tw, _dyf * TH,
                                tw, TH, opacity=_op)
                _dxf, _dyf, _op = u_ops['home_dock']
                if _op > 0.001:
                    if 'home_dock_glass' in self.ui_texs:
                        self._frost_block('home_dock', _dxf, _dyf, _op)
                    elif 'home_dock' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['home_dock'], _dxf * tw, _dyf * TH,
                                    tw, TH, opacity=_op)
                gl_draw_tex(ctx, self.ui_texs['hw'], 0, 0, tw, TH)
            else:
                if desk_op > 0.001:
                    gl_draw_tex(ctx, self.ui_texs['desk'], 0, 0, tw, TH, opacity=desk_op)
                if lock_op > 0.001:
                    if 'lock_btn_glass' in self.ui_texs:
                        self._frost_block('lock_btn', 0.0, 0.0, lock_op)
                        if 'lock_bar' in self.ui_texs:
                            gl_draw_tex(ctx, self.ui_texs['lock_bar'], 0, 0, tw, TH, opacity=lock_op)
                    elif 'lock_rest' in self.ui_texs and 'status' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['lock_rest'], 0, 0, tw, TH, opacity=lock_op)
                    elif 'lock_aod' in self.ui_texs and 'status' in self.ui_texs:
                        gl_draw_tex(ctx, self.ui_texs['lock_aod'], 0, 0, tw, TH, opacity=lock_op)
                    else:
                        gl_draw_tex(ctx, self.ui_texs['lock'], 0, 0, tw, TH, opacity=lock_op)
                    if ('lock_btn_glass' in self.ui_texs or 'lock_rest' in self.ui_texs
                            or 'lock_aod' in self.ui_texs) and 'status' in self.ui_texs:
                        _sop = lock_op * max(0.0, 1.0 - min(1.0, dim))
                        if _sop > 0.001:
                            gl_draw_tex(ctx, self.ui_texs['status'], 0, 0, tw, TH, opacity=_sop)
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
            if getattr(self, 'tmp_fbo', None) is not None:
                GL.glDeleteFramebuffers(1, ctypes.byref(self.tmp_fbo))
        except Exception:
            pass
        self._textures = []


def render_tendies_states(pkg_path, out_dir):
    """渲染三态静帧（动画首帧），返回 ({'Locked':..., 'Unlock':..., 'Sleep':...}, W, H)。"""
    pkg = parse_tendies(pkg_path)
    os.makedirs(out_dir, exist_ok=True)
    out = {}
    for state in ('Locked', 'Unlock', 'Sleep'):
        rgb = render_tendies_frame(pkg, state, 0.0, preview=True)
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
    print('fonts:', F_CN, '|', F_CNB, '|', F_BOLD)
    try:
        print('fonts found:', _scan_cjk_fonts()[:6])
        print('loaded font:', type(_load_font(F_CNB, 20)).__name__)
        try:
            import PIL._imagingft as _ftmod
            print('PIL._imagingft:', _ftmod.__file__)
        except Exception as _ie:
            print('PIL._imagingft FAILED:', repr(_ie))
        try:
            _tf = ImageFont.truetype(F_CNB, 20)
            print('truetype:', type(_tf).__name__)
        except Exception as _te:
            print('truetype FAILED:', repr(_te))
    except Exception as _fe:
        print('font diag error:', _fe)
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
    gif_out = os.path.join(td, 'wall_sim_selftest.gif')
    try:
        os.remove(gif_out)
    except OSError:
        pass
    gp, gn, gfpsy, gdur, gnote = export_single_state_gif(
        pkg, dev, gif_out, 'center', True, fps=8, thumb_h=320)
    try:
        gim = Image.open(gp)
        g_n = getattr(gim, 'n_frames', 1)
        g_loop = gim.info.get('loop')
        g_size = gim.size
        g_total_ms = 0
        for _gi in range(g_n):
            gim.seek(_gi)
            g_total_ms += int(gim.info.get('duration', 0) or 0)
    except Exception as e:
        print('FAIL: GIF 自测打不开:', e)
        return 1
    if g_n < 2 or g_loop != 0 or g_size[0] <= 1 or g_size[1] != 320 or abs(g_total_ms - gdur * 1000) > 300:
        print('FAIL: GIF 自测异常 n_frames=%s loop=%s size=%s total_ms=%s dur=%.3f' % (
            g_n, g_loop, g_size, g_total_ms, gdur))
        return 1
    print('OK gif', gp, gnote, 'n_frames', g_n, 'total_ms', g_total_ms)
    # GIF 体积上限自测：把上限压到 150 KB，确认会自动降帧率/缩分辨率并压进上限
    gif_cap = os.path.join(td, 'wall_sim_selftest_cap.gif')
    try:
        os.remove(gif_cap)
    except OSError:
        pass
    gcp, gcn, gcfpsy, gcdur, gcnote = export_single_state_gif(
        pkg, dev, gif_cap, 'center', True, fps=8, thumb_h=320, max_bytes=150000)
    gcap_sz = os.path.getsize(gcp) if os.path.exists(gcp) else 0
    try:
        gcim = Image.open(gcp)
        gc_loop = gcim.info.get('loop')
        gc_n = getattr(gcim, 'n_frames', 1)
    except Exception as e:
        print('FAIL: GIF 体积上限自测打不开:', e)
        return 1
    if gcap_sz <= 0 or gcap_sz > 150000 or gc_loop != 0 or gc_n < 2:
        print('FAIL: GIF 体积上限自测异常 size=%s loop=%s n=%s note=%s' % (gcap_sz, gc_loop, gc_n, gcnote))
        return 1
    print('OK gif cap', gcp, gcnote, 'bytes', gcap_sz)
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
        self._font_normal = tkfont.Font(family=_UI_FONT, size=_us(10), weight='normal')
        self._font_bold = tkfont.Font(family=_UI_FONT, size=_us(10), weight='bold')
        self._font_small = tkfont.Font(family=_UI_FONT, size=_us(9), weight='normal')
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


def _fit_window(root, w=1360, h=980, minw=1120, minh=720):
    """按屏幕逻辑尺寸收一点初始窗口，适配 MacBook 13/14 寸屏幕。"""
    try:
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        w = max(minw, min(w, sw - 60))
        h = max(minh, min(h, sh - 100))
    except Exception:
        pass
    root.geometry('%dx%d' % (w, h))
    root.minsize(minw, minh)


# ---------------------------------------------------------------- GUI（旧 Tk 图片版，作为直绘失败时的回退）
def run_gui_tk():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    from tkinter import font as tkfont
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

    if TkinterDnD is not None:
        try:
            root = TkinterDnD.Tk()
        except Exception:
            TkinterDnD = None
            DND_FILES = None
            root = tk.Tk()
    else:
        root = tk.Tk()
    try:
        root.report_callback_exception = _tk_exc_hook
    except Exception:
        pass
    root.title(APP_FULL_TITLE)
    _fit_window(root)
    root.configure(bg=BG)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('TFrame', background=BG)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('TLabel', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.configure('Sub.TLabel', background=PANEL, foreground=SUB, font=(_UI_FONT, _us(8)))
    style.configure('Title.TLabel', background=PANEL, foreground=FG, font=(_UI_FONT, _us(14), 'bold'))
    style.configure('TCheckbutton', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.map('TCheckbutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TButton', background=CARD, foreground=FG, borderwidth=0,
                    font=(_UI_FONT, _us(10)), padding=(10, 6))
    style.map('TButton', background=[('active', '#2d3345'), ('disabled', '#1a1d26')],
              foreground=[('disabled', '#5c6475')])
    style.configure('Accent.TButton', background=ACC, foreground='#ffffff', font=(_UI_FONT, _us(10), 'bold'))
    style.map('Accent.TButton', background=[('active', '#3d78e8')])
    style.configure('TRadiobutton', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.map('TRadiobutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TCombobox', fieldbackground=CARD, background=CARD, foreground=FG)
    style.configure('TEntry', fieldbackground=CARD, foreground=FG, insertcolor=FG)
    style.configure('Group.TLabel', background=PANEL, foreground=ACC, font=(_UI_FONT, _us(10), 'bold'))
    style.configure('List.TFrame', background=LISTBG)
    style.configure('Dev.TCheckbutton', background=LISTBG, foreground=FG, font=(_UI_FONT, _us(9)), padding=(0, 0))
    style.map('Dev.TCheckbutton', background=[('active', LISTBG)], foreground=[('active', FG)])
    style.configure('DevTag.TLabel', background=LISTBG, foreground=SUB, font=(_UI_FONT, _us(7)))
    style.configure('Tab.TButton', background=CARD, foreground=SUB, borderwidth=0,
                    font=(_UI_FONT, _us(10)), padding=(10, 6))
    style.map('Tab.TButton', background=[('active', '#2d3345')])
    style.configure('TabSel.TButton', background=ACC, foreground='#ffffff', borderwidth=0,
                    font=(_UI_FONT, _us(10), 'bold'), padding=(10, 6))
    style.map('TabSel.TButton', background=[('active', '#3d78e8')])

    state = dict(src=None, src_name='（未载入）', states=None, cur_state='Locked',
                 base_w=402, base_h=874, parsed=None, playing=False, t0=0.0, orient='portrait')
    state['_wheel_acc'] = 0.0

    def _wheel_scroll_units(delta, speed=1):
        """统一 Windows 滚轮（±120）和 macOS 触控板/鼠标（小整数）的滚动量。"""
        if not delta:
            return 0
        try:
            d = float(delta)
        except Exception:
            return 0
        if abs(d) >= 120:
            return -int(d / 120.0) * speed
        acc = state.get('_wheel_acc', 0.0) - d * speed
        units = int(acc)
        if units == 0:
            state['_wheel_acc'] = acc
            return 0
        state['_wheel_acc'] = acc - units
        return units

    def _touchpad_dx_dy(delta):
        """Tk 9 的 <TouchpadScroll> 把横纵滚动量打包在 %D：高 16 位 dx，低 16 位有符号 dy。"""
        try:
            packed = int(delta)
        except Exception:
            try:
                packed = int(float(delta))
            except Exception:
                return 0, 0
        dx = packed >> 16
        low = packed & 0xffff
        dy = low if low < 0x8000 else low - 0x10000
        return dx, dy

    def _scroll_canvas_pixels(canvas, dy):
        if not dy:
            return
        try:
            parts = [float(x) for x in str(canvas.cget('scrollregion')).split()]
            if len(parts) < 4:
                return
            total = parts[3] - parts[1]
            if total <= 1:
                return
            cur = canvas.yview()
            new_f = cur[0] - float(dy) / total
            if new_f < 0.0:
                new_f = 0.0
            elif new_f > 1.0:
                new_f = 1.0
            canvas.yview_moveto(new_f)
        except Exception:
            pass
    # v1.3.36: 启动默认只勾选「iPhone 18 Pro (6.3″)」一个机型（单一机型才走原生预览）
    _default_iphone_names = {'iPhone 18 Pro (6.3″)'}
    dev_vars = [tk.BooleanVar(value=(d[0] in _default_iphone_names)) for d in DEVICES]
    anchor_var = tk.StringVar(value='center')
    ui_var = tk.BooleanVar(value=True)
    bw_var = tk.StringVar(value='402')
    bh_var = tk.StringVar(value='874')

    # ---- 左侧控制面板
    left = ttk.Frame(root, style='Panel.TFrame', width=(380 if _IS_MAC else 340), padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    _title_row = ttk.Frame(left, style='Panel.TFrame')
    _title_row.pack(fill='x')
    ttk.Label(_title_row, text=APP_TITLE, style='Title.TLabel').pack(side='left')
    _ver_lbl = tk.Label(_title_row, text='v' + APP_VERSION, bg=PANEL, fg=SUB,
                        font=(_UI_FONT, _us(8)), cursor='hand2')
    _ver_lbl.pack(side='right', pady=(3, 0))
    def _show_version_info(event=None):
        try:
            messagebox.showinfo('版本信息', '%s\n\n版本：v%s\n平台：%s' % (
                APP_TITLE, APP_VERSION,
                'Windows' if sys.platform.startswith('win') else ('macOS' if sys.platform == 'darwin' else sys.platform)))
        except Exception:
            pass
    _ver_lbl.bind('<Button-1>', _show_version_info)
    ttk.Label(left, text='拖入 .tendies / .tendiex / 预览图，查看各机型裁切效果',
              style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300), justify='left').pack(anchor='w', pady=(1, 4))

    RoundButton(left, text='① 打开预览图片 (PNG/JPG/IOS 帧)…', command=lambda: pick_image(), height=34, radius=13).pack(fill='x', pady=2)
    RoundButton(left, text='① 打开 .tendies / .tendiex 包（渲染三态帧）…', command=lambda: pick_tendies(), height=34, radius=13).pack(fill='x', pady=2)
    src_lbl = ttk.Label(left, text='图片：' + state['src_name'], style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
    src_lbl.pack(anchor='w', pady=(4, 1))
    ttk.Label(left, text='💡 拖入打开 · 点击机型卡片可放大预览（滚轮缩放）',
              style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300), justify='left').pack(anchor='w', pady=(0, 2))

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
        for _nm, _b in state_btns.items():
            en = has_states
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
                          state='disabled', height=28, radius=10)
        _sb.pack(side='left', expand=True, fill='x', padx=(4 if _sname != 'Locked' else 0, 0))
        state_btns[_sname] = _sb
    # 「三态」「状态动画」各自单独占一行，放在三个状态按钮下方
    extra_state_box = ttk.Frame(left, style='Panel.TFrame')
    extra_state_box.pack(fill='x', pady=(0, 3))
    for _sname in (TRIPLE_STATE, TRANS_STATE):
        _sb = RoundButton(extra_state_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=28, radius=10)
        _sb.pack(side='left', expand=True, fill='x', padx=(0 if _sname == TRIPLE_STATE else 3, 0))
        state_btns[_sname] = _sb
    _refresh_state_buttons()
    _vf = ttk.Frame(left, style='Panel.TFrame')
    _vf.pack(fill='x', pady=(2, 1))
    ttk.Label(_vf, text='外观变体：').pack(side='left')
    variant_var = tk.StringVar(value='默认')
    _variant_labels = []
    def _pick_variant(idx):
        p_ = state.get('pkg_path')
        if not p_ or not state.get('states'):
            return
        try:
            idx = int(idx)
            if idx < 0 or idx >= len(_variant_labels):
                return
            variant_var.set(_variant_labels[idx])
            variant_btn.config(text=_variant_labels[idx] + '  ▾', state='normal')
            if idx == int(state.get('variant_index', 0) or 0):
                return
            load_tendies_file(p_, variant=idx, password=state.get('pkg_pw'))
        except Exception as e:
            messagebox.showerror('切换外观变体失败', str(e))
    def _open_variant_menu():
        if len(_variant_labels) <= 1:
            return
        try:
            _m = tk.Menu(_vf, tearoff=0)
            _cur = int(state.get('variant_index', 0) or 0)
            for _i, _lab in enumerate(_variant_labels):
                _txt = ('✓ ' + _lab) if _i == _cur else ('    ' + _lab)
                _m.add_command(label=_txt, command=lambda i=_i: _pick_variant(i))
            _bx = variant_btn._canvas.winfo_rootx()
            _by = variant_btn._canvas.winfo_rooty() + variant_btn._canvas.winfo_height()
            _m.tk_popup(_bx, _by)
        except Exception as e:
            try:
                _log('variant menu error: ' + str(e))
            except Exception:
                pass
    variant_btn = RoundButton(_vf, text='默认', command=_open_variant_menu, height=28, radius=10)
    variant_btn.pack(side='left', fill='x', expand=True, padx=(2, 0))
    def _sync_variant_combo(pkg_=None):
        try:
            vals = (pkg_ or {}).get('variants') if pkg_ else None
            if vals and len(vals) > 1:
                labels = [str(v.get('label') or ('变体%d' % (i + 1))) for i, v in enumerate(vals)]
                _variant_labels[:] = labels
                cur = int(pkg_.get('variant_index', 0) or 0)
                txt = labels[cur] if 0 <= cur < len(labels) else labels[0]
                variant_var.set(txt)
                variant_btn.config(text=txt + '  ▾', state='normal')
            else:
                _variant_labels[:] = []
                variant_var.set('默认')
                variant_btn.config(text='默认（无多外观）', state='disabled')
        except Exception:
            pass
    play_btn = RoundButton(left, text='▶ 播放动画', command=lambda: toggle_play(), state='disabled', height=32, radius=12)
    play_btn.pack(fill='x', pady=(0, 1))

    def _update_play_btn_state():
        pkg_ = state.get('parsed')
        if pkg_ is not None and (pkg_.get('anim_count', 0) > 0 or
                                 state_var.get() == TRANS_STATE):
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
    gpu_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
    gpu_lbl.pack(anchor='w', pady=(0, 2))

    size_frame = ttk.Frame(left, style='Panel.TFrame')
    size_frame.pack(fill='x', pady=(2, 2))
    ttk.Label(size_frame, text='原画尺寸(pt)：').pack(side='left')
    tk.Entry(size_frame, textvariable=bw_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
             relief='flat', font=(_UI_FONT, _us(10))).pack(side='left', padx=2)
    ttk.Label(size_frame, text='×').pack(side='left')
    tk.Entry(size_frame, textvariable=bh_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
             relief='flat', font=(_UI_FONT, _us(10))).pack(side='left', padx=2)
    ttk.Label(size_frame, text='= 402 874', style='Sub.TLabel').pack(side='left', padx=4)

    # 锚点
    af = ttk.Frame(left, style='Panel.TFrame')
    af.pack(fill='x', pady=2)
    ttk.Label(af, text='裁切重心：').pack(side='left')
    for txt, val in (('居中', 'center'), ('靠上', 'top'), ('靠下', 'bottom')):
        ttk.Radiobutton(af, text=txt, value=val, variable=anchor_var, command=lambda: refresh()).pack(side='left', padx=2)
    ttk.Checkbutton(left, text='叠加模拟锁屏界面（时钟 / 灵动岛 / 刘海）', variable=ui_var,
                    command=lambda: refresh()).pack(anchor='w', pady=(2, 2))

    ttk.Separator(left).pack(fill='x', pady=2)
    ttk.Label(left, text='机型（选一组切换，勾选要一起对比的）', style='Sub.TLabel').pack(anchor='w')

    n_iph = len(IPHONE_DEVICES)
    n_ipad = len(IPAD_DEVICES)
    _mismatch_warned = set()
    def _warn_if_mismatch(indices=None):
        try:
            pkg_ = state.get('parsed')
            if not pkg_ or not pkg_.get('_v2'):
                return
            fam = str(pkg_.get('family') or '').lower()
            if fam not in ('iphone', 'ipad'):
                return
            if indices is None:
                indices = [k for k, v in enumerate(dev_vars) if v.get()]
            bad = any((fam == 'iphone' and k >= n_iph) or (fam == 'ipad' and k < n_iph) for k in indices)
            if not bad:
                return
            key = (state.get('pkg_path') or state.get('src_name'), fam)
            if key in _mismatch_warned:
                return
            _mismatch_warned.add(key)
            if fam == 'iphone':
                msg = '这个壁纸包是专为 iPhone 设计的。\n\n当前勾选了 iPad 机型，切换到 iPad 时可能会裁切、留边或显示不完整（不是渲染出错）。'
            else:
                msg = '这个壁纸包是专为 iPad 设计的。\n\n当前勾选了 iPhone 机型，切换到 iPhone 时可能会裁切或显示不完整（不是渲染出错）。'
            try:
                if not os.environ.get('WALLSIM_MAC_TEST_PKG'):
                    messagebox.showwarning('机型不匹配提醒', msg, parent=root)
            except Exception:
                pass
        except Exception:
            pass

    tab_bar = ttk.Frame(left, style='Panel.TFrame')
    tab_bar.pack(fill='x', pady=(2, 2))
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

    dev_box = ttk.Frame(left, style='Panel.TFrame', height=192)
    dev_box.pack(fill='x', pady=(0, 1))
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
        # 先把「全选 / 全不选」按钮行 pack 到底部并预留高度，再让列表卡片填满剩余空间；
        # 否则固定高度的 dev_box 里列表卡会先把高度占满，把按钮挤出可见区域。
        bf = ttk.Frame(outer, style='Panel.TFrame')
        bf.pack(side='bottom', fill='x', pady=(2, 1))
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
                    _warn_if_mismatch([i])
                refresh()
            cb = ttk.Checkbutton(row, text=dev[0], variable=dev_vars[idx], style='Dev.TCheckbutton',
                                 command=_on_toggle)
            cb.pack(side='left')
            tag = ttk.Label(row, text='%d×%d pt' % (dev[1], dev[2]), style='DevTag.TLabel')
            tag.pack(side='right', padx=(0, 2))
            wheel_widgets.extend([row, cb, tag])
        def _set_group(on, s=start, c=count):
            if on:
                others = range(n_iph, n_iph + n_ipad) if s == 0 else range(0, n_iph)
                for k in others:
                    dev_vars[k].set(False)
            for k in range(s, s + c):
                dev_vars[k].set(on)
            if on:
                _warn_if_mismatch(list(range(s, s + c)))
            refresh()
        ba = RoundButton(bf, text=title + ' 全选', command=lambda: _set_group(True), height=30, radius=11)
        ba.pack(side='left', expand=True, fill='x')
        bn = RoundButton(bf, text=title + ' 全不选', command=lambda: _set_group(False), height=30, radius=11)
        bn.pack(side='left', expand=True, fill='x', padx=(6, 0))
        def _wheel(e):
            units = _wheel_scroll_units(getattr(e, 'delta', 0), 1 if _IS_MAC else 2)
            if units:
                canvas.yview_scroll(units, 'units')
            return 'break'
        def _touchpad(e):
            try:
                _dx, dy = _touchpad_dx_dy(getattr(e, 'delta', 0))
            except Exception:
                dy = 0
            if os.environ.get('WALLSIM_MAC_TEST_EVLOG'):
                try:
                    with open(os.environ['WALLSIM_MAC_TEST_EVLOG'], 'a', encoding='utf-8') as _ef:
                        _ef.write('list touchpad raw=%r dx=%r dy=%r\n' % (getattr(e, 'delta', None), _dx, dy))
                except Exception:
                    pass
            if dy:
                _scroll_canvas_pixels(canvas, dy)
            return 'break'
        for w in wheel_widgets + [bf, ba, bn]:
            w.bind('<MouseWheel>', _wheel)
            try:
                w.bind('<TouchpadScroll>', _touchpad)
            except Exception:
                pass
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

    ttk.Separator(left).pack(fill='x', pady=4)
    btn_export_sheet = RoundButton(left, text='💾 导出对比图…', style='Accent.TButton', command=lambda: export_sheet(), height=36, radius=14)
    btn_export_sheet.pack(fill='x', pady=2)
    exp2 = ttk.Frame(left, style='Panel.TFrame')
    exp2.pack(fill='x', pady=(0, 2))
    btn_export_states = RoundButton(exp2, text='🖼 三态图…', command=lambda: export_states(), height=32, radius=12)
    btn_export_states.pack(side='left', expand=True, fill='x')
    btn_export_video = RoundButton(exp2, text='🎬 视频…', command=lambda: export_video(), height=32, radius=12)
    btn_export_video.pack(side='left', expand=True, fill='x', padx=(6, 0))
    exp_anim = ttk.Frame(left, style='Panel.TFrame')
    exp_anim.pack(fill='x', pady=(0, 2))
    btn_export_state_anim = RoundButton(exp_anim, text='🎬 状态动画(批量)…',
                                       command=lambda: export_state_anim_batch(), height=32, radius=12)
    btn_export_state_anim.pack(side='left', expand=True, fill='x')
    exp_gif = ttk.Frame(left, style='Panel.TFrame')
    exp_gif.pack(fill='x', pady=(0, 2))
    btn_export_state_gif = RoundButton(exp_gif, text='📷 GIF 导出(动态照片)…',
                                       command=lambda: export_state_gif_batch(), height=32, radius=12)
    btn_export_state_gif.pack(side='left', expand=True, fill='x')
    stat_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
    stat_lbl.pack(anchor='w', pady=(2, 0))

    # ---- 右侧预览
    right = ttk.Frame(root, style='TFrame')
    right.pack(side='left', fill='both', expand=True)
    cv = tk.Canvas(right, bg=BG, highlightthickness=0)
    if _IS_MAC:
        cv.configure(yscrollincrement=20)
    vsb = ttk.Scrollbar(right, orient='vertical', command=cv.yview)
    cv.configure(yscrollcommand=vsb.set)
    vsb.pack(side='right', fill='y')
    cv.pack(side='left', fill='both', expand=True)
    inner = tk.Frame(cv, bg=BG)
    win_id = cv.create_window((0, 0), window=inner, anchor='nw')

    def on_conf(e=None):
        cv.configure(scrollregion=cv.bbox('all'))

    inner.bind('<Configure>', on_conf)

    def _cv_on_configure(e):
        cv.itemconfigure(win_id, width=e.width)
        try:
            _native_images_suspend()
        except Exception:
            pass
        try:
            _native_schedule_frame()
        except Exception:
            pass
    cv.bind('<Configure>', _cv_on_configure)

    def on_root_configure(e):
        if e.widget is root:
            state['move_until'] = time.monotonic() + 0.35
            try:
                _native_schedule_frame()
            except Exception:
                pass
    root.bind('<Configure>', on_root_configure)

    def _on_root_unmap(e):
        if e is not None and e.widget is not root:
            return
        try:
            _native_hide_send()
        except Exception:
            pass

    def _on_root_map(e):
        if e is not None and e.widget is not root:
            return
        try:
            root.after(30, _native_resync_any)
        except Exception:
            pass
    root.bind('<Unmap>', _on_root_unmap)
    root.bind('<Map>', _on_root_map)

    def mouse_wheel(e):
        state['scroll_until'] = time.monotonic() + 0.35
        try:
            _native_images_suspend()
        except Exception:
            pass
        if os.environ.get('WALLSIM_MAC_TEST_EVLOG'):
            try:
                with open(os.environ['WALLSIM_MAC_TEST_EVLOG'], 'a', encoding='utf-8') as _ef:
                    _ef.write('right mousewheel raw=%r\n' % (getattr(e, 'delta', None),))
            except Exception:
                pass
        units = _wheel_scroll_units(getattr(e, 'delta', 0), 1)
        if units:
            cv.yview_scroll(units, 'units')
        return 'break'
    cv.bind_all('<MouseWheel>', mouse_wheel)

    def touchpad_wheel(e):
        state['scroll_until'] = time.monotonic() + 0.35
        try:
            _native_images_suspend()
        except Exception:
            pass
        try:
            _dx, dy = _touchpad_dx_dy(getattr(e, 'delta', 0))
        except Exception:
            _dx, dy = 0, 0
        if os.environ.get('WALLSIM_MAC_TEST_EVLOG'):
            try:
                with open(os.environ['WALLSIM_MAC_TEST_EVLOG'], 'a', encoding='utf-8') as _ef:
                    _ef.write('right touchpad raw=%r dx=%r dy=%r\n' % (getattr(e, 'delta', None), _dx, dy))
            except Exception:
                pass
        if dy:
            _scroll_canvas_pixels(cv, dy)
        if os.environ.get('WALLSIM_MAC_TEST_EVLOG'):
            try:
                with open(os.environ['WALLSIM_MAC_TEST_EVLOG'], 'a', encoding='utf-8') as _ef:
                    _ef.write('  right yview=%r\n' % (cv.yview(),))
            except Exception:
                pass
        return 'break'
    try:
        cv.bind_all('<TouchpadScroll>', touchpad_wheel)
    except Exception:
        pass
    cv.bind('<ButtonPress-1>', lambda e: state.update(scroll_until=time.monotonic() + 0.4))
    cv.bind('<B1-Motion>', lambda e: state.update(scroll_until=time.monotonic() + 0.4))

    # 占位
    placeholder = tk.Label(inner, text='把 .tendies / .tendiex 或预览图拖进窗口，或在左侧点击打开',
                           bg=BG, fg=SUB, font=(_UI_FONT, _us(12)))
    placeholder.pack(pady=80)

    photo_refs = []
    cells = []
    triple_rends = {}
    live_rends = {}
    ui_cache = {}
    ui_parts_cache = {}
    mask_cache = {}

    def _live_budget_for_count(n):
        """v1.3.28: 动画播放时按同时渲染的卡片数分配每张卡片的像素预算（Mac CPU 富渲染）。"""
        if n <= 1:
            return 110000
        if n == 2:
            return 65000
        if n == 3:
            return 50000
        return max(35000, int(140000 / max(1, n)))

    def _get_live_rend(pkg, c, bw, bh, anchor, with_ui, orient, budget):
        """给 CPU 富渲染包建立/复用低分辨率播放渲染器；静止时仍用满分辨率渲染器。"""
        if not (pkg and pkg.get('_v2') and pkg.get('use_cpu')):
            return None
        TH = int(c.get('TH') or 300)
        tw = int(c.get('tw') or max(1, int(round(c['dev'][1] * TH / float(c['dev'][2])))))
        lth = _rich_live_thumb_th(tw, TH, budget)
        if lth >= TH - max(8, int(TH * 0.06)):
            return None
        lkey = (c.get('di'), TH, lth, bw, bh, anchor, with_ui, orient)
        lr = live_rends.get(lkey)
        if lr is None:
            lr = ThumbRenderer(pkg, c['dev'], bw, bh, anchor, with_ui, lth, fast=True)
            live_rends[lkey] = lr
        c['live_TH'] = lth
        return lr

    def _get_ui_thumb(dev, tw, TH, with_ui):
        key = (dev[0], dev[1], dev[2], tw, TH, with_ui)
        if key in ui_cache:
            return ui_cache[key]
        W, H, top = dev[1], dev[2], dev[4]
        if with_ui:
            _p = _ui_parts(tw, TH, top, pt_w=W)
            ui_t = Image.alpha_composite(_p['hw'], _p['lock'])
        else:
            ui_t = None
        ui_cache[key] = ui_t
        return ui_t

    def _get_mask_thumb(dev, tw, TH):
        key = (dev[0], tw, TH)
        m = mask_cache.get(key)
        if m is None:
            W, H = dev[1], dev[2]
            r = corner_radius(W, dev[4], H)
            m = device_mask((tw, TH), dev[4], max(1, round(r * TH / H)))
            mask_cache[key] = m
        return m

    def _get_ui_parts_thumb(dev, tw, TH, with_ui):
        """按状态叠加用的分层缩略 UI（hw 灵动岛/刘海、lock 锁屏、desk 桌面状态栏）。"""
        key = (dev[0], dev[1], dev[2], tw, TH, with_ui)
        if key in ui_parts_cache:
            return ui_parts_cache[key]
        W, H, top = dev[1], dev[2], dev[4]
        parts = _ui_parts(tw, TH, top, pt_w=W) if with_ui else None
        ui_parts_cache[key] = parts
        return parts

    def _fast_thumb(frame, bw, bh, dev, anchor, with_ui, TH, state=None, pkg=None):
        """静态/三态缓存帧的快速缩略：裁切到缩略尺寸，按状态叠加 UI 与全天候减暗。"""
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
        # 三态缓存帧按 3× 分辨率渲染，裁切框要按 frame 实际像素与原画坐标的比例换算
        rx = frame.width / float(bw)
        ry = frame.height / float(bh)
        bx0 = max(0.0, x0) * rx
        by0 = max(0.0, y0) * ry
        bx1 = min(float(frame.width), (x0 + cw) * rx)
        by1 = min(float(frame.height), (y0 + ch) * ry)
        _rs = Image.LANCZOS if frame.height > TH * 1.15 else Image.BILINEAR
        disp = frame.resize((tw, TH), _rs, box=(bx0, by0, bx1, by1)).convert('RGBA')
        if state is not None and pkg is not None:
            parts = _get_ui_parts_thumb(dev, tw, TH, with_ui)
            composite_state_ui(disp, parts, pkg, state, 0.0)
        else:
            ui_t = _get_ui_thumb(dev, tw, TH, with_ui)
            if ui_t is not None:
                disp = Image.alpha_composite(disp, ui_t)
        disp.putalpha(_get_mask_thumb(dev, tw, TH))
        return disp

    # ------------------------------------------------------------ 原生 Core Animation 预览（macOS）
    # v1.3.32：单机型 + 2D tendies 包时，把右侧预览交给独立 Swift 辅助进程，用 Core Animation
    # 在 GPU 上直接合成并播放；Python 只负责把包采样成 scene.json / assets / masks / ui.png。
    # 多机型对比、三态/状态动画、横屏、非 2D 结构等自动回退到原来的 Python 预览。
    _NATIVE_STATES = ('Locked', 'Unlock', 'Sleep', TRANS_STATE)
    _NATIVE_FPS = 15
    # v1.3.33：原生预览按 Retina 预览像素高度采样（2200px），不再用 1000px 低清场景再放大，
    # 否则锁屏文字/遮罩/描边在 2x 屏上会明显发糊。修改采样高度后必须同步更新缓存版本号。
    _NATIVE_EXPORT_H = 2200

    def _native_log(msg):
        try:
            lp = os.path.expanduser('~/Library/Logs/壁纸机型模拟器.log')
            os.makedirs(os.path.dirname(lp), exist_ok=True)
            with open(lp, 'a', encoding='utf-8') as _lf:
                _lf.write('[%s] [native] %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))
        except Exception:
            pass

    def _native_exe_path():
        cands = []
        _mp = getattr(sys, '_MEIPASS', None)
        if _mp:
            cands.append(os.path.join(_mp, 'native_ca_preview'))
        if getattr(sys, 'frozen', False):
            _exed = os.path.dirname(os.path.abspath(sys.executable))
            cands.append(os.path.join(_exed, 'native_ca_preview'))
            for _sub in ('Resources', 'Frameworks'):
                cands.append(os.path.join(os.path.dirname(_exed), _sub, 'native_ca_preview'))
        try:
            _here = os.path.dirname(os.path.abspath(__file__))
            cands.append(os.path.join(_here, 'native_ca_preview'))
        except Exception:
            pass
        for _c in cands:
            try:
                if _c and os.path.isfile(_c) and os.access(_c, os.X_OK):
                    return _c
            except Exception:
                pass
        return None

    def _native_lib_path():
        # v1.3.36: 进程内嵌入版原生预览库（Swift 编译成 dylib，ctypes 加载；画布直接挂进主窗口）
        cands = []
        _mp = getattr(sys, '_MEIPASS', None)
        if _mp:
            cands.append(os.path.join(_mp, 'libnative_ca_embed.dylib'))
        if getattr(sys, 'frozen', False):
            _exed = os.path.dirname(os.path.abspath(sys.executable))
            cands.append(os.path.join(_exed, 'libnative_ca_embed.dylib'))
            for _sub in ('Resources', 'Frameworks'):
                cands.append(os.path.join(os.path.dirname(_exed), _sub, 'libnative_ca_embed.dylib'))
        try:
            _here = os.path.dirname(os.path.abspath(__file__))
            cands.append(os.path.join(_here, 'libnative_ca_embed.dylib'))
        except Exception:
            pass
        for _c in cands:
            try:
                if _c and os.path.isfile(_c):
                    return _c
            except Exception:
                pass
        return None

    def _native_available():
        if not _IS_MAC:
            return False
        if os.environ.get('WALLSIM_MAC_DISABLE_NATIVE') == '1':
            return False
        # 旧自动化测试依赖 Python 逐帧渲染日志/放大预览脚本，保持原路径不受影响
        for _ek in ('WALLSIM_MAC_TEST_ZOOM_STEPS', 'WALLSIM_MAC_TEST_PLAY_LOG',
                    'WALLSIM_MAC_TEST_DIRECT_EXPORT', 'WALLSIM_MAC_TEST_SCROLL'):
            if os.environ.get(_ek):
                return False
        if os.environ.get('WALLSIM_MAC_NATIVE_PROC') == '1':
            # 调试用：强制走旧的独立浮窗 helper 进程
            return _native_exe_path() is not None
        return (_native_lib_path() is not None) or (_native_exe_path() is not None)

    def _native_mod_load():
        _rt = state.setdefault('_native_rt', {})
        _m = _rt.get('mod')
        if _m is not None:
            return _m
        if _rt.get('mod_failed'):
            return None
        try:
            try:
                _here = os.path.dirname(os.path.abspath(__file__))
                if _here and _here not in sys.path:
                    sys.path.insert(0, _here)
            except Exception:
                pass
            import native_ca_export as _nce
            _rt['mod'] = _nce
            return _nce
        except Exception as _e:
            _rt['mod_failed'] = True
            _native_log('导入 native_ca_export 失败: %r' % (_e,))
            return None

    def _native_is_active():
        return bool(state.get('_native_rt', {}).get('shown'))

    def _native_can_show():
        if not _native_available():
            return False
        if state.get('zoom') is not None:
            return False
        if state_var.get() not in _NATIVE_STATES:
            return False
        if state.get('orient', 'portrait') != 'portrait':
            return False
        _pkg = state.get('parsed')
        if not (isinstance(_pkg, dict) and _pkg.get('_v2') and state.get('pkg_path')):
            return False
        try:
            _sel = [i for i, v in enumerate(dev_vars) if v.get()]
        except Exception:
            return False
        if len(_sel) != 1:
            return False
        return _native_mod_load() is not None

    def _native_spec_text(dev, bw, bh):
        W, H = dev[1], dev[2]
        s_ = max(W / float(bw), H / float(bh))
        crop_v_ = (1 - H / (bh * s_)) * 100
        crop_h_ = (1 - W / (bw * s_)) * 100
        l1 = '%d×%dpt @%dx' % (W, H, dev[3])
        l2 = '缩放 %.1f%%' % (s_ * 100)
        if crop_v_ > 0.05:
            l2 += '  上下裁 %.1f%%' % crop_v_
        if crop_h_ > 0.05:
            l2 += '  左右裁 %.1f%%' % crop_h_
        if abs(crop_v_) <= 0.05 and abs(crop_h_) <= 0.05:
            l2 += '  不裁切'
        return l1 + '   ' + l2

    def _native_scene_for(pkg, pkg_path, di, dev, state_name, anchor):
        import json as _json
        _rt = state.setdefault('_native_rt', {})
        _nce = _native_mod_load()
        if _nce is None:
            raise RuntimeError('native_ca_export 不可用')
        try:
            _st = os.stat(pkg_path)
            _msig = '%d:%d' % (getattr(_st, 'st_mtime_ns', 0), getattr(_st, 'st_size', 0))
        except Exception:
            _msig = '0:0'
        _raw = '|'.join([os.path.abspath(pkg_path), _msig, str(di), dev[0],
                         str(dev[1]), str(dev[2]), str(dev[3]), str(dev[4]),
                         anchor, state_name, 'v34|h%d' % _NATIVE_EXPORT_H])
        _key = hashlib.sha1(_raw.encode('utf-8')).hexdigest()[:20]
        _base = os.path.expanduser('~/Library/Caches/WallpaperSimulator/native_ca')
        _out = os.path.join(_base, _key)
        _scene = os.path.join(_out, 'scene.json')
        _meta = None
        if os.path.isfile(_scene):
            try:
                with open(_scene, 'r', encoding='utf-8') as _f:
                    _meta = _json.load(_f)
                if not (isinstance(_meta, dict) and _meta.get('version') == 2 and _meta.get('state') == state_name and _meta.get('layers')):
                    _meta = None
            except Exception:
                _meta = None
        if _meta is None:
            os.makedirs(_base, exist_ok=True)
            _main_mod = sys.modules.get(__name__)
            if _main_mod is None:
                import __main__ as _main_mod
            _res = _nce.export_scene(_main_mod, pkg, pkg_path, dev, state_name, _out,
                                     anchor=anchor, fps=_NATIVE_FPS, thumb_h=_NATIVE_EXPORT_H)
            _scene = _res.get('scene') or _scene
            with open(_scene, 'r', encoding='utf-8') as _f:
                _meta = _json.load(_f)
        _meta['_scene_path'] = _scene
        _meta['_cache_key'] = _key
        return _scene, _meta

    def _native_proc_alive():
        _rt = state.get('_native_rt', {})
        _lib = _rt.get('lib')
        if _lib is not None:
            try:
                return bool(_lib.nca_alive())
            except Exception:
                return False
        _p = _rt.get('proc')
        return _p is not None and _p.poll() is None

    def _native_ensure_proc():
        import subprocess as _sp
        _rt = state.setdefault('_native_rt', {})
        _lib = _rt.get('lib')
        if _lib is not None and _native_proc_alive():
            return _lib
        if _lib is not None:
            try:
                _lib.nca_shutdown()
            except Exception:
                pass
            _rt['lib'] = None
        _p = _rt.get('proc')
        if _p is not None and _p.poll() is None:
            return _p
        # v1.3.36: 优先使用进程内嵌入版（dylib），原生预览画布是主窗口的子视图：
        # 跟随窗口拖动 / 调度中心动画，不会置顶也不会抢激活。找不到 dylib 时退回旧的独立 helper 进程。
        if os.environ.get('WALLSIM_MAC_NATIVE_PROC') != '1':
            _libp = _native_lib_path()
            if _libp:
                try:
                    import ctypes as _ct
                    _l = _ct.CDLL(_libp)
                    _l.nca_init.restype = _ct.c_int32
                    _l.nca_init.argtypes = []
                    _l.nca_alive.restype = _ct.c_int32
                    _l.nca_alive.argtypes = []
                    _l.nca_cmd_json.restype = _ct.c_int32
                    _l.nca_cmd_json.argtypes = [_ct.c_char_p]
                    _l.nca_shutdown.restype = _ct.c_int32
                    _l.nca_shutdown.argtypes = []
                    if _l.nca_init() == 1:
                        _rt['lib'] = _l
                        _rt['proc'] = None
                        _rt['shown'] = False
                        _rt['scene_path'] = None
                        _rt['ui'] = None
                        _rt['playing'] = None
                        _rt['geom'] = None
                        _native_log('启用进程内嵌入式原生预览: %s' % _libp)
                        return _l
                    _native_log('nca_init 失败，回退旧 helper 进程')
                except Exception as _e:
                    _native_log('加载嵌入式原生预览库失败: %r' % (_e,))
        _exe = _native_exe_path()
        if not _exe:
            return None
        try:
            _lp = os.path.expanduser('~/Library/Logs/壁纸机型模拟器.log')
            os.makedirs(os.path.dirname(_lp), exist_ok=True)
            _lf = open(_lp, 'a', encoding='utf-8')
            _p = _sp.Popen([_exe, '--parent-pid', str(os.getpid())],
                           stdin=_sp.PIPE, stdout=_lf, stderr=_sp.STDOUT,
                           text=True, bufsize=1, close_fds=True)
            _rt['proc'] = _p
            _rt['logf'] = _lf
            _rt['shown'] = False
            _rt['scene_path'] = None
            _rt['ui'] = None
            _rt['playing'] = None
            _rt['geom'] = None
            _native_log('启动原生预览进程 pid=%s exe=%s' % (_p.pid, _exe))
            return _p
        except Exception as _e:
            _native_log('启动原生预览进程失败: %r' % (_e,))
            return None

    def _native_send(obj):
        import json as _json
        _rt = state.setdefault('_native_rt', {})
        _lib = _rt.get('lib')
        if _lib is not None:
            try:
                _rc = _lib.nca_cmd_json(_json.dumps(obj, ensure_ascii=False).encode('utf-8'))
                if _rc == 1:
                    return True
                _native_log('嵌入命令返回失败 %r rc=%r' % (obj.get('cmd'), _rc))
                return False
            except Exception as _e:
                _native_log('嵌入发送命令失败 %r: %r' % (obj.get('cmd'), _e))
                return False
        _p = _rt.get('proc')
        if _p is None or _p.poll() is not None:
            return False
        try:
            _p.stdin.write(_json.dumps(obj, ensure_ascii=False) + '\n')
            _p.stdin.flush()
            return True
        except Exception as _e:
            _native_log('发送命令失败 %r: %r' % (obj.get('cmd'), _e))
            _native_kill_proc()
            return False

    def _native_kill_proc():
        _rt = state.get('_native_rt')
        if not _rt:
            return
        _lib = _rt.pop('lib', None)
        if _lib is not None:
            try:
                _lib.nca_shutdown()
            except Exception:
                pass
        _p = _rt.pop('proc', None)
        if _p is not None:
            try:
                if _p.poll() is None and _p.stdin is not None:
                    _p.stdin.close()
            except Exception:
                pass
            try:
                _p.wait(timeout=0.35)
            except Exception:
                try:
                    _p.terminate()
                    _p.wait(timeout=0.35)
                except Exception:
                    try:
                        _p.kill()
                    except Exception:
                        pass
        _lf = _rt.pop('logf', None)
        if _lf is not None:
            try:
                _lf.close()
            except Exception:
                pass
        _rt['shown'] = False
        _rt['images'] = None
        _rt['scene_path'] = None
        _rt['playing'] = None
        _rt['geom'] = None

    def _native_shutdown():
        _rt = state.get('_native_rt')
        if not _rt:
            return
        _fa = _rt.pop('frame_after', None)
        if _fa:
            try:
                root.after_cancel(_fa)
            except Exception:
                pass
        if _rt.get('proc') is not None and _rt['proc'].poll() is None:
            try:
                _native_send({'cmd': 'quit'})
            except Exception:
                pass
            try:
                _rt['proc'].wait(timeout=0.5)
            except Exception:
                pass
        _native_kill_proc()

    def _native_geom():
        try:
            if not cv.winfo_exists() or not cv.winfo_ismapped():
                return None
            _w, _h = cv.winfo_width(), cv.winfo_height()
            if _w < 60 or _h < 60:
                return None
            return {'x': int(cv.winfo_rootx()), 'y': int(cv.winfo_rooty()),
                    'w': int(_w), 'h': int(_h),
                    'rx': int(root.winfo_rootx()), 'ry': int(root.winfo_rooty()),
                    'rw': int(root.winfo_width()), 'rh': int(root.winfo_height())}
        except Exception:
            return None

    def _native_current_time(period):
        if state.get('playing'):
            try:
                return (time.monotonic() - float(state.get('t0') or time.monotonic())) % max(0.01, float(period or 1.0))
            except Exception:
                return 0.0
        try:
            _pt = state.get('_native_pause_t')
            if _pt is not None:
                return float(_pt)
        except Exception:
            pass
        return 0.0

    def _native_set_status(kind):
        try:
            if kind == 'active':
                _pkg = state.get('parsed')
                _sm = (state.get('_native_rt') or {}).get('scene_meta') or {}
                _per = float(_sm.get('period') or 0.0)
                if _per <= 0.02 and _pkg:
                    _per = float(_pkg.get('period') or 0.0)
                gpu_lbl.config(text='⚡ 原生 Core Animation 预览（GPU 合成，%.1fs 循环）' % _per if _per > 0.02 else '⚡ 原生 Core Animation 预览（GPU 合成）')
            elif kind == 'fallback':
                gpu_lbl.config(text='⚠ 此壁纸包含原生未支持的结构，已回退普通预览')
            elif kind == 'hint':
                gpu_lbl.config(text='提示：只勾选 1 个机型（竖屏）即可启用 Core Animation 原生流畅预览')
            else:
                gpu_lbl.config(text='')
        except Exception:
            pass

    def _native_hide_send():
        _rt = state.get('_native_rt')
        if not _rt:
            return
        if _rt.get('shown') or _rt.get('images'):
            _native_send({'cmd': 'hide'})
        _rt['shown'] = False
        _rt['images'] = None
        _rt['playing'] = None

    # ---- v1.3.37: 静态卡片高清覆盖层（三态 / 多机型静止网格）
    # Tk 的 PhotoImage 在 Retina 上只能 1 图素 = 1pt，被系统最近邻放大 2× 后画面发虚。
    # 这里把静态卡片再用 ThumbRenderer 以 2× 分辨率渲染成 PNG，交给原生库（dylib）用
    # CALayer 1:1 像素直接贴到主窗口预览区上；播放动画/放大预览/滚动时自动撤下。
    _SC2X_DIR = os.path.expanduser('~/Library/Caches/WallpaperSimulator/static2x')

    def _pkg_sig():
        try:
            _st = os.stat(state.get('pkg_path') or '')
            return '%s:%d:%d' % (state.get('pkg_path'), getattr(_st, 'st_mtime_ns', 0), getattr(_st, 'st_size', 0))
        except Exception:
            return str(state.get('pkg_path'))

    def _static2x_path(parts):
        try:
            _h = hashlib.sha1(('|'.join(str(_p) for _p in parts)).encode('utf-8')).hexdigest()[:20]
            return os.path.join(_SC2X_DIR, 's_%s.png' % _h)
        except Exception:
            return None

    def _render_static2x(pkg, dev, bw, bh, anchor, with_ui, orient, TH, st_name, gkey):
        """用 2× 分辨率渲染一张静止卡片图，存 PNG 供原生覆盖层 1:1 显示；返回 (path, PIL.Image) 或 None。"""
        try:
            _k2 = tuple(gkey) + ('2x',)
            r2 = triple_rends.get(_k2)
            if r2 is None:
                r2 = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, int(TH) * 2)
                triple_rends[_k2] = r2
            im2 = r2.render(st_name, 0.0)
            if im2 is None:
                return None
            pth = _static2x_path([_pkg_sig(), gkey[0], int(TH), bw, bh, anchor, bool(with_ui), orient, st_name])
            if not pth:
                return None
            try:
                os.makedirs(_SC2X_DIR, exist_ok=True)
                im2.save(pth)
            except Exception:
                return None
            return pth, im2
        except Exception:
            try:
                _native_log('静态 2x 渲染失败: ' + __import__('traceback').format_exc().splitlines()[-1])
            except Exception:
                pass
            return None

    def _native_images_can_show():
        if not _native_available():
            return False
        if state.get('zoom') is not None or state.get('playing'):
            return False
        if state.get('orient', 'portrait') != 'portrait':
            return False
        _pkg = state.get('parsed')
        if not (isinstance(_pkg, dict) and _pkg.get('_v2') and state.get('states')):
            return False
        return True

    def _native_show_images(cells_list):
        """把当前静态卡片（cells 里带 img2x 路径的）交给原生透明覆盖层高清显示。"""
        try:
            if not cells_list or not _native_images_can_show():
                _native_hide_send()
                return False
            items = []
            for c in cells_list:
                p = c.get('img2x')
                lbl = c.get('lbl')
                if not p or lbl is None or not os.path.isfile(p):
                    continue
                try:
                    x = int(lbl.winfo_rootx()); y = int(lbl.winfo_rooty())
                    w = int(lbl.winfo_width()); h = int(lbl.winfo_height())
                except Exception:
                    continue
                if w < 8 or h < 8:
                    continue
                items.append({'path': p, 'x': x, 'y': y, 'w': w, 'h': h})
            if not items:
                _native_hide_send()
                return False
            geom = _native_geom()
            if geom is None:
                _native_hide_send()
                return False
            if _native_ensure_proc() is None:
                return False
            _rt = state.setdefault('_native_rt', {})
            # 仅进程内嵌入版（dylib）支持把 CALayer 贴进主窗口；旧独立 helper 浮窗模式不做覆盖
            if _rt.get('lib') is None:
                return False
            if not _native_send({'cmd': 'images', 'frame': geom, 'items': items}):
                return False
            _rt['images'] = len(items)
            _rt['geom'] = dict(geom)
            if os.environ.get('WALLSIM_DEBUG_IMAGES'):
                try:
                    with open('/tmp/wallsim_images_debug.log', 'a', encoding='utf-8') as _df:
                        _df.write('IMAGES %r\n' % (items,))
                except Exception:
                    pass
            _rt['shown'] = False
            return True
        except Exception as _e:
            try:
                _native_log('静态高清覆盖层失败: %r' % (_e,))
            except Exception:
                pass
            return False

    def _native_images_resync():
        """滚动/缩放窗口后按卡片控件新位置重贴一次高清覆盖层（若之前正处于覆盖显示中）。"""
        _rt = state.get('_native_rt')
        if not _rt or not _rt.get('images'):
            return
        if state.get('zoom') is not None or state.get('playing') or not cells:
            return
        try:
            _native_show_images(cells)
        except Exception:
            pass

    def _native_resync_any():
        """v1.3.37: 先尝试原生 CA 场景；不行（三态/多机型静止网格）就用 2× 静态覆盖层。"""
        ok = False
        try:
            ok = _native_sync()
        except Exception:
            ok = False
        if not ok and not state.get('playing') and state.get('zoom') is None and cells:
            try:
                _native_show_images(cells)
            except Exception:
                pass

    def _native_images_suspend():
        """滚动 / 改窗口尺寸时先撤下静态覆盖层（卡片位置已变），停稳后再按新位置重贴。"""
        _rt = state.get('_native_rt')
        if not _rt:
            return
        _id = _rt.pop('images_resync_after', None)
        if _id:
            try:
                root.after_cancel(_id)
            except Exception:
                pass
        if _rt.get('images'):
            _native_hide_send()

        def _do():
            _rt2 = state.get('_native_rt') or {}
            _rt2.pop('images_resync_after', None)
            try:
                if cells and not state.get('playing') and state.get('zoom') is None:
                    _native_show_images(cells)
            except Exception:
                pass
        try:
            _rt['images_resync_after'] = root.after(220, _do)
        except Exception:
            pass

    def _native_sync(force=False):
        """把当前单机型预览同步给原生覆盖窗口；返回 True 表示原生预览正在显示。"""
        _rt = state.setdefault('_native_rt', {})
        if not _native_can_show():
            _native_hide_send()
            return False
        _pkg = state['parsed']
        _pkg_path = state.get('pkg_path')
        try:
            _bw = max(1, int(float(bw_var.get())))
            _bh = max(1, int(float(bh_var.get())))
        except Exception:
            _bw, _bh = 402, 874
        _anchor = anchor_var.get()
        _sname = state_var.get()
        _sel = [i for i, v in enumerate(dev_vars) if v.get()]
        if len(_sel) != 1:
            _native_hide_send()
            return False
        _di = _sel[0]
        _dev = effective_device(DEVICES[_di], 'portrait')
        _sig = (_di, DEVICES[_di][0], _dev[1], _dev[2], _bw, _bh, _anchor, _sname, _pkg_path)
        if _rt.get('failed_sig') == _sig:
            _native_hide_send()
            _native_set_status('fallback')
            return False
        try:
            _scene_path, _meta = _native_scene_for(_pkg, _pkg_path, _di, _dev, _sname, _anchor)
        except Exception as _e:
            import traceback as _tb
            _rt['failed_sig'] = _sig
            _native_log('原生场景导出失败，回退 Python 预览: %r\n%s' % (_e, _tb.format_exc()))
            _native_hide_send()
            _native_set_status('fallback')
            return False
        _rt.pop('failed_sig', None)
        _proc = _native_ensure_proc()
        if _proc is None:
            _native_set_status('')
            return False
        _geom = _native_geom()
        if _geom is None:
            _native_hide_send()
            return False
        _show_ui = bool(ui_var.get())
        _playing = bool(state.get('playing'))
        _per = float(_meta.get('period') or 0.0)
        _can_anim = _per > 0.02
        _want_play = _playing and _can_anim
        _skey = _meta.get('_cache_key') or _scene_path
        _scene_changed = (_rt.get('scene_path') != _scene_path or _rt.get('scene_key') != _skey)
        _t = _native_current_time(_per)
        if _scene_changed and not _playing:
            _t = 0.0
        _title = _dev[0]
        _spec = _native_spec_text(_dev, _bw, _bh)
        if _scene_changed or not _rt.get('shown'):
            _cmd = {'cmd': 'show', 'frame': _geom, 'title': _title, 'spec': _spec,
                    'scene': _scene_path, 'show_ui': _show_ui,
                    'playing': _want_play, 'time': float(_t)}
            if not _native_send(_cmd):
                return False
            _rt.update(shown=True, images=None, scene_path=_scene_path, scene_key=_skey,
                       scene_meta=_meta, geom=dict(_geom), ui=_show_ui,
                       playing=_want_play, title=_title, spec=_spec, t=float(_t))
            _native_set_status('active')
            return True
        # 同一个场景已经显示：只发增量命令，播放期间不去打断根图层时钟
        if _geom != _rt.get('geom'):
            if not _native_send({'cmd': 'frame', 'frame': _geom}):
                return False
            _rt['geom'] = dict(_geom)
        if _show_ui != _rt.get('ui'):
            if not _native_send({'cmd': 'show_ui', 'show_ui': _show_ui}):
                return False
            _rt['ui'] = _show_ui
        if bool(_rt.get('playing')) != _want_play or force:
            _cmd_t = float(_t) if _want_play else float(_t)
            if not _native_send({'cmd': 'play', 'playing': _want_play, 'time': _cmd_t}):
                return False
            _rt['playing'] = _want_play
            _rt['t'] = float(_t)
        if _title != _rt.get('title') or _spec != _rt.get('spec'):
            if not _native_send({'cmd': 'show', 'frame': _geom, 'title': _title, 'spec': _spec,
                                 'scene': _scene_path, 'show_ui': _show_ui,
                                 'playing': _want_play, 'time': float(_t)}):
                return False
            _rt.update(title=_title, spec=_spec, geom=dict(_geom), ui=_show_ui,
                       playing=_want_play, t=float(_t))
        _native_set_status('active')
        return True

    def _native_update_frame():
        _rt = state.get('_native_rt')
        if not _rt or not (_rt.get('shown') or _rt.get('images')) or not _native_proc_alive():
            return
        _geom = _native_geom()
        if _geom is None or _geom == _rt.get('geom'):
            return
        if _native_send({'cmd': 'frame', 'frame': _geom}):
            _rt['geom'] = dict(_geom)

    def _native_schedule_frame():
        _rt = state.get('_native_rt')
        if not _rt or not (_rt.get('shown') or _rt.get('images')):
            return
        if _rt.get('frame_after'):
            return
        def _do():
            _rt2 = state.get('_native_rt')
            if _rt2:
                _rt2['frame_after'] = None
            _native_update_frame()
        try:
            _rt['frame_after'] = root.after(16, _do)
        except Exception:
            pass

    # ------------------------------------------------------------ 单机型放大预览
    ZOOM_MAX = 3.0
    ZBAR_BG = '#161922'
    zoom_overlay = tk.Frame(right, bg=BG)
    zoom_top = tk.Frame(zoom_overlay, bg=ZBAR_BG, height=52)
    zoom_top.pack(side='top', fill='x')
    zoom_top.pack_propagate(False)
    zoom_title = tk.Label(zoom_top, text='', bg=ZBAR_BG, fg=FG, font=(_UI_FONT, _us(12), 'bold'))
    zoom_title.pack(side='left', padx=(16, 10))
    zoom_spec = tk.Label(zoom_top, text='', bg=ZBAR_BG, fg='#7fc79a', font=(_UI_FONT, _us(9)))
    zoom_spec.pack(side='left')
    zoom_close_btn = RoundButton(zoom_top, text='× 退出放大 (Esc)', command=lambda: close_zoom(),
                                 height=30, radius=11, bg=ZBAR_BG)
    zoom_close_btn.pack(side='right', padx=10, pady=11)
    zoom_hint = tk.Label(zoom_overlay, text='', bg=ZBAR_BG, fg=SUB, font=(_UI_FONT, _us(9)))
    zoom_hint.pack(side='bottom', fill='x', ipady=5)
    zoom_canvas = tk.Canvas(zoom_overlay, bg=BG, highlightthickness=0, bd=0)
    zoom_canvas.pack(side='top', fill='both', expand=True)

    def _zoom_fit(z, vw, vh):
        """1× 时设备图在放大画布里的显示尺寸与中心坐标。"""
        tw, th0 = max(1, z['tw']), max(1, z['TH'])
        avail_w = max(40.0, vw - 48.0)
        avail_h = max(40.0, vh - 24.0)
        fh = min(avail_h, avail_w * th0 / float(tw))
        fw = fh * tw / float(th0)
        return fw, fh, vw / 2.0, vh / 2.0

    def _zoom_clamp(z, vw, vh):
        fw, fh, _cx, _cy = _zoom_fit(z, vw, vh)
        s = z['scale']
        mx = max(0.0, (fw * s - vw) / 2.0)
        my = max(0.0, (fh * s - vh) / 2.0)
        z['ox'] = max(-mx, min(mx, z['ox']))
        z['oy'] = max(-my, min(my, z['oy']))

    def _zoom_update_hint(z):
        try:
            txt = '缩放 %.2f×   ·   滚轮 / 触控板滑动缩放 · 按住拖动平移 · 双击复位 · Esc 退出' % z['scale']
            if z.get('_hint_txt') != txt:
                z['_hint_txt'] = txt
                zoom_hint.config(text=txt)
        except Exception:
            pass

    def _zdump_zoom():
        z = state.get('zoom')
        if z is None:
            return 'None'
        return 'on scale=%.2f ox=%.1f oy=%.1f tw=%d TH=%d kind=%s dev=%s' % (
            z['scale'], z['ox'], z['oy'], z['tw'], z['TH'], z['kind'], z['dev'][0])

    def _zoom_draw(high_quality=True):
        """把当前缩放/平移状态画到放大画布。
        high_quality=False 时用 BOX/BILINEAR 快速重采样（缩放、拖动交互中的过渡帧），
        松手后再用 LANCZOS 补一帧高质量图，避免交互时每一帧都做高开销重采样导致卡顿。
        v1.3.31 Mac 补充：画布背景色与原来 view 背景一致，直接只把手机可见区域贴成
        一个 bbox 大小的 PhotoImage（不再每帧创建/上传 980×873 整张黑底 view），
        Tk 每帧绘制的像素少 ~2.5 倍；播放期帧率从 ~31fps 提到接近 60fps。"""
        _zt0 = time.monotonic()
        z = state.get('zoom')
        if z is None:
            return
        master = z.get('master')
        if master is None:
            return
        vw = zoom_canvas.winfo_width()
        vh = zoom_canvas.winfo_height()
        if vw < 8 or vh < 8:
            return
        _zoom_clamp(z, vw, vh)
        fw, fh, cfx, cfy = _zoom_fit(z, vw, vh)
        s = z['scale']
        dw, dh = fw * s, fh * s
        dx = cfx + z['ox'] - dw / 2.0
        dy = cfy + z['oy'] - dh / 2.0
        ix0 = max(0, int(math.floor(dx)))
        iy0 = max(0, int(math.floor(dy)))
        ix1 = min(vw, int(math.ceil(dx + dw)))
        iy1 = min(vh, int(math.ceil(dy + dh)))
        piece = None
        if ix1 > ix0 and iy1 > iy0:
            mw, mh = master.size
            kx = mw / float(dw)
            ky = mh / float(dh)
            bx0 = max(0.0, (ix0 - dx) * kx)
            by0 = max(0.0, (iy0 - dy) * ky)
            bx1 = min(float(mw), (ix1 - dx) * kx)
            by1 = min(float(mh), (iy1 - dy) * ky)
            if bx1 - bx0 > 0.01 and by1 - by0 > 0.01:
                tw_v, th_v = ix1 - ix0, iy1 - iy0
                shrink = (bx1 - bx0) >= tw_v and (by1 - by0) >= th_v
                if high_quality:
                    rs = Image.LANCZOS if shrink else Image.BILINEAR
                else:
                    rs = Image.BOX if shrink else Image.BILINEAR
                piece = master.resize((tw_v, th_v), rs, box=(bx0, by0, bx1, by1))
        try:
            z['vw'], z['vh'] = vw, vh
            ph = z.get('photo')
            if piece is None:
                if z.get('img_id') is not None:
                    zoom_canvas.itemconfigure(z['img_id'], image='')
                    z['photo'] = None
            elif (ph is not None and z.get('img_id') is not None
                  and ph.width() == piece.width and ph.height() == piece.height):
                ph.paste(piece)
                zoom_canvas.coords(z['img_id'], ix0, iy0)
            else:
                ph = ImageTk.PhotoImage(piece)
                z['photo'] = ph
                if z.get('img_id') is not None:
                    zoom_canvas.itemconfigure(z['img_id'], image=ph)
                    zoom_canvas.coords(z['img_id'], ix0, iy0)
                else:
                    z['img_id'] = zoom_canvas.create_image(ix0, iy0, anchor='nw', image=ph)
        except Exception:
            pass
        z['_last_ms'] = (time.monotonic() - _zt0) * 1000.0
        if high_quality:
            z['_last_hq_ms'] = z['_last_ms']
        else:
            z['_last_fast_ms'] = z['_last_ms']

    def _zoom_redraw():
        _zoom_draw(True)

    def _zoom_cancel_timers(z):
        if z is None:
            return
        for key in ('_rpend_id', '_hq_after'):
            tid = z.pop(key, None)
            if tid is not None:
                try:
                    root.after_cancel(tid)
                except Exception:
                    pass
        z['_rpend'] = False

    def _zoom_schedule_redraw(fast=True):
        """交互期间节流重绘：约每 16ms 最多画一帧（快速算法），停手约 0.18s 后补一帧高质量重绘。
        触控板一次滑动会连续发很多事件，只取最新状态画一帧，避免事件排队越积越卡。"""
        z = state.get('zoom')
        if z is None:
            return
        hq = z.pop('_hq_after', None)
        if hq is not None:
            try:
                root.after_cancel(hq)
            except Exception:
                pass
        if z.get('_rpend'):
            if fast:
                z['_rpend_fast'] = True
            return
        z['_rpend'] = True
        z['_rpend_fast'] = bool(fast)

        def _frame():
            zz = state.get('zoom')
            if zz is not z:
                return
            zz['_rpend'] = False
            zz['_rpend_id'] = None
            _zoom_draw(high_quality=not zz.get('_rpend_fast'))

            def _hq():
                zz2 = state.get('zoom')
                if zz2 is not z:
                    return
                zz2['_hq_after'] = None
                if zz2.get('_rpend'):
                    return
                _zoom_draw(True)
            try:
                zz['_hq_after'] = root.after(180, _hq)
            except Exception:
                pass

        try:
            # 按上一帧耗时自适应节流：目标约 60fps，上一帧越慢就少等一会，避免事件堆积
            delay = 16
            _lf = z.get('_last_fast_ms', 0.0)
            if _lf:
                delay = int(round(max(1.0, 16.0 - min(_lf, 15.0))))
            z['_rpend_id'] = root.after(delay, _frame)
        except Exception:
            z['_rpend_id'] = None
            _frame()

    def _zoom_master_th(z, vw, vh):
        """放大主人图（高清渲染）的目标高度：约 1× 显示高度的 2.4 倍，并限制总量避免拖慢。"""
        _fw, fh, _cx, _cy = _zoom_fit(z, vw, vh)
        th0 = int(round(fh * 2.4))
        th0 = max(960, min(2400, th0))
        tw0 = max(1, int(round(z['dev'][1] * th0 / float(z['dev'][2]))))
        if tw0 * th0 > 3600000:
            k = math.sqrt(3600000.0 / float(tw0 * th0))
            th0 = max(480, int(th0 * k))
            tw0 = max(1, int(round(z['dev'][1] * th0 / float(z['dev'][2]))))
        return tw0, th0

    def _zoom_make_pkg_rend(z, pkg, rkey, bw, bh, anchor, with_ui):
        """建一个高清（约 2.4 倍）渲染器；高负载时回退 CPU。"""
        old = z.get('rend')
        if old is not None and hasattr(old, 'close'):
            try:
                old.close()
            except Exception:
                pass
        z['rend'] = None
        oldl = z.get('live_rend')
        if oldl is not None and hasattr(oldl, 'close'):
            try:
                oldl.close()
            except Exception:
                pass
        z['live_rend'] = None
        z['live_TH'] = None
        dev = z['dev']
        th0 = z['TH']
        rend = None
        if state.get('gpu_available') is None:
            try:
                state['gpu_available'] = gpu_info() is not None
            except Exception:
                state['gpu_available'] = False
        if state.get('gpu_available') and not pkg.get('use_cpu'):
            try:
                rend = GpuThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, th0, prefer_orig=True)
                z['rend_gpu'] = True
            except Exception:
                state['gpu_available'] = False
                rend = None
        if rend is None:
            rend = ThumbRenderer(pkg, dev, bw, bh, anchor, with_ui, th0, prefer_orig=True)
            z['rend_gpu'] = False
        z['rend'] = rend
        z['rkey'] = rkey
        z['bw'], z['bh'], z['anchor'], z['with_ui'] = bw, bh, anchor, with_ui
        z['tw'] = rend.tw
        z['TH'] = rend.TH
        # v1.3.31: CPU 富渲染包在放大预览播放时按实际显示高度自适应标定快渲染器；
        # 便宜的包接近 1:1 清晰播放，昂贵的包仍保留低分辨率保流畅。
        try:
            _zw = max(400, zoom_canvas.winfo_width())
            _zh = max(400, zoom_canvas.winfo_height())
            _fw, _fh, _cfx, _cfy = _zoom_fit(z, _zw, _zh)
            if hasattr(rend, 'set_fit_live_th'):
                rend.set_fit_live_th(_fh)
            z['live_rend'] = getattr(rend, 'live_rend', None)
            z['live_TH'] = getattr(rend, 'live_TH', None)
        except Exception:
            pass

    def _zoom_apply_state(name):
        z = state.get('zoom')
        if z is None:
            return
        z['state_name'] = name
        if z.get('kind') == 'pkg' and z.get('rend') is not None:
            try:
                z['master'] = z['rend'].render(name, 0.0)
                _zoom_redraw()
            except Exception:
                pass

    def close_zoom(silent=False):
        nonlocal win_id
        z = state.get('zoom')
        if z is None:
            return
        state['zoom'] = None
        _zoom_cancel_timers(z)
        try:
            try:
                zoom_canvas.delete('all')
            except Exception:
                pass
            zoom_overlay.place_forget()
            try:
                # macOS Tk 9 下 place_forget 后下层画布不重绘：
                # 不再 cv.pack_forget()/pack() 拆整块布局（界面白屏一闪的来源），
                # 只重建画布里的内层窗口 item 来强制立即重绘。
                cv.delete(win_id)
                _cw = max(1, cv.winfo_width())
                win_id = cv.create_window((0, 0), window=inner, anchor='nw', width=_cw)
                cv.update_idletasks()
                on_conf()
            except Exception:
                pass
        except Exception:
            if os.environ.get('WALLSIM_MAC_TEST_ZOOM_LOG'):
                import traceback
                traceback.print_exc()
        rend = z.get('rend')
        if rend is not None and hasattr(rend, 'close'):
            try:
                rend.close()
            except Exception:
                pass
        z['rend'] = None
        _lz = z.get('live_rend')
        if _lz is not None and hasattr(_lz, 'close'):
            try:
                _lz.close()
            except Exception:
                pass
        z['live_rend'] = None
        z['master'] = None
        z['photo'] = None
        if not silent and state.pop('_zoom_state_dirty', False):
            refresh()
        else:
            try:
                root.after(10, _restore_full_frames)
            except Exception:
                pass
            if not silent:
                try:
                    root.after(20, _native_resync_any)
                except Exception:
                    pass

    def enter_zoom(di, dev, spec_txt, st_override=None):
        if state.get('zoom') is not None:
            close_zoom(silent=True)
        try:
            _native_hide_send()
        except Exception:
            pass
        src = get_src()
        if src is None:
            return
        kind = 'pkg' if (state.get('parsed') is not None and state.get('states')) else 'img'
        try:
            bw = max(1, int(float(bw_var.get())))
            bh = max(1, int(float(bh_var.get())))
        except Exception:
            bw, bh = 402, 874
        sname = state_var.get()
        if st_override:
            sname = st_override
        elif sname not in ('Locked', 'Unlock', 'Sleep', TRANS_STATE):
            sname = 'Locked'
        z = dict(di=di, dev=dev, spec=spec_txt, kind=kind, bw=bw, bh=bh,
                 anchor=anchor_var.get(), with_ui=bool(ui_var.get()),
                 scale=1.0, ox=0.0, oy=0.0, master=None, rend=None, rend_gpu=False,
                 tw=max(1, int(dev[1])), TH=max(1, int(dev[2])), photo=None, img_id=None, vw=0, vh=0,
                 state_name=sname, t=0.0, rkey=None, _drag=None, _tp_acc=0.0,
                 _rpend=False, _rpend_fast=False, _rpend_id=None, _hq_after=None, _last_ms=0.0,
                 _stats=[0, 0.0, 0.0])
        state['zoom'] = z
        if sname == TRANS_STATE:
            _zt_add = '  ·  ' + TRANS_STATE + ' · 上滑解锁/全天候'
        elif st_override:
            _zt_add = '  ·  %s · %s' % (sname, STATE_CN.get(sname, ''))
        else:
            _zt_add = ''
        zoom_title.config(text='🔍 ' + dev[0] + _zt_add)
        zoom_spec.config(text=spec_txt)
        zoom_overlay.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        zoom_overlay.lift()
        try:
            zoom_overlay.update_idletasks()
        except Exception:
            pass
        vw = zoom_canvas.winfo_width()
        vh = zoom_canvas.winfo_height()
        if vw < 40 or vh < 40:
            vw = max(320, right.winfo_width())
            vh = max(320, right.winfo_height() - 90)
        tw0, th0 = _zoom_master_th(z, vw, vh)
        z['tw'], z['TH'] = tw0, th0
        try:
            if kind == 'pkg':
                _zoom_make_pkg_rend(z, state['parsed'],
                                    (bw, bh, z['anchor'], z['with_ui'], state.get('orient', 'portrait')),
                                    bw, bh, z['anchor'], z['with_ui'])
                z['master'] = z['rend'].render(sname, 0.0)
            else:
                _zsrc = state['states'][sname] if st_override else src
                z['master'] = _fast_thumb(_zsrc, bw, bh, dev, z['anchor'], z['with_ui'], th0)
        except Exception:
            if os.environ.get('WALLSIM_MAC_TEST_ZOOM_LOG'):
                import traceback
                traceback.print_exc()
            close_zoom(silent=True)
            return
        _zoom_update_hint(z)
        _zoom_redraw()
        try:
            if vw != zoom_canvas.winfo_width() or vh != zoom_canvas.winfo_height():
                root.after(30, _zoom_redraw)
        except Exception:
            pass

    def _zoom_cell_down(e, di, dev, spec_txt, st=None):
        state['_cell_press'] = (time.monotonic(), e.x_root, e.y_root, di, dev, spec_txt, st)

    def _zoom_cell_up(e):
        p = state.pop('_cell_press', None)
        if not p:
            return
        t0, xr, yr, di, dev, spec_txt, st = p
        if time.monotonic() - t0 <= 0.45 and abs(e.x_root - xr) <= 5 and abs(e.y_root - yr) <= 5:
            enter_zoom(di, dev, spec_txt, st)

    def _zoom_scale_to(mx, my, new):
        """把缩放改到 new，并保持光标下的画面点 (mx, my) 不动。"""
        z = state.get('zoom')
        if z is None:
            return
        vw = zoom_canvas.winfo_width()
        vh = zoom_canvas.winfo_height()
        if vw < 8 or vh < 8:
            return
        old = z['scale']
        if new < 1.0:
            new = 1.0
        elif new > ZOOM_MAX:
            new = ZOOM_MAX
        if abs(new - old) < 1e-4:
            return
        fw, fh, cfx, cfy = _zoom_fit(z, vw, vh)
        dx0 = cfx + z['ox'] - fw * old / 2.0
        dy0 = cfy + z['oy'] - fh * old / 2.0
        u = (mx - dx0) / max(1e-6, fw * old)
        v = (my - dy0) / max(1e-6, fh * old)
        z['scale'] = new
        if new <= 1.0001:
            z['scale'] = 1.0
            z['ox'] = 0.0
            z['oy'] = 0.0
        else:
            dx1 = mx - u * fw * new
            dy1 = my - v * fh * new
            z['ox'] = dx1 - (cfx - fw * new / 2.0)
            z['oy'] = dy1 - (cfy - fh * new / 2.0)
        _zoom_clamp(z, vw, vh)
        _zoom_update_hint(z)
        _zoom_schedule_redraw(True)

    def _zoom_scale_apply(mx, my, steps):
        z = state.get('zoom')
        if z is None or not steps:
            return
        _zoom_scale_to(mx, my, z['scale'] * (1.18 ** steps))

    def _zoom_reset(e=None):
        z = state.get('zoom')
        if z is None:
            return 'break'
        z['scale'] = 1.0
        z['ox'] = 0.0
        z['oy'] = 0.0
        z['_drag'] = None
        _zoom_cancel_timers(z)
        _zoom_update_hint(z)
        _zoom_redraw()
        return 'break'

    def _zoom_on_wheel(e):
        if state.get('zoom') is None:
            return
        units = _wheel_scroll_units(getattr(e, 'delta', 0), 1)
        if units:
            _zoom_scale_apply(e.x, e.y, -units)
        return 'break'

    ZOOM_PER_PX = 0.0025   # 触控板连续滚动：每 1px 滚动量对应的指数缩放系数（约 440px 覆盖 1×→3×）

    def _zoom_on_touchpad(e):
        z = state.get('zoom')
        if z is None:
            return 'break'
        try:
            _dx, dy = _touchpad_dx_dy(getattr(e, 'delta', 0))
        except Exception:
            dy = 0
        if not dy:
            return 'break'
        vw = zoom_canvas.winfo_width()
        vh = zoom_canvas.winfo_height()
        if vw < 8 or vh < 8:
            return 'break'
        try:
            mx = float(e.x)
            my = float(e.y)
            if not (0 <= mx <= vw and 0 <= my <= vh):
                mx, my = vw / 2.0, vh / 2.0
        except Exception:
            mx, my = vw / 2.0, vh / 2.0
        # 连续缩放：每次滚动事件都按滚动量成比例更新缩放（不设 150px 的累积阈值，
        # 慢速滑动也有即时、跟手的反馈；重绘由 _zoom_schedule_redraw 节流到约 60fps）。
        new = z['scale'] * math.exp(dy * ZOOM_PER_PX)
        if new < 1.0:
            new = 1.0
        elif new > ZOOM_MAX:
            new = ZOOM_MAX
        _zoom_scale_to(mx, my, new)
        return 'break'

    def _zoom_on_press(e):
        z = state.get('zoom')
        if z is None:
            return
        z['_drag'] = [e.x_root, e.y_root, z['ox'], z['oy']]

    def _zoom_on_drag(e):
        z = state.get('zoom')
        if z is None:
            return
        d = z.get('_drag')
        if not d:
            return
        z['ox'] = d[2] + (e.x_root - d[0])
        z['oy'] = d[3] + (e.y_root - d[1])
        _zoom_clamp(z, zoom_canvas.winfo_width(), zoom_canvas.winfo_height())
        _zoom_schedule_redraw(True)

    def _zoom_on_release(e):
        z = state.get('zoom')
        if z is not None:
            z['_drag'] = None

    def _zoom_on_configure(e=None):
        if state.get('zoom') is not None:
            _zoom_schedule_redraw(True)

    def _on_escape(e=None):
        if state.get('zoom') is not None:
            close_zoom()
            return 'break'

    zoom_canvas.bind('<MouseWheel>', _zoom_on_wheel)
    try:
        zoom_canvas.bind('<TouchpadScroll>', _zoom_on_touchpad)
    except Exception:
        pass
    zoom_canvas.bind('<ButtonPress-1>', _zoom_on_press)
    zoom_canvas.bind('<B1-Motion>', _zoom_on_drag)
    zoom_canvas.bind('<ButtonRelease-1>', _zoom_on_release)
    zoom_canvas.bind('<Double-Button-1>', _zoom_reset)
    zoom_canvas.bind('<Configure>', _zoom_on_configure)
    root.bind('<Escape>', _on_escape, add='+')

    def get_src(resolve=False):
        src = state.get('src')
        if isinstance(src, LazyStateFrames):
            if not resolve:
                return src
            nm = state.get('cur_state') or 'Locked'
            if nm not in LazyStateFrames.STATE_NAMES:
                nm = 'Locked'
            return src[nm]
        return src

    # v10: 卡片文字字体（用真实像素宽度排版；保留引用，避免 Tk 命名字体被垃圾回收）
    f_name = tkfont.Font(root=root, family=_UI_FONT, size=_us(10), weight='bold')
    f_spec = tkfont.Font(root=root, family=_UI_FONT, size=_us(8))

    def refresh():
        nonlocal placeholder
        if state.get('zoom') is not None:
            close_zoom(silent=True)
        state.pop('_zoom_state_dirty', None)
        for w in inner.winfo_children():
            w.destroy()
        _closed_r = set()
        for c in cells:
            r = c.get('rend')
            if r is not None and id(r) not in _closed_r and hasattr(r, 'close'):
                _closed_r.add(id(r))
                try:
                    r.close()
                except Exception:
                    pass
        triple_rends.clear()
        for _lr in list(live_rends.values()):
            try:
                if hasattr(_lr, 'close'):
                    _lr.close()
            except Exception:
                pass
        live_rends.clear()
        photo_refs.clear()
        cells.clear()
        src = get_src()
        if src is None:
            _native_hide_send()
            _native_set_status('')
            tk.Label(inner, text='把 .tendies / .tendiex 或预览图拖进窗口，或在左侧点击打开',
                     bg=BG, fg=SUB, font=(_UI_FONT, _us(12))).pack(pady=80)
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
            tk.Label(inner, text='没有勾选机型', bg=BG, fg=SUB, font=(_UI_FONT, _us(11))).pack(pady=60)
            return

        # 「三态」：初始/暂停用载入壁纸包时已缓存的三帧做缩略展示；点播放后由 _tick_play 三列同时间轴动态渲染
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
                # 三列并排宽度不能超出预览区；只看一个机型时尽量放大（上限 680）
                th_w = (avail - PADX * 2 - GAPX * 2 - 6) * H / (3.0 * W)
                th_cap = 680 if single_dev else 300
                TH = int(max(140, min(th_cap, th_w)))
                tw = round(W * TH / H)
                sc_ = max(W / bw, H / bh)
                l1 = '%d×%dpt @%dx' % (W, H, dev[3])
                l2 = '缩放 %.1f%%' % (sc_ * 100)
                crop_v_ = (1 - H / (bh * sc_)) * 100
                crop_h_ = (1 - W / (bw * sc_)) * 100
                if crop_v_ > 0.05:
                    l2 += '  上下裁 %.1f%%' % crop_v_
                if crop_h_ > 0.05:
                    l2 += '  左右裁 %.1f%%' % crop_h_
                spec_txt = l1 + '   ' + l2
                tw3 = tw * 3 + GAPX * 2
                txt_w = max(f_name.measure(dev[0]), f_spec.measure(l1), f_spec.measure(l2))
                item_w = int(max(tw3, txt_w)) + PADX * 2
                if rowf is None or (row_w > 0 and row_w + item_w > avail):
                    rowf = tk.Frame(inner, bg=BG)
                    rowf.pack(anchor='n', pady=PADY)
                    row_w = 0
                row_w += item_w
                grp = tk.Frame(rowf, bg=BG)
                grp.pack(side='left', padx=PADX)
                _gw = max(120, int(min(avail - PADX * 2, max(tw3, txt_w) + 8)))
                tk.Label(grp, text=dev[0], bg=BG, fg=FG, font=f_name,
                         wraplength=_gw, justify='center').pack()
                tk.Label(grp, text=l1, bg=BG, fg='#7fc79a', font=f_spec,
                         wraplength=_gw, justify='center').pack(pady=(1, 0))
                tk.Label(grp, text=l2, bg=BG, fg='#7fc79a', font=f_spec,
                         wraplength=_gw, justify='center').pack(pady=(0, 5))
                cols_f = tk.Frame(grp, bg=BG)
                cols_f.pack()
                for ci, st in enumerate(STATE_ORDER):
                    col = tk.Frame(cols_f, bg=BG)
                    col.pack(side='left', padx=(0 if ci == 0 else GAPX, 0))
                    st_lbl = tk.Label(col, text='%s · %s' % (st, STATE_CN[st]), bg=BG, fg=SUB,
                                      font=(_UI_FONT, _us(9), 'bold'))
                    st_lbl.pack(pady=(0, 3))
                    # 静止三态也必须按“背景→日期/大时钟→Floating 人物→前景”的景深顺序合成，
                    # 不能再用无 UI 的缓存帧 + 在最上层盖 UI（那样时钟不会被人物遮住）。
                    _gkey = (di, TH, bw, bh, anchor_var.get(), ui_var.get(), orient)
                    rend = triple_rends.get(_gkey)
                    if rend is None:
                        rend = ThumbRenderer(state['parsed'], dev, bw, bh, anchor_var.get(),
                                             ui_var.get(), TH)
                        triple_rends[_gkey] = rend
                    # v1.3.37: 静止三态用 2× 分辨率渲染（PNG 交给原生覆盖层 1:1 像素显示），
                    # Tk 标签里放 1× 缩略兜底；这样 Retina 上不再是 1× 放大后的发虚画面。
                    _img2x = None
                    _r2 = _render_static2x(state['parsed'], dev, bw, bh, anchor_var.get(),
                                           bool(ui_var.get()), orient, TH, st, _gkey)
                    if _r2 is not None:
                        _img2x, _im2 = _r2
                        try:
                            disp = _im2.resize((tw, TH), Image.LANCZOS)
                        except Exception:
                            disp = rend.render(st, 0.0)
                    else:
                        disp = rend.render(st, 0.0)
                    ph = ImageTk.PhotoImage(disp)
                    photo_refs.append(ph)
                    lbl = tk.Label(col, image=ph, bg=BG, bd=0)
                    lbl.pack()
                    cells.append(dict(di=di, dev=dev, spec=spec_txt, lbl=lbl, TH=TH, ph=ph,
                                      tw=tw, bw=bw, bh=bh, anchor=anchor_var.get(),
                                      with_ui=bool(ui_var.get()), orient=orient,
                                      tstate=st, rend=rend, img2x=_img2x, img2x_state=st,
                                      rkey=(st, bw, bh, anchor_var.get(), ui_var.get(), orient)))
                    st_spec = spec_txt + ' · ' + st
                    for w in (col, st_lbl, lbl):
                        try:
                            w.configure(cursor='hand2')
                        except Exception:
                            pass
                        w.bind('<ButtonPress-1>',
                               lambda e, i=di, d=dev, s_=st_spec, t_=st: _zoom_cell_down(e, i, d, s_, t_))
                        w.bind('<ButtonRelease-1>', _zoom_cell_up)
            inner.update_idletasks()
            on_conf()
            _native_hide_send()
            _native_set_status('')
            if state.get('playing'):
                _aid_t = state.pop('after_id', None)
                if _aid_t:
                    try:
                        root.after_cancel(_aid_t)
                    except Exception:
                        pass
                try:
                    root.after(1, _tick_play)
                except Exception:
                    pass
            else:
                # 静止三态：2× 静态图交给原生透明覆盖层，Retina 下清晰显示
                _native_show_images(cells)
            return

        # v10: 按真实文字宽度排布——先用 tkfont 量出每张卡片的标题/规格宽度，再用「列数打分」挑一个能铺满
        # 可用宽度、标题不折行、不超高的网格列数（选得少时自动放大卡片），每行居中。不再用 字符数×经验宽度 估算。
        nsel = len(sel)
        if nsel == 1:
            base_th = 680
        elif nsel <= 3:
            base_th = 560
        elif nsel == 4:
            base_th = 440
        elif nsel <= 6:
            base_th = 350
        else:
            base_th = 300
        TH = base_th
        PADY = 18
        GAP_X = 12
        CELL_PAD = 6
        try:
            cv_w = cv.winfo_width()
            cv_h = cv.winfo_height()
        except Exception:
            cv_w, cv_h = 0, 0
        if cv_w < 420:
            cv_w = 1004
        avail = max(320, cv_w - 24)          # 扣掉右侧滚动条与左右留白
        avail_h = max(360, cv_h - 16)
        pkg = state.get('parsed')
        cur_st = state_var.get()
        if cur_st not in ('Locked', 'Unlock', 'Sleep'):
            cur_st = 'Locked'
        # 第一遍：只算文案并量宽度（缩略图要等列宽定了再渲染）
        metas = []
        for di, dev in sel:
            W, H = dev[1], dev[2]
            s_ = max(W / float(bw), H / float(bh))
            crop_v_ = (1 - H / (bh * s_)) * 100
            crop_h_ = (1 - W / (bw * s_)) * 100
            l1 = '%d×%dpt @%dx' % (W, H, dev[3])
            l2 = '缩放 %.1f%%' % (s_ * 100)
            if crop_v_ > 0.05:
                l2 += '  上下裁 %.1f%%' % crop_v_
            if crop_h_ > 0.05:
                l2 += '  左右裁 %.1f%%' % crop_h_
            if abs(crop_v_) <= 0.05 and abs(crop_h_) <= 0.05:
                l2 += '  不裁切'
            txt_w = max(f_name.measure(dev[0]), f_spec.measure(l1), f_spec.measure(l2))
            metas.append(dict(di=di, dev=dev, W=W, H=H, l1=l1, l2=l2, txt_w=txt_w))
        max_txt_w = max(m['txt_w'] for m in metas)
        head_h = f_name.metrics('linespace') + 2 * f_spec.metrics('linespace') + 16
        best = None
        for k in range(1, min(nsel, 6) + 1):
            cell_w = (avail - GAP_X * (k - 1)) / float(k)
            if max_txt_w + CELL_PAD * 2 > cell_w:
                continue
            th_k = base_th
            for m in metas:
                th_k = min(th_k, int((cell_w - CELL_PAD * 2) * m['H'] / float(m['W'])))
            th_k = max(120, th_k)
            rows = int(math.ceil(nsel / float(k)))
            total_h = rows * (th_k + head_h) + (rows - 1) * PADY + PADY
            fill = nsel / float(rows * k)
            fits = (total_h <= avail_h) or (rows == 1)
            base_score = th_k * (0.6 + 0.4 * fill)
            # v11: 一屏放得下 → 优先卡片大；放不下要滚动（全选了 30 多个机型）→ 优先列数多、滚动短，其次才看卡片大小
            score = (1, base_score, 0) if fits else (0, k, base_score)
            if best is None or score > best['score']:
                best = dict(k=k, cell_w=cell_w, th=th_k, rows=rows, score=score)
        if best is None:
            best = dict(k=1, cell_w=avail, th=base_th, rows=nsel, score=(-1, 0, 0.0))
        ncol = best['k']
        cell_budget = best['cell_w']
        # 列数 >=3 时用 grid 等分列宽铺满整个预览区（左右不再留大片黑边）；1~2 个时居中紧凑排布
        stretch = (ncol >= 3)
        rowf = None
        # v1.3.37: 单机型静止预览走原生 CA 画布时不需要 2× 静态覆盖图，跳过以省一次渲染；
        # 多机型网格 / 原生不可用（如 Windows 或禁用原生）时才需要
        _want_static2x = True
        try:
            _want_static2x = not _native_can_show()
        except Exception:
            _want_static2x = True
        for pos, m in enumerate(metas):
            di, dev, W, H = m['di'], m['dev'], m['W'], m['H']
            if pos % ncol == 0:
                rowf = tk.Frame(inner, bg=BG)
                if stretch:
                    rowf.pack(anchor='n', fill='x', padx=8, pady=(4, PADY))
                    for _ci in range(ncol):
                        rowf.grid_columnconfigure(_ci, weight=1, uniform='v10col')
                else:
                    rowf.pack(anchor='n', pady=(4, PADY))
            TH_use = int(max(120, min(base_th, (cell_budget - CELL_PAD * 2) * H / float(W))))
            tw = round(W * TH_use / H)
            _rend = None
            _img2x = None
            if pkg is not None and state.get('states'):
                # 静止预览同样走完整景深渲染（日期/大时钟在 Floating 人物图层之下）
                _rend = ThumbRenderer(pkg, dev, bw, bh, anchor_var.get(), ui_var.get(), TH_use)
                _gkey = (di, TH_use, bw, bh, anchor_var.get(), ui_var.get(), orient)
                _r2 = _render_static2x(pkg, dev, bw, bh, anchor_var.get(),
                                       bool(ui_var.get()), orient, TH_use, cur_st, _gkey) if _want_static2x else None
                if _r2 is not None:
                    _img2x, _im2 = _r2
                    try:
                        disp = _im2.resize((tw, TH_use), Image.LANCZOS)
                    except Exception:
                        disp = _rend.render(cur_st, 0.0)
                else:
                    disp = _rend.render(cur_st, 0.0)
            else:
                screen, _l1, _l2 = simulate_device(src, bw, bh, dev, anchor_var.get(), ui_var.get())
                disp = screen.resize((tw, TH_use), Image.LANCZOS)
            spec_txt = m['l1'] + '   ' + m['l2']
            ph = ImageTk.PhotoImage(disp)
            photo_refs.append(ph)
            cell = tk.Frame(rowf, bg=BG)
            if stretch:
                cell.grid(row=0, column=pos % ncol, sticky='n')
            else:
                cell.pack(side='left', padx=(0 if pos % ncol == 0 else GAP_X, 0))
            _cw = max(120, int(max(tw, m['txt_w']) + 4))
            title_lbl = tk.Label(cell, text=dev[0], bg=BG, fg=FG, font=f_name,
                                 wraplength=_cw, justify='center')
            title_lbl.pack()
            l1_lbl = tk.Label(cell, text=m['l1'], bg=BG, fg='#7fc79a', font=f_spec,
                              wraplength=_cw, justify='center')
            l1_lbl.pack(pady=(1, 0))
            l2_lbl = tk.Label(cell, text=m['l2'], bg=BG, fg='#7fc79a', font=f_spec,
                              wraplength=_cw, justify='center')
            l2_lbl.pack(pady=(0, 5))
            lbl = tk.Label(cell, image=ph, bg=BG, bd=0)
            lbl.pack()
            _cell = dict(di=di, dev=dev, spec=spec_txt, lbl=lbl, TH=TH_use, ph=ph,
                         tw=tw, bw=bw, bh=bh, anchor=anchor_var.get(),
                         with_ui=bool(ui_var.get()), orient=orient, img2x=_img2x,
                         img2x_state=cur_st)
            if _rend is not None:
                _cell['rend'] = _rend
                _cell['rkey'] = (cur_st, bw, bh, anchor_var.get(), ui_var.get(), orient)
            cells.append(_cell)
            for w in (cell, title_lbl, l1_lbl, l2_lbl, lbl):
                try:
                    w.configure(cursor='hand2')
                except Exception:
                    pass
                w.bind('<ButtonPress-1>', lambda e, i=di, d=dev, s=spec_txt: _zoom_cell_down(e, i, d, s))
                w.bind('<ButtonRelease-1>', _zoom_cell_up)
        inner.update_idletasks()
        on_conf()
        _nat_ok = False
        try:
            _nat_ok = _native_sync()
        except Exception as _ne:
            _native_log('sync 异常: %r' % (_ne,))
        if not _nat_ok and _native_available():
            _pkg_ = state.get('parsed')
            if (_pkg_ is not None and len(sel) > 1 and orient == 'portrait'
                    and state_var.get() in _NATIVE_STATES):
                _native_set_status('hint')
        # v1.3.37: 原生 CA 场景没接管时（多机型网格等），静止卡片改用 2× 静态图覆盖层显示，避免 Retina 发虚
        if not _nat_ok and not state.get('playing'):
            try:
                _native_show_images(cells)
            except Exception:
                pass
        if state.get('playing'):
            _aid = state.pop('after_id', None)
            if _aid:
                try:
                    root.after_cancel(_aid)
                except Exception:
                    pass
            if not _nat_ok:
                state['t0'] = time.monotonic()
                state['_native_pause_t'] = None
                try:
                    play_btn.config(state='normal', text='⏸ 暂停动画')
                except Exception:
                    pass
                try:
                    root.after(1, _tick_play)
                except Exception:
                    pass

    def _zoom_render_hq(z, t=None):
        """放大预览停止播放后，用满分辨率渲染器重画一帧高清静止图。"""
        if z is None or state.get('zoom') is not z or z.get('kind') != 'pkg':
            return
        rend = z.get('rend')
        if rend is None:
            return
        try:
            zname = z.get('state_name') or 'Locked'
            if t is None:
                t = z.get('t', 0.0) if zname == TRANS_STATE else 0.0
            z['master'] = rend.render(zname, t)
            _zoom_draw(True)
        except Exception:
            pass

    def _restore_full_frames():
        """网格卡片停止播放后，用满分辨率渲染器恢复清晰静止帧。"""
        if state.get('playing') or state.get('zoom') is not None:
            return
        pkg = state.get('parsed')
        if not (pkg and pkg.get('_v2') and pkg.get('use_cpu')):
            return
        nm = state_var.get()
        is_tr = (nm == TRIPLE_STATE)
        for c in list(cells):
            try:
                cn = c.get('tstate') if is_tr else nm
                if cn not in ('Locked', 'Unlock', 'Sleep', TRANS_STATE):
                    cn = 'Locked'
                rend = c.get('rend')
                if rend is None:
                    continue
                im = rend.render(cn, 0.0)
                ph = c.get('ph')
                if ph is not None and ph.width() == im.width and ph.height() == im.height:
                    ph.paste(im)
                else:
                    ph = ImageTk.PhotoImage(im)
                    c['ph'] = ph
                    c['lbl'].config(image=ph)
            except Exception:
                pass
        # v1.3.37: 暂停/退出放大后恢复静止卡片的高清覆盖层（状态不符的 2× 图作废，退回 Tk 1× 显示）
        try:
            _cur_nm = state_var.get()
            for c in list(cells):
                _want = c.get('tstate') if _cur_nm == TRIPLE_STATE else _cur_nm
                if c.get('img2x') and c.get('img2x_state') != _want:
                    c['img2x'] = None
            if cells and not state.get('playing') and state.get('zoom') is None:
                _native_show_images(cells)
        except Exception:
            pass

    def _stop_play():
        state['playing'] = False
        aid = state.pop('after_id', None)
        if aid:
            try:
                root.after_cancel(aid)
            except Exception:
                pass
        play_btn.config(text='▶ 播放动画')
        if _native_is_active():
            # 原生预览：暂停在那一帧，不重建 Tk 帧
            try:
                _native_sync()
            except Exception:
                pass
            return
        # v1.3.28: 播放期用低分辨率渲染器，停止后恢复满分辨率清晰画面
        try:
            _z = state.get('zoom')
            if _z is not None and _z.get('kind') == 'pkg':
                root.after(1, lambda zz=_z: _zoom_render_hq(zz))
        except Exception:
            pass
        try:
            root.after(40, _restore_full_frames)
        except Exception:
            pass

    def _tick_play():
        if not state.get('playing'):
            return
        if _native_is_active():
            return
        frame_start = time.monotonic()
        _perf_path = os.environ.get('WALLSIM_MAC_TEST_PLAY_LOG')
        if _perf_path:
            try:
                _pa = state.setdefault('_perf_acc', [0, 0.0, 0.0])
                if _pa[2] > 0.0:
                    _pa[1] += frame_start - _pa[2]
                    _pa[0] += 1
                _pa[2] = frame_start
                if _pa[0] > 2 and _pa[1] > 0.2:
                    _pt = state.get('_perf_t', [0.0, 0.0, 0.0])
                    _pn = max(1, _pa[0])
                    with open(_perf_path, 'w', encoding='utf-8') as _pf:
                        _pf.write('frames=%d elapsed=%.2f fps=%.1f render_ms=%.1f resize_ms=%.1f paste_ms=%.1f live_TH=%s TH=%s\n' % (
                            _pa[0], _pa[1], _pa[0] / _pa[1],
                            _pt[0] / _pn * 1000.0, _pt[1] / _pn * 1000.0, _pt[2] / _pn * 1000.0,
                            (cells[0].get('live_TH') if cells else None), (cells[0].get('TH') if cells else None)))
            except Exception:
                pass
        pkg = state.get('parsed')
        if pkg is None:
            _stop_play()
            return
        name = state_var.get()
        is_triple = (name == TRIPLE_STATE)
        is_trans = (name == TRANS_STATE)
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
        orient = state.get('orient', 'portrait')
        if not state.get('gpu_checked'):
            info = gpu_info()
            state['gpu_checked'] = True
            state['gpu_available'] = info is not None
            if info:
                gpu_lbl.config(text='🎮 显卡渲染：%s' % info)
            else:
                gpu_lbl.config(text='⚠ 显卡不可用，使用 CPU 渲染')
        z = state.get('zoom')
        if z is not None:
            # 放大预览中：只更新放大主人图，网格卡片被遮住不用重绘
            if z.get('kind') == 'pkg':
                try:
                    zname = z.get('state_name') if is_triple else name
                    if zname not in ('Locked', 'Unlock', 'Sleep', TRANS_STATE):
                        zname = 'Locked'
                    zrkey = (bw, bh, anchor, with_ui, orient)
                    if z.get('rkey') != zrkey or z.get('rend') is None:
                        _zoom_make_pkg_rend(z, pkg, zrkey, bw, bh, anchor, with_ui)
                    _zrd = z['rend']
                    if pkg.get('_v2') and pkg.get('use_cpu'):
                        _zlr = z.get('live_rend')
                        if _zlr is None:
                            # 标定未产生快渲染器（如非富渲染 / 旧渲染器回退）：沿用固定预算兜底
                            _zlth = _rich_live_thumb_th(z['tw'], z['TH'], 60000)
                            if _zlth < z['TH']:
                                try:
                                    _zlr = ThumbRenderer(pkg, z['dev'], bw, bh, anchor, with_ui,
                                                         _zlth, prefer_orig=True, fast=True)
                                    z['live_rend'] = _zlr
                                    z['live_TH'] = _zlth
                                except Exception:
                                    _zlr = None
                        if _zlr is not None:
                            _zrd = _zlr
                    z['master'] = _zrd.render(zname, t)
                    z['t'] = t
                    # v1.3.24: 播放中逐帧放大用 BOX/BILINEAR 快速重采样，避免每帧 LANCZOS 卡顿；暂停后补高质量帧
                    _zoom_draw(False)
                    st = z.setdefault('_stats', [0, 0.0, 0.0])
                    st[0] += 1
                    st[1] += time.monotonic() - frame_start
                except Exception:
                    _zlp = os.environ.get('WALLSIM_MAC_TEST_ZOOM_LOG')
                    if _zlp:
                        try:
                            import traceback as _tb
                            with open(_zlp, 'a', encoding='utf-8') as _zf:
                                _zf.write('tick err: ' + _tb.format_exc().replace('\n', ' | ') + '\n')
                        except Exception:
                            pass
            cost = time.monotonic() - frame_start
            _rich_live = bool(pkg.get('_v2') and pkg.get('use_cpu'))
            # v1.3.31 Mac 补充：Tk 在回调之外还要把画布合成到窗口（约 8~10ms），按 16ms 排程实际只有 ~39fps；
            # 目标周期压到 11ms 后实际帧率约 55fps，便宜包也不会超过 60fps 太多。
            target_ms = 11 if (state.get('gpu_available') or _rich_live) else 33
            if state.get('playing'):
                state['after_id'] = root.after(max(0, int(target_ms - cost * 1000)), _tick_play)
            return
        if not is_triple:
            rkey = (name, bw, bh, anchor, with_ui, orient)
        _live_budget = _live_budget_for_count(max(1, len(cells)))
        for c in list(cells):
            try:
                cname = c.get('tstate') if is_triple else name
                if cname not in ('Locked', 'Unlock', 'Sleep', TRANS_STATE):
                    cname = 'Locked'
                rkey = (cname, bw, bh, anchor, with_ui, orient)
                old = c.get('rend')
                # 静止预览用 CPU ThumbRenderer（启动快且景深正确）；一旦开始播放，升级为 GPU 渲染保持流畅。
                _pcpu = bool(pkg.get('use_cpu'))
                _upgrade = (old is not None and state.get('gpu_available') and not _pcpu and
                            not isinstance(old, GpuThumbRenderer))
                if c.get('rkey') != rkey or old is None or _upgrade:
                    gkey = (c.get('di'), c['TH'], bw, bh, anchor, with_ui, orient)
                    rend = None if _upgrade else (triple_rends.get(gkey) if is_triple else None)
                    if rend is not None and state.get('gpu_available') and not _pcpu and not isinstance(rend, GpuThumbRenderer):
                        rend = None
                    if rend is None:
                        if old is not None and not is_triple and hasattr(old, 'close'):
                            try:
                                old.close()
                            except Exception:
                                pass
                        if state.get('gpu_available') and not _pcpu:
                            try:
                                rend = GpuThumbRenderer(pkg, c['dev'], bw, bh, anchor, with_ui, c['TH'])
                            except Exception:
                                state['gpu_available'] = False
                                gpu_lbl.config(text='⚠ 显卡初始化失败，已回退 CPU 渲染')
                        if rend is None:
                            rend = ThumbRenderer(pkg, c['dev'], bw, bh, anchor, with_ui, c['TH'])
                        if is_triple:
                            triple_rends[gkey] = rend
                    c['rend'] = rend
                    c['rkey'] = rkey
                _rr = c['rend']
                _lr = _get_live_rend(pkg, c, bw, bh, anchor, with_ui, orient, _live_budget)
                if _lr is not None:
                    _rr = _lr
                _t_r0 = time.monotonic()
                disp = _rr.render(cname, t)
                _t_r1 = time.monotonic()
                _ph = c.get('ph')
                _t_rs = 0.0
                if _ph is not None:
                    if (disp.width, disp.height) != (_ph.width(), _ph.height()):
                        disp = disp.resize((_ph.width(), _ph.height()), Image.BILINEAR)
                        _t_rs = time.monotonic() - _t_r1
                    _t_p0 = time.monotonic()
                    if _ph.width() == disp.width and _ph.height() == disp.height:
                        _ph.paste(disp)
                    else:
                        ph = ImageTk.PhotoImage(disp)
                        c['ph'] = ph
                        c['lbl'].config(image=ph)
                    _t_p1 = time.monotonic()
                else:
                    _t_p0 = time.monotonic()
                    ph = ImageTk.PhotoImage(disp)
                    c['ph'] = ph
                    c['lbl'].config(image=ph)
                    _t_p1 = time.monotonic()
                if _perf_path:
                    _pt = state.setdefault('_perf_t', [0.0, 0.0, 0.0])
                    _pt[0] += _t_r1 - _t_r0
                    _pt[1] += _t_rs
                    _pt[2] += _t_p1 - _t_p0
            except Exception:
                pass
        cost = time.monotonic() - frame_start
        _rich_live = bool(pkg.get('_v2') and pkg.get('use_cpu'))
        target_ms = 16 if (state.get('gpu_available') or _rich_live) else 33
        if is_triple and not _rich_live:
            target_ms = max(target_ms, 33)
        if state.get('playing'):
            state['after_id'] = root.after(max(0, int(target_ms - cost * 1000)), _tick_play)

    def toggle_play():
        pkg = state.get('parsed')
        if pkg is None or (pkg['anim_count'] <= 0 and state_var.get() != TRANS_STATE):
            return
        if state.get('playing'):
            try:
                per = float(pkg.get('period') or 1.0)
                if _native_is_active():
                    _sm = (state.get('_native_rt') or {}).get('scene_meta') or {}
                    if float(_sm.get('period') or 0.0) > 0.02:
                        per = float(_sm.get('period'))
                    state['_native_pause_t'] = (time.monotonic() - float(state.get('t0') or time.monotonic())) % max(0.01, per)
            except Exception:
                pass
            _stop_play()
        else:
            state['playing'] = True
            state['t0'] = time.monotonic()
            state['_native_pause_t'] = None
            play_btn.config(text='⏸ 暂停动画')
            _nat_started = False
            try:
                _nat_started = _native_sync(force=True)
            except Exception as _ne:
                _native_log('原生播放启动失败: %r' % (_ne,))
            if _nat_started:
                return
            # v1.3.38: 三态静止时原生 2× 覆盖层正盖在 Tk 卡片上；开始 Python 播放前
            # 必须先撤下覆盖层，否则动画在底下跑、屏幕上仍是静止的覆盖图。
            try:
                _native_hide_send()
            except Exception:
                pass
            _tick_play()

    def load_image_file(path):
        img = Image.open(path).convert('RGB')
        state['src'] = img
        state['src_name'] = os.path.basename(path)
        state.pop('pkg_path', None); state.pop('pkg_pw', None); state['variant_index'] = 0
        try:
            _sync_variant_combo(None)
        except Exception:
            pass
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

    def load_tendies_file(p, variant=None, password=None):
        state['playing'] = False
        _old_aid = state.pop('after_id', None)
        if _old_aid:
            try:
                root.after_cancel(_old_aid)
            except Exception:
                pass
        state['_native_pause_t'] = None
        state.pop('_zoom_state_dirty', None)
        try:
            if _native_is_active():
                _native_sync()
        except Exception:
            pass
        pw = password if password is not None else os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        while True:
            try:
                pkg = parse_tendies(p, password=pw, variant=variant)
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
        # v1.3.25: 不再在导入时同步渲染三张 3× 大图（复杂包要十几秒）；改为懒加载，导出等用到时再算
        states = LazyStateFrames(pkg)
        pw, ph = pkg['W'], pkg['H']
        state['parsed'] = pkg
        state['states'] = states
        state['cur_state'] = 'Locked'
        state_var.set('Locked')
        _refresh_state_buttons()
        state['src'] = states
        state['src_name'] = os.path.basename(p)
        state['pkg_path'] = p
        state['pkg_pw'] = pw
        state['variant_index'] = int(pkg.get('variant_index', 0) or 0)
        _sync_variant_combo(pkg)
        _warn_if_mismatch()
        if pkg['anim_count'] > 0 or bool(state.get('states')):
            play_btn.config(state='normal', text='▶ 播放动画')
            extra = '，含状态动画（上滑解锁/全天候）'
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
                if pkg is not None:
                    state['t_frozen'] = 0.0
                    state['t0'] = time.monotonic()
                    was_playing = bool(state.get('playing'))
                    state['playing'] = True
                    state['cur_state'] = TRANS_STATE
                    try:
                        play_btn.config(state='normal', text='⏸ 暂停动画')
                    except Exception:
                        pass
                    if state.get('zoom') is not None and state['zoom'].get('kind') == 'pkg':
                        state['zoom']['state_name'] = TRANS_STATE
                        state['_zoom_state_dirty'] = True
                        # 放大预览切换状态后再起表
                        state['t0'] = time.monotonic()
                        if not was_playing:
                            _tick_play()
                    else:
                        refresh()
                        # 刷新完成后再起表，确保从 Locked 停留段开始播放。
                        # v1.3.32: refresh() 内部已经根据 playing 状态启动了 Python 播放循环，
                        # 这里只校正计时起点，避免重复拉起两套 _tick_play。
                        state['t0'] = time.monotonic()
                    _refresh_state_buttons()
                    return
            elif name == TRIPLE_STATE:
                # v1.3.38: 进入三态时不再继承「状态动画」等的播放状态。
                # 之前从状态动画（playing=True）切到三态会继续跑 Python 三列逐帧动画，
                # 既卡又只能用 Tk 1× 图被 Retina 最近邻放大，三态看起来仍然发糊；
                # 现在三态先以静止三列显示，交给原生 2× CALayer 覆盖层清晰显示。
                state['playing'] = False
                state['_native_pause_t'] = None
                _aid_t = state.pop('after_id', None)
                if _aid_t:
                    try:
                        root.after_cancel(_aid_t)
                    except Exception:
                        pass
                try:
                    play_btn.config(text='▶ 播放动画')
                except Exception:
                    pass
                _update_play_btn_state()
                refresh()
            elif name in state['states']:
                # v1.3.25: state['src'] 保持 LazyStateFrames 哨兵；导出时 get_src(resolve=True) 按 cur_state 取帧
                state['cur_state'] = name
                # v1.3.37: 当前网格是三态卡片（每台机型 3 列）时必须重建为单机型单状态卡片；
                # 之前「播放中」分支只做 _native_sync 不 refresh，从三态切回 Locked/Unlock/Sleep
                # 会一直停留在 3 列三态画面（通过「状态动画」播放中→三态→单状态 可稳定复现）。
                _was_triple = any(bool(c.get('tstate')) for c in cells)
                if state.get('zoom') is not None:
                    if state.get('playing'):
                        state['t0'] = time.monotonic()
                    else:
                        _update_play_btn_state()
                    _zoom_apply_state(name)
                    state['_zoom_state_dirty'] = True
                elif state.get('playing') and not _was_triple:
                    # 播放中不重建卡片控件：原生预览换新状态场景继续播放；
                    # 原生不支持则回退到 Python 播放循环。
                    state['t0'] = time.monotonic()
                    state['_native_pause_t'] = None
                    if _native_is_active() or (state.get('after_id') is None and _native_can_show()):
                        _nat_ok = False
                        if _native_can_show():
                            try:
                                _nat_ok = _native_sync()
                            except Exception as _ne:
                                _native_log('切换状态原生同步失败: %r' % (_ne,))
                        if not _nat_ok:
                            _aid = state.pop('after_id', None)
                            if _aid:
                                try:
                                    root.after_cancel(_aid)
                                except Exception:
                                    pass
                            state['t0'] = time.monotonic()
                            try:
                                root.after(1, _tick_play)
                            except Exception:
                                pass
                elif state.get('playing'):
                    # 从三态播放中切回单状态：必须重建单元格并重新同步原生预览（同非播放路径）。
                    state['t0'] = time.monotonic()
                    state['_native_pause_t'] = None
                    _update_play_btn_state()
                    refresh()
                else:
                    state['_native_pause_t'] = 0.0
                    _update_play_btn_state()
                    refresh()
        _refresh_state_buttons()

    def export_sheet():
        if isinstance(state.get('src'), LazyStateFrames) and not state.get('playing'):
            try:
                stat_lbl.config(text='正在渲染当前状态高清帧…')
                stat_lbl.update_idletasks()
            except Exception:
                pass
        src = get_src(resolve=True)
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
        for _b in (btn_export_sheet, btn_export_states, btn_export_video,
                   btn_export_state_anim, btn_export_state_gif):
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
        """单机型状态动画导出（可批量）：锁屏 → 上滑解锁（桌面图标/Dock）→ 下滑回锁 → 全天候 → 回锁。"""
        anim_cn = '状态动画'
        anim_cycle = '锁屏 → 上滑解锁 → 桌面 → 回锁 → 全天候 → 回锁'
        if paths is None and outdir is None:
            messagebox.showinfo('单机型%s（可批量）使用方法' % anim_cn,
                '使用步骤：\n'
                '1. 先在左侧机型列表里只勾选 1 个机型（一次只导出一个机型）；\n'
                '2. 点击“确定”后，在文件选择窗口按住 Command（⌘）逐个点选，或按住 Shift 连选多个 .tendies / .tendiex 壁纸包；\n'
                '3. 选择保存文件夹后，程序会为每个壁纸包各导出一段「%s」循环视频（MP4，无编码器时回退 GIF）。\n\n'
                '提示：加密 .tendiex 会逐个提示输入密码，取消即跳过该文件；同名文件自动加 _2。' % anim_cycle)
        if state.get('_exporting_video'):
            return
        dev = _sel_one_dev('单机型%s' % anim_cn)
        if dev is None:
            return
        if paths is None:
            init_dir = ''
            if state.get('pkg_path'):
                init_dir = os.path.dirname(state['pkg_path'])
            if not init_dir or not os.path.isdir(init_dir):
                init_dir = os.path.join(os.path.expanduser('~'), 'Desktop')
            paths = filedialog.askopenfilenames(
                title='选择要导出%s的壁纸包（可多选）' % anim_cn, initialdir=init_dir,
                filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
            if not paths:
                return
            paths = list(paths)
        if outdir is None:
            first_dir = os.path.dirname(paths[0]) if paths else ''
            outdir = filedialog.askdirectory(
                title='选择%s保存文件夹（每个壁纸导出一个视频）' % anim_cn,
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
        stat_lbl.config(text='正在导出单机型%s 1/%d…' % (anim_cn, len(items)))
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
                stat_lbl.config(text='已导出 %d 个%s：%s' % (len(results), anim_cn, outdir))
                lines = ['已导出 %d 个单机型%s：' % (len(results), anim_cn), outdir, '']
                for _out, _base, _note in results[:12]:
                    lines.append('• %s — %s' % (os.path.basename(_out), _note))
                if len(results) > 12:
                    lines.append('… 以及另外 %d 个文件' % (len(results) - 12))
                if all_errs:
                    lines.append('')
                    lines.append('跳过/失败 %d 个：' % len(all_errs))
                    for _p, _m in all_errs[:6]:
                        lines.append('• %s：%s' % (os.path.basename(_p), _m))
                messagebox.showinfo('单机型%s导出完成' % anim_cn, '\n'.join(lines))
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
                        _finish_batch(item)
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

    def export_state_gif_batch(paths=None, outdir=None):
            """单机型 GIF 导出（动态照片，可批量）：只导出手机屏幕内容（像真机录屏，无标题/状态标签/页脚文字），
            循环顺序：锁屏 → 上滑解锁（桌面）→ 下滑回锁 → 锁屏 → 全天候 → 回锁。"""
            anim_cn = 'GIF（动态照片）'
            anim_cycle = '锁屏 → 上滑解锁 → 桌面 → 回锁 → 全天候 → 回锁'
            if paths is None and outdir is None:
                messagebox.showinfo('单机型 GIF 导出（动态照片，可批量）使用方法',
                    '使用步骤：\n'
                    '1. 先在左侧机型列表里只勾选 1 个机型（一次只导出一个机型）；\n'
                    '2. 点击“确定”后，在文件选择窗口按住 Command（⌘）逐个点选，或按住 Shift 连选多个 .tendies / .tendiex 壁纸包；\n'
                    '3. 选择保存文件夹后，程序会为每个壁纸包各导出一个循环 GIF 动图（动态照片）：画面只有手机屏幕内容，像真机录屏一样，没有标题、状态标签、页脚等文字。\n\n'
                    '循环顺序：%s。\n'
                    '提示：加密 .tendiex 会逐个提示输入密码，取消即跳过该文件；同名文件自动加 _2。' % anim_cycle)
            if state.get('_exporting_video'):
                return
            dev = _sel_one_dev('单机型 GIF 导出')
            if dev is None:
                return
            if paths is None:
                init_dir = ''
                if state.get('pkg_path'):
                    init_dir = os.path.dirname(state['pkg_path'])
                if not init_dir or not os.path.isdir(init_dir):
                    init_dir = os.path.join(os.path.expanduser('~'), 'Desktop')
                paths = filedialog.askopenfilenames(
                    title='选择要导出 GIF（动态照片）的壁纸包（可多选）', initialdir=init_dir,
                    filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
                if not paths:
                    return
                paths = list(paths)
            if outdir is None:
                first_dir = os.path.dirname(paths[0]) if paths else ''
                outdir = filedialog.askdirectory(
                    title='选择 GIF（动态照片）保存文件夹（每个壁纸导出一个 GIF）',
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
            stat_lbl.config(text='正在导出单机型%s 1/%d…' % (anim_cn, len(items)))
            q = queue.Queue()
            job = dict(anchor=anchor_var.get(), ui=bool(ui_var.get()))
            _cancel_ev = threading.Event()
            state['_export_cancel'] = _cancel_ev

            def _worker():
                _log('GIF导出线程: 启动（dev=%s, items=%d）' % (dev[0], len(items)))
                try:
                    res, errs = export_single_state_gifs_batch(
                        items, dev, outdir, job['anchor'], job['ui'],
                        progress=lambda fi, ft, base, i, n: q.put(('prog', fi, ft, base, i, n)),
                        cancel_event=_cancel_ev)
                except _ExportCancelled:
                    _log('GIF导出线程: 用户取消，已清理半成品')
                    q.put(('cancelled',))
                except Exception as _e:
                    try:
                        import traceback as _tb
                        _log('GIF导出线程: 异常\n' + _tb.format_exc())
                    except Exception:
                        pass
                    q.put(('err', _e))
                else:
                    _log('GIF导出线程: 正常结束 res=%d errs=%d' % (len(res), len(errs)))
                    q.put(('done', res, errs))
                finally:
                    _unregister_active_export(_cancel_ev)
                _log('GIF导出线程: 退出')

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
                    stat_lbl.config(text='已导出 %d 个%s：%s' % (len(results), anim_cn, outdir))
                    lines = ['已导出 %d 个单机型%s：' % (len(results), anim_cn), outdir, '']
                    for _out, _base, _note in results[:12]:
                        lines.append('• %s — %s' % (os.path.basename(_out), _note))
                    if len(results) > 12:
                        lines.append('… 以及另外 %d 个文件' % (len(results) - 12))
                    if all_errs:
                        lines.append('')
                        lines.append('跳过/失败 %d 个：' % len(all_errs))
                        for _p, _m in all_errs[:6]:
                            lines.append('• %s：%s' % (os.path.basename(_p), _m))
                    messagebox.showinfo('单机型%s导出完成' % anim_cn, '\n'.join(lines))
                else:
                    stat_lbl.config(text='导出失败')
                    msg = '没有成功导出 GIF。'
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
                            _log('主线程: 收到 GIF 导出结果 %r' % (item[0],))
                            try:
                                _finish_batch(item)
                            except Exception:
                                try:
                                    import traceback as _tb
                                    _log('主线程: GIF _finish_batch 异常\n' + _tb.format_exc())
                                except Exception:
                                    pass
                                raise
                            _log('主线程: GIF 导出结果处理完成')
                            return
                except queue.Empty:
                    pass
                if last is not None:
                    _fi, _ft, _base, _i, _n = last[1], last[2], last[3], last[4], last[5]
                    pct = int(round(_i * 100.0 / max(1, _n)))
                    stat_lbl.config(text='正在导出 GIF（动态照片） %d/%d：%s %d/%d（%d%%）' % (
                        _fi + 1, _ft, _base[:18], _i, _n, pct))
                if state.get('_exporting_video'):
                    root.after(80, _poll_batch)

            _eth = threading.Thread(target=_worker, daemon=True)
            state['_export_thread'] = _eth
            _register_active_export(_cancel_ev, _eth)
            _eth.start()
            root.after(60, _poll_batch)

    # ---- 拖放打开文件（Windows）
    def _handle_dropped(p):
        try:
            low = p.lower()
            if low.endswith(('.tendies', '.tendiex')):
                load_tendies_file(p)
            elif low.endswith(('.png', '.jpg', '.jpeg', '.webp', '.bmp')):
                load_image_file(p)
        except Exception as e:
            try:
                import time as _time
                _lp = os.path.expanduser('~/Library/Logs/壁纸机型模拟器.log')
                os.makedirs(os.path.dirname(_lp), exist_ok=True)
                with open(_lp, 'a', encoding='utf-8') as _lf:
                    _lf.write('[%s] %s: %r\n' % (_time.strftime('%Y-%m-%d %H:%M:%S'), p, e))
                    import traceback as _tb
                    _tb.print_exc(file=_lf)
            except Exception:
                pass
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

    # ---- macOS 自动化测试钩子（只在设置环境变量时生效，不影响正常使用）
    _mac_pkg = os.environ.get('WALLSIM_MAC_TEST_PKG')
    if _mac_pkg:
        root.after(500, lambda: _handle_dropped(_mac_pkg))
    if os.environ.get('WALLSIM_MAC_TEST_TAB'):
        _want_tab = os.environ.get('WALLSIM_MAC_TEST_TAB')
        root.after(1300, lambda: show_tab(_want_tab, clear_other=True))
    if os.environ.get('WALLSIM_MAC_TEST_ORIENT') in ('portrait', 'landscape'):
        _want_orient = os.environ.get('WALLSIM_MAC_TEST_ORIENT')
        root.after(1800, lambda: set_orient(_want_orient))
    _only_name = os.environ.get('WALLSIM_MAC_TEST_ONLY')
    if _only_name:
        def _pick_only_test():
            try:
                for _k, _d in enumerate(DEVICES):
                    dev_vars[_k].set(_only_name in _d[0])
                refresh()
            except Exception:
                import traceback
                traceback.print_exc()
        root.after(2000, _pick_only_test)
    if os.environ.get('WALLSIM_MAC_TEST_IPAD_PICK') == '1':
        def _pick_ipad_test():
            try:
                for k in range(n_iph, min(n_iph + 3, n_iph + n_ipad)):
                    dev_vars[k].set(True)
                refresh()
            except Exception:
                import traceback
                traceback.print_exc()
        root.after(2200, _pick_ipad_test)
    if os.environ.get('WALLSIM_MAC_TEST_PLAY') == '1':
        root.after(1500, toggle_play)
    if os.environ.get('WALLSIM_MAC_TEST_PLAY_AT'):
        try:
            for _pat in os.environ.get('WALLSIM_MAC_TEST_PLAY_AT').replace(',', ' ').split():
                root.after(int(_pat), toggle_play)
        except Exception:
            pass
    if os.environ.get('WALLSIM_MAC_TEST_STATE'):
        _want_state = os.environ.get('WALLSIM_MAC_TEST_STATE')
        root.after(int(os.environ.get('WALLSIM_MAC_TEST_STATE_AT', '1500')),
                   lambda: _pick_state_btn(_want_state))
    if os.environ.get('WALLSIM_MAC_TEST_SEQ'):
        # v1.3.37 测试用：按时间点依次点击状态按钮，例如 "4000:三态,6000:Locked"（不禁用原生预览）
        try:
            for _st_step in os.environ.get('WALLSIM_MAC_TEST_SEQ').split(','):
                _st_step = _st_step.strip()
                if not _st_step or ':' not in _st_step:
                    continue
                _st_ms, _st_nm = _st_step.split(':', 1)
                root.after(int(_st_ms.strip()),
                           lambda _n=_st_nm.strip(): _pick_state_btn(_n))
        except Exception:
            pass
    if os.environ.get('WALLSIM_MAC_TEST_SCROLL') == '1':
        def _test_scroll():
            try:
                import types as _types
                before = cv.yview()
                for _ in range(3):
                    mouse_wheel(_types.SimpleNamespace(delta=-1))
                root.update_idletasks()
                after = cv.yview()
                lb = iph_canvas.yview()
                for _ in range(3):
                    iph_canvas.yview_scroll(_wheel_scroll_units(-1, 1), 'units')
                root.update_idletasks()
                la = iph_canvas.yview()
                with open('/tmp/wallsim_scroll_result.log', 'w', encoding='utf-8') as _sf:
                    _sf.write('scroll_right=%s->%s\nscroll_left=%s->%s\n' % (before, after, lb, la))
            except Exception:
                import traceback
                traceback.print_exc()
        root.after(3000, _test_scroll)

    # ---- Mac 打包验证钩子：直接调用单机型状态动画导出，检查冻结环境中的 PyAV / 字体是否可用
    _direct_export = os.environ.get('WALLSIM_MAC_TEST_DIRECT_EXPORT')
    if _direct_export:
        def _run_direct_export():
            _lg = _direct_export + '.log'
            try:
                _epkg = parse_tendies('/private/tmp/Tokyo_Ghoul.tendies')
                _edev = next(d for d in DEVICES if d[0].startswith('iPhone 16 Pro (6.3'))
                _eres, _eerrs = export_single_state_animations_batch(
                    [('/private/tmp/Tokyo_Ghoul.tendies', _epkg)], _edev, _direct_export,
                    'center', True, None, thumb_h=600, fps=15)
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

    # ---- macOS 放大预览自动化测试钩子（WALLSIM_MAC_TEST_ZOOM_STEPS）
    _zsteps = os.environ.get('WALLSIM_MAC_TEST_ZOOM_STEPS')
    if _zsteps:
        import subprocess as _sp
        _zlog_path = os.environ.get('WALLSIM_MAC_TEST_ZOOM_LOG', '/tmp/wallsim_zoom_test.log')

        def _zlog(msg):
            try:
                with open(_zlog_path, 'a', encoding='utf-8') as _zf:
                    _zf.write(msg + '\n')
            except Exception:
                pass

        def _zstate_str():
            _sv = ''
            try:
                _cur = state.get('src')
                _m = None
                if state.get('states') and _cur is not None:
                    for _k, _v in state['states'].items():
                        if _v is _cur:
                            _m = _k
                _sv = ' var=%s src=%s ov=%s/%s yview=%s' % (
                state_var.get(), _m,
                zoom_overlay.winfo_manager() if zoom_overlay.winfo_exists() else 'gone',
                zoom_overlay.winfo_ismapped() if zoom_overlay.winfo_exists() else 'gone',
                tuple(round(v, 3) for v in cv.yview()))
            except Exception:
                pass
            z = state.get('zoom')
            if z is None:
                return 'zoom=None' + _sv
            st = z.get('_stats') or [0, 0.0, 0.0]
            return ('zoom=on dev=%s kind=%s scale=%.3f ox=%.1f oy=%.1f tw=%d TH=%d vw=%d vh=%d gpu=%s state=%s frames=%d avg_ms=%.1f draw_ms=%.1f fast_ms=%.1f hq_ms=%.1f' % (
                z['dev'][0], z['kind'], z['scale'], z['ox'], z['oy'], z['tw'], z['TH'],
                z.get('vw', 0), z.get('vh', 0), z.get('rend_gpu'), z.get('state_name'),
                st[0], (st[1] / st[0] * 1000.0) if st[0] else 0.0, z.get('_last_ms', 0.0),
                z.get('_last_fast_ms', 0.0), z.get('_last_hq_ms', 0.0))) + _sv

        def _zfind_cell(want):
            want = (want or '1').strip().lower()
            idx = 0
            if want not in ('1', 'first'):
                for k, c in enumerate(cells):
                    if want == str(k) or want == str(k + 1) or want in c['dev'][0].lower():
                        idx = k
                        break
            return min(idx, len(cells) - 1)

        def _zrun_step(tok):
            tok = tok.strip()
            if not tok:
                return
            if tok.startswith('enter'):
                parts = tok.split(':', 1)
                want = parts[1].strip() if len(parts) > 1 else '1'
                if not cells:
                    _zlog('enter skipped: no cells')
                    return
                idx = _zfind_cell(want)
                c = cells[idx]
                _t0 = time.monotonic()
                enter_zoom(c.get('di', idx), c['dev'], c.get('spec', ''), c.get('tstate'))
                _zlog('enter[%s] cost_ms=%.0f  %s' % (c['dev'][0], (time.monotonic() - _t0) * 1000.0, _zstate_str()))
            elif tok.startswith('clickcard'):
                parts = tok.split(':', 1)
                want = parts[1].strip() if len(parts) > 1 else '1'
                if not cells:
                    _zlog('clickcard skipped: no cells')
                    return
                idx = _zfind_cell(want)
                c = cells[idx]
                class _E:
                    pass
                e1 = _E()
                e1.x_root = 500
                e1.y_root = 400
                _zoom_cell_down(e1, c.get('di', idx), c['dev'], c.get('spec', ''), c.get('tstate'))
                e2 = _E()
                e2.x_root = 502
                e2.y_root = 401
                _zoom_cell_up(e2)
                _zlog('clickcard[%s]  %s' % (c['dev'][0], _zstate_str()))
            elif tok.startswith('wheel:'):
                body = tok.split(':', 1)[1]
                fx, fy = 0.5, 0.5
                if '@' in body:
                    body, fp = body.split('@', 1)
                    try:
                        fx, fy = [float(v) for v in fp.split(',')]
                    except Exception:
                        pass
                n = int(float(body))
                vw = zoom_canvas.winfo_width()
                vh = zoom_canvas.winfo_height()
                _t0 = time.monotonic()
                _zoom_scale_apply(vw * fx, vh * fy, n)
                _zlog('wheel %d cost_ms=%.0f  %s' % (n, (time.monotonic() - _t0) * 1000.0, _zstate_str()))
            elif tok.startswith('pan:'):
                dx, dy = [float(v) for v in tok.split(':', 1)[1].split(',')]
                z = state.get('zoom')
                if z is not None:
                    z['ox'] += dx
                    z['oy'] += dy
                    _zoom_clamp(z, zoom_canvas.winfo_width(), zoom_canvas.winfo_height())
                    _zoom_redraw()
                _zlog('pan %s  %s' % (tok, _zstate_str()))
            elif tok.startswith('drag:'):
                # 走真实的按下-拖动-松开处理函数
                dx, dy = [float(v) for v in tok.split(':', 1)[1].split(',')]

                class _D:
                    pass
                z = state.get('zoom')
                if z is not None:
                    p1 = _D()
                    p1.x_root, p1.y_root = 600.0, 500.0
                    _zoom_on_press(p1)
                    p2 = _D()
                    p2.x_root, p2.y_root = 600.0 + dx, 500.0 + dy
                    _zoom_on_drag(p2)
                    _zoom_on_release(p2)
                _zlog('drag %s  %s' % (tok, _zstate_str()))
            elif tok == 'dbl':
                _zoom_reset()
                _zlog('dbl  %s' % _zstate_str())
            elif tok.startswith('state:'):
                nm = tok.split(':', 1)[1].strip()
                _pick_state_btn(nm)
                _zlog('state %s  %s' % (nm, _zstate_str()))
            elif tok == 'play':
                toggle_play()
                _zlog('play  %s' % _zstate_str())
            elif tok == 'pause':
                if state.get('playing'):
                    toggle_play()
                _zlog('pause  %s' % _zstate_str())
            elif tok == 'esc':
                _on_escape()
                _zlog('esc  %s' % _zstate_str())
            elif tok == 'close':
                zoom_close_btn.invoke()
                _zlog('close  %s' % _zstate_str())
            elif tok.startswith('shot:'):
                pth = tok.split(':', 1)[1]
                _zlog('shot %s  %s' % (pth, _zstate_str()))
                try:
                    _sp.run(['/usr/sbin/screencapture', '-x', pth], timeout=10)
                except Exception as _se:
                    _zlog('shot fail %r' % (_se,))
            elif tok.startswith('evwheel:'):
                d = int(float(tok.split(':', 1)[1]))
                vw = zoom_canvas.winfo_width()
                vh = zoom_canvas.winfo_height()
                try:
                    zoom_canvas.event_generate('<MouseWheel>', x=int(vw * 0.5), y=int(vh * 0.4), delta=d)
                    root.update_idletasks()
                except Exception as ex:
                    _zlog('evwheel err %r' % (ex,))
                _zlog('evwheel %d  %s' % (d, _zstate_str()))
            elif tok.startswith('evtouchpad:'):
                dy = int(float(tok.split(':', 1)[1]))
                vw = zoom_canvas.winfo_width()
                vh = zoom_canvas.winfo_height()
                try:
                    zoom_canvas.event_generate('<TouchpadScroll>', x=int(vw * 0.5), y=int(vh * 0.5),
                                               delta=dy & 0xffff)
                    root.update_idletasks()
                except Exception as ex:
                    _zlog('evtouchpad err %r' % (ex,))
                _zlog('evtouchpad %d  %s' % (dy, _zstate_str()))
            elif tok == 'evdbl':
                vw = zoom_canvas.winfo_width()
                vh = zoom_canvas.winfo_height()
                try:
                    zoom_canvas.event_generate('<Double-Button-1>', x=int(vw * 0.5), y=int(vh * 0.5))
                    root.update_idletasks()
                except Exception as ex:
                    _zlog('evdbl err %r' % (ex,))
                _zlog('evdbl  %s' % _zstate_str())
            elif tok.startswith('resize:'):
                wh = tok.split(':', 1)[1]
                try:
                    root.geometry(wh)
                    root.update_idletasks()
                except Exception as ex:
                    _zlog('resize err %r' % (ex,))
                _zlog('resize %s  %s' % (wh, _zstate_str()))
            elif tok.startswith('gscroll:'):
                import types as _types
                n = int(float(tok.split(':', 1)[1]))
                for _ in range(abs(n)):
                    mouse_wheel(_types.SimpleNamespace(delta=-1 if n > 0 else 1))
                root.update_idletasks()
                _zlog('gscroll %d  %s' % (n, _zstate_str()))
            elif tok.startswith('all:'):
                which = tok.split(':', 1)[1].strip()
                try:
                    (btn_ipad_all if which == 'ipad' else btn_all).invoke()
                except Exception:
                    pass
                _zlog('all %s cells=%d  %s' % (which, len(cells), _zstate_str()))
            elif tok == 'upd':
                try:
                    root.update_idletasks()
                    root.update()
                except Exception:
                    pass
                _zlog('upd  %s' % _zstate_str())
            elif tok.startswith('log:'):
                _zlog(tok.split(':', 1)[1] + '  ' + _zstate_str())
            elif tok == 'quit':
                _zlog('quit')
                try:
                    _stop_play()
                except Exception:
                    pass
                root.after(150, root.destroy)
            else:
                _zlog('unknown step %r' % tok)

        def _zrun_script():
            try:
                items = []
                for raw in _zsteps.split(';'):
                    raw = raw.strip()
                    if not raw:
                        continue
                    delay = 250
                    if raw.startswith('wait:'):
                        items.append((int(float(raw.split(':', 1)[1])), None))
                        continue
                    if raw.startswith('@'):
                        head, _sep, rest = raw.partition(' ')
                        try:
                            delay = int(float(head[1:]))
                        except Exception:
                            delay = 250
                        raw = rest.strip()
                    items.append((delay, raw))

                def _next(i):
                    if i >= len(items):
                        _zlog('script done')
                        return
                    delay, tok = items[i]
                    if tok is None:
                        root.after(max(1, delay), lambda: _next(i + 1))
                        return

                    def _go():
                        try:
                            _zrun_step(tok)
                        except Exception:
                            import traceback
                            _zlog('step error (%s): %s' % (tok, traceback.format_exc().replace('\n', ' | ')))
                        root.after(1, lambda: _next(i + 1))
                    root.after(max(1, delay), _go)
                root.after(2400, lambda: _next(0))
            except Exception:
                import traceback
                _zlog('script parse error: ' + traceback.format_exc())
        _zrun_script()

    _mac_log = os.environ.get('WALLSIM_MAC_TEST_LOG')
    if _mac_log:
        def _mac_dump_log():
            try:
                with open(_mac_log, 'w', encoding='utf-8') as _f:
                    _f.write('src=%s\n' % state.get('src_name'))
                    _f.write('gpu=%s\n' % gpu_lbl.cget('text'))
                    _f.write('play=%s\n' % state.get('playing'))
                    _f.write('cells=%d\n' % len(cells))
                    _f.write('btn=%s\n' % play_btn.cget('text'))
                    _f.write('state=%s\n' % state_var.get())
                    _f.write('play_state=%s\n' % play_btn.cget('state'))
                    _f.write('triple_cells=%d\n' % sum(1 for _c in cells if _c.get('tstate')))
                    _f.write('stat=%s\n' % stat_lbl.cget('text'))
                    _f.write('orient=%s\n' % state.get('orient'))
                    _f.write('dnd=%s\n' % (TkinterDnD is not None and hasattr(root, 'drop_target_register')))
                    _f.write('zoom=%s\n' % _zdump_zoom())
                    try:
                        _f.write('geom=%d,%d,%d,%d\n' % (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()))
                    except Exception:
                        pass
            except Exception as _e:
                pass
            root.after(1200, _mac_dump_log)
        root.after(3200, _mac_dump_log)

    # 启动时不自动加载任何壁纸，保持空状态等用户拖入或打开
    def _native_safe_shutdown():
        try:
            _native_shutdown()
        except Exception:
            pass
    def _on_close_root():
        _native_safe_shutdown()
        try:
            root.destroy()
        except Exception:
            pass
    try:
        root.protocol('WM_DELETE_WINDOW', _on_close_root)
    except Exception:
        pass
    try:
        import atexit as _atexit
        _atexit.register(_native_safe_shutdown)
    except Exception:
        pass
    _test_gif_out = os.environ.get('WALLSIM_TEST_GIF_EXPORT')
    if _test_gif_out:
        def _run_test_gif():
            try:
                _gpkg = os.environ.get('WALLSIM_TEST_GIF_PKG') or os.path.expanduser('~/Downloads/touka.tendies')
                _gpkg2 = os.environ.get('WALLSIM_TEST_GIF_PKG2')
                _gpths = [_gpkg] + ([_gpkg2] if _gpkg2 else [])
                _gdev_nm = os.environ.get('WALLSIM_TEST_GIF_DEV') or 'iPhone 18 Pro (6.3'
                _gi = next((i for i, d in enumerate(DEVICES) if d[0].startswith(_gdev_nm)), None)
                if _gi is not None:
                    for _j, _v in enumerate(dev_vars):
                        _v.set(_j == _gi)
                    refresh()
                    _log('TEST: 已选机型 %s' % DEVICES[_gi][0])
                if os.environ.get('WALLSIM_TEST_GIF_NODIALOG') == '1':
                    messagebox.showinfo = lambda *a, **k: _log('DIALOG showinfo: %r' % (a[:2],))
                    messagebox.showerror = lambda *a, **k: _log('DIALOG showerror: %r' % (a[:2],))
                _log('TEST: 触发 export_state_gif_batch out=%s' % _test_gif_out)
                export_state_gif_batch(paths=_gpths, outdir=_test_gif_out)
            except Exception:
                import traceback as _tb
                _log('TEST: GIF 触发异常\n' + _tb.format_exc())
        _gac = os.environ.get('WALLSIM_TEST_GIF_AUTOCLOSE_MS')
        if _gac:
            def _test_gif_auto_close():
                _log('TEST: GIF 自动关闭窗口')
                try:
                    root.destroy()
                except Exception:
                    pass
                _log('TEST: root.destroy 已调用')
            root.after(int(_gac), _test_gif_auto_close)
        root.after(int(os.environ.get('WALLSIM_TEST_GIF_AT', '2400')), _run_test_gif)

    root.mainloop()
    _native_safe_shutdown()
    # pyglet 隐藏 GL 窗口在解释器退出阶段的析构顺序问题，在 macOS 上用过显卡渲染后
    # 正常退出时可能触发段错误（系统弹“意外退出”）；这里刷完输出直接结束进程。
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(0)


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
    _DIRECT_LEAK['root'] = root
    try:
        root.report_callback_exception = _tk_exc_hook
    except Exception:
        pass
    root.title(APP_FULL_TITLE)
    _fit_window(root)
    root.configure(bg=BG)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('TFrame', background=BG)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('TLabel', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.configure('Sub.TLabel', background=PANEL, foreground=SUB, font=(_UI_FONT, _us(8)))
    style.configure('Title.TLabel', background=PANEL, foreground=FG, font=(_UI_FONT, _us(14), 'bold'))
    style.configure('TCheckbutton', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.map('TCheckbutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TButton', background=CARD, foreground=FG, borderwidth=0,
                    font=(_UI_FONT, _us(10)), padding=(10, 6))
    style.map('TButton', background=[('active', '#2d3345'), ('disabled', '#1a1d26')],
              foreground=[('disabled', '#5c6475')])
    style.configure('Accent.TButton', background=ACC, foreground='#ffffff', font=(_UI_FONT, _us(10), 'bold'))
    style.map('Accent.TButton', background=[('active', '#3d78e8')])
    style.configure('TRadiobutton', background=PANEL, foreground=FG, font=(_UI_FONT, _us(10)))
    style.map('TRadiobutton', background=[('active', PANEL)], foreground=[('active', FG)])
    style.configure('TCombobox', fieldbackground=CARD, background=CARD, foreground=FG)
    style.configure('TEntry', fieldbackground=CARD, foreground=FG, insertcolor=FG)
    style.configure('List.TFrame', background=LISTBG)
    style.configure('Dev.TCheckbutton', background=LISTBG, foreground=FG, font=(_UI_FONT, _us(9)), padding=(0, 0))
    style.map('Dev.TCheckbutton', background=[('active', LISTBG)], foreground=[('active', FG)])
    style.configure('DevTag.TLabel', background=LISTBG, foreground=SUB, font=(_UI_FONT, _us(7)))
    style.configure('Tab.TButton', background=CARD, foreground=SUB, borderwidth=0,
                    font=(_UI_FONT, _us(10)), padding=(10, 6))
    style.map('Tab.TButton', background=[('active', '#2d3345')])
    style.configure('TabSel.TButton', background=ACC, foreground='#ffffff', borderwidth=0,
                    font=(_UI_FONT, _us(10), 'bold'), padding=(10, 6))
    style.map('TabSel.TButton', background=[('active', '#3d78e8')])

    state = dict(src=None, src_name='（未载入）', states=None, cur_state='Locked',
                 base_w=402, base_h=874, parsed=None, playing=False, t0=0.0,
                 orient='portrait', t_frozen=0.0, dirty=True, scroll=0.0, scroll_target=0.0,
                 content_h=0.0, drag=None, prev_down=False, frames=0)
    # v1.3.36: 启动默认只勾选「iPhone 18 Pro (6.3″)」一个机型（单一机型才走原生预览）
    _default_iphone_names = {'iPhone 18 Pro (6.3″)'}
    dev_vars = [tk.BooleanVar(value=(d[0] in _default_iphone_names)) for d in DEVICES]
    anchor_var = tk.StringVar(value='center')
    ui_var = tk.BooleanVar(value=True)
    bw_var = tk.StringVar(value='402')
    bh_var = tk.StringVar(value='874')

    # ---- 左侧控制面板
    left = ttk.Frame(root, style='Panel.TFrame', width=(380 if _IS_MAC else 340), padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    _title_row = ttk.Frame(left, style='Panel.TFrame')
    _title_row.pack(fill='x')
    ttk.Label(_title_row, text=APP_TITLE, style='Title.TLabel').pack(side='left')
    _ver_lbl = tk.Label(_title_row, text='v' + APP_VERSION, bg=PANEL, fg=SUB,
                        font=(_UI_FONT, _us(8)), cursor='hand2')
    _ver_lbl.pack(side='right', pady=(3, 0))
    def _show_version_info(event=None):
        try:
            messagebox.showinfo('版本信息', '%s\n\n版本：v%s\n平台：%s' % (
                APP_TITLE, APP_VERSION,
                'Windows' if sys.platform.startswith('win') else ('macOS' if sys.platform == 'darwin' else sys.platform)))
        except Exception:
            pass
    _ver_lbl.bind('<Button-1>', _show_version_info)
    ttk.Label(left, text='拖入 .tendies / .tendiex / 预览图，查看各机型裁切效果',
              style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300), justify='left').pack(anchor='w', pady=(1, 4))

    RoundButton(left, text='① 打开预览图片 (PNG/JPG/IOS 帧)…', command=lambda: pick_image(), height=34, radius=13).pack(fill='x', pady=2)
    RoundButton(left, text='① 打开 .tendies / .tendiex 包（渲染三态帧）…', command=lambda: pick_tendies(), height=34, radius=13).pack(fill='x', pady=2)
    src_lbl = ttk.Label(left, text='图片：' + state['src_name'], style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
    src_lbl.pack(anchor='w', pady=(4, 1))
    ttk.Label(left, text='💡 拖入打开 · 点击机型卡片可放大预览（滚轮缩放）', style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300)).pack(anchor='w', pady=(0, 4))

    st_frame = ttk.Frame(left, style='Panel.TFrame')
    st_frame.pack(fill='x', pady=(1, 2))
    ttk.Label(st_frame, text='状态帧：').pack(side='left')
    state_var = tk.StringVar(value='Locked')
    state_cb = ttk.Combobox(st_frame, textvariable=state_var, values=['Locked', 'Unlock', 'Sleep', TRIPLE_STATE],
                            state='disabled', width=10)
    state_cb.pack(side='left')
    state_cb.bind('<<ComboboxSelected>>', lambda e: on_state_change())
    _vf = ttk.Frame(left, style='Panel.TFrame')
    _vf.pack(fill='x', pady=(2, 1))
    ttk.Label(_vf, text='外观变体：').pack(side='left')
    variant_var = tk.StringVar(value='默认')
    _variant_labels = []
    def _pick_variant(idx):
        p_ = state.get('pkg_path')
        if not p_ or not state.get('states'):
            return
        try:
            idx = int(idx)
            if idx < 0 or idx >= len(_variant_labels):
                return
            variant_var.set(_variant_labels[idx])
            variant_btn.config(text=_variant_labels[idx] + '  ▾', state='normal')
            if idx == int(state.get('variant_index', 0) or 0):
                return
            load_tendies_file(p_, variant=idx, password=state.get('pkg_pw'))
        except Exception as e:
            messagebox.showerror('切换外观变体失败', str(e))
    def _open_variant_menu():
        if len(_variant_labels) <= 1:
            return
        try:
            _m = tk.Menu(_vf, tearoff=0)
            _cur = int(state.get('variant_index', 0) or 0)
            for _i, _lab in enumerate(_variant_labels):
                _txt = ('✓ ' + _lab) if _i == _cur else ('    ' + _lab)
                _m.add_command(label=_txt, command=lambda i=_i: _pick_variant(i))
            _bx = variant_btn._canvas.winfo_rootx()
            _by = variant_btn._canvas.winfo_rooty() + variant_btn._canvas.winfo_height()
            _m.tk_popup(_bx, _by)
        except Exception as e:
            try:
                _log('variant menu error: ' + str(e))
            except Exception:
                pass
    variant_btn = RoundButton(_vf, text='默认', command=_open_variant_menu, height=28, radius=10)
    variant_btn.pack(side='left', fill='x', expand=True, padx=(2, 0))
    def _sync_variant_combo(pkg_=None):
        try:
            vals = (pkg_ or {}).get('variants') if pkg_ else None
            if vals and len(vals) > 1:
                labels = [str(v.get('label') or ('变体%d' % (i + 1))) for i, v in enumerate(vals)]
                _variant_labels[:] = labels
                cur = int(pkg_.get('variant_index', 0) or 0)
                txt = labels[cur] if 0 <= cur < len(labels) else labels[0]
                variant_var.set(txt)
                variant_btn.config(text=txt + '  ▾', state='normal')
            else:
                _variant_labels[:] = []
                variant_var.set('默认')
                variant_btn.config(text='默认（无多外观）', state='disabled')
        except Exception:
            pass
    play_btn = RoundButton(left, text='▶ 播放动画', command=lambda: toggle_play(), state='disabled', height=32, radius=12)
    play_btn.pack(fill='x', pady=(0, 1))

    def _update_play_btn_state():
        pkg_ = state.get('parsed')
        if state_var.get() == TRIPLE_STATE and state.get('states'):
            try:
                _stop_play()
            except Exception:
                state['playing'] = False
            try:
                play_btn.config(state='disabled', text='▶ 播放动画（三态为静态帧）')
            except Exception:
                pass
        elif pkg_ is not None and pkg_.get('anim_count', 0) > 0:
            try:
                play_btn.config(state='normal', text='▶ 播放动画')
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
    gpu_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
    gpu_lbl.pack(anchor='w', pady=(0, 2))

    size_frame = ttk.Frame(left, style='Panel.TFrame')
    size_frame.pack(fill='x', pady=(2, 2))
    ttk.Label(size_frame, text='原画尺寸(pt)：').pack(side='left')
    bw_entry = tk.Entry(size_frame, textvariable=bw_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
                        relief='flat', font=(_UI_FONT, _us(10)))
    bw_entry.pack(side='left', padx=2)
    ttk.Label(size_frame, text='×').pack(side='left')
    bh_entry = tk.Entry(size_frame, textvariable=bh_var, width=5, bg=CARD, fg=FG, insertbackground=FG,
                        relief='flat', font=(_UI_FONT, _us(10)))
    bh_entry.pack(side='left', padx=2)
    ttk.Label(size_frame, text='（回车应用）', style='Sub.TLabel').pack(side='left', padx=2)
    for _e in (bw_entry, bh_entry):
        _e.bind('<Return>', lambda ev: refresh(reset_scroll=False))
        _e.bind('<FocusOut>', lambda ev: refresh(reset_scroll=False))

    af = ttk.Frame(left, style='Panel.TFrame')
    af.pack(fill='x', pady=2)
    ttk.Label(af, text='裁切重心：').pack(side='left')
    for txt, val in (('居中', 'center'), ('靠上', 'top'), ('靠下', 'bottom')):
        ttk.Radiobutton(af, text=txt, value=val, variable=anchor_var,
                        command=lambda: refresh(reset_scroll=False)).pack(side='left', padx=2)
    ttk.Checkbutton(left, text='叠加模拟锁屏界面（时钟 / 灵动岛 / 刘海）', variable=ui_var,
                    command=lambda: refresh(reset_scroll=False)).pack(anchor='w', pady=(3, 4))

    ttk.Separator(left).pack(fill='x', pady=2)
    ttk.Label(left, text='机型（选一组切换，勾选要一起对比的）', style='Sub.TLabel').pack(anchor='w')

    n_iph = len(IPHONE_DEVICES)
    n_ipad = len(IPAD_DEVICES)
    _mismatch_warned = set()
    def _warn_if_mismatch(indices=None):
        try:
            pkg_ = state.get('parsed')
            if not pkg_ or not pkg_.get('_v2'):
                return
            fam = str(pkg_.get('family') or '').lower()
            if fam not in ('iphone', 'ipad'):
                return
            if indices is None:
                indices = [k for k, v in enumerate(dev_vars) if v.get()]
            bad = any((fam == 'iphone' and k >= n_iph) or (fam == 'ipad' and k < n_iph) for k in indices)
            if not bad:
                return
            key = (state.get('pkg_path') or state.get('src_name'), fam)
            if key in _mismatch_warned:
                return
            _mismatch_warned.add(key)
            if fam == 'iphone':
                msg = '这个壁纸包是专为 iPhone 设计的。\n\n当前勾选了 iPad 机型，切换到 iPad 时可能会裁切、留边或显示不完整（不是渲染出错）。'
            else:
                msg = '这个壁纸包是专为 iPad 设计的。\n\n当前勾选了 iPhone 机型，切换到 iPhone 时可能会裁切或显示不完整（不是渲染出错）。'
            try:
                if not os.environ.get('WALLSIM_MAC_TEST_PKG'):
                    messagebox.showwarning('机型不匹配提醒', msg, parent=root)
            except Exception:
                pass
        except Exception:
            pass

    tab_bar = ttk.Frame(left, style='Panel.TFrame')
    tab_bar.pack(fill='x', pady=(2, 2))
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

    dev_box = ttk.Frame(left, style='Panel.TFrame', height=152)
    dev_box.pack(fill='x', pady=(0, 1))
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
            _warn_if_mismatch([i])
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
        if on:
            _warn_if_mismatch(list(range(start, start + count)))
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
        bf.pack(fill='x', pady=(2, 1))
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

    ttk.Separator(left).pack(fill='x', pady=4)
    btn_export_sheet = RoundButton(left, text='💾 导出对比图…', style='Accent.TButton', command=lambda: export_sheet(), height=36, radius=14)
    btn_export_sheet.pack(fill='x', pady=2)
    exp2 = ttk.Frame(left, style='Panel.TFrame')
    exp2.pack(fill='x', pady=(0, 2))
    btn_export_states = RoundButton(exp2, text='🖼 三态图…', command=lambda: export_states(), height=32, radius=12)
    btn_export_states.pack(side='left', expand=True, fill='x')
    btn_export_video = RoundButton(exp2, text='🎬 视频…', command=lambda: export_video(), height=32, radius=12)
    btn_export_video.pack(side='left', expand=True, fill='x', padx=(6, 0))
    stat_lbl = ttk.Label(left, text='', style='Sub.TLabel', wraplength=(344 if _IS_MAC else 300))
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
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    rc = wintypes.RECT()
    user32.GetClientRect(fh, ctypes.byref(rc))
    gl_w = max(64, rc.right)
    gl_h = max(64, rc.bottom)

    gl_win = pyglet.window.Window(width=gl_w, height=gl_h, caption=APP_FULL_TITLE,
                                  resizable=False,
                                  style=pyglet.window.Window.WINDOW_STYLE_BORDERLESS,
                                  visible=False, vsync=False, file_drops=True)
    _DIRECT_LEAK['gl'] = gl_win
    gl_hwnd = gl_win._hwnd
    user32.SetParent(gl_hwnd, fh)
    _st = user32.GetWindowLongW(gl_hwnd, -16)
    _st = (_st & ~(0x00C00000 | 0x00040000)) | 0x40000000 | 0x10000000
    user32.SetWindowLongW(gl_hwnd, -16, _st)
    user32.MoveWindow(gl_hwnd, 0, 0, gl_w, gl_h, True)
    user32.ShowWindow(gl_hwnd, 5)
    gl_ctx = _make_direct_ctx(gl_win)
    gpu_lbl.config(text='🎮 显卡直绘：%s（无回读）' % gl_ctx['renderer'])

    label_cache = {}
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
        """按每张卡片的真实宽度流式排布并逐行居中，横屏宽卡不会再和相邻列重叠。"""
        if not cells:
            state['content_h'] = 0.0
            return
        pad_x = 9.0
        gap_x = 26.0
        usable = max(1.0, gl_w - pad_x * 2.0)
        row = 0
        row_items = []
        row_w = 0.0
        def _flush(items, r, width):
            start_x = max(pad_x, (gl_w - width) / 2.0)
            cx = start_x
            for c in items:
                c['cx'] = cx + c['item_w'] / 2.0
                c['x'] = cx
                c['y'] = 10.0 + r * ROW_H
                cx += c['item_w'] + gap_x
        for c in cells:
            tw_l = c['title'][1]
            sw_l = c['spec'][1]
            c['item_w'] = float(max(c['tw'], tw_l, sw_l)) + 18.0
            if row_items and (c.get('row_start') or row_w + gap_x + c['item_w'] > usable):
                _flush(row_items, row, row_w)
                row += 1
                row_items = []
                row_w = 0.0
            if not row_items:
                row_w = c['item_w']
            else:
                row_w += gap_x + c['item_w']
            row_items.append(c)
        _flush(row_items, row, row_w)
        state['content_h'] = (row + 1) * ROW_H + 10.0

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
            font = _load_font(F_CNB if bold else F_CN, size)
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
        if with_ui:
            _p = _ui_parts(tw, TH, top, pt_w=W)
            ui_t = Image.alpha_composite(_p['hw'], _p['lock'])
        else:
            ui_t = None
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
            # 「三态」：直接用载入时缓存的三帧（Locked / Unlock / Sleep）做缩略图，不再创建渲染器/重新渲染
            for idx, dev in sel:
                name = dev[0]
                spec_rec = make_label(name, 9, False, GREEN_RGBA)
                for ci, st in enumerate(STATE_ORDER):
                    src_st = state['states'][st]
                    key = (id(src_st), idx, bw, bh, anchor, with_ui, GRID_TH, orient, st)
                    rec = img_tex_cache.get(key)
                    if rec is None:
                        im = fast_thumb(src_st, bw, bh, dev, anchor, with_ui, GRID_TH)
                        tex = _gl_make_tex(gl_ctx, im)
                        rec = (tex, im.width, im.height)
                        img_tex_cache[key] = rec
                    tex, tw, th = rec
                    title_rec = make_label('%s · %s' % (st, STATE_CN[st]), 12, True, FG_RGBA)
                    new_cells.append(dict(kind='img', idx=idx, dev=dev, tex=tex, tw=tw, TH=th,
                                          title=title_rec, spec=spec_rec, tstate=st,
                                          row_start=(ci == 0)))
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
            return
        for idx, dev in sel:
            name, W, H, sc, top = dev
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
                key = (id(pkg), idx, bw, bh, anchor, with_ui, GRID_TH, orient)
                rend = gpu_cache.get(key)
                if rend is None or getattr(rend, '_closed', False):
                    if pkg.get('use_cpu'):
                        rend = CpuDirectDevice(gl_ctx, pkg, dev, bw, bh, anchor, with_ui, GRID_TH)
                    else:
                        rend = GpuDirectDevice(gl_ctx, pkg, dev, bw, bh, anchor, with_ui, GRID_TH)
                    gpu_cache[key] = rend
                new_cells.append(dict(kind='pkg', idx=idx, dev=dev, rend=rend,
                                      tw=rend.tw, TH=GRID_TH, title=title_rec, spec=spec_rec))
            else:
                key = (id(src), idx, bw, bh, anchor, with_ui, GRID_TH, orient)
                rec = img_tex_cache.get(key)
                if rec is None:
                    im = fast_thumb(src, bw, bh, dev, anchor, with_ui, GRID_TH)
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
        if pkg is None or pkg['anim_count'] <= 0:
            return
        if state_var.get() == TRIPLE_STATE:
            return
        if state['playing']:
            _stop_play()
        else:
            state['playing'] = True
            state['t0'] = time.monotonic()
            state['t_frozen'] = 0.0
            play_btn.config(text='⏸ 暂停动画')
            state['dirty'] = True

    def load_image_file(path):
        nonlocal last_cfg
        img = Image.open(path).convert('RGB')
        clear_img_cache()
        clear_gpu_cache()
        last_cfg[0] = None
        state['src'] = img
        state['src_name'] = os.path.basename(path)
        state.pop('pkg_path', None); state.pop('pkg_pw', None); state['variant_index'] = 0
        try:
            _sync_variant_combo(None)
        except Exception:
            pass
        state['states'] = None
        state['parsed'] = None
        state['playing'] = False
        state['t_frozen'] = 0.0
        state['cur_state'] = 'Locked'
        play_btn.config(state='disabled', text='▶ 播放动画')
        src_lbl.config(text='图片：%s（%d×%d px）' % (state['src_name'], img.width, img.height))
        state_var.set('Locked')
        state_cb.config(state='disabled')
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

    def load_tendies_file(p, variant=None, password=None):
        nonlocal last_cfg
        state['playing'] = False
        pw = password if password is not None else os.environ.get('WALLSIM_TEST_TENDIEX_PW')
        while True:
            try:
                pkg = parse_tendies(p, password=pw, variant=variant)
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
        states = {s: render_tendies_frame(pkg, s, 0.0, scale=STATE_CACHE_SCALE, preview=True) for s in ('Locked', 'Unlock', 'Sleep')}
        pw, ph = pkg['W'], pkg['H']
        clear_img_cache()
        clear_gpu_cache()
        last_cfg[0] = None
        state['parsed'] = pkg
        state['states'] = states
        state['cur_state'] = 'Locked'
        state['t_frozen'] = 0.0
        state_var.set('Locked')
        state_cb.config(state='readonly')
        state['src'] = states['Locked']
        state['src_name'] = os.path.basename(p)
        state['pkg_path'] = p
        state['pkg_pw'] = pw
        state['variant_index'] = int(pkg.get('variant_index', 0) or 0)
        _sync_variant_combo(pkg)
        _warn_if_mismatch()
        if pkg['anim_count'] > 0:
            play_btn.config(state='normal', text='▶ 播放动画')
            src_lbl.config(text='壁纸包：%s（%d×%d pt，%d 条动画，周期 %.1fs）'
                           % (os.path.basename(p), pw, ph, pkg['anim_count'], pkg['period']))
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
            if name == TRIPLE_STATE:
                state['playing'] = False
                _update_play_btn_state()
                refresh(reset_scroll=False)
            elif name in state['states']:
                was_triple = bool(state.get('triple_view'))
                state['src'] = state['states'][name]
                state['cur_state'] = name
                state['t_frozen'] = 0.0
                if state.get('playing'):
                    state['t0'] = time.monotonic()
                if was_triple:
                    _update_play_btn_state()
                    refresh(reset_scroll=False)
                state['dirty'] = True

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
        for _b in (btn_export_sheet, btn_export_states, btn_export_video):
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

    def _handle_dropped(p):
        try:
            low = p.lower()
            if low.endswith(('.tendies', '.tendiex')):
                load_tendies_file(p)
            elif low.endswith(('.png', '.jpg', '.jpeg', '.webp', '.bmp')):
                load_image_file(p)
        except Exception as e:
            try:
                import time as _time
                _lp = os.path.expanduser('~/Library/Logs/壁纸机型模拟器.log')
                os.makedirs(os.path.dirname(_lp), exist_ok=True)
                with open(_lp, 'a', encoding='utf-8') as _lf:
                    _lf.write('[%s] %s: %r\n' % (_time.strftime('%Y-%m-%d %H:%M:%S'), p, e))
                    import traceback as _tb
                    _tb.print_exc(file=_lf)
            except Exception:
                pass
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

        cur_state = state_var.get() if state_var.get() in ('Locked', 'Unlock', 'Sleep') else 'Locked'
        if cells:
            row_top = 10.0 - state['scroll']
            for c in cells:
                ry = c['y'] - state['scroll']
                if ry + ROW_H < 0 or ry > gl_h:
                    continue
                cx = c['cx']
                ttex, tw_l, th_l = c['title']
                stex, sw_l, sh_l = c['spec']
                gl_draw_tex(gl_ctx, ttex, round(cx - tw_l / 2.0), round(ry + 10), tw_l, th_l)
                gl_draw_tex(gl_ctx, stex, round(cx - sw_l / 2.0), round(ry + 32), sw_l, sh_l)
                px = round(cx - c['tw'] / 2.0)
                py = round(ry + 54)
                if c['kind'] == 'pkg':
                    c['rend'].draw_window(px, py, cur_state, t, gl_w, gl_h)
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
            with open(os.path.join(tempfile.gettempdir(), 'wall_sim_direct_error.log'),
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
                layout_cells()
            maxs = max(0.0, state['content_h'] - gl_h)
            state['scroll'] = max(0.0, min(state['scroll'], maxs))
            state['scroll_target'] = max(0.0, min(state['scroll_target'], maxs))
            state['dirty'] = True

        try:
            gl_win.dispatch_events()
        except Exception:
            pass

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.ScreenToClient(gl_hwnd, ctypes.byref(pt))
        mx, my = pt.x, pt.y
        inside = (0 <= mx < gl_w and 0 <= my < gl_h)
        down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        if down and not state['prev_down'] and inside:
            if mx >= gl_w - 16 and scrollbar_info() is not None:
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
                state['dirty'] = True
            else:
                state['drag'] = ('content', my, state['scroll_target'])
        elif down and state.get('drag'):
            d = state['drag']
            maxs = max(0.0, state['content_h'] - gl_h)
            if d[0] == 'content':
                v = d[2] - (my - d[1])
                v = max(0.0, min(maxs, v))
                state['scroll'] = v
                state['scroll_target'] = v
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
        if not down:
            state['drag'] = None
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
            per = pkg['period'] or 1.0
            t = (now - state['t0']) % per
            state['t_frozen'] = t
        else:
            t = state.get('t_frozen', 0.0)

        if playing or state.get('dirty') or state.get('drag'):
            _ds = time.monotonic()
            try:
                draw_scene(t)
                state['dirty'] = False
                if _collect_stats:
                    frame_costs.append(time.monotonic() - _ds)
            except Exception:
                try:
                    with open(os.path.join(tempfile.gettempdir(), 'wall_sim_direct_error.log'),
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
            clear_img_cache()
            clear_gpu_cache()
            if 'white_tex' in gl_ctx:
                gl_del_tex(gl_ctx['white_tex'])
            for tex, _w, _h in label_cache.values():
                gl_del_tex(tex)
            label_cache.clear()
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

    # 可选自动化测试钩子（不影响正常使用）
    _test_pkg = os.environ.get('WALLSIM_TEST_PKG')
    if _test_pkg and os.environ.get('WALLSIM_TEST_AUTODIALOG', '1') != '0':
        # v1.3.31: 自动化测试时模态弹窗会阻塞 load_tendies_file（后续 refresh/尺寸设置不执行），
        # 这里自动确认并把提示内容记到日志，真实用户环境不会走这里。
        def _test_autodialog(kind):
            def _auto(*a, **k):
                try:
                    _msg = ('%s | %s' % (kind, a[1] if len(a) > 1 else a[0] if a else ''))[:2000]
                    with open(os.environ.get('WALLSIM_TEST_DIALOG_LOG') or os.path.join(os.environ.get('TEMP', '.'), 'wallsim_test_dialog.log'), 'a', encoding='utf-8') as _df:
                        _df.write(_msg.replace('\n', '\\n') + '\n')
                except Exception:
                    pass
                return 'ok'
            return _auto
        for _dk in ('showwarning', 'showinfo', 'showerror', 'askyesno'):
            try:
                setattr(messagebox, _dk, _test_autodialog(_dk))
            except Exception:
                pass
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
        def _test_pick_state():
            state_var.set(_test_state)
            on_state_change()
        root.after(int(os.environ.get('WALLSIM_TEST_STATE_AT', '1000')), _test_pick_state)
    _resize = os.environ.get('WALLSIM_TEST_RESIZE')
    if _resize:
        root.after(500, lambda: root.geometry(_resize))
    _tab_seq = [t.strip() for t in (os.environ.get('WALLSIM_TEST_TAB') or '').split(',') if t.strip() in ('iphone', 'ipad')]
    for _ti, _tab in enumerate(_tab_seq):
        root.after(650 + _ti * 350, lambda _t=_tab: show_tab(_t))
    _chk_name = os.environ.get('WALLSIM_TEST_CHECK_NAME')
    if _chk_name:
        def _test_check_name():
            for _i, _d in enumerate(DEVICES):
                if _d[0] == _chk_name:
                    dev_vars[_i].set(True)
            refresh(reset_scroll=False)
        root.after(820, _test_check_name)
    _test_orient = os.environ.get('WALLSIM_TEST_ORIENT')
    if _test_orient in ('portrait', 'landscape'):
        root.after(780, lambda: set_orient(_test_orient))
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
                    with open(os.path.join(tempfile.gettempdir(), 'wall_sim_direct_error.log'),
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
    # Windows 专用 API（SetParent / WM_DROPFILES）不能用于 macOS；
    # macOS 使用 Tk 控制面板 + pyglet 离屏 OpenGL 缩略 GPU 合成。
    if not sys.platform.startswith('win'):
        _log('GUI: Mac Tk 模式启动')
        try:
            r = run_gui_tk()
            _log('GUI: Mac Tk 主循环正常返回')
            return r
        except BaseException:
            try:
                import traceback as _tb
                _log('GUI: Mac Tk 异常\n' + _tb.format_exc())
            except Exception:
                pass
            raise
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
        return run_gui_direct()
    except Exception:
        try:
            import tempfile
            with open(os.path.join(tempfile.gettempdir(), 'wall_sim_direct_error.log'), 'w', encoding='utf-8') as _f:
                import traceback
                _f.write(traceback.format_exc())
        except Exception:
            pass
        _cleanup_direct_leak()
        return run_gui_tk()


if __name__ == '__main__':
    if '--gpucheck' in sys.argv:
        info = gpu_info()
        p = os.path.join(tempfile.gettempdir(), 'wall_sim_gpucheck.txt')
        try:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(str(info))
        except Exception:
            pass
        sys.exit(0 if info else 1)
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    sys.exit(run_gui())
