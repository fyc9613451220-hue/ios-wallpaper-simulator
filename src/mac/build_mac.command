#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

echo "== 壁纸机型模拟器 macOS 打包脚本 =="

PY=""
for c in python3.12 python3.13 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import tkinter, sys; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; then
      PY="$c"
      break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "没有找到带 tkinter 的 Python 3.10+。"
  echo "请先安装 python.org 的 Python 3.12 或 3.13（macOS 默认的 Xcode python3 可能没有 tkinter）。"
  echo "下载地址：https://www.python.org/downloads/macos/"
  exit 1
fi

echo "使用 Python：$PY ($($PY --version 2>&1))"

if [ ! -d .venv_mac ]; then
  "$PY" -m venv .venv_mac
fi
# shellcheck disable=SC1091
source .venv_mac/bin/activate

python -m pip install --upgrade pip
python -m pip install pillow pillow-heif numpy pyglet tkinterdnd2 pycryptodome pyinstaller av opencv-python-headless

# v1.3.32–v1.3.33: 编译原生 Core Animation 预览助手（Swift / AppKit / QuartzCore）
if [ -f native_ca_preview.swift ]; then
  if command -v swiftc >/dev/null 2>&1; then
    echo "== 编译原生 Core Animation 助手（swiftc）=="
    swiftc -O -swift-version 5 -parse-as-library \
      -framework AppKit -framework QuartzCore -framework CoreImage -framework CoreText \
      native_ca_preview.swift -o native_ca_preview
    echo "== 编译进程内嵌入版原生预览库（libnative_ca_embed.dylib）=="
    swiftc -O -swift-version 5 -parse-as-library -D NCA_EMBED_LIB -emit-library \
      -framework AppKit -framework QuartzCore -framework CoreImage -framework CoreText \
      native_ca_preview.swift -o libnative_ca_embed.dylib
  elif [ ! -x native_ca_preview ]; then
    echo "打包失败：缺少 swiftc，也没有可用的预编译 native_ca_preview。"
    exit 1
  fi
fi
if [ ! -x native_ca_preview ]; then
  echo "打包失败：native_ca_preview 不存在或不可执行。"
  exit 1
fi
chmod 755 native_ca_preview
if [ -f libnative_ca_embed.dylib ]; then chmod 755 libnative_ca_embed.dylib; fi

rm -rf build_mac dist_mac
python -m PyInstaller --noconfirm --clean --windowed --name "壁纸机型模拟器" \
  --osx-bundle-identifier com.doubao.wallsim \
  --collect-all tkinterdnd2 --collect-all pyglet \
  --collect-all numpy --collect-all pillow_heif --collect-all pillow-heif --collect-all cv2 --exclude-module PIL._avif --exclude-module PIL.AvifImagePlugin \
  --hidden-import Crypto.Cipher.AES --hidden-import Crypto.Util.Counter \
  --hidden-import Crypto.Protocol.KDF --hidden-import Crypto.Hash.HMAC --hidden-import Crypto.Hash.SHA1 \
  --hidden-import native_ca_export --add-binary "$(pwd)/native_ca_preview:." \
  --add-binary "$(pwd)/libnative_ca_embed.dylib:." \
  --distpath dist_mac --workpath build_mac --specpath build_mac \
  "壁纸机型模拟器_mac.py"

APP="dist_mac/壁纸机型模拟器.app"
if [ -d "$APP" ]; then
  HELPER="$(find "$APP" -name native_ca_preview -type f | head -n 1)"
  if [ -z "$HELPER" ]; then
    echo "打包失败：原生预览助手 native_ca_preview 没有进入 app 包。"
    exit 1
  fi
  chmod 755 "$HELPER"
  echo "原生预览助手：$HELPER"
  LIBF="$(find "$APP" -name libnative_ca_embed.dylib -type f | head -n 1)"
  if [ -n "$LIBF" ]; then
    chmod 755 "$LIBF"
    echo "嵌入版原生预览库：$LIBF"
  else
    echo "警告：libnative_ca_embed.dylib 没有进入 app 包（将退回独立浮窗助手）"
  fi
  # v2.0.0: 把源码里的 APP_VERSION 写进 Info.plist（Finder 简介 / 关于本机可见）
  APP_VER="$(grep -m1 '^APP_VERSION' "壁纸机型模拟器_mac.py" | sed -E "s/.*['\"]([^'\"]+)['\"].*/\1/")"
  if [ -n "$APP_VER" ]; then
    /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $APP_VER" "$APP/Contents/Info.plist" 2>/dev/null \
      || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $APP_VER" "$APP/Contents/Info.plist"
    /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $APP_VER" "$APP/Contents/Info.plist" 2>/dev/null \
      || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $APP_VER" "$APP/Contents/Info.plist"
    echo "Bundle 版本号：$APP_VER"
  fi
  codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
  echo ""
  echo "打包完成：$(pwd)/$APP"
  echo "首次打开如果被系统拦截：右键点 .app → 打开 → 仍要打开。"
else
  echo "打包失败，请把上面的报错截图发给豆包。"
  exit 1
fi