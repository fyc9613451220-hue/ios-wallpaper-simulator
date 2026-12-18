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

from PIL import Image, ImageDraw, ImageFont

APP_TITLE = '壁纸机型模拟器'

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


def _draw_apple_battery(d, x_right, cy, scale, alpha=242, level=1.0):
    """画苹果 iOS 状态栏电池：圆角外框 + 右侧小帽 + 圆角内部填充。"""
    bw = 25.0 * scale
    bh = 12.0 * scale
    stroke = max(1, int(round(1.45 * scale)))
    x1 = x_right - bw
    y1 = cy - bh / 2.0
    x2 = x_right
    y2 = cy + bh / 2.0
    rad = max(2.0, bh * 0.31)
    col = (255, 255, 255, alpha)
    d.rounded_rectangle([x1, y1, x2, y2], radius=rad, outline=col, width=stroke)
    # 右侧电池小帽
    cap_gap = max(1.0, 0.9 * scale)
    cap_w = max(1.0, 2.1 * scale)
    cap_h = bh * 0.44
    d.rounded_rectangle([x2 + cap_gap, cy - cap_h / 2.0, x2 + cap_gap + cap_w, cy + cap_h / 2.0],
                        radius=max(1.0, cap_w / 2.0), fill=col)
    # 内部电量圆角填充，留出真实 iOS 那样的细白边空隙
    inset = stroke + max(1.0, 1.25 * scale)
    iw = (bw - inset * 2.0) * max(0.0, min(1.0, level))
    if iw > 1.0:
        d.rounded_rectangle([x1 + inset, y1 + inset, x1 + inset + iw, y2 - inset],
                            radius=max(1.0, rad - inset), fill=col)
    return x1 - cap_gap


def _draw_apple_wifi(d, cx, cy_base, scale, alpha=242):
    col = (255, 255, 255, alpha)
    wd = max(1, int(round(1.55 * scale)))
    center_y = cy_base - 0.5 * scale
    for rr in (10.5 * scale, 7.4 * scale, 4.3 * scale):
        d.arc([cx - rr, center_y - rr, cx + rr, center_y + rr],
              start=225, end=315, fill=col, width=wd)
    dr = max(1.2, 1.55 * scale)
    d.ellipse([cx - dr, center_y - dr, cx + dr, center_y + dr], fill=col)


def _draw_apple_signal(d, x_left, cy, scale, alpha=242):
    col = (255, 255, 255, alpha)
    bar_w = max(1.5, 2.8 * scale)
    gap = max(1.0, 2.0 * scale)
    bottom = cy + 5.8 * scale
    heights = (4.2, 6.6, 9.0, 11.4)
    for i, hh in enumerate(heights):
        bh = hh * scale
        bx = x_left + i * (bar_w + gap)
        d.rounded_rectangle([bx, bottom - bh, bx + bar_w, bottom],
                            radius=max(1.0, bar_w * 0.38), fill=col)


def _ui_layer(W, H, top):
    """生成透明底的模拟锁屏 UI 图层（时钟/日期/灵动岛/刘海/Duo 挖孔/苹果状态栏）。"""
    ui = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ui)
    u = min(W, H)
    landscape = W > H
    is_ipad = top == 'ipad'
    is_duo_outer = top == 'duo_outer'
    is_duo_inner = top == 'duo_inner'

    def text_shadow(xy, text, font, anchor, fill=(255, 255, 255, 238)):
        x, y = xy
        d.text((x, y + 2), text, font=font, anchor=anchor, fill=(0, 0, 0, 75))
        d.text((x, y), text, font=font, anchor=anchor, fill=fill)

    # ---- 状态栏（苹果风格）
    st_s = max(0.82, min(1.18, u / 402.0))
    sy = round(23 * st_s) if not is_ipad else round(25 * st_s)
    rm = round(max(20, min(42, W * 0.062)))
    alpha = 242

    if not is_duo_outer:
        # 右上角图标：电池 / Wi-Fi / 信号（iPad 无蜂窝信号条）
        batt_right = W - rm
        batt_left = _draw_apple_battery(d, batt_right, sy, st_s, alpha)
        wifi_center = batt_left - 12.5 * st_s
        _draw_apple_wifi(d, wifi_center, sy + 5.2 * st_s, st_s, alpha)
        if not is_ipad:
            wifi_left = wifi_center - 7.6 * st_s
            sig_w = (2.8 * 3 + 2.0 * 3) * st_s
            _draw_apple_signal(d, wifi_left - 5.0 * st_s - sig_w, sy, st_s, alpha)
        # 左上角运营商（iPhone 锁屏样式；Duo 大屏与 iPad 不显示）
        if top not in ('ipad', 'duo_inner'):
            f_car = _load_font(F_CNB, max(10, round(13 * st_s)))
            text_shadow((round(max(24, W * 0.062)), sy), '中国联通', f_car, 'lm', (255, 255, 255, 232))

    # ---- 顶部形态
    if top in ('island', 'island_small'):
        if top == 'island_small':
            # iPhone 18 Pro / 18 Pro Max：苹果官方尺寸图灵动岛 15.66 × 6.07 mm（460ppi @3x ≈ 95×37pt），
            # 比 17 Pro 的 20.76 mm（约 126pt）窄约 25%
            iw, ih = min(W - 36, 95), 37
        else:
            # 苹果灵动岛固定物理尺寸：126×37pt，顶部距边框约 11pt
            iw, ih = min(W - 36, 126), 37
        ix0 = W // 2 - iw // 2
        iy0 = 11
        d.rounded_rectangle([ix0, iy0, ix0 + iw, iy0 + ih], radius=ih / 2.0, fill=(0, 0, 0, 255))
        # 镜头微弱反光，让它看起来像真实灵动岛而不是一条纯黑条
        lens_cx = ix0 + iw - max(14, round(iw * 0.175))
        lens_cy = iy0 + ih / 2.0
        d.ellipse([lens_cx - 4.2, lens_cy - 4.2, lens_cx + 4.2, lens_cy + 4.2], fill=(8, 11, 18, 255))
        d.ellipse([lens_cx - 2.0, lens_cy - 2.0, lens_cx + 2.0, lens_cy + 2.0], fill=(3, 5, 10, 255))
    elif top == 'notch':
        nw, nh = min(W - 80, 157), 34
        nx0 = W // 2 - nw // 2
        d.rounded_rectangle([nx0, -nh, nx0 + nw, nh], radius=21, fill=(0, 0, 0, 255))
        # 听筒条
        sp_w, sp_h = 44, 5
        d.rounded_rectangle([W // 2 - sp_w // 2, 9, W // 2 + sp_w // 2, 9 + sp_h],
                            radius=sp_h / 2.0, fill=(26, 28, 34, 255))
    elif is_duo_outer:
        # 外屏右上角单挖孔前摄（无顶部横向灵动岛，灵动岛在右侧边缘）
        ccx, ccy = W - 36, 36
        cr = 13
        d.ellipse([ccx - cr, ccy - cr, ccx + cr, ccy + cr], fill=(0, 0, 0, 255))
        d.ellipse([ccx - 5.2, ccy - 5.2, ccx + 5.2, ccy + 5.2], fill=(7, 13, 24, 255))
        d.ellipse([ccx - 2.0, ccy - 2.0, ccx + 2.0, ccy + 2.0], fill=(2, 4, 9, 255))
        # 右侧边缘贴合的竖向灵动岛（收起态是一小段竖向胶囊）
        # 与外屏右上角摄像头区域垂直对齐
        # 注：锁屏时保持低调，不抢画面
        # d.rounded_rectangle([W - 49, 19, W - 23, 84], ...)  # 预留展开态
    elif is_duo_inner:
        # 内屏是屏下前摄，无刘海、无挖孔、无顶部灵动岛
        pass

    # ---- 日期与锁屏大时钟
    if is_ipad:
        clock_ratio = 0.185
    elif is_duo_inner:
        clock_ratio = 0.205
    elif is_duo_outer:
        clock_ratio = 0.245
    else:
        clock_ratio = 0.235
    clk_size = max(36, round(u * clock_ratio))
    date_size = max(12, round(clk_size * 0.195))
    f_date = _load_font(F_CNB, date_size)
    f_clk = _load_font(F_BOLD, clk_size)
    if landscape:
        date_y = round(H * 0.105)
        clk_y = round(H * 0.250)
    else:
        date_y = round(H * 0.120)
        clk_y = round(H * 0.200)
    # Duo 外屏横向空间较窄，字号略收一点
    if is_duo_outer:
        date_y = round(H * 0.120)
        clk_y = round(H * 0.205)
    text_shadow((W // 2, date_y), '12月17日 星期四', f_date, 'mm')
    text_shadow((W // 2, clk_y), '9:41', f_clk, 'mm')

    # ---- 底部横条
    if top != 'se':
        hbw = min(140, max(48, round(W * 0.36)))
        hbh = 5
        d.rounded_rectangle([W // 2 - hbw // 2, H - 14, W // 2 + hbw // 2, H - 14 + hbh],
                            radius=hbh // 2.0, fill=(255, 255, 255, 200))
    return ui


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
STATE_CN = {'Locked': '锁屏', 'Unlock': '解锁', 'Sleep': '息屏'}
STATE_ORDER = ('Locked', 'Unlock', 'Sleep')
TRIPLE_STATE = '三态'   # 状态帧「三态」选项：同时查看 Locked / Unlock / Sleep（直接复用已缓存的帧）
STATE_CACHE_SCALE = 3.0   # 载入时把三态缓存帧按 3× 分辨率渲染，三态缩略/放大预览都不糊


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
    tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True)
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
        tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True)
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
    tr = ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, with_ui, th, prefer_orig=True)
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
        stream.options = {'crf': '16', 'preset': 'veryfast'}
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
        layers, states, bgcol = [], {}, None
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
        return layers, states, bgcol

    so, base = group_caml('Background')
    bg_layers, bg_states, bg_col = parse_caml(so, base)
    fl_layers, fl_states, fl_col = [], {}, None
    sf, basef = group_caml('Floating')
    if sf:
        fl_layers, fl_states, fl_col = parse_caml(sf, basef)
    fg_layers, fg_states, fg_col = [], {}, None
    sfg, baseg = group_caml('Foreground')
    if sfg:
        fg_layers, fg_states, fg_col = parse_caml(sfg, baseg)
    back_rgb = bg_col or fl_col or fg_col or (0, 0, 0)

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
    for layers, states in pkg['groups']:
        for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
            w, h, x, y, op, rot = layer_geom(L, states, state, t)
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
                    if a == L['asset']:
                        rat = max(iw / cw0, cw0 / iw, ih / ch0, ch0 / ih)
                        if rat < best_ratio:
                            best_ratio = rat
                            src = cim
                if src is im0:
                    im = im0.resize((iw, ih), Image.LANCZOS)
                else:
                    im = src.resize((iw, ih), Image.BILINEAR)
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


class ThumbRenderer:
    """按单个机型的缩略图尺寸直接渲染动画帧（不调用显卡，纯 CPU PIL）：
    静态图层一次性预合成为背景块，动态图层逐帧用缓存小图叠加。"""
    def __init__(self, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False):
        self.pkg = pkg
        self.dev = dev
        self.TH = TH
        self.prefer_orig = prefer_orig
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
        self.ui_t = _ui_layer(W, H, top).resize((tw, TH), Image.LANCZOS) if with_ui else None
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
        # 放大预览（prefer_orig=True）时跳过 1× 逻辑分辨率的缓存，直接从原画素材重采样，保证细节清晰
        src = None if self.prefer_orig else pkg['resized'].get((asset, fw, fh))
        if src is None:
            best = None
            br = 1.35
            for (a, cw0, ch0), cim in self.small.items():
                if a == asset:
                    rat = max(iw / cw0, cw0 / iw, ih / ch0, ch0 / ih)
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
            im = src.resize((iw, ih), Image.LANCZOS)
        else:
            im = src.resize((iw, ih), Image.BILINEAR)
        if len(self.small) > 200:
            self.small.clear()
        self.small[key] = im
        return im

    def _draw_layer(self, dst, L, g):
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
            im = im.rotate(-math.degrees(rot), expand=True, resample=Image.BICUBIC)
        if op < 0.999:
            im = im.copy()
            a = im.split()[3].point(lambda v: int(v * op))
            im.putalpha(a)
        pxi, pyi = int(round(px)), int(round(py))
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
        for layers, states in self.pkg['groups']:
            for idx, L in sorted(enumerate(layers), key=lambda tt: (tt[1]['z'], tt[0])):
                if L['anims']:
                    if cur_on:
                        seq.append(('static', cur))
                        cur = None
                        cur_on = False
                    seq.append(('dyn', (L, states)))
                else:
                    if not cur_on:
                        cur = Image.new('RGBA', (tw, TH), (0, 0, 0, 0))
                        cur_on = True
                    self._draw_layer(cur, L, layer_geom(L, states, state, 0.0))
        if cur_on:
            seq.append(('static', cur))
        res = (seq[0][1], seq[1:])
        self.prepped[state] = res
        return res

    def render(self, state, t):
        base, rest = self._prep(state)
        out = base.copy()
        for kind, obj in rest:
            if kind == 'static':
                out.alpha_composite(obj)
            else:
                L, states = obj
                self._draw_layer(out, L, layer_geom(L, states, state, t))
        if self.ui_t is not None:
            out = Image.alpha_composite(out, self.ui_t)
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
out vec4 f_color;
void main() {
    vec4 c = texture(u_tex, v_uv);
    f_color = vec4(c.rgb, c.a * u_opacity);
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
    d = _build_gl_quad(GL, _GL_VS, _GL_FS)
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
    def __init__(self, pkg, dev, bw, bh, anchor, with_ui, TH, prefer_orig=False):
        ctx = _get_gl()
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
        self._ui_tex = None
        if self.ui_t is not None:
            self._ui_tex = _gl_make_tex(ctx, self.ui_t)
            self._textures.append(self._ui_tex)

    def _prep_gpu(self, state):
        cached = self._state_cache.get(state)
        if cached is not None:
            return cached
        base, rest = self.cpu._prep(state)
        items = []
        t = _gl_make_tex(self.ctx, base)
        self._textures.append(t)
        items.append(('static', t))
        for kind, obj in rest:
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

    def _draw(self, tex, cx, cy, w, h, rot, op):
        GL = self.ctx['GL']
        ctx = self.ctx
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glUniform4f(ctx['u_rect'], float(cx), float(cy), float(w), float(h))
        GL.glUniform1f(ctx['u_rot'], float(rot))
        GL.glUniform1f(ctx['u_op'], float(op))
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)

    def render(self, state, t):
        items = self._prep_gpu(state)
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
            if kind == 'static':
                self._draw(obj, tw / 2.0, TH / 2.0, tw, TH, 0.0, 1.0)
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
                self._draw(tex, cx, cy, ww, hh, rot, op)
        if self._ui_tex is not None:
            self._draw(self._ui_tex, tw / 2.0, TH / 2.0, tw, TH, 0.0, 1.0)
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
out vec4 f_color;
void main() {
    vec2 tuv = v_uv;
    if (u_flip == 1) tuv.y = 1.0 - tuv.y;
    vec4 c = texture(u_tex, tuv) * u_tint;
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
                           ('u_mask', 'u_use_mask', 'u_flip', 'u_tint'))
    except Exception:
        # 个别驱动首次创建上下文时偶尔返回空着色器，清空错误状态后再试一次
        try:
            while GL.glGetError() != GL.GL_NO_ERROR:
                pass
        except Exception:
            pass
        d = _build_gl_quad(GL, _GL_VS, _GL_FS_DIRECT,
                           ('u_mask', 'u_use_mask', 'u_flip', 'u_tint'))
    ctx = dict(window=win, GL=GL, renderer=renderer, **d)
    white = Image.new('RGBA', (1, 1), (255, 255, 255, 255))
    ctx['white_tex'] = _gl_make_tex(ctx, white)
    return ctx


def gl_draw_tex(ctx, tex, x, y, w, h, opacity=1.0, rot=0.0, flip=0,
                use_mask=0, mask_tex=None, tint=(1.0, 1.0, 1.0, 1.0)):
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
    GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)


class GpuDirectDevice:
    """单机型 GPU 直绘：整帧在显存 FBO 里合成，再把 FBO 贴图直接画到窗口，
    全程不回读 CPU、不经过 PIL/Tk 图片。"""
    def __init__(self, ctx, pkg, dev, bw, bh, anchor, with_ui, TH):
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
        self._textures = []
        self._state_cache = {}
        self._closed = False
        self.mask_tex = _gl_make_tex(ctx, self.cpu.mask)
        self._textures.append(self.mask_tex)
        self._ui_tex = None
        if self.cpu.ui_t is not None:
            self._ui_tex = _gl_make_tex(ctx, self.cpu.ui_t)
            self._textures.append(self._ui_tex)
        GL = ctx['GL']
        fb = GL.GLuint()
        GL.glGenFramebuffers(1, ctypes.byref(fb))
        tex = GL.GLuint()
        GL.glGenTextures(1, ctypes.byref(tex))
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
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

    def _prep_gpu(self, state):
        cached = self._state_cache.get(state)
        if cached is not None:
            return cached
        base, rest = self.cpu._prep(state)
        items = []
        t = _gl_make_tex(self.ctx, base)
        self._textures.append(t)
        items.append(('static', t))
        for kind, obj in rest:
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
            if kind == 'static':
                gl_draw_tex(ctx, obj, 0, 0, tw, TH)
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
                gl_draw_tex(ctx, tex, cx - ww / 2, cy - hh / 2, ww, hh, opacity=op, rot=rot)
        if self._ui_tex is not None:
            gl_draw_tex(ctx, self._ui_tex, 0, 0, tw, TH)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)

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
    root.title(APP_TITLE)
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
    left = ttk.Frame(root, style='Panel.TFrame', width=(380 if _IS_MAC else 340), padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    ttk.Label(left, text='壁纸机型模拟器', style='Title.TLabel').pack(anchor='w')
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
        enabled = bool(state.get('states'))
        for _nm, _b in state_btns.items():
            try:
                _b.configure(style='TabSel.TButton' if _nm == cur else 'Tab.TButton',
                             state='normal' if enabled else 'disabled')
            except Exception:
                pass

    def _pick_state_btn(name):
        if not state.get('states'):
            return
        if state_var.get() != name:
            state_var.set(name)
        on_state_change()

    for _sname in ('Locked', 'Unlock', 'Sleep', TRIPLE_STATE):
        _sb = RoundButton(state_btn_box, text=_sname, style='Tab.TButton',
                          command=lambda n=_sname: _pick_state_btn(n),
                          state='disabled', height=28, radius=10)
        _sb.pack(side='left', expand=True, fill='x', padx=(4 if _sname != 'Locked' else 0, 0))
        state_btns[_sname] = _sb
    _refresh_state_buttons()
    play_btn = RoundButton(left, text='▶ 播放动画', command=lambda: toggle_play(), state='disabled', height=32, radius=12)
    play_btn.pack(fill='x', pady=(0, 1))

    def _update_play_btn_state():
        pkg_ = state.get('parsed')
        if pkg_ is not None and pkg_.get('anim_count', 0) > 0:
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
    cv.bind('<Configure>', lambda e: cv.itemconfigure(win_id, width=e.width))

    def on_root_configure(e):
        if e.widget is root:
            state['move_until'] = time.monotonic() + 0.35
    root.bind('<Configure>', on_root_configure)

    def mouse_wheel(e):
        state['scroll_until'] = time.monotonic() + 0.35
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

    def _get_mask_thumb(dev, tw, TH):
        key = (dev[0], tw, TH)
        m = mask_cache.get(key)
        if m is None:
            W, H = dev[1], dev[2]
            r = corner_radius(W, dev[4], H)
            m = device_mask((tw, TH), dev[4], max(1, round(r * TH / H)))
            mask_cache[key] = m
        return m

    def _fast_thumb(frame, bw, bh, dev, anchor, with_ui, TH):
        """动画播放时的快速缩略：直接从原画裁切区域缩放到缩略尺寸并叠 UI。"""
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
        ui_t = _get_ui_thumb(dev, tw, TH, with_ui)
        if ui_t is not None:
            disp = Image.alpha_composite(disp, ui_t)
        disp.putalpha(_get_mask_thumb(dev, tw, TH))
        return disp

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
        松手后再用 LANCZOS 补一帧高质量图，避免交互时每一帧都做高开销重采样导致卡顿。"""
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
        view = Image.new('RGB', (vw, vh), (18, 20, 26))
        ix0 = max(0, int(math.floor(dx)))
        iy0 = max(0, int(math.floor(dy)))
        ix1 = min(vw, int(math.ceil(dx + dw)))
        iy1 = min(vh, int(math.ceil(dy + dh)))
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
                view.paste(piece, (ix0, iy0), piece)
        try:
            z['vw'], z['vh'] = vw, vh
            ph = z.get('photo')
            if ph is not None and ph.width() == vw and ph.height() == vh and z.get('img_id') is not None:
                ph.paste(view)
            else:
                ph = ImageTk.PhotoImage(view)
                z['photo'] = ph
                if z.get('img_id') is not None:
                    zoom_canvas.itemconfigure(z['img_id'], image=ph)
                else:
                    z['img_id'] = zoom_canvas.create_image(0, 0, anchor='nw', image=ph)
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
        dev = z['dev']
        th0 = z['TH']
        rend = None
        if state.get('gpu_available') is None:
            try:
                state['gpu_available'] = gpu_info() is not None
            except Exception:
                state['gpu_available'] = False
        if state.get('gpu_available'):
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
        z['master'] = None
        z['photo'] = None
        if not silent and state.pop('_zoom_state_dirty', False):
            refresh()

    def enter_zoom(di, dev, spec_txt, st_override=None):
        if state.get('zoom') is not None:
            close_zoom(silent=True)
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
        elif sname not in ('Locked', 'Unlock', 'Sleep'):
            sname = 'Locked'
        z = dict(di=di, dev=dev, spec=spec_txt, kind=kind, bw=bw, bh=bh,
                 anchor=anchor_var.get(), with_ui=bool(ui_var.get()),
                 scale=1.0, ox=0.0, oy=0.0, master=None, rend=None, rend_gpu=False,
                 tw=max(1, int(dev[1])), TH=max(1, int(dev[2])), photo=None, img_id=None, vw=0, vh=0,
                 state_name=sname, t=0.0, rkey=None, _drag=None, _tp_acc=0.0,
                 _rpend=False, _rpend_fast=False, _rpend_id=None, _hq_after=None, _last_ms=0.0,
                 _stats=[0, 0.0, 0.0])
        state['zoom'] = z
        zoom_title.config(text='🔍 ' + dev[0] + (('  ·  %s · %s' % (sname, STATE_CN.get(sname, ''))) if st_override else ''))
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

    def get_src():
        return state['src']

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
        photo_refs.clear()
        cells.clear()
        src = get_src()
        if src is None:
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
            fsc_ = 1.22 if _IS_MAC else 1.0
            rowf = None
            row_w = 0
            for pos, (di, dev) in enumerate(sel):
                W, H = dev[1], dev[2]
                # 三列并排宽度不能超出预览区；只看一个机型时尽量放大（上限 560）
                th_w = (avail - PADX * 2 - GAPX * 2 - 6) * H / (3.0 * W)
                th_cap = 560 if single_dev else 300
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
                item_w = int(max(tw * 3 + GAPX * 2, len(dev[0]) * 11.5 * fsc_, len(spec_txt) * 6.8 * fsc_)) + PADX * 2
                if rowf is None or (row_w > 0 and row_w + item_w > avail):
                    rowf = tk.Frame(inner, bg=BG)
                    rowf.pack(anchor='n', pady=PADY)
                    row_w = 0
                row_w += item_w
                grp = tk.Frame(rowf, bg=BG)
                grp.pack(side='left', padx=PADX)
                _gw = max(120, int(min(avail - PADX * 2, max(tw * 3 + GAPX * 2, 180))))
                tk.Label(grp, text=dev[0], bg=BG, fg=FG, font=(_UI_FONT, _us(10), 'bold'),
                         wraplength=_gw, justify='center').pack()
                tk.Label(grp, text=spec_txt, bg=BG, fg='#7fc79a', font=(_UI_FONT, _us(8)),
                         wraplength=_gw, justify='center').pack(pady=(1, 5))
                cols_f = tk.Frame(grp, bg=BG)
                cols_f.pack()
                for ci, st in enumerate(STATE_ORDER):
                    col = tk.Frame(cols_f, bg=BG)
                    col.pack(side='left', padx=(0 if ci == 0 else GAPX, 0))
                    st_lbl = tk.Label(col, text='%s · %s' % (st, STATE_CN[st]), bg=BG, fg=SUB,
                                      font=(_UI_FONT, _us(9), 'bold'))
                    st_lbl.pack(pady=(0, 3))
                    disp = _fast_thumb(state['states'][st], bw, bh, dev, anchor_var.get(), ui_var.get(), TH)
                    ph = ImageTk.PhotoImage(disp)
                    photo_refs.append(ph)
                    lbl = tk.Label(col, image=ph, bg=BG, bd=0)
                    lbl.pack()
                    cells.append(dict(di=di, dev=dev, spec=spec_txt, lbl=lbl, TH=TH, ph=ph, tstate=st))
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
            return

        # 按卡片实际宽度流式排布（横屏宽卡自动换行，不重叠）
        TH = 300
        PADX, PADY = 14, 20
        try:
            avail = cv.winfo_width() - 36
        except Exception:
            avail = 0
        if avail < 420:
            avail = 960
        fsc_ = 1.22 if _IS_MAC else 1.0
        rowf = None
        row_w = 0
        for pos, (di, dev) in enumerate(sel):
            screen, l1, l2 = simulate_device(src, bw, bh, dev, anchor_var.get(), ui_var.get())
            W, H = dev[1], dev[2]
            tw_b = round(W * TH / H)
            TH_use = TH
            if tw_b + PADX * 2 > avail:
                # iPad / Duo 横屏等宽卡：按预览区宽度缩小，避免超出窗口
                TH_use = int(max(140, (avail - PADX * 2 - 4) * H / float(W)))
            tw = round(W * TH_use / H)
            spec_txt = l1 + '   ' + l2
            item_w = int(max(tw, len(dev[0]) * 11.5 * fsc_, len(spec_txt) * 6.8 * fsc_)) + PADX * 2
            if rowf is None or (row_w > 0 and row_w + item_w > avail):
                rowf = tk.Frame(inner, bg=BG)
                rowf.pack(anchor='n', pady=PADY)
                row_w = 0
            row_w += item_w
            disp = screen.resize((tw, TH_use), Image.LANCZOS)
            ph = ImageTk.PhotoImage(disp)
            photo_refs.append(ph)
            cell = tk.Frame(rowf, bg=BG)
            cell.pack(side='left', padx=PADX)
            _cw = max(120, int(min(avail - PADX * 2, max(tw, 180))))
            title_lbl = tk.Label(cell, text=dev[0], bg=BG, fg=FG, font=(_UI_FONT, _us(10), 'bold'),
                                 wraplength=_cw, justify='center')
            title_lbl.pack()
            spec_lbl = tk.Label(cell, text=spec_txt, bg=BG, fg='#7fc79a', font=(_UI_FONT, _us(8)),
                                wraplength=_cw, justify='center')
            spec_lbl.pack(pady=(1, 5))
            lbl = tk.Label(cell, image=ph, bg=BG, bd=0)
            lbl.pack()
            cells.append(dict(di=di, dev=dev, spec=spec_txt, lbl=lbl, TH=TH_use, ph=ph))
            for w in (cell, title_lbl, spec_lbl, lbl):
                try:
                    w.configure(cursor='hand2')
                except Exception:
                    pass
                w.bind('<ButtonPress-1>', lambda e, i=di, d=dev, s=spec_txt: _zoom_cell_down(e, i, d, s))
                w.bind('<ButtonRelease-1>', _zoom_cell_up)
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
        is_triple = (name == TRIPLE_STATE)
        if not is_triple and name not in ('Locked', 'Unlock', 'Sleep'):
            name = 'Locked'
        per = pkg['period'] or 1.0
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
                    if zname not in ('Locked', 'Unlock', 'Sleep'):
                        zname = 'Locked'
                    zrkey = (bw, bh, anchor, with_ui, orient)
                    if z.get('rkey') != zrkey or z.get('rend') is None:
                        _zoom_make_pkg_rend(z, pkg, zrkey, bw, bh, anchor, with_ui)
                    z['master'] = z['rend'].render(zname, t)
                    z['t'] = t
                    _zoom_redraw()
                    st = z.setdefault('_stats', [0, 0.0, 0.0])
                    st[0] += 1
                    st[1] += time.monotonic() - frame_start
                except Exception:
                    pass
            cost = time.monotonic() - frame_start
            target_ms = 16 if state.get('gpu_available') else 33
            if state.get('playing'):
                state['after_id'] = root.after(max(1, int(target_ms - cost * 1000)), _tick_play)
            return
        if not is_triple:
            rkey = (name, bw, bh, anchor, with_ui, orient)
        for c in list(cells):
            try:
                cname = c.get('tstate') if is_triple else name
                if cname not in ('Locked', 'Unlock', 'Sleep'):
                    cname = 'Locked'
                rkey = (cname, bw, bh, anchor, with_ui, orient)
                if c.get('rkey') != rkey or c.get('rend') is None:
                    gkey = (c.get('di'), c['TH'], bw, bh, anchor, with_ui, orient)
                    old = c.get('rend')
                    rend = triple_rends.get(gkey) if is_triple else None
                    if rend is None:
                        if old is not None and not is_triple and hasattr(old, 'close'):
                            try:
                                old.close()
                            except Exception:
                                pass
                        if state.get('gpu_available'):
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
                disp = c['rend'].render(cname, t)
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
        if is_triple:
            target_ms = max(target_ms, 33)
        if state.get('playing'):
            state['after_id'] = root.after(max(1, int(target_ms - cost * 1000)), _tick_play)

    def toggle_play():
        pkg = state.get('parsed')
        if pkg is None or pkg['anim_count'] <= 0:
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
        if pkg['anim_count'] > 0:
            play_btn.config(state='normal', text='▶ 播放动画')
            src_lbl.config(text='壁纸包：%s（%d×%d pt，%d 条动画，周期 %.1fs）'
                           % (os.path.basename(p), pw, ph, pkg['anim_count'], pkg['period']))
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
            if name == TRIPLE_STATE:
                if state.get('playing'):
                    state['t0'] = time.monotonic()
                _update_play_btn_state()
                refresh()
            elif name in state['states']:
                state['src'] = state['states'][name]
                state['cur_state'] = name
                if state.get('zoom') is not None:
                    if state.get('playing'):
                        state['t0'] = time.monotonic()
                    else:
                        _update_play_btn_state()
                    _zoom_apply_state(name)
                    state['_zoom_state_dirty'] = True
                elif state.get('playing'):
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
                src = render_tendies_frame(state['parsed'], st_name, t_now)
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
    if os.environ.get('WALLSIM_MAC_TEST_STATE'):
        _want_state = os.environ.get('WALLSIM_MAC_TEST_STATE')
        root.after(int(os.environ.get('WALLSIM_MAC_TEST_STATE_AT', '1500')),
                   lambda: _pick_state_btn(_want_state))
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
    root.mainloop()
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
    root.title(APP_TITLE)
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
    left = ttk.Frame(root, style='Panel.TFrame', width=(380 if _IS_MAC else 340), padding=(16, 10))
    left.pack(side='left', fill='y')
    left.pack_propagate(False)

    ttk.Label(left, text='壁纸机型模拟器', style='Title.TLabel').pack(anchor='w')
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

    gl_win = pyglet.window.Window(width=gl_w, height=gl_h, caption=APP_TITLE,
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

    def load_tendies_file(p):
        nonlocal last_cfg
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
        state_cb.config(state='readonly')
        state['src'] = states['Locked']
        state['src_name'] = os.path.basename(p)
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
                src = render_tendies_frame(state['parsed'], st_name, t_now)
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
        return run_gui_tk()
    if os.environ.get('WALLSIM_FORCE_TK') == '1':
        return run_gui_tk()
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