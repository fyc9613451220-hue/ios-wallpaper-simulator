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
python -m pip install pillow pyglet tkinterdnd2 pycryptodome pyinstaller

rm -rf build_mac dist_mac
python -m PyInstaller --noconfirm --clean --windowed --name "壁纸机型模拟器" \
  --osx-bundle-identifier com.doubao.wallsim \
  --collect-all tkinterdnd2 --collect-all pyglet \
  --exclude-module numpy --exclude-module PIL._avif --exclude-module PIL.AvifImagePlugin \
  --hidden-import Crypto.Cipher.AES --hidden-import Crypto.Util.Counter \
  --hidden-import Crypto.Protocol.KDF --hidden-import Crypto.Hash.HMAC --hidden-import Crypto.Hash.SHA1 \
  --distpath dist_mac --workpath build_mac --specpath build_mac \
  "壁纸机型模拟器_mac.py"

APP="dist_mac/壁纸机型模拟器.app"
if [ -d "$APP" ]; then
  codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
  echo ""
  echo "打包完成：$(pwd)/$APP"
  echo "首次打开如果被系统拦截：右键点 .app → 打开 → 仍要打开。"
else
  echo "打包失败，请把上面的报错截图发给豆包。"
  exit 1
fi