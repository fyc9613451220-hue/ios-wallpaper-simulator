@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo == 壁纸机型模拟器 Windows 单文件版构建 ==

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)

%PY% -m pip install --upgrade pip
%PY% -m pip install pillow pyglet tkinterdnd2 pycryptodome pyinstaller av

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "壁纸机型模拟器" ^
  --collect-all tkinterdnd2 ^
  --collect-all pyglet ^
  --hidden-import Crypto.Cipher.AES ^
  --hidden-import Crypto.Util.Counter ^
  --hidden-import Crypto.Protocol.KDF ^
  --hidden-import Crypto.Hash.HMAC ^
  --hidden-import Crypto.Hash.SHA1 ^
  --exclude-module numpy ^
  --exclude-module PIL._avif ^
  --exclude-module PIL.AvifImagePlugin ^
  "src\windows\壁纸机型模拟器.py"

if exist "dist\壁纸机型模拟器.exe" (
  echo.
  echo 构建完成：%cd%\dist\壁纸机型模拟器.exe
) else (
  echo 构建失败，请检查上方报错。
  exit /b 1
)
