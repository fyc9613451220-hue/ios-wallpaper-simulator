@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo == tendies / tendiex 转换器 Windows 免安装版构建 ==

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  set "PY=python"
)

%PY% -m pip install --upgrade pip
%PY% -m pip install pycryptodome tkinterdnd2 pyinstaller

if exist build_conv rmdir /s /q build_conv
if exist dist rmdir /s /q dist

%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "tendies转换器" ^
  --collect-all tkinterdnd2 ^
  --hidden-import Crypto.Cipher.AES ^
  --hidden-import Crypto.Util.Counter ^
  --hidden-import Crypto.Protocol.KDF ^
  --hidden-import Crypto.Hash.HMAC ^
  --hidden-import Crypto.Hash.SHA1 ^
  --workpath build_conv --specpath build_conv ^
  "converter\tendies_convert.py"

if exist "dist\tendies转换器.exe" (
  echo.
  echo 构建完成：%cd%\dist\tendies转换器.exe
) else (
  echo 构建失败，请检查上方报错。
  exit /b 1
)