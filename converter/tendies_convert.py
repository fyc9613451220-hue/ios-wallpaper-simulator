# -*- coding: utf-8 -*-
"""
tendies ↔ tendiex 转换器（Windows）
- .tendies → .tendiex：WinZip AES-256 加密（PBKDF2-HMAC-SHA1×1000，AES-CTR，AE-2，HMAC-SHA1-80）
- .tendiex → .tendies：兼容标准小端计数器 / 大端计数器，以及两种 HMAC 范围
命令行：
  tendies_convert.py encrypt in.tendies out.tendiex 密码
  tendies_convert.py decrypt in.tendiex out.tendies 密码
"""
import os
import sys
import struct
import zlib
import hmac
import hashlib
import zipfile

try:
    from Crypto.Cipher import AES
    from Crypto.Util import Counter
    from Crypto.Protocol.KDF import PBKDF2
    from Crypto.Hash import SHA1, HMAC
    HAVE_AES = True
except Exception:
    HAVE_AES = False


class PasswordError(Exception):
    pass


def _deflate_raw(data):
    co = zlib.compressobj(6, zlib.DEFLATED, -15)
    return co.compress(data) + co.flush()


def _encrypt_payload(comp, password):
    salt = os.urandom(16)
    key_len = 32
    dk = PBKDF2(password.encode('utf-8'), salt, 2 * key_len + 2, count=1000,
                hmac_hash_module=SHA1)
    enc_key = dk[:key_len]
    auth_key = dk[key_len:2 * key_len]
    verifier = dk[2 * key_len:2 * key_len + 2]
    ctr = Counter.new(128, initial_value=1, little_endian=True)
    ct = AES.new(enc_key, AES.MODE_CTR, counter=ctr).encrypt(comp)
    mac = HMAC.new(auth_key, ct, digestmod=SHA1).digest()[:10]
    return salt + verifier + ct + mac


def encrypt_tendies(src, dst, password):
    if not HAVE_AES:
        raise RuntimeError('缺少 pycryptodome')
    if not password:
        raise PasswordError('密码不能为空（测试请随便设一个，解密时要用同一个密码）')
    entries = []
    with zipfile.ZipFile(src) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            data = zf.read(info.filename)
            comp = _deflate_raw(data)
            raw = _encrypt_payload(comp, password)
            extra = struct.pack('<HHH2sBH', 0x9901, 7, 2, b'AE', 3, 8)
            fn = info.filename.encode('utf-8')
            flags = 0x0801  # UTF-8 + encrypted
            entries.append((fn, raw, 0, len(data), extra, flags))  # AE-2: CRC=0

    lf = bytearray()
    cd = bytearray()
    for fn, raw, crc, usize, extra, flags in entries:
        off = len(lf)
        lh = struct.pack('<IHHHHHIIIHH', 0x04034b50, 51, flags, 99, 0, 0,
                         crc, len(raw), usize, len(fn), len(extra))
        lf += lh + fn + extra + raw
        ch = struct.pack('<IHHHHHHIIIHHHHHII', 0x02014b50, 51, 51, flags, 99, 0, 0,
                         crc, len(raw), usize, len(fn), len(extra), 0, 0, 0, 0, off)
        cd += ch + fn + extra
    eocd = struct.pack('<IHHHHIIH', 0x06054b50, 0, 0, len(entries), len(entries),
                       len(cd), len(lf), 0)
    with open(dst, 'wb') as f:
        f.write(lf + cd + eocd)


def _parse_aes_extra(extra):
    off = 0
    while off + 4 <= len(extra):
        hid, ln = struct.unpack_from('<HH', extra, off)
        body = extra[off + 4:off + 4 + ln]
        off += 4 + ln
        if hid == 0x9901 and len(body) >= 7:
            ver, vendor, strength, comp = struct.unpack('<H2sBH', body[:7])
            return ver, vendor, strength, comp
    return None


def _decompress(plain, comp_method):
    if comp_method == 0:
        return plain
    if comp_method == 8:
        try:
            return zlib.decompress(plain, -15)
        except zlib.error:
            return zlib.decompress(plain)
    if comp_method == 12:
        import bz2
        return bz2.decompress(plain)
    if comp_method == 14:
        import lzma
        return lzma.decompress(plain)
    raise ValueError('不支持的压缩方式: %s' % comp_method)


def decrypt_tendiex(src, dst, password):
    if not HAVE_AES:
        raise RuntimeError('缺少 pycryptodome')
    if not password:
        raise PasswordError('请输入密码')
    with zipfile.ZipFile(src) as zf:
        infos = zf.infolist()
        fp = zf.fp
        records = []
        first_pw_checked = False
        for info in infos:
            if info.is_dir():
                continue
            if not (info.flag_bits & 0x1):
                records.append((info.filename, zf.read(info)))
                continue
            extra = _parse_aes_extra(info.extra) or _parse_aes_extra(info.extra)
            if not extra:
                raise ValueError('缺少 AES extra: %s' % info.filename)
            ver, vendor, strength, comp = extra
            salt_len = {1: 8, 2: 12, 3: 16}.get(strength, 16)
            key_len = {1: 16, 2: 24, 3: 32}.get(strength, 32)
            fp.seek(info.header_offset)
            hdr = fp.read(30)
            if len(hdr) < 30 or hdr[:4] != b'PK\x03\x04':
                raise ValueError('局部文件头损坏: %s' % info.filename)
            fn_len, ex_len = struct.unpack('<HH', hdr[26:30])
            # 局部文件头里的 extra 可能有更完整的信息
            fp.seek(info.header_offset + 30 + fn_len)
            lex = fp.read(ex_len)
            extra2 = _parse_aes_extra(lex)
            if extra2:
                ver, vendor, strength, comp = extra2
                salt_len = {1: 8, 2: 12, 3: 16}.get(strength, 16)
                key_len = {1: 16, 2: 24, 3: 32}.get(strength, 32)
            fp.seek(info.header_offset + 30 + fn_len + ex_len)
            raw = fp.read(info.compress_size)
            salt = raw[:salt_len]
            pwv = raw[salt_len:salt_len + 2]
            ct = raw[salt_len + 2:-10]
            mac = raw[-10:]

            pwd_bytes = password.encode('utf-8')
            dk = PBKDF2(pwd_bytes, salt, 2 * key_len + 2, count=1000, hmac_hash_module=SHA1)
            enc_key, auth_key = dk[:key_len], dk[key_len:2 * key_len]
            if not hmac.compare_digest(dk[2 * key_len:2 * key_len + 2], pwv):
                raise PasswordError('密码不正确')
            first_pw_checked = True
            mac_ok = hmac.compare_digest(
                HMAC.new(auth_key, ct, digestmod=SHA1).digest()[:10], mac)
            if not mac_ok:
                mac_ok = hmac.compare_digest(
                    HMAC.new(auth_key, raw[:-10], digestmod=SHA1).digest()[:10], mac)
            if not mac_ok:
                raise PasswordError('密码不正确或文件已损坏: %s' % info.filename)

            plain = None
            last_err = None
            for little_endian in (True, False):
                try:
                    ctr = Counter.new(128, initial_value=1, little_endian=little_endian)
                    pt = AES.new(enc_key, AES.MODE_CTR, counter=ctr).decrypt(ct)
                    # 先试裸 DEFLATE，再试 zlib
                    data = None
                    if comp == 8:
                        try:
                            data = zlib.decompress(pt, -15)
                        except zlib.error:
                            try:
                                data = zlib.decompress(pt)
                            except zlib.error as e:
                                last_err = e
                    else:
                        data = _decompress(pt, comp)
                    if data is not None:
                        if info.CRC and (zlib.crc32(data) & 0xffffffff) != info.CRC:
                            last_err = ValueError('CRC mismatch')
                            continue
                        plain = data
                        break
                except Exception as e:
                    last_err = e
            if plain is None:
                raise ValueError('解密/解压失败: %s (%s)' % (info.filename, last_err))
            records.append((info.filename, plain))
        if not records:
            raise ValueError('包里没有可解密的文件')

    with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as out:
        for name, data in records:
            out.writestr(name, data)


def _log(msg):
    try:
        print(msg)
    except Exception:
        try:
            with open(os.path.join(os.path.dirname(sys.executable), 'last_run.log'),
                      'a', encoding='utf-8') as f:
                f.write(str(msg) + '\n')
        except Exception:
            pass


def run_cli():
    if len(sys.argv) < 5:
        _log('用法: encrypt|decrypt 输入 输出 密码')
        return 2
    mode, src, dst, pw = sys.argv[1:5]
    try:
        if mode == 'encrypt':
            encrypt_tendies(src, dst, pw)
        elif mode == 'decrypt':
            decrypt_tendiex(src, dst, pw)
        else:
            _log('未知模式: ' + mode)
            return 2
    except Exception as e:
        _log('ERROR: %s' % e)
        return 1
    _log('OK ' + dst)
    return 0


def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    import secrets
    import string
    import time

    BG = '#14161c'
    CARD = '#1c2029'
    CARD_ACTIVE = '#22355a'
    FG = '#e8ebf2'
    SUB = '#98a1b3'
    ACC = '#4f8cff'
    OK = '#7fc79a'
    ERR = '#ff7b7b'

    have_dnd = False
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        root = TkinterDnD.Tk()
        have_dnd = True
    except Exception:
        root = tk.Tk()
        DND_FILES = None

    root.title('tendies ↔ tendiex 转换器')
    root.geometry('700x620')
    root.minsize(640, 560)
    root.configure(bg=BG)

    style = ttk.Style(root)
    try:
        style.theme_use('clam')
    except Exception:
        pass
    style.configure('TFrame', background=BG)
    style.configure('TLabel', background=BG, foreground=FG, font=('Microsoft YaHei UI', 10))
    style.configure('Sub.TLabel', background=BG, foreground=SUB, font=('Microsoft YaHei UI', 9))
    style.configure('TEntry', fieldbackground=CARD, foreground=FG, insertcolor=FG,
                    bordercolor='#2c3344', lightcolor='#2c3344', darkcolor='#2c3344')
    style.configure('TCheckbutton', background=BG, foreground=FG, font=('Microsoft YaHei UI', 9))
    style.map('TCheckbutton', background=[('active', BG)], foreground=[('active', FG)])
    style.configure('TButton', background='#283044', foreground=FG, borderwidth=0,
                    font=('Microsoft YaHei UI', 10), padding=(12, 7))
    style.map('TButton', background=[('active', '#343d55')])

    wrap = ttk.Frame(root, padding=(18, 14))
    wrap.pack(fill='both', expand=True)

    # ---- 1. 拖放 / 上传区域
    drop_canvas = tk.Canvas(wrap, height=138, bg=BG, highlightthickness=0, bd=0, cursor='hand2')
    drop_canvas.pack(fill='x', pady=(0, 10))
    _drop_state = {'active': False}

    def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1, x1 + r, y1]
        return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    def draw_drop(*_a):
        c = drop_canvas
        w = max(200, c.winfo_width())
        h = max(100, c.winfo_height())
        c.delete('all')
        active = _drop_state['active']
        _round_rect(c, 2, 2, w - 2, h - 2, 18, fill=CARD_ACTIVE if active else CARD,
                    outline=ACC if active else '#323a4e', width=2)
        c.create_text(w / 2, h / 2 - 16, text='把 .tendies / .tendiex 文件拖到这里',
                      fill=FG, font=('Microsoft YaHei UI', 13, 'bold'))
        c.create_text(w / 2, h / 2 + 14, text='或者点击这里选择 / 上传文件（支持一次选多个）',
                      fill=SUB, font=('Microsoft YaHei UI', 9))

    drop_canvas.bind('<Configure>', draw_drop)

    # ---- 2. 文件列表与密码 / 生成
    files = []

    def _unique_path(path):
        if not os.path.exists(path):
            return path
        base, ext = os.path.splitext(path)
        for i in range(2, 1000):
            cand = '%s_%d%s' % (base, i, ext)
            if not os.path.exists(cand):
                return cand
        return '%s_%d%s' % (base, int(time.time()), ext)

    def out_for(src):
        d, name = os.path.split(src)
        base, ext = os.path.splitext(name)
        low = ext.lower()
        if low == '.tendies':
            dst = os.path.join(d, base + '.tendiex')
            if os.path.exists(dst):
                dst = os.path.join(d, base + '_encrypted.tendiex')
            return 'encrypt', _unique_path(dst)
        if low == '.tendiex':
            b2 = base[:-10] if base.endswith('_encrypted') else base
            dst = os.path.join(d, b2 + '.tendies')
            if os.path.exists(dst):
                dst = os.path.join(d, b2 + '_decrypted.tendies')
            return 'decrypt', _unique_path(dst)
        return None, None

    list_frame = ttk.Frame(wrap)
    list_frame.pack(fill='x', pady=(0, 8))
    file_list = tk.Listbox(list_frame, height=4, bg=CARD, fg=FG, selectbackground='#33415e',
                           highlightthickness=0, bd=0, font=('Microsoft YaHei UI', 10),
                           activestyle='none')
    file_list.pack(fill='x')

    def update_list_display():
        file_list.delete(0, 'end')
        if not files:
            file_list.insert('end', '（还没有选择文件）')
            file_list.itemconfigure(0, fg=SUB)
            return
        for p in files:
            mode, dst = out_for(p)
            tag = '加密 → .tendiex' if mode == 'encrypt' else '解密 → .tendies'
            file_list.insert('end', '  [%s]  %s' % (tag, os.path.basename(p)))

    btn_row = ttk.Frame(wrap)
    btn_row.pack(fill='x', pady=(0, 12))
    pick_btn = ttk.Button(btn_row, text='📂 选择 / 上传文件…', command=lambda: pick_files())
    pick_btn.pack(side='left')
    clear_btn = ttk.Button(btn_row, text='清空列表', command=lambda: clear_files())
    clear_btn.pack(side='left', padx=(8, 0))
    ttk.Label(btn_row, text='输出文件保存在原文件同目录，不会覆盖已有文件', style='Sub.TLabel').pack(side='right')

    # ---- 日志区（先创建，后续函数可写入）
    log_wrap = ttk.Frame(wrap)
    log_wrap.pack(fill='both', expand=True, pady=(10, 0))
    log_box = tk.Text(log_wrap, height=7, bg=CARD, fg=FG, insertbackground=FG, bd=0,
                      highlightthickness=0, font=('Microsoft YaHei UI', 9), state='disabled', wrap='word')
    log_sb = ttk.Scrollbar(log_wrap, orient='vertical', command=log_box.yview)
    log_box.configure(yscrollcommand=log_sb.set)
    log_sb.pack(side='right', fill='y')
    log_box.pack(side='left', fill='both', expand=True)

    def log(msg):
        try:
            log_box.configure(state='normal')
            log_box.insert('end', msg)
            log_box.see('end')
            log_box.configure(state='disabled')
        except Exception:
            pass

    def clear_files():
        files.clear()
        update_list_display()
        log('已清空文件列表。\n')

    def add_files(paths):
        added = 0
        skipped = []
        for raw in paths:
            if isinstance(raw, bytes):
                try:
                    raw = raw.decode('gbk')
                except Exception:
                    raw = raw.decode('utf-8', 'ignore')
            p = str(raw).strip().strip('{}').strip('"')
            if not p:
                continue
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            if ext not in ('.tendies', '.tendiex'):
                skipped.append(os.path.basename(p))
                continue
            ap = os.path.abspath(p)
            if ap in files:
                continue
            files.append(ap)
            added += 1
        update_list_display()
        if added:
            log('已添加 %d 个文件。\n' % added)
        if skipped:
            log('已忽略不支持的文件：%s\n' % '、'.join(skipped))
        return added

    def pick_files():
        names = filedialog.askopenfilenames(
            title='选择 .tendies / .tendiex 文件',
            filetypes=[('tendies / tendiex 壁纸包', '*.tendies *.tendiex'), ('所有文件', '*.*')])
        if names:
            add_files(list(names))

    def on_drop_event(event):
        try:
            raw_files = root.tk.splitlist(event.data)
        except Exception:
            raw_files = [event.data]
        add_files(raw_files)
        _drop_state['active'] = False
        draw_drop()
        return getattr(event, 'action', 'copy') or 'copy'

    def set_drop_active(active):
        _drop_state['active'] = active
        draw_drop()

    drop_canvas.bind('<Button-1>', lambda e: pick_files())
    if have_dnd:
        for _w in (drop_canvas, root):
            try:
                _w.drop_target_register(DND_FILES)
                _w.dnd_bind('<<DropEnter>>', lambda e: (set_drop_active(True), getattr(e, 'action', 'copy'))[1])
                _w.dnd_bind('<<DropLeave>>', lambda e: (set_drop_active(False), 'copy')[1])
                _w.dnd_bind('<<Drop>>', on_drop_event)
            except Exception:
                pass

    pw_frame = ttk.Frame(wrap)
    pw_frame.pack(fill='x', pady=(0, 6))
    ttk.Label(pw_frame, text='密码（加密可留空自动生成；解密 .tendiex 必填）').pack(anchor='w')
    pw_row = ttk.Frame(wrap)
    pw_row.pack(fill='x', pady=(3, 8))
    pw_var = tk.StringVar(value='')
    pw_entry = ttk.Entry(pw_row, textvariable=pw_var, show='*', width=40)
    pw_entry.pack(side='left', fill='x', expand=True)
    show_var = tk.BooleanVar(value=False)

    def toggle_pw():
        pw_entry.configure(show='' if show_var.get() else '*')
    ttk.Checkbutton(pw_row, text='显示密码', variable=show_var, command=toggle_pw).pack(side='left', padx=(10, 0))

    gen_btn = tk.Button(wrap, text='🚀 开始生成', bg=ACC, fg='#ffffff', activebackground='#3d78e8',
                        activeforeground='#ffffff', relief='flat', bd=0, cursor='hand2',
                        font=('Microsoft YaHei UI', 12, 'bold'), pady=11)
    gen_btn.pack(fill='x', pady=(4, 2))
    ttk.Label(wrap, text='先拖入 / 选择文件，再点「开始生成」即可', style='Sub.TLabel').pack(anchor='center', pady=(2, 0))

    def generate():
        if not files:
            messagebox.showinfo('提示', '先把 .tendies 或 .tendiex 文件拖进来，或点击上方选择文件。')
            return
        if not HAVE_AES:
            messagebox.showerror('缺少组件', '缺少 pycryptodome，无法加密/解密。')
            return
        pw = pw_var.get()
        need_dec = any(os.path.splitext(p)[1].lower() == '.tendiex' for p in files)
        if need_dec and not pw:
            messagebox.showwarning('还差密码', '列表里有 .tendiex 文件，解密需要密码。\n请在密码栏填写当时加密用的密码，再点「开始生成」。')
            pw_entry.focus_set()
            return
        gen_pw = None
        if not pw:
            gen_pw = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))
            pw = gen_pw
            pw_var.set(pw)
            show_var.set(True)
            toggle_pw()
            log('未填写密码，已自动生成密码：%s（以后解密要用这个密码）\n' % gen_pw)
        try:
            gen_btn.configure(state='disabled', text='正在生成…')
            root.update_idletasks()
        except Exception:
            pass
        ok = 0
        fail = 0
        outputs = []
        errors = []
        for p in list(files):
            mode, dst = out_for(p)
            try:
                if mode == 'encrypt':
                    encrypt_tendies(p, dst, pw)
                    log('✓ 加密成功：%s → %s\n' % (os.path.basename(p), os.path.basename(dst)))
                else:
                    decrypt_tendiex(p, dst, pw)
                    log('✓ 解密成功：%s → %s\n' % (os.path.basename(p), os.path.basename(dst)))
                ok += 1
                outputs.append(dst)
            except Exception as e:
                fail += 1
                errors.append('%s: %s' % (os.path.basename(p), e))
                log('✗ 失败：%s（%s）\n' % (os.path.basename(p), e))
        try:
            gen_btn.configure(state='normal', text='🚀 开始生成')
        except Exception:
            pass
        test_result = os.environ.get('TENDIES_TEST_RESULT')
        if test_result:
            try:
                with open(test_result, 'w', encoding='utf-8') as f:
                    f.write('ok=%d\nfail=%d\ngen_pw=%s\n' % (ok, fail, gen_pw or ''))
                    for o in outputs:
                        f.write('out=%s\n' % o)
                    for er in errors:
                        f.write('err=%s\n' % er)
                    f.write('log=%s\n' % log_box.get('1.0', 'end').strip().replace('\n', ' | '))
            except Exception:
                pass
            try:
                root.after(80, root.destroy)
            except Exception:
                pass
            return
        msg = '生成完成：成功 %d 个，失败 %d 个。' % (ok, fail)
        if gen_pw:
            msg += '\n\n自动生成的密码：%s\n（解密时要用这个密码，请记好）' % gen_pw
        if outputs:
            msg += '\n\n输出位置：\n' + '\n'.join(outputs[:6])
            if len(outputs) > 6:
                msg += '\n…'
        if errors:
            msg += '\n\n失败原因：\n' + '\n'.join(errors[:4])
        if fail:
            messagebox.showwarning('完成（部分失败）', msg)
        else:
            messagebox.showinfo('生成完成', msg)

    gen_btn.configure(command=generate)
    update_list_display()
    log('使用步骤：1) 把 .tendies / .tendiex 拖进来（或点击选择）；2) 需要时填密码；3) 点「开始生成」。\n')

    # ---- 自动化测试钩子（不影响正常使用）
    _test_files = os.environ.get('TENDIES_TEST_FILES')
    if _test_files:
        root.after(120, lambda: add_files(_test_files.split('|')))
    if os.environ.get('TENDIES_TEST_PW') is not None:
        pw_var.set(os.environ.get('TENDIES_TEST_PW', ''))
    if os.environ.get('TENDIES_TEST_AUTOGEN') == '1':
        root.after(450, generate)
    if os.environ.get('TENDIES_TEST_TOPMOST') == '1':
        try:
            root.attributes('-topmost', True)
            root.lift()
        except Exception:
            pass

    root.mainloop()


if __name__ == '__main__':
    if len(sys.argv) >= 2:
        sys.exit(run_cli())
    run_gui()
