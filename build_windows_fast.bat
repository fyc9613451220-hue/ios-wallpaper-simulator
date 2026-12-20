@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo == 壁纸机型模拟器 Windows 快速目录版构建 ==

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)

%PY% -m pip install --upgrade pip
%PY% -m pip install pillow pyglet tkinterdnd2 pycryptodome pyinstaller av opencv-python-headless numpy

if exist build_fast rmdir /s /q build_fast
if exist dist_fast rmdir /s /q dist_fast

%PY% -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name "壁纸机型模拟器_快速版" ^
  --collect-all tkinterdnd2 ^
  --collect-all pyglet ^
  --hidden-import Crypto.Cipher.AES ^
  --hidden-import Crypto.Util.Counter ^
  --hidden-import Crypto.Protocol.KDF ^
  --hidden-import Crypto.Hash.HMAC ^
  --hidden-import Crypto.Hash.SHA1 ^
  --hidden-import cv2 ^
  --hidden-import numpy ^
  --additional-hooks-dir "src\windows\build_hooks" ^
  --exclude-module PIL._avif ^
  --exclude-module PIL.AvifImagePlugin ^
  --distpath dist_fast --workpath build_fast --specpath build_fast ^
  "src\windows\壁纸机型模拟器.py"

if exist "dist_fast\壁纸机型模拟器_快速版\壁纸机型模拟器_快速版.exe" (
  echo.
  echo 构建完成：%cd%\dist_fast\壁纸机型模拟器_快速版\
) else (
  echo 构建失败，请检查上方报错。
  exit /b 1
)
