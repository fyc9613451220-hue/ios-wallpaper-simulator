# -*- coding: utf-8 -*-
"""把 tendies 包采样成 Core Animation 可播放的原生图层场景（Mac 原生预览用）。

v1.3.34：
  - 支持「状态动画」(TRANS_STATE)：整个解锁/回锁/全天候循环采样成一个 period，
    所有图层（壁纸、纯色背景、锁屏 UI、毛玻璃按钮、Dock、搜索胶囊、减暗层）按真实
    z 序写入 scene.json；Swift 端用 Core Animation 的 CAKeyframeAnimation 在 GPU 上
    播放，不再回退 Python 逐帧合成。
  - 支持 dyn_visual 的纯色填充层（如 HarmonyOSEmoji 的黄色/全天候黑色背景），
    逐帧导出 fill 颜色，Swift 用 backgroundColor 关键帧动画合成。
  - UI 不再是一张压在最上面的 ui.png：日期/大时钟在组 0 和组 1 之间（景深效果），
    锁屏按钮/状态栏/Dock/搜索/灵动岛分层叠加，并按解锁动画逐帧位移/显隐。
  - 仍只处理 2D 图片 + 纯色图层；粒子、液态玻璃、3D、视频、重复平铺、未知滤镜等
    结构继续抛 NativeCAUnsupported，回退 Python 预览。
"""
import hashlib
import io
import json
import math
import os
import re
import shutil
import zipfile
from urllib.parse import unquote as _unquote

from PIL import Image, ImageDraw, ImageFilter


class NativeCAUnsupported(Exception):
    pass


def _safe_name(s):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', str(s))[:80] or 'x'


def _parse_cm(s):
    if not s:
        return None
    m = re.search(r'matrix\(([^)]+)\)', str(s))
    if not m:
        return None
    try:
        v = [float(x) for x in re.split(r'[\s,]+', m.group(1).strip()) if x]
    except Exception:
        return None
    if len(v) != 20:
        return None
    ident = [1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0]
    if all(abs(a - b) < 1e-6 for a, b in zip(v, ident)):
        return None
    return v


def _filter_meta(filters, px_scale=1.0):
    out = []
    for f in filters or []:
        if not isinstance(f, dict):
            raise NativeCAUnsupported('未知滤镜')
        t = str(f.get('type') or f.get('filter') or '').lower().replace(' ', '')
        if t.startswith('ci'):
            t = t[2:]
        if t == 'gaussianblur':
            try:
                rad = float(f.get('inputRadius', 0.0) or 0.0)
            except Exception:
                rad = 0.0
            if rad > 0.01:
                out.append({'type': 'gaussianBlur', 'radius': rad * max(0.15, float(px_scale or 1.0))})
        elif t == 'colormatrix':
            cm = _parse_cm(f.get('inputColorMatrix'))
            if cm is not None:
                out.append({'type': 'colorMatrix', 'matrix': cm})
        elif t in ('', 'none'):
            continue
        else:
            raise NativeCAUnsupported('未支持的滤镜: ' + t)
    return out


def _asset_source(pkg, pkg_path, asset):
    if not asset:
        return None
    # v1.3.40: CAML 里带空格的素材路径可能是百分号编码（如 swipe%201.png），
    # zip 实际条目名是解码后的 swipe 1.png；原样查不到时再试着 unquote。
    cands = [asset]
    try:
        from urllib.parse import unquote as _unq
        _u = _unq(asset)
        if _u and _u != asset:
            cands.append(_u)
    except Exception:
        pass
    orig = pkg.get('orig') or {}
    for a in cands:
        if a in orig:
            im = orig[a]
            if im is None:
                return None
            return im.convert('RGBA') if im.mode != 'RGBA' else im
    try:
        with zipfile.ZipFile(pkg_path) as zf:
            names = set(zf.namelist())
            for a in cands:
                if a in names:
                    return Image.open(io.BytesIO(zf.read(a))).convert('RGBA')
    except Exception:
        pass
    return None


def _norm_rgba(col):
    """把 tendies 的 fill 颜色统一成 0~1 的 RGBA 列表。"""
    if col is None:
        return None
    try:
        vals = [float(c) for c in list(col)[:4]]
    except Exception:
        return None
    if len(vals) < 3:
        return None
    if any(v > 1.5 for v in vals):
        vals = [v / 255.0 for v in vals]
    if len(vals) == 3:
        vals.append(1.0)
    return [max(0.0, min(1.0, v)) for v in vals]


def _is_simple_dyn_fill(L):
    """判断 dyn_visual 图层是否只是纯色填充（HarmonyOSEmoji 的全屏背景就是这种）。"""
    if L.get('asset') or L.get('fills') or L.get('gradient') is not None:
        return False
    if L.get('text') or L.get('wrapped'):
        return False
    if L.get('emitter') or L.get('liquid') or L.get('video') or L.get('is3d'):
        return False
    try:
        if float(L.get('corner') or 0.0) > 0.01 or float(L.get('border_w') or 0.0) > 0.01:
            return False
    except Exception:
        return False
    return L.get('fill') is not None


def _bake_frosted_ui(mod, parts, key, W, H, ref_bg):
    """离线烘焙一块完整的毛玻璃 UI 图层（投影 + 对参考背景的模糊提饱和 + 玻璃底 + 亮边 + 图标）。

    Python 播放时毛玻璃每帧对当前位置的背景实时模糊；原生预览里 UI 层由 Core Animation
    刚体位移/淡入淡出，玻璃材质用参考帧预烘焙，避免每一帧回读像素，画面与 Python 非常接近。
    """
    out = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    shadow = parts.get(key + '_shadow')
    if shadow is not None:
        out.alpha_composite(shadow)
    glass = parts.get(key + '_glass')
    if glass is not None:
        bbox = mod._img_alpha_bbox(glass)
        if bbox:
            x0, y0, x1, y1 = bbox
            mask = mod._glass_mask_crop_cached(glass, bbox, 1.0)
            sigma = mod.FROST_SIGMA_REF * H / 1920.0
            pad = int(math.ceil(sigma * 2.8)) + 2
            bx0, by0 = max(0, x0 - pad), max(0, y0 - pad)
            bx1, by1 = min(W, x1 + pad), min(H, y1 + pad)
            src_rgb = ref_bg.crop((bx0, by0, bx1, by1)).convert('RGB')
            blur = mod._frost_blur_crop(src_rgb, sigma)
            bcrop = blur.crop((x0 - bx0, y0 - by0, x1 - bx0, y1 - by0))
            rgb = mod._frost_tint_rgb(bcrop, key)
            patch = rgb.convert('RGBA')
            patch.putalpha(mask)
            out.alpha_composite(patch, (x0, y0))
    for suffix in ('_rim', '_icons'):
        over = parts.get(key + suffix)
        if over is not None:
            out.alpha_composite(over)
    return out


def export_scene(mod, pkg, pkg_path, dev, state, out_dir, anchor='center', fps=15, thumb_h=2200):
    """采样 pkg 在指定设备/状态下的图层几何，写 scene.json / UI 素材 / assets / masks。

    state 支持 Locked / Unlock / Sleep / 状态动画(TRANS_STATE)。
    返回 dict: scene(路径), W, H, period, frames, layers, dim。
    """
    trans_state = getattr(mod, 'TRANS_STATE', '状态动画')
    is_trans = (state == trans_state)
    if state not in ('Locked', 'Unlock', 'Sleep', trans_state):
        raise NativeCAUnsupported('原生预览仅支持 Locked / Unlock / Sleep / 状态动画')
    if not (isinstance(pkg, dict) and pkg.get('_v2')):
        raise NativeCAUnsupported('旧格式 tendies 包')

    dev = mod.effective_device(dev, 'portrait')
    Wdev, Hdev, top = dev[1], dev[2], dev[4]
    out_dir = os.path.abspath(out_dir)
    assets_dir = os.path.join(out_dir, 'assets')
    masks_dir = os.path.join(out_dir, 'masks')
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(assets_dir, exist_ok=True)
    os.makedirs(masks_dir, exist_ok=True)

    orig_draw = mod._v2_draw_layer
    orig_mask = mod._v2_get_mask_cov

    try:
        tr = mod.ThumbRenderer(pkg, dev, pkg['W'], pkg['H'], anchor, False, thumb_h,
                               prefer_orig=True, fast=True)
    except Exception as e:
        raise NativeCAUnsupported('渲染器创建失败: %s' % e)
    tw, th = int(tr.tw), int(tr.TH)
    W, H = tw, th
    card_r = float(mod.corner_radius(Wdev, top, Hdev)) * (float(tw) / float(Wdev))

    trans_cycle = None
    if is_trans:
        try:
            trans_cycle = mod.transition_cycle(pkg)
            period = float(trans_cycle.get('total') or 0.0)
        except Exception as e:
            raise NativeCAUnsupported('状态动画时间轴不可用: %s' % e)
        if period <= 0.05:
            raise NativeCAUnsupported('状态动画周期为空')
        # v1.3.45: 状态动画按 60fps 采样，让锁屏卡片/按钮/Dock 的上滑回弹丝滑（原先 15fps 线性插值发顿）
        eff_fps = max(60.0, float(fps or 0.0))
        N = max(2, min(720, int(round(period * eff_fps)) + 1))
    else:
        eff_fps = float(fps or 15.0)
        period = float(pkg.get('period') or 0.0)
        has_anim = bool(pkg.get('anim_count')) and period > 0.03
        if not has_anim:
            period = 0.0
            N = 1
        else:
            N = max(2, min(360, int(round(period * eff_fps)) + 1))

    layers = {}          # key -> {meta, samples dict[idx], kind, has_asset}
    order = []
    asset_paths = {}
    video_meta_cache = {}
    mask_paths = {}
    mask_ref = {}
    mask_changed = set()
    mask_dyn_samples = {}
    mask_node_infos = {}
    layer_mask_specs = {}

    def safe(s):
        return _safe_name(s)

    def _mask_geom_sample(L, info, pkg2, ctx, states, state2, t, gi, trans=None):
        # 复刻 _v2_get_mask_cov 里遮罩层的世界几何计算，供 Core Animation 动态遮罩层逐帧使用。
        specs = mod._v2_mask_specs(L)
        if len(specs) != 1:
            return None, None
        kk, mn = specs[0]
        chain = L.get('chain') or []
        mchain_all = info.get('matrix_chain') or []
        if kk >= len(chain) or kk >= len(mchain_all):
            return None, None
        mchain = [dict(e) for e in chain[:kk + 1]] + [{'node': mn, 'delay': 0.0, 'rep_i': None}]
        try:
            mp = mod._c2_node_params_at(mn, states, state2, t, 0.0)
        except Exception:
            return None, None
        _m_rx = float(mp.get('rx', 0.0) or 0.0)
        _m_ry = float(mp.get('ry', 0.0) or 0.0)
        _m_rz = float(mp.get('rz', 0.0) or 0.0)
        _mask_hflip = (abs(abs(_m_ry) - math.pi) < 0.35 and abs(_m_rx) < 0.35
                       and abs(math.sin(_m_rz)) < 0.05)
        mp['rx'] = 0.0; mp['ry'] = 0.0
        mparams = [dict(p) for p in mchain_all[:kk + 1]] + [mp]
        mleaf = dict(
            id=mn.get('sid', 'mask'), raw_id=mn.get('raw_id', ''), name=mn.get('name', ''),
            view=mn.get('view', ''), _v2=True, chain=mchain, node=mn,
            anims=mn.get('anims') or [], src=mn.get('src'), asset=mn.get('asset'),
            base_w=mn['bw'], base_h=mn['bh'], emitter=None, liquid=None, video=None,
            gradient=mn.get('gradient'), filters=mn.get('filters') or [], blend=None,
            text=mn.get('text'), text_color=mn.get('text_color'),
            font_size=mn.get('font_size', 0.0), font_name=mn.get('font_name', ''),
            text_align=mn.get('text_align', 'left'), wrapped=mn.get('wrapped', False),
            fill=mn.get('fill'), corner=mn.get('corner', 0.0),
            border_w=mn.get('border_w', 0.0), border_col=mn.get('border_col'),
            zpos=mn.get('zpos', 0.0), is3d=False, rich=True, chain_state=True,
            dyn_visual=False, _mask_skip=True, _mask_alpha_only=True,
        )
        try:
            minfo = mod._c2_eval_world(mleaf, mparams)
        except Exception:
            return None, None
        if minfo is None:
            return None, mn
        m_op = float(minfo.get('op', 0.0) or 0.0)
        cx, cy = mod._v2_world_to_px(ctx, minfo.get('x', 0.0), minfo.get('y', 0.0))
        kx, ky = ctx['kx'], ctx['ky']
        sample = dict(x=float(cx), y=float(cy), w=float(minfo.get('w', 0.0)) * kx,
                      h=float(minfo.get('h', 0.0)) * ky, rot=float(minfo.get('rot', 0.0)),
                      op=max(0.0, min(1.0, m_op)))
        if _mask_hflip:
            # 左右镜像：绕遮罩锚点翻转，用负宽度让 CA 层/遮罩层镜像
            sample['flipX'] = True
        return sample, mn

    def _flatten_3d_info(info, ctx):
        """v1.3.41: 仅支持「绕 Y 轴 180° 镜像 + 小角度 Z 旋转」这类可精确退化为 2D 的 3D 图层
        （Frieren 的 Butterfly 2 蝴蝶帧就是这样：父层 rotation.y=π 恒定，无透视畸变）。
        返回 (flattened_info, flipX)；复杂 3D/透视/梯形畸变返回 None 交给外层回退。"""
        quad = info.get('quad') or []
        if len(quad) != 4:
            return None, False
        try:
            q = [mod._v2_world_to_px(ctx, float(pt[0]), float(pt[1])) for pt in quad]
        except Exception:
            return None, False

        def dist(a, b):
            return math.hypot(b[0] - a[0], b[1] - a[1])

        wb = dist(q[0], q[1])
        wt = dist(q[3], q[2])
        hl = dist(q[0], q[3])
        hr = dist(q[1], q[2])
        w = 0.5 * (wb + wt)
        h = 0.5 * (hl + hr)
        if w < 1.0 or h < 1.0:
            return None, False
        # 对角线中点重合（平行四边形）；上下/左右边长差 <5%（无透视梯形）；夹角近 90°
        if abs((q[0][0] + q[2][0]) - (q[1][0] + q[3][0])) > max(1.5, 0.03 * w):
            return None, False
        if abs((q[0][1] + q[2][1]) - (q[1][1] + q[3][1])) > max(1.5, 0.03 * h):
            return None, False
        if abs(wb - wt) > 0.05 * max(w, 1.0) or abs(hl - hr) > 0.05 * max(h, 1.0):
            return None, False
        v1x, v1y = q[1][0] - q[0][0], q[1][1] - q[0][1]
        v2x, v2y = q[3][0] - q[0][0], q[3][1] - q[0][1]
        denom = max(1e-6, dist(q[0], q[1]) * dist(q[0], q[3]))
        if abs(v1x * v2x + v1y * v2y) / denom > 0.08:
            return None, False
        # q 的像素坐标 y 向下：q0/q1 是上边，q2/q3 是下边；正常时上边在下边之上。
        if 0.5 * (q[2][1] + q[3][1]) <= 0.5 * (q[0][1] + q[1][1]):
            return None, False  # 上下镜像（rx=π）不支持
        flip_x = (q[1][0] - q[0][0]) < 0.0
        if flip_x:
            lx, ly = q[1]
            rx, ry = q[0]
        else:
            lx, ly = q[0]
            rx, ry = q[1]
        # 像素坐标 y 向下，而 layer 的 rot 采用 y 向上的逆时针正角，所以取反。
        rot = -math.atan2(ry - ly, rx - lx)
        if abs(rot) > 1.2:
            return None, False
        info2 = dict(info)
        # 注意：q 已经是像素坐标，后续 wrap_draw 还会用 _v2_world_to_px 再转一次，
        # 所以中心点必须取原始 quad 的世界坐标（像素坐标留着算宽度/角度）。
        info2['x'] = sum(float(pt[0]) for pt in quad) / 4.0
        info2['y'] = sum(float(pt[1]) for pt in quad) / 4.0
        info2['w'] = w / max(1e-6, ctx['kx'])
        info2['h'] = h / max(1e-6, ctx['ky'])
        info2['rot'] = rot
        info2['is3d'] = False
        return info2, flip_x

    def _build_video_meta(L, info):
        """v1.3.41: 把逐帧序列视频层（如 Frieren 的 HairVideo webp 序列）导出为原生 contents 逐帧动画。
        原始帧原样缓存在 native_ca/_video_cache，场景里只写相对路径；Swift 用定时器按根时钟切换 contents。"""
        v = L.get('video') or {}
        frames = v.get('frames') or []
        if not frames:
            raise NativeCAUnsupported('视频图层缺少帧列表')
        if len(frames) > 600:
            raise NativeCAUnsupported('视频图层帧数过多')
        try:
            fps = float(v.get('fps_override') or v.get('fps') or 25.0)
        except Exception:
            fps = 25.0
        if fps <= 0.1 or fps > 120.0:
            raise NativeCAUnsupported('视频图层帧率异常')
        p0 = info.get('params') or {}
        try:
            speed = float(p0.get('speed', L.get('speed', 1.0)) if p0.get('speed') is not None else 1.0)
        except Exception:
            speed = 1.0
        if abs(speed) < 1e-4:
            speed = 1.0
        try:
            toff = float(p0.get('time_offset', L.get('time_offset', 0.0)) or 0.0)
        except Exception:
            toff = 0.0
        sig = (os.path.abspath(pkg_path) + '|' + str(os.path.getmtime(pkg_path) if os.path.exists(pkg_path) else 0)
               + '|' + '\n'.join(str(x) for x in frames))
        key = hashlib.sha1(sig.encode('utf-8')).hexdigest()[:16]
        cache_root = os.path.join(os.path.dirname(out_dir), '_video_cache')
        vdir = os.path.join(cache_root, key)
        os.makedirs(vdir, exist_ok=True)
        rels = []
        zf = None
        names = set()
        try:
            zf = zipfile.ZipFile(pkg_path)
            names = set(zf.namelist())
        except Exception:
            zf = None
        try:
            for i, fr in enumerate(frames):
                frs = str(fr)
                cands = [frs]
                u = _unquote(frs)
                if u and u != frs:
                    cands.append(u)
                got = None
                if zf is not None:
                    for a in cands:
                        if a in names:
                            ext = os.path.splitext(a)[1].lower()
                            if ext not in ('.png', '.jpg', '.jpeg', '.webp', '.gif'):
                                ext = '.png'
                            fn = os.path.join(vdir, '%04d%s' % (i, ext))
                            try:
                                need = zf.getinfo(a).file_size
                            except Exception:
                                need = -1
                            if (not os.path.isfile(fn)) or (need >= 0 and os.path.getsize(fn) != need):
                                with open(fn, 'wb') as f:
                                    f.write(zf.read(a))
                            got = fn
                            break
                if got is None:
                    im = _asset_source(pkg, pkg_path, frs)
                    if im is None:
                        raise NativeCAUnsupported('缺少视频帧素材: ' + frs)
                    fn = os.path.join(vdir, '%04d.png' % i)
                    im.convert('RGBA').save(fn)
                    got = fn
                rels.append(os.path.relpath(got, out_dir))
        finally:
            if zf is not None:
                try:
                    zf.close()
                except Exception:
                    pass
        return {
            'frames': rels,
            'fps': fps,
            'count': len(rels),
            'autoRev': bool(v.get('auto_rev', False)),
            'speed': speed,
            'timeOffset': toff,
            'duration': float(v.get('duration') or (len(rels) / fps)),
        }

    def _build_emitter_meta(L, info, ctx):
        """v1.3.39: 把简单 2D 精灵粒子层（CAEmitterLayer）导出给 Swift 端原生 CAEmitterLayer。
        只支持单层普通精灵细胞（有 PNG/JPG 素材、无嵌套子细胞/colorOverLife）；复杂粒子仍回退 Python。"""
        em = L.get('emitter') or {}
        cells_em = em.get('cells') or []
        p = info.get('params') or {}
        if p.get('gf'):
            raise NativeCAUnsupported('包含 geometryFlipped 粒子图层')
        kx, ky = ctx['kx'], ctx['ky']
        bw = float(p.get('bw') or 1.0)
        bh = float(p.get('bh') or 1.0)
        fx = float(info.get('w') or 0.0) * kx / max(1e-6, abs(bw))
        fy = float(info.get('h') or 0.0) * ky / max(1e-6, abs(bh))
        if fx <= 0.001 or fy <= 0.001:
            raise NativeCAUnsupported('粒子图层几何无效')
        sc = 0.5 * (fx + fy)
        out_cells = []
        max_life = 0.0
        lf_mul = float(em.get('lifetime', 1.0) or 1.0)
        for ci, c in enumerate(cells_em):
            if c.get('sub_cells') or c.get('color_over_life'):
                raise NativeCAUnsupported('粒子结构过于复杂')
            asset = c.get('asset') or c.get('src')
            if not asset:
                raise NativeCAUnsupported('粒子单元缺少素材')
            src_im = _asset_source(pkg, pkg_path, asset)
            if src_im is None:
                raise NativeCAUnsupported('缺少粒子素材: ' + str(asset))
            fn = 'emit_%s_%d.png' % (safe(L.get('id') or 'emitter'), ci)
            src_im.convert('RGBA').save(os.path.join(assets_dir, fn))
            life = float(c.get('lifetime', 1.0) or 1.0) * lf_mul
            lrange = float(c.get('lifetime_range', 0.0) or 0.0) * abs(lf_mul)
            max_life = max(max_life, abs(life) + 0.5 * abs(lrange))
            col = _norm_rgba(c.get('color') or [255, 255, 255, 255]) or [1.0, 1.0, 1.0, 1.0]
            out_cells.append({
                'asset': os.path.relpath(os.path.join(assets_dir, fn), out_dir),
                'contentsScale': float(c.get('contents_scale', 1.0) or 1.0),
                'birthRate': float(c.get('birth_rate', 1.0) or 1.0),
                'lifetime': float(c.get('lifetime', 1.0) or 1.0),
                'lifetimeRange': float(c.get('lifetime_range', 0.0) or 0.0),
                'velocity': float(c.get('velocity', 0.0) or 0.0),
                'velocityRange': float(c.get('velocity_range', 0.0) or 0.0),
                'emissionRange': float(c.get('emission_range', 0.0) or 0.0),
                'emissionLongitude': -float(c.get('emission_longitude', 0.0) or 0.0),
                'emissionLatitude': float(c.get('emission_latitude', 0.0) or 0.0),
                'spin': -float(c.get('spin', 0.0) or 0.0),
                'spinRange': -float(c.get('spin_range', 0.0) or 0.0),
                'scale': float(c.get('scale', 1.0) or 1.0),
                'scaleRange': float(c.get('scale_range', 0.0) or 0.0),
                'scaleSpeed': float(c.get('scale_speed', 0.0) or 0.0),
                'alphaRange': float(c.get('alpha_range', 0.0) or 0.0),
                'alphaSpeed': float(c.get('alpha_speed', 0.0) or 0.0),
                'xAcceleration': float(c.get('x_accel', 0.0) or 0.0) * fx,
                'yAcceleration': -float(c.get('y_accel', 0.0) or 0.0) * fy,
                'zAcceleration': float(c.get('z_accel', 0.0) or 0.0),
                'color': col,
                'redRange': float(c.get('red_range', 0.0) or 0.0),
                'greenRange': float(c.get('green_range', 0.0) or 0.0),
                'blueRange': float(c.get('blue_range', 0.0) or 0.0),
                'redSpeed': float(c.get('red_speed', 0.0) or 0.0),
                'greenSpeed': float(c.get('green_speed', 0.0) or 0.0),
                'blueSpeed': float(c.get('blue_speed', 0.0) or 0.0),
                'rotationRange': float(c.get('rotation_range', 0.0) or 0.0),
                'enabled': bool(c.get('enabled', True)),
            })
        epx, epy = em.get('position', (0.0, 0.0)) or (0.0, 0.0)
        esx, esy = em.get('size', (0.0, 0.0)) or (0.0, 0.0)
        bx, by = float(p.get('bx') or 0.0), float(p.get('by') or 0.0)
        return {
            'position': [(float(epx) - bx) * fx, (bh - (float(epy) - by)) * fy],
            'size': [float(esx) * fx, float(esy) * fy],
            'shape': str(em.get('shape') or 'point'),
            'mode': str(em.get('mode') or 'volume'),
            'render': str(em.get('render') or 'unordered'),
            'birthRate': float(em.get('birth_rate', 1.0) or 1.0),
            'lifetime': float(em.get('lifetime', 1.0) or 1.0),
            'velocity': float(em.get('velocity', 1.0) or 1.0) * sc,
            'spin': float(em.get('spin', 1.0) or 1.0),
            'scale': float(em.get('scale', 1.0) or 1.0) * sc,
            'preRoll': max(0.0, min(600.0, max_life + 0.5)),
            'cells': out_cells,
        }

    def wrap_mask(pkg2, L, info, ctx, states, state2, t, gi, trans=None):
        # _v2_get_mask_cov 内部会用一个临时透明画布调用 _v2_draw_layer 来绘制 mask 层；
        # 此时必须临时恢复原版 _v2_draw_layer，否则 mask 层被我们的采样 wrapper 吞掉，遮罩会全黑。
        k = (id(L), int(gi))
        try:
            msamp, mn = _mask_geom_sample(L, info, pkg2, ctx, states, state2, t, gi, trans=trans)
            if msamp is not None:
                mask_dyn_samples.setdefault(k, {})[frame_idx[0]] = msamp
            if mn is not None and k not in mask_node_infos:
                mask_node_infos[k] = {
                    'asset': mn.get('asset'), 'filters': mn.get('filters') or [],
                    'bw': float(mn.get('bw') or 1.0), 'bh': float(mn.get('bh') or 1.0),
                    'name': str(mn.get('name') or ''), 'masks': bool(mn.get('masks')),
                    'gradient': mn.get('gradient') is not None,
                    'shape_path': bool(mn.get('shape_path')),
                    'text': mn.get('text') is not None,
                    'spec_count': len(mod._v2_mask_specs(L)),
                }
        except Exception:
            pass
        mod._v2_draw_layer = orig_draw
        try:
            r = orig_mask(pkg2, L, info, ctx, states, state2, t, gi, trans=trans)
        finally:
            mod._v2_draw_layer = wrap_draw
        if r is not None:
            if k not in mask_ref:
                mask_ref[k] = r.copy()
                p = os.path.join(masks_dir, '%s_%s.png' % (safe(L.get('id')), int(gi)))
                a = r.convert('L')
                rgba = Image.merge('RGBA', (Image.new('L', r.size, 255),) * 3 + (a,))
                rgba.save(p)
                mask_paths[k] = p
            else:
                try:
                    import numpy as np
                    d = float(np.abs(np.asarray(r, dtype=np.int16) - np.asarray(mask_ref[k], dtype=np.int16)).mean())
                    if d > 4.0:
                        mask_changed.add(k)
                except Exception:
                    pass
        return r

    def wrap_draw(dst, L, info, pkg2, ctx, states, state2, t, gi, trans=None, bright=1.0):
        if info is None:
            return
        op = float(info.get('op', 0.0) or 0.0)
        if op <= 0.001:
            return
        if L.get('is3d') and not info.get('is3d'):
            # 3D 图层在动画首帧（begin≈0）会暂时退化成 2D 投影；跳过该帧以保持整段镜像/旋转一致
            return
        is_emit = bool(L.get('emitter'))
        if is_emit and not (L.get('emitter') or {}).get('cells'):
            return  # v1.3.39: 没有发射单元的粒子层什么都不画，直接跳过
        is_video = isinstance(L.get('video'), dict) and bool(L['video'].get('frames'))
        if L.get('liquid'):
            raise NativeCAUnsupported('包含液态玻璃图层')
        flip_x = False
        if info.get('is3d'):
            if mod._v2_mask_specs(L):
                raise NativeCAUnsupported('3D 图层带遮罩')
            flat = _flatten_3d_info(info, ctx)
            if flat[0] is None:
                raise NativeCAUnsupported('包含复杂 3D 图层')
            info, flip_x = flat
        p = info.get('params') or {}
        simple_fill = (not L.get('asset')) and _is_simple_dyn_fill(L)
        if not is_emit and not is_video:
            if L.get('video') or (L.get('dyn_visual') and not simple_fill):
                raise NativeCAUnsupported('包含视频/动态视觉图层')
        if is_video:
            # v1.3.41: 逐帧序列视频层走原生素材帧切换；带遮罩/重复/滤镜等复杂结构仍回退。
            if L.get('masks') or mod._v2_mask_specs(L):
                raise NativeCAUnsupported('视频图层带遮罩')
            if L.get('repeat') or (L.get('node') or {}).get('repeat') or p.get('repeat'):
                raise NativeCAUnsupported('视频图层重复平铺')
            if L.get('gradient') is not None or L.get('filters'):
                raise NativeCAUnsupported('视频图层带滤镜/渐变')
        if not is_emit:
            if L.get('repeat') or (L.get('node') or {}).get('repeat') or p.get('repeat'):
                raise NativeCAUnsupported('包含重复平铺图层')
            if abs(float(bright or 1.0) - 1.0) > 0.01:
                raise NativeCAUnsupported('包含亮度动画图层')
            if p.get('color_add') is not None:
                raise NativeCAUnsupported('包含 color_add 图层')

        k = (id(L), int(gi))
        if k not in layers:
            asset = L.get('asset')
            ap = None
            kind = 'image'
            emit_meta = None
            video_meta = None
            if is_emit:
                kind = 'emitter'
                emit_meta = _build_emitter_meta(L, info, ctx)
            elif is_video:
                kind = 'video'
                if k not in video_meta_cache:
                    video_meta_cache[k] = _build_video_meta(L, info)
                video_meta = video_meta_cache[k]
            elif simple_fill:
                kind = 'fill'
            elif asset:
                ap = asset_paths.get(asset)
                if ap is None:
                    im = _asset_source(pkg2, pkg_path, asset)
                    if im is None:
                        raise NativeCAUnsupported('缺少素材: ' + str(asset))
                    fn = safe(L.get('id') or asset) + '.png'
                    ap = os.path.join(assets_dir, fn)
                    im.save(ap)
                    asset_paths[asset] = ap
            else:
                if not (L.get('fills') or L.get('fill') or L.get('backgroundColor')):
                    raise NativeCAUnsupported('包含无素材矢量图层')
                raise NativeCAUnsupported('包含纯色/形状图层')
            blend = p.get('blend') if p.get('blend') is not None else L.get('blend')
            bl = str(blend or '').lower().replace(' ', '')
            allowed_blends = {
                '', 'normal', 'normalblendmode', 'sourceover',
                'overlayblendmode', 'softlightblendmode', 'screenblendmode',
                'multiplyblendmode', 'pluslighterblendmode', 'plusl', 'pluslighter', 'lightenblendmode',
                'colordodgeblendmode', 'darkenblendmode',
            }
            if bl not in allowed_blends:
                raise NativeCAUnsupported('未支持的混合模式: ' + str(blend))
            if kind == 'fill' and bl not in ('', 'normal', 'normalblendmode', 'sourceover'):
                raise NativeCAUnsupported('纯色图层使用了未支持的混合模式: ' + str(blend))
            order.append(k)
            layers[k] = {
                'meta': {
                    'name': str(L.get('name') or ''),
                    'asset': os.path.relpath(ap, out_dir) if ap else '',
                    'mask': '',
                    'blend': bl or None,
                    'filters': [],
                    'raw_filters': L.get('filters') or [],
                    'keys': sorted([n for n in L.keys() if not isinstance(L.get(n), (dict, list))])[:20],
                    'kind': kind,
                    'emitter': emit_meta,
                    'video': video_meta,
                    'flipX': bool(flip_x),
                    'group': int(gi),
                    'ui': False,
                },
                'samples': {},
                'first': None,
                'has_asset': bool(ap) or is_emit or is_video,
                'kind': kind,
                'base_w': float(p.get('bw', L.get('bw', 1.0)) or 1.0),
            }
        if bool(layers[k]['meta'].get('flipX')) != bool(flip_x):
            raise NativeCAUnsupported('3D 图层镜像状态在动画中变化')
        kx, ky = ctx['kx'], ctx['ky']
        cx, cy = mod._v2_world_to_px(ctx, info['x'], info['y'])
        ww = float(info['w']) * kx
        hh = float(info['h']) * ky
        rot = float(info['rot'])
        s = dict(x=float(cx), y=float(cy), w=ww, h=hh, rot=rot, op=op)
        if layers[k]['kind'] == 'fill':
            col = _norm_rgba(p.get('fill') if p.get('fill') is not None else L.get('fill'))
            if col is None:
                col = _norm_rgba(L.get('backgroundColor')) or [0.0, 0.0, 0.0, 1.0]
            s['color'] = col
        layers[k]['samples'][frame_idx[0]] = s
        if layers[k]['first'] is None:
            layers[k]['first'] = t
        # 因为我们跳过了 orig_draw，这里显式触发遮罩采样（无遮罩的层 _v2_mask_specs 立即返回）
        try:
            if mod._v2_mask_specs(L):
                if layers[k]['kind'] == 'fill':
                    raise NativeCAUnsupported('纯色图层带遮罩')
                wrap_mask(pkg2, L, info, ctx, states, state2, t, gi, trans=trans)
        except NativeCAUnsupported:
            raise
        except Exception:
            pass

    frame_idx = [0]
    times = []
    if N > 1:
        for i in range(N):
            times.append(period * i / float(N - 1))
    else:
        times.append(0.0)

    mod._v2_draw_layer = wrap_draw
    mod._v2_get_mask_cov = wrap_mask
    try:
        ctx = tr._v2_ctx()
        for i in range(N):
            frame_idx[0] = i
            tt = times[i]
            try:
                if is_trans:
                    sA, sB, te, trans_phase = mod.transition_timeline(pkg, tt)
                    mod._v2_render_scene(pkg, ctx, sA, tt, trans_on=True, trans_phase=trans_phase,
                                         sA=sA, sB=sB, te=te, bright=1.0)
                else:
                    mod._v2_render_scene(pkg, ctx, state, tt, bright=1.0)
            except NativeCAUnsupported:
                raise
            except Exception as e:
                raise NativeCAUnsupported('采样失败: %s' % e)
    finally:
        mod._v2_draw_layer = orig_draw
        mod._v2_get_mask_cov = orig_mask

    if not order:
        raise NativeCAUnsupported('没有可导出的 2D 图层')

    def _fill_samples(sm):
        if not sm:
            return []
        seen_sorted = sorted(sm.keys())
        out = []
        for i in range(N):
            s = sm.get(i)
            if s is None:
                # 该帧没有绘制：沿用最近一次几何但透明度为 0
                prev_i = max([j for j in seen_sorted if j <= i], default=seen_sorted[0])
                prev = sm[prev_i]
                s = dict(prev)
                s['op'] = 0.0
            out.append(s)
        return out

    wallpaper_layers = []
    dyn_mask_paths = {}
    for k in order:
        lay = layers[k]
        kind = lay['kind']
        if kind != 'fill' and not lay['has_asset']:
            raise NativeCAUnsupported('包含纯色/形状图层')
        meta = lay['meta']
        sm = lay['samples']
        samples = _fill_samples(sm) if sm else []
        raw_f = meta.pop('raw_filters', None) or []
        if kind == 'image' and raw_f:
            blur_fs = []
            other_bad = False
            for f in raw_f:
                ft = str(f.get('type') or f.get('filter') or '').lower()
                if ft == 'gaussianblur':
                    try:
                        rad = float(f.get('inputRadius', f.get('radius', 0.0)) or 0.0)
                    except Exception:
                        rad = 0.0
                    if rad > 0.01:
                        blur_fs.append((f, rad))
                elif ft in ('', 'none', 'colormatrix'):
                    other_bad = True
                else:
                    other_bad = True
            if blur_fs:
                if other_bad or kind != 'image':
                    raise NativeCAUnsupported('包含未支持的滤镜组合')
                # 把 gaussianBlur 预烘焙进带透明边距的 PNG：CALayer 的 CIFilter 会被图层 bounds 裁掉，
                # 直接挂滤镜会把模糊层的硬边画出来（LilUzi 的 void 黑底就是这种），必须在离线烘焙时外扩。
                try:
                    src_im = Image.open(os.path.join(out_dir, meta['asset'])).convert('RGBA')
                except Exception as e:
                    raise NativeCAUnsupported('模糊图层素材读取失败: %s' % e)
                max_w = max(float(x['w']) for x in samples)
                max_h = max(float(x['h']) for x in samples)
                to_w = max(1, int(round(max_w)))
                to_h = max(1, int(round(max_h)))
                resized = src_im.resize((to_w, to_h), Image.LANCZOS)
                try:
                    blurred = mod._v2_apply_filters(
                        resized, raw_f,
                        px_scale=to_w / max(1.0, float(lay.get('base_w') or 1.0)),
                        pad_ok=True, pad_fill=(0, 0, 0, 0))
                except Exception as e:
                    raise NativeCAUnsupported('模糊烘焙失败: %s' % e)
                pad_x = max(0.0, (blurred.width - to_w) / 2.0)
                pad_y = max(0.0, (blurred.height - to_h) / 2.0)
                bfn = 'blur_%s_%d.png' % (safe(lay['meta'].get('name') or 'layer'), len(dyn_mask_paths) + len(wallpaper_layers))
                bp = os.path.join(assets_dir, bfn)
                blurred.save(bp)
                meta['asset'] = os.path.relpath(bp, out_dir)
                meta['filters'] = []
                for x in samples:
                    x['w'] = float(x['w']) + 2.0 * pad_x
                    x['h'] = float(x['h']) + 2.0 * pad_y
            else:
                meta['filters'] = _filter_meta(raw_f, samples[0]['w'] / max(1.0, float(lay.get('base_w') or 1.0))) if samples else []
        else:
            meta['filters'] = []
        if k in mask_paths:
            meta['mask'] = os.path.relpath(mask_paths[k], out_dir)
            meta['maskAnim'] = False
        if k in mask_changed:
            # 遮罩在动画中移动/缩放：导出遮罩层自身的素材 + 逐帧几何，由 CA 动画遮罩层。
            minfo = mask_node_infos.get(k) or {}
            ms = mask_dyn_samples.get(k) or {}
            if (minfo.get('spec_count') != 1 or not minfo.get('asset')
                    or minfo.get('masks') or minfo.get('gradient') or minfo.get('shape_path')
                    or minfo.get('text')):
                raise NativeCAUnsupported('动态遮罩结构过于复杂')
            m_asset = minfo.get('asset')
            ms_filled = [dict(_s) for _s in _fill_samples(ms)]
            if k not in dyn_mask_paths:
                raw_im = _asset_source(pkg, pkg_path, m_asset)
                if raw_im is None:
                    raise NativeCAUnsupported('缺少动态遮罩素材: ' + str(m_asset))
                raw_im = raw_im.convert('RGBA')
                sig_asset = 0.0
                for f in (minfo.get('filters') or []):
                    ft = str(f.get('type') or f.get('filter') or '').lower()
                    if ft == 'gaussianblur':
                        try:
                            rad = float(f.get('inputRadius', 0.0) or 0.0)
                        except Exception:
                            rad = 0.0
                        if rad > 0.01:
                            sig_asset = math.hypot(sig_asset, rad)
                    elif ft in ('', 'none', 'colormatrix'):
                        continue
                    else:
                        raise NativeCAUnsupported('动态遮罩包含未支持滤镜: ' + ft)
                # v1.3.37: 动态遮罩的羽化必须连同「矩形外沿的透明区」一起模糊才有效。
                # 旧实现只模糊素材自身的 alpha——素材是整张不透明底图，模糊后仍是硬边矩形，
                # 所以状态动画里底部模糊带出现一条笔直的硬分界（静态遮罩路径没走这里，之前只修好了静态）。
                # 这里按遮罩层首帧几何建一张带 2.6σ 透明边距的画布：先把素材 alpha 缩放到遮罩矩形尺寸，
                # 再整体高斯模糊得到「白色 + 四周渐隐羽化」的遮罩贴图；同时把每个 sample 的 w/h
                # 按同一比例加上边距，CA 拉伸时矩形与羽化就都对齐到遮罩层的真实几何上。
                base_s = ms_filled[0] if ms_filled else None
                if base_s is None or float(base_s.get('w', 0.0)) <= 0.5 or float(base_s.get('h', 0.0)) <= 0.5:
                    raise NativeCAUnsupported('动态遮罩缺少几何采样')
                base_w = max(1.0, float(minfo.get('bw') or 1.0))
                W0 = max(1.0, float(base_s['w']))
                H0 = max(1.0, float(base_s['h']))
                sig_px = sig_asset * (W0 / base_w)
                pad = int(math.ceil(2.6 * sig_px)) if sig_px > 0.2 else 0
                rw0 = max(1, int(round(W0)))
                rh0 = max(1, int(round(H0)))
                a0 = raw_im.getchannel('A').resize((rw0, rh0), Image.LANCZOS)
                canvas = Image.new('L', (rw0 + 2 * pad, rh0 + 2 * pad), 0)
                canvas.paste(a0, (pad, pad))
                if sig_px > 0.2:
                    canvas = canvas.filter(ImageFilter.GaussianBlur(sig_px))
                mask_rgba = Image.new('RGBA', canvas.size, (255, 255, 255, 0))
                mask_rgba.putalpha(canvas)
                mpath = os.path.join(masks_dir, 'dyn_%s_%s.png' % (safe(lay['meta'].get('name') or 'mask'), len(dyn_mask_paths)))
                mask_rgba.save(mpath)
                fx = (rw0 + 2.0 * pad) / W0
                fy = (rh0 + 2.0 * pad) / H0
                dyn_mask_paths[k] = (mpath, fx, fy)
            _mpath, _fx, _fy = dyn_mask_paths[k]
            meta['mask'] = os.path.relpath(_mpath, out_dir)
            meta['maskAnim'] = True
            meta['maskFilters'] = []
            for _s in ms_filled:
                _s['w'] = float(_s['w']) * _fx
                _s['h'] = float(_s['h']) * _fy
            meta['maskSamples'] = ms_filled
        if not samples:
            continue
        wallpaper_layers.append({'meta': meta, 'samples': samples})

    # ------------------------------------------------------------ 分层 UI 素材
    # 先恢复原版绘制钩子，再按需要渲染参考帧（用于离线烘焙毛玻璃）。
    parts = mod._ui_parts(tw, th, top, pt_w=Wdev)
    has_lock_buttons = bool(parts.get('lock_btn_geoms'))   # v1.3.61: iPad 没有锁屏手电筒/相机按钮
    ref_bg_cache = {}

    def ref_bg(state_name):
        if state_name not in ref_bg_cache:
            try:
                im = tr.render(state_name, 0.0)
            except Exception as e:
                raise NativeCAUnsupported('参考背景渲染失败: %s' % e)
            ref_bg_cache[state_name] = im.convert('RGBA')
        return ref_bg_cache[state_name]

    wallpaper_cache = {}

    def ref_wallpaper(state_name):
        """v1.3.46: 只渲染壁纸（不叠加时钟/按钮等 UI），用于烘焙锁屏整页液态玻璃卡片。
        做法：临时清空 tr.ui_parts 再调用同一渲染器，得到与真机预览一致的清晰壁纸。"""
        if state_name not in wallpaper_cache:
            try:
                saved_ui = tr.ui_parts
                tr.ui_parts = None
                try:
                    im = tr.render(state_name, 0.0)
                finally:
                    tr.ui_parts = saved_ui
                im = im.convert('RGB')
                if im.size != (tw, th):
                    im = im.resize((tw, th), Image.LANCZOS)
                wallpaper_cache[state_name] = im
            except Exception:
                wallpaper_cache[state_name] = ref_bg(state_name).convert('RGB')
        return wallpaper_cache[state_name]

    ui_files = {}

    def save_ui(name, im):
        if im is None:
            return None
        try:
            if im.getbbox() is None:
                return None
        except Exception:
            pass
        if name in ui_files:
            return ui_files[name]
        p = os.path.join(out_dir, 'ui_%s.png' % safe(name))
        if not os.path.isfile(p):
            im.convert('RGBA').save(p)
        rel = os.path.relpath(p, out_dir)
        ui_files[name] = rel
        return rel

    def baked_ui(key, ref_state):
        if (key + '_glass') in parts:
            return save_ui(key, _bake_frosted_ui(mod, parts, key, tw, th, ref_bg(ref_state)))
        im = parts.get(key)
        return save_ui(key, im)

    # ---- v1.3.42: macOS 26+ 液态玻璃（NSGlassEffectView）覆盖层素材与几何 ----
    glass_items = []

    def save_glass_asset(name, im):
        p = os.path.join(out_dir, 'glass_%s.png' % safe(name))
        if not os.path.isfile(p):
            im.convert('RGBA').save(p)
        return os.path.relpath(p, out_dir)

    def g_samples(offsets):
        vals = [(float(d[0]), float(d[1]), float(d[2])) for d in offsets]
        if vals and all(abs(v[0] - vals[0][0]) < 1e-9 and abs(v[1] - vals[0][1]) < 1e-9
                        and abs(v[2] - vals[0][2]) < 1e-9 for v in vals[1:]):
            vals = [vals[0]]
        return [{'dx': v[0], 'dy': v[1], 'op': v[2]} for v in vals]

    def _clock_mask_geom():
        tc = parts.get('time_clock')
        if tc is None:
            return None, None, None
        try:
            from PIL import ImageChops as _IC, ImageFilter as _IF
            import numpy as _np
            alpha = tc.getchannel('A')
            gray = tc.convert('L')
            m = _IC.multiply(alpha, gray)
            bbox = m.getbbox()
            if not bbox:
                return None, None, None
            pad = 2
            x0 = max(0, bbox[0] - pad); y0 = max(0, bbox[1] - pad)
            x1 = min(tc.width, bbox[2] + pad); y1 = min(tc.height, bbox[3] + pad)
            mc = m.crop((x0, y0, x1, y1))
            out = Image.new('RGBA', mc.size, (255, 255, 255, 0))
            out.putalpha(mc)
            rel = save_glass_asset('clock_mask', out)
            # v1.3.50: 时钟玻璃字形高光层（按用户反馈：透明度太高、与背景太接近、没有高光）：
            # 提亮整体亮度 + 顶部/底部两侧内缘高光带 + 底部内侧柔光，不再有暗描边（避免「平面文字」感）。
            rim_rel = None
            try:
                a = _np.asarray(mc, dtype=_np.float32) / 255.0
                def _gblur(arr, rad):
                    im8 = Image.fromarray(_np.clip(arr * 255.0, 0, 255).astype(_np.uint8), 'L')
                    return _np.asarray(im8.filter(_IF.GaussianBlur(radius=rad)), dtype=_np.float32) / 255.0
                yn = _np.linspace(0.0, 1.0, a.shape[0], dtype=_np.float32)[:, None]
                # 内缘带：贴近字形轮廓内侧的一圈（宽约 2px）
                edge_all = _np.clip((a - _gblur(a, 1.5)) * 3.2, 0.0, 1.0) * a
                # 顶部内缘高光：字形上半部分增强，越靠顶越亮
                w_top = _np.clip(1.0 - yn * 2.6, 0.0, 1.0) ** 1.35
                top_hl = edge_all * w_top
                # 底部内缘高光：字形下半部分增强，越靠底越亮
                w_bot = _np.clip((yn - 0.72) / 0.28, 0.0, 1.0) ** 1.25
                bot_hl = edge_all * w_bot
                # 底部内侧柔光带（玻璃厚度）
                bot_glow = a * _np.clip((yn - 0.80) / 0.20, 0.0, 1.0) * 0.28
                # v1.3.51: 再提一点整体不透明度（上 0.42 → 下 0.30），配合原生 tintColor 让时钟更实
                fill_a = a * (0.42 - 0.12 * yn)
                top_a = top_hl * 0.88
                bot_a = bot_hl * 0.76
                # 全部为白色叠加层，合并成一层 alpha
                keep = 1.0 - fill_a
                keep *= (1.0 - top_a)
                keep *= (1.0 - bot_a)
                keep *= (1.0 - bot_glow)
                total_a = 1.0 - keep
                arr = _np.zeros((a.shape[0], a.shape[1], 4), dtype=_np.uint8)
                arr[..., :3] = 255
                arr[..., 3] = (_np.clip(total_a, 0.0, 1.0) * 255.0).astype(_np.uint8)
                comp = Image.fromarray(arr, 'RGBA')
                rim_rel = save_glass_asset('clock_rim', comp)
            except Exception:
                rim_rel = None
            return rel, rim_rel, (x0, y0, x1 - x0, y1 - y0)
        except Exception:
            return None, None, None

    def add_clock_glass(offsets):
        rel, rim_rel, geom = _clock_mask_geom()
        if rel is None or geom is None:
            return
        x, y, w, h = geom
        item = {'id': 'clock', 'kind': 'clock', 'x': float(x), 'y': float(y),
                'w': float(w), 'h': float(h), 'r': 0.0, 'asset': rel,
                'style': 'clear', 'samples': g_samples(offsets)}
        # v1.3.50: 恢复高光层（提亮 + 顶部/底部高光，见 _clock_mask_geom），叠在原生玻璃字形之上
        if rim_rel:
            item['rim'] = rim_rel
        glass_items.append(item)

    def add_button_glass(offsets):
        geoms = parts.get('lock_btn_geoms') or []
        icons = parts.get('lock_btn_icons')
        if not geoms or icons is None:
            return
        for geom in geoms:
            cx = int(geom['cx']); cy = int(geom['cy']); r = int(geom['r'])
            x0 = max(0, cx - r); y0 = max(0, cy - r)
            x1 = min(tw, cx + r + 1); y1 = min(th, cy + r + 1)
            crop = icons.crop((x0, y0, x1, y1))
            try:
                from PIL import ImageChops as _IC2, ImageFilter as _IF2
                al = crop.getchannel('A')
                sh = al.filter(_IF2.GaussianBlur(2.4))
                sh = _IC2.offset(sh, 0, 2)
                sh = sh.point(lambda v: int(min(255, v * 0.30)))
                shadow = Image.new('RGBA', crop.size, (0, 0, 0, 0))
                shadow.putalpha(sh)
                crop = Image.alpha_composite(shadow, crop)
            except Exception:
                pass
            rel = save_glass_asset('btn_%s' % geom.get('kind', 'icon'), crop)
            glass_items.append({'id': 'btn_' + str(geom.get('kind', 'icon')), 'kind': 'button',
                                'x': float(x0), 'y': float(y0), 'w': float(x1 - x0), 'h': float(y1 - y0),
                                'r': float(r), 'asset': rel, 'style': 'clear',
                                'samples': g_samples(offsets)})

    def add_dock_glass(offsets):
        dg = parts.get('home_dock_glass'); di = parts.get('home_dock_icons')
        if dg is None or di is None:
            return
        bbox = dg.getbbox()
        if not bbox:
            return
        x0, y0, x1, y1 = bbox
        crop = di.crop(bbox)
        rel = save_glass_asset('dock_icons', crop)
        # v1.3.48: Dock 液态玻璃条不是全圆胶囊！真机录屏 f116 实测：圆角 ≈ 屏宽 8.3%（约为条高 0.32），
        # 是圆角矩形（底栏图标下方一块淡淡的玻璃条），旧版 r=h/2 画成了大胶囊「太圆了」
        glass_items.append({'id': 'dock', 'kind': 'dock', 'x': float(x0), 'y': float(y0),
                            'w': float(x1 - x0), 'h': float(y1 - y0), 'r': float(y1 - y0) * 0.32,
                            'asset': rel, 'style': 'clear', 'samples': g_samples(offsets)})

    def add_search_glass(offsets):
        # v1.3.45: 桌面「搜索」胶囊同样改纯透明玻璃，不再烘焙乳白毛玻璃
        sg = parts.get('home_search_glass'); si = parts.get('home_search_icons')
        if sg is None or si is None:
            return
        bbox = sg.getbbox()
        if not bbox:
            return
        x0, y0, x1, y1 = bbox
        crop = si.crop(bbox)
        rel = save_glass_asset('search_icons', crop)
        glass_items.append({'id': 'search', 'kind': 'search', 'x': float(x0), 'y': float(y0),
                            'w': float(x1 - x0), 'h': float(y1 - y0), 'r': float(y1 - y0) / 2.0,
                            'asset': rel, 'style': 'clear', 'samples': g_samples(offsets)})

    def ui_layer(name, asset_rel, offsets, ui=True):
        """offsets: list of (dxf, dyf, op)"""
        samples = []
        for dxf, dyf, op in offsets:
            samples.append(dict(
                x=tw / 2.0 + float(dxf) * tw,
                y=th / 2.0 + float(dyf) * th,
                w=float(tw), h=float(th), rot=0.0,
                op=max(0.0, min(1.0, float(op))),
            ))
        return {
            'meta': {'name': name, 'asset': asset_rel, 'mask': '', 'blend': None,
                     'filters': [], 'kind': 'image', 'ui': bool(ui), 'group': -1},
            'samples': samples,
        }

    def dim_layer(ops):
        samples = []
        for o in ops:
            samples.append(dict(x=tw / 2.0, y=th / 2.0, w=float(tw), h=float(th),
                                rot=0.0, op=max(0.0, min(1.0, float(o)))))
        return {
            'meta': {'name': 'dim', 'asset': '', 'mask': '', 'blend': None,
                     'filters': [], 'kind': 'dim', 'ui': False, 'group': -1},
            'samples': samples,
        }

    def _bake_lock_card_glass():
            """v1.3.53: 烘焙「锁屏 → 桌面」滑动页的整页透明液态玻璃卡片。
            参考真机 IMG_0700 / IMG_0699 与录屏 f130：卡片是「透明液态玻璃」而不是磨砂模糊——
            背面的桌面壁纸/图标清晰透出；玻璃叠有：极淡白色光泽 + 斜向柔光 +
            底部内侧高光带 + 细白亮边（无彩色色散，v1.3.53 按用户反馈去掉绿色/彩虹描边）+
            卡片下方柔和投影；底角圆角约屏宽 8.3%（比机身 R 角小一圈，真机 IMG_0700 实测）。"""
            gcr = max(8.0, float(card_r))  # v1.3.55: 与 iPhone 屏幕 R 角同一曲度
            mask = Image.new('L', (tw, th), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw - 1, th - 1], radius=gcr, fill=255)
            veil = None
            inner_glow = None
            rim = None
            soft_rim = None
            try:
                import numpy as _np
                m_arr = _np.asarray(mask).astype(_np.float32) / 255.0
                ks = max(3, int(round(tw / 360.0)) * 2 + 1)
                inner = _np.asarray(mask.filter(ImageFilter.MinFilter(ks))).astype(_np.float32) / 255.0
                edge = _np.clip(m_arr - inner, 0.0, 1.0)
                ys = _np.linspace(0.0, 1.0, th, dtype=_np.float32)[:, None]
                xs = _np.linspace(0.0, 1.0, tw, dtype=_np.float32)[None, :]
                # ① 透明玻璃本体：极淡白色光泽（顶部约 1.6%，往下渐亮到约 5%）+ 极淡斜向柔光
                v_arr = _np.zeros((th, tw, 4), dtype=_np.uint8)
                v_arr[..., :3] = 255
                v_alpha = 0.016 + 0.018 * ys + 0.020 * _np.clip((ys - 0.84) / 0.16, 0.0, 1.0) ** 2
                _gl = _np.clip(1.0 - _np.abs((xs * 0.62 + ys * 0.38) - 0.30) / 0.26, 0.0, 1.0)
                v_alpha = v_alpha + 0.022 * (_gl * _gl)
                v_arr[..., 3] = _np.clip(v_alpha * m_arr * 255.0, 0, 255).astype(_np.uint8)
                veil = Image.fromarray(v_arr, 'RGBA')
                # ② v1.3.54: 柔和玻璃内缘光——用各向同性高斯扩散得到从边缘向内自然衰减的光带，
                # 不再用腐蚀出硬边（旧做法在圆角处会积成一条又亮又硬的白色勾线，用户误看成残留边/绿边）。
                ks_blur = max(2.0, 0.0075 * tw)
                gb = _np.asarray(mask.filter(ImageFilter.GaussianBlur(ks_blur))).astype(_np.float32) / 255.0
                fall = _np.clip((1.0 - gb) / 0.5, 0.0, 1.0)
                feather = fall * fall * (3.0 - 2.0 * fall)
                w_arr = _np.zeros((th, tw, 4), dtype=_np.uint8)
                w_arr[..., :3] = 255
                e_alpha = (0.050 + 0.130 * ys) * (feather ** 1.8)
                e_alpha = e_alpha + (0.030 + 0.060 * ys) * (feather ** 6.0)
                w_arr[..., 3] = _np.clip(e_alpha * m_arr * 255.0, 0, 255).astype(_np.uint8)
                rim = Image.fromarray(w_arr, 'RGBA')
                soft_rim = None
                # ④ 内侧底部高光带 + 顶部细高光：让透明玻璃有厚度感（参考 IMG_0700 底边）
                glow = _np.zeros((th, tw, 4), dtype=_np.uint8)
                band = max(6, int(round(0.022 * th)))
                for k in range(band):
                    yy = th - 2 - k
                    if yy < 0 or yy >= th:
                        continue
                    a = int(round(56.0 * (1.0 - k / float(band)) ** 2))
                    row = _np.asarray(mask)[yy] > 0
                    glow[yy, row, :3] = 255
                    glow[yy, row, 3] = a
                band_t = max(4, int(round(0.008 * th)))
                for k in range(band_t):
                    yy = 1 + k
                    if yy < 0 or yy >= th:
                        continue
                    a = int(round(22.0 * (1.0 - k / float(band_t)) ** 2))
                    row = _np.asarray(mask)[yy] > 0
                    glow[yy, row, :3] = 255
                    glow[yy, row, 3] = a
                inner_glow = Image.fromarray(glow, 'RGBA')
            except Exception:
                rim = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
                ImageDraw.Draw(rim).rounded_rectangle(
                    [1, 1, tw - 2, th - 2], radius=max(1.0, gcr - 1.0),
                    outline=(255, 255, 255, 170), width=max(2, tw // 600))
            pad = int(round(0.075 * tw))
            out = Image.new('RGBA', (tw, th + pad), (0, 0, 0, 0))
            # 底部柔和投影（只用落在卡片外侧的投影，不能透过透明玻璃把卡片压暗）
            sh_mask = Image.new('L', (tw, th + pad), 0)
            sh_mask.paste(mask, (0, int(round(0.010 * th))))
            sh_mask = sh_mask.filter(ImageFilter.GaussianBlur(max(2.0, 0.024 * tw)))
            sh_mask = sh_mask.point(lambda v: int(v * 0.38))
            try:
                import numpy as _np
                _sh = _np.asarray(sh_mask).astype(_np.float32) / 255.0
                _mk = _np.zeros((th + pad, tw), dtype=_np.float32)
                _mk[:th, :] = _np.asarray(mask).astype(_np.float32) / 255.0
                _sh = _np.clip(_sh * (1.0 - _mk), 0.0, 1.0)
                sh_mask = Image.fromarray((_sh * 255.0).astype(_np.uint8), 'L')
            except Exception:
                pass
            sh = Image.new('RGBA', out.size, (0, 0, 0, 0))
            sh.putalpha(sh_mask)
            out.alpha_composite(sh, (0, 0))
            if veil is not None:
                out.alpha_composite(veil, (0, 0))
            if inner_glow is not None:
                out.alpha_composite(inner_glow, (0, 0))
            if soft_rim is not None:
                out.alpha_composite(soft_rim, (0, 0))
            if rim is not None:
                out.alpha_composite(rim, (0, 0))
            p = os.path.join(out_dir, 'ui_lock_card_glass.png')
            out.save(p)
            return os.path.relpath(p, out_dir), pad

    def card_dim_layer(ops_list):
        """v1.3.46: 锁屏卡片下方（露出的桌面区域）的 28% 压暗层。
        dyf 复用为卡片底边占屏比例：图层从 bottom*H 铺到 H，向上多覆盖一个大圆角半径，
        保证卡片圆角缺口处也露出压暗后的桌面（卡片玻璃层叠在它上面）。"""
        samples = []
        for ops in ops_list:
            bottom = float(ops.get('card_dim', (0.0, 0.0, 0.0))[1])
            op = float(ops.get('card_dim', (0.0, 0.0, 0.0))[2])
            bottom = max(0.0, min(1.0, bottom))
            y_start = max(0.0, min(float(th - 1), bottom * th - card_r * 1.15))
            h = max(1.0, th - y_start)
            samples.append(dict(x=tw / 2.0, y=y_start + h / 2.0, w=float(tw), h=float(h),
                                rot=0.0, op=max(0.0, min(1.0, op))))
        return {
            'meta': {'name': 'lock_card_dim', 'asset': '', 'mask': '', 'blend': None,
                     'filters': [], 'kind': 'fill', 'ui': True, 'group': -1},
            'samples': samples,
        }

    def card_glass_layer(ops_list):
        """v1.3.46: 锁屏整页圆角液态玻璃卡片图层（比屏幕高出一个底部投影 pad）。"""
        offs = [ops.get('card_glass', (0.0, 0.0, 0.0)) for ops in ops_list]
        asset_rel, pad = _bake_lock_card_glass()
        samples = []
        for dxf, dyf, op in offs:
            samples.append(dict(x=tw / 2.0 + float(dxf) * tw,
                                y=(th + pad) / 2.0 + float(dyf) * th,
                                w=float(tw), h=float(th + pad), rot=0.0,
                                op=max(0.0, min(1.0, float(op)))))
        return {
            'meta': {'name': 'lock_card_glass', 'asset': asset_rel, 'mask': '', 'blend': None,
                     'filters': [], 'kind': 'image', 'ui': True, 'group': -1},
            'samples': samples,
        }

    def all_op_zero(offsets):
        return max((abs(float(o[2])) for o in offsets), default=0.0) <= 0.001

    bg_layers = []
    rest_layers = []
    for lay in wallpaper_layers:
        g = lay['meta'].get('group', 0)
        (bg_layers if g <= 0 else rest_layers).append(lay)

    time_layer = None
    time_date_layer = None
    dim_item = None
    time_top_layer = None
    card_dim_item = None
    card_glass_item = None
    front_layers = []
    sleep_dim_strength = float(getattr(mod, 'SLEEP_DIM_STRENGTH', 0.30))

    if is_trans:
        cyc = trans_cycle
        # 逐帧采 UI 位移/透明度
        u_ops = []
        dims = []
        dim_ui = []
        for tt in times:
            ui_phase, ui_u = mod.state_anim_ui_phase(pkg, tt)
            ops = mod._unlock_ui_ops(ui_phase, ui_u)
            _lo, _do, dim_v = mod.overlay_state_params(pkg, trans_state, tt)
            dim_c = max(0.0, min(1.0, float(dim_v)))
            u_ops.append(ops)
            dim_ui.append(dim_c)
            dims.append(max(0.0, min(1.0, sleep_dim_strength * dim_c)))

        # 素材：日期/时钟、锁屏按钮、锁屏横条、状态栏、桌面状态栏、搜索、Dock、灵动岛
        time_rel = save_ui('time', parts.get('time'))
        time_date_rel = save_ui('time_date', parts.get('time_date'))
        lock_btn_rel = baked_ui('lock_btn', 'Locked') if has_lock_buttons else None
        lock_bar_rel = save_ui('lock_bar', parts.get('lock_bar'))
        status_rel = save_ui('status', parts.get('status'))
        desk_rel = save_ui('desk', parts.get('desk'))
        home_search_rel = baked_ui('home_search', 'Unlock')
        home_dock_rel = baked_ui('home_dock', 'Unlock')
        hw_rel = save_ui('hw', parts.get('hw'))
        if (has_lock_buttons and lock_btn_rel is None) or (top != 'se' and lock_bar_rel is None):
            raise NativeCAUnsupported('缺少分层锁屏 UI 素材')

        if time_rel is not None:
            off_time = []
            off_time_top = []
            for ops, d in zip(u_ops, dims):
                dx, dy, op = ops['time']
                off_time.append((dx, dy, op))
                off_time_top.append((dx, dy, op * d))
            if not all_op_zero(off_time):
                time_layer = ui_layer('time', time_rel, off_time, ui=True)
                if time_date_rel is not None:
                    time_date_layer = ui_layer('time_date', time_date_rel, off_time, ui=True)
                add_clock_glass(off_time)
            if max(dims or [0.0]) > 0.001 and not all_op_zero(off_time_top):
                time_top_layer = ui_layer('time_top', time_rel, off_time_top, ui=True)

        if max(dims or [0.0]) > 0.001:
            dim_item = dim_layer(dims)

        def add_front(name, rel, get_off):
            if rel is None:
                return
            offs = [get_off(ops, dim_c) for ops, dim_c in zip(u_ops, dim_ui)]
            if all_op_zero(offs):
                return
            front_layers.append(ui_layer(name, rel, offs, ui=True))

        _lock_btn_offs = [ops['lock_rest'] for ops in u_ops]
        _dock_offs = [ops['home_dock'] for ops in u_ops]
        _search_offs = [ops['home_search'] for ops in u_ops]
        add_front('lock_btn', lock_btn_rel, lambda ops, dc: ops['lock_rest'])
        add_button_glass(_lock_btn_offs)
        add_front('lock_bar', lock_bar_rel, lambda ops, dc: ops.get('lock_bar', ops['lock_rest']))
        add_front('status', status_rel,
                  lambda ops, dc: (ops['status'][0], ops['status'][1], ops['status'][2] * (1.0 - dc)))
        add_front('desk', desk_rel, lambda ops, dc: ops['desk'])
        add_front('home_search', home_search_rel, lambda ops, dc: ops['home_search'])
        add_front('home_dock', home_dock_rel, lambda ops, dc: ops['home_dock'])
        add_dock_glass(_dock_offs)
        add_search_glass(_search_offs)
        add_front('hw', hw_rel, lambda ops, dc: (0.0, 0.0, 1.0))
        if any(float(ops.get('card_dim', (0.0, 0.0, 0.0))[2]) > 0.001 for ops in u_ops):
            card_dim_item = card_dim_layer(u_ops)
        if any(float(ops.get('card_glass', (0.0, 0.0, 0.0))[2]) > 0.001 for ops in u_ops):
            card_glass_item = card_glass_layer(u_ops)
            # v1.3.54: 下拉/回锁的整页卡片改用 NSGlassEffectView(.clear) 原生液态玻璃（macOS 26+），
            # 与时钟/按钮/Dock 同一套原生玻璃通道；烘焙图仅作为旧系统兜底。
            # v1.3.57: 原生玻璃卡片 = 一块满屏尺寸（tw × th、四角 R = 屏幕 R 角）的原生玻璃页，
            # Swift 端跟着 samples 的 dy 整体上下平移（dy=0 与屏幕完全重合；dy=-1 整页在屏幕上方）。
            # 屏幕内只露出页面自己的底边（带原生液态玻璃 R 角/高光/折射）和左右边，
            # 顶边始终在屏幕外/与屏幕顶重合——顶部不会多出一圈玻璃边，底部又有完整的原生玻璃边。
            _card_offs = [ops.get('card_glass', (0.0, 0.0, 0.0)) for ops in u_ops]
            # v1.3.58: 玻璃页向上加长（顶边永远在屏幕上方 E 像素处，E > 屏幕 R 角半径 + 余量），
            # 保证页面自己的顶部圆角/顶边永远落不进屏幕，屏幕里只露出底边（带 R 角）和左右边；
            # 底边仍贴 y+h=th，轨迹与原 samples 完全一致。
            _card_ext_top = float(card_r) + 0.12 * float(th)
            _card_g = {'id': 'lock_card', 'kind': 'card',
                       'x': 0.0, 'y': -_card_ext_top,
                       'w': float(tw), 'h': float(th) + _card_ext_top,
                       'r': float(card_r),
                       'asset': '', 'style': 'clear', 'samples': g_samples(_card_offs)}
            # z 序：桌面玻璃（Dock/搜索）在卡片之下，锁屏玻璃（时钟/按钮）在卡片之上
            _lower = [g for g in glass_items if g.get('kind') in ('dock', 'search')]
            _upper = [g for g in glass_items if g.get('kind') not in ('dock', 'search')]
            glass_items = _lower + [_card_g] + _upper

    elif state == 'Locked':
        time_rel = save_ui('time', parts.get('time'))
        time_date_rel = save_ui('time_date', parts.get('time_date'))
        lock_btn_rel = baked_ui('lock_btn', 'Locked') if has_lock_buttons else None
        lock_bar_rel = save_ui('lock_bar', parts.get('lock_bar'))
        status_rel = save_ui('status', parts.get('status'))
        hw_rel = save_ui('hw', parts.get('hw'))
        if (has_lock_buttons and lock_btn_rel is None) or (top != 'se' and lock_bar_rel is None):
            raise NativeCAUnsupported('缺少分层锁屏 UI 素材')
        ui_const = [(0.0, 0.0, 1.0)] * N
        if time_rel is not None:
            time_layer = ui_layer('time', time_rel, ui_const, ui=True)
            if time_date_rel is not None:
                time_date_layer = ui_layer('time_date', time_date_rel, ui_const, ui=True)
            add_clock_glass(ui_const)
        add_button_glass(ui_const)
        for nm, rel in (('lock_btn', lock_btn_rel), ('lock_bar', lock_bar_rel),
                        ('status', status_rel), ('hw', hw_rel)):
            if rel is not None:
                front_layers.append(ui_layer(nm, rel, ui_const, ui=True))

    elif state == 'Unlock':
        desk_rel = save_ui('desk', parts.get('desk'))
        hw_rel = save_ui('hw', parts.get('hw'))
        home_search_rel = baked_ui('home_search', 'Unlock')
        home_dock_rel = baked_ui('home_dock', 'Unlock')
        ui_const = [(0.0, 0.0, 1.0)] * N
        for nm, rel in (('desk', desk_rel), ('home_search', home_search_rel),
                        ('home_dock', home_dock_rel), ('hw', hw_rel)):
            if rel is not None:
                front_layers.append(ui_layer(nm, rel, ui_const, ui=True))
        # v1.3.45: 静态 Unlock 的 Dock/搜索胶囊也用纯透明玻璃，与状态动画一致
        add_dock_glass(ui_const)
        add_search_glass(ui_const)

    elif state == 'Sleep':
        time_rel = save_ui('time', parts.get('time'))
        time_date_rel = save_ui('time_date', parts.get('time_date'))
        lock_btn_rel = baked_ui('lock_btn', 'Locked') if has_lock_buttons else None
        lock_bar_rel = save_ui('lock_bar', parts.get('lock_bar'))
        hw_rel = save_ui('hw', parts.get('hw'))
        if (has_lock_buttons and lock_btn_rel is None) or (top != 'se' and lock_bar_rel is None):
            raise NativeCAUnsupported('缺少分层锁屏 UI 素材')
        ui_const = [(0.0, 0.0, 1.0)] * N
        if time_rel is not None:
            time_layer = ui_layer('time', time_rel, ui_const, ui=True)
            if time_date_rel is not None:
                time_date_layer = ui_layer('time_date', time_date_rel, ui_const, ui=True)
            # AOD 常亮：时钟玻璃层按真机减暗强度降到约 0.8，与日期/背景协调
            add_clock_glass([(0.0, 0.0, 1.0 - sleep_dim_strength * 0.55)] * N)
            time_top_layer = ui_layer('time_top', time_rel, [(0.0, 0.0, sleep_dim_strength)] * N, ui=True)
        add_button_glass(ui_const)
        dim_item = dim_layer([sleep_dim_strength] * N)
        for nm, rel in (('lock_btn', lock_btn_rel), ('lock_bar', lock_bar_rel), ('hw', hw_rel)):
            if rel is not None:
                front_layers.append(ui_layer(nm, rel, ui_const, ui=True))

    out_layers = []
    if is_trans:
        # v1.3.46: 状态动画里整张锁屏页是一块圆角液态玻璃卡片：壁纸（含人物）全部在卡片之下，
        # 先铺卡片下方压暗层，再叠玻璃卡片，最后才是时钟/日期/按钮等前景 UI
        out_layers.extend(bg_layers)
        out_layers.extend(rest_layers)
        if card_dim_item is not None:
            out_layers.append(card_dim_item)
        if card_glass_item is not None:
            out_layers.append(card_glass_item)
        if time_layer is not None:
            out_layers.append(time_layer)
        if time_date_layer is not None:
            out_layers.append(time_date_layer)
    else:
        out_layers.extend(bg_layers)
        if time_layer is not None:
            out_layers.append(time_layer)
        if time_date_layer is not None:
            out_layers.append(time_date_layer)
        out_layers.extend(rest_layers)
        if card_dim_item is not None:
            out_layers.append(card_dim_item)
    if dim_item is not None:
        out_layers.append(dim_item)
    if time_top_layer is not None:
        out_layers.append(time_top_layer)
    out_layers.extend(front_layers)

    cr = card_r

    scene = {
        'version': 2,
        'W': tw,
        'H': th,
        'period': period,
        'fps': eff_fps,
        'frames': N,
        'corner_radius': cr,
        'device': {'name': dev[0], 'w': Wdev, 'h': Hdev, 'scale': dev[3], 'top': top},
        'state': state,
        'ui': '',
        'dim': 0.0,
        'layers': out_layers,
        'glass': glass_items,
    }
    scene_path = os.path.join(out_dir, 'scene.json')
    with open(scene_path, 'w', encoding='utf-8') as f:
        json.dump(scene, f, ensure_ascii=False)
    return {
        'dir': out_dir,
        'scene': scene_path,
        'ui': '',
        'W': tw,
        'H': th,
        'period': period,
        'frames': N,
        'layers': len(out_layers),
        'state': state,
        'dim': 0.0,
    }