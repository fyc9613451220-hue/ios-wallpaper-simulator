#!/bin/bash
# 在 GitHub Actions (macOS arm64) 上构建、冒烟测试并发布 macOS 版壁纸机型模拟器。
# v2.0.0：包含 Swift 原生预览引擎（native_ca_preview.swift）与冻结版打包。
set -euo pipefail

echo "== Runner =="
sw_vers
uname -m
test "$(uname -m)" = "arm64"
swiftc --version

echo "== 选择带 tkinter 的 Python =="
if python -c "import tkinter; print('tkinter OK, Tk', tkinter.TkVersion)" 2>/dev/null; then
  PY=python
else
  echo "setup-python 的 Python 缺少 tkinter，改用 Homebrew 的 python@3.12 + python-tk@3.12"
  brew install python@3.12 python-tk@3.12
  PY=/opt/homebrew/bin/python3.12
fi
echo "PY=$PY"
"$PY" -c "import tkinter; print('tkinter OK, Tk', tkinter.TkVersion)"

echo "== 安装中文字体（--selftest 需要 CJK 字体） =="
mkdir -p "$HOME/Library/Fonts"
curl -fsSL -o "$HOME/Library/Fonts/NotoSansSC-Regular.otf" "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf"
curl -fsSL -o "$HOME/Library/Fonts/NotoSansSC-Bold.otf" "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/SubsetOTF/SC/NotoSansSC-Bold.otf"
ls -l "$HOME/Library/Fonts"

echo "== 安装依赖 =="
"$PY" -m pip install --upgrade pip
"$PY" -m pip install pillow pillow-heif numpy pyglet tkinterdnd2 pycryptodome pyinstaller av opencv-python-headless

echo "== 编译 Swift 原生引擎（与 src/mac/build_mac.command 一致） =="
swiftc -O -swift-version 5 -parse-as-library \
  -framework AppKit -framework QuartzCore -framework CoreImage -framework CoreText \
  src/mac/native_ca_preview.swift -o src/mac/native_ca_preview
swiftc -O -swift-version 5 -parse-as-library -D NCA_EMBED_LIB -emit-library \
  -framework AppKit -framework QuartzCore -framework CoreImage -framework CoreText \
  src/mac/native_ca_preview.swift -o src/mac/libnative_ca_embed.dylib
chmod 755 src/mac/native_ca_preview src/mac/libnative_ca_embed.dylib
file src/mac/native_ca_preview src/mac/libnative_ca_embed.dylib

echo "== 读取 APP_VERSION =="
VER="$(grep -m1 '^APP_VERSION' src/mac/壁纸机型模拟器_mac.py | sed -E "s/.*['\"]([^'\"]+)['\"].*/\1/")"
echo "APP_VERSION=$VER"
FORMAL=0
if [[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] && [ "${VER%%.*}" -ge 2 ]; then
  FORMAL=1
fi
echo "FORMAL=$FORMAL"

echo "== PyInstaller 打包 =="
"$PY" -m PyInstaller --noconfirm --clean --windowed \
  --name "壁纸机型模拟器" \
  --osx-bundle-identifier com.doubao.wallsim \
  --paths src/mac \
  --collect-all tkinterdnd2 --collect-all pyglet \
  --collect-all numpy --collect-all pillow_heif --collect-all pillow-heif --collect-all cv2 \
  --exclude-module PIL._avif --exclude-module PIL.AvifImagePlugin \
  --hidden-import Crypto.Cipher.AES --hidden-import Crypto.Util.Counter \
  --hidden-import Crypto.Protocol.KDF --hidden-import Crypto.Hash.HMAC --hidden-import Crypto.Hash.SHA1 \
  --hidden-import native_ca_export \
  --add-binary "$(pwd)/src/mac/native_ca_preview:." \
  --add-binary "$(pwd)/src/mac/libnative_ca_embed.dylib:." \
  --distpath dist_mac --workpath build_mac --specpath build_mac \
  "src/mac/壁纸机型模拟器_mac.py"
APP="dist_mac/壁纸机型模拟器.app"
test -d "$APP"
HELPER="$(find "$APP" -name native_ca_preview -type f | head -n 1)"
test -n "$HELPER"
chmod 755 "$HELPER"
LIBF="$(find "$APP" -name libnative_ca_embed.dylib -type f | head -n 1)"
test -n "$LIBF"
chmod 755 "$LIBF"
echo "helper=$HELPER"
echo "embed=$LIBF"
# 把 APP_VERSION 写进 Info.plist（与 build_mac.command 一致）
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VER" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VER" "$APP/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VER" "$APP/Contents/Info.plist"
# ad-hoc 本地签名（和 build_mac.command 一致）
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
codesign -dv --verbose=2 "$APP" 2>&1 | head -n 5
/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$APP/Contents/Info.plist"

echo "== 冒烟测试（--selftest） =="
BIN="dist_mac/壁纸机型模拟器.app/Contents/MacOS/壁纸机型模拟器"
file "$BIN"
lipo -archs "$BIN"
"$BIN" --selftest

echo "== 压缩发行包 =="
FIXED="WallpaperSimulator-macOS-arm64.zip"
MAIN_ZIP=""
# 正式版标签（v*）沿用 WallpaperSimulator-vX.Y.Z-macOS-arm64.zip 的命名；
# main 上 APP_VERSION >= 2 时也生成带版本号的正式包（同时保留固定名副本供 mac-latest 使用）；
# 其余日常构建用固定名。
if [[ "${GITHUB_REF:-}" == refs/tags/v* ]]; then
  ZIP="WallpaperSimulator-${GITHUB_REF_NAME}-macOS-arm64.zip"
  ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
elif [ "$FORMAL" = "1" ]; then
  ZIP="WallpaperSimulator-v${VER}-macOS-arm64.zip"
  ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
  cp "$ZIP" "$FIXED"
  MAIN_ZIP="$FIXED"
else
  ZIP="$FIXED"
  ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
  MAIN_ZIP="$FIXED"
fi
shasum -a 256 "$ZIP" | tee SHA256SUMS-macOS.txt
ls -lh *.zip SHA256SUMS-macOS.txt

echo "== 发布 GitHub Release =="
TARGET="${BOOT_TARGET:-${GITHUB_SHA:-}}"
if [[ "${GITHUB_REF:-}" == refs/tags/v* ]]; then
  TAG="$GITHUB_REF_NAME"
  gh release view "$TAG" >/dev/null 2>&1 || \
    gh release create "$TAG" --title "$TAG" --generate-notes
  gh release upload "$TAG" "$ZIP" SHA256SUMS-macOS.txt --clobber
elif [[ "${GITHUB_REF:-}" == refs/heads/main ]]; then
  if ! gh release view mac-latest >/dev/null 2>&1; then
    gh release create mac-latest --target "$TARGET" --prerelease \
      --title "macOS 最新构建（自动，非正式版）" \
      --notes "由 GitHub Actions 自动构建：每次修改 src/mac/ 并推送到 main 时更新，包含 macOS（Apple Silicon）最新测试包，可能比正式版新。"
  fi
  gh release upload mac-latest "$MAIN_ZIP" SHA256SUMS-macOS.txt --clobber
  if [ "$FORMAL" = "1" ]; then
    TAG="v${VER}"
    if gh release view "$TAG" >/dev/null 2>&1; then
      echo "Release $TAG 已存在，仅覆盖上传发行包"
    else
      NOTES="docs/release_notes_v${VER}.md"
      if [ -f "$NOTES" ]; then
        gh release create "$TAG" --target "$TARGET" --title "v${VER} · macOS 专属版" --notes-file "$NOTES"
      else
        gh release create "$TAG" --target "$TARGET" --title "v${VER} · macOS 专属版" --generate-notes
      fi
    fi
    gh release upload "$TAG" "$ZIP" SHA256SUMS-macOS.txt --clobber
    gh release view "$TAG" --json tagName,url,assets --jq '{tag: .tagName, url: .url, assets: [.assets[].name]}'
  fi
else
  echo "非 main / v* 触发（GITHUB_REF=${GITHUB_REF:-}），跳过发布"
fi
echo "== 完成 =="