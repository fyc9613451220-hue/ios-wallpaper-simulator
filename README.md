# 壁纸机型模拟器

一个跨平台（Windows / macOS）的 iOS 壁纸多机型预览工具：把 `.tendies` / `.tendiex` 动态壁纸包或普通锁屏图片，按 38 款 iPhone 与 30 款 iPad 的逻辑分辨率等比铺满、裁切，并叠加模拟锁屏界面，方便检查同一张壁纸在不同屏幕上的实际显示效果。仓库同时附带 Windows 免安装的 **tendies ↔ tendiex 转换器**，可把 `.tendies` 加密成 `.tendiex`，或把 `.tendiex` 解密回 `.tendies`。

> **软件安装包请到 [Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases) 下载**；仓库中只保留源码、构建脚本、说明文档和校验文件。

> 非 Apple 官方工具，与 Apple 无关；iPhone、iPad 是 Apple Inc. 的商标。  
> 本仓库只包含软件源码与构建产物，**不包含任何受版权保护的壁纸、漫画或字体素材**；README 预览图使用的是脚本生成的抽象测试图。

![多机型预览示例](docs/preview.jpg)

## 功能特性

- **68 款机型**：38 款 iPhone（含 iPhone 18 / 17 / 16 / 15 / 14 / 13 / 12 / 11 / XS / XR / SE、iPhone Air、iPhone Duo 外屏与内屏）+ 30 款 iPad（iPad Pro M5/M4/M2/M1、iPad Air M4/M3/M2/Air 5/4/3、iPad A16 / 第 10/9/8/7 代、iPad mini A20 Pro / A17 Pro / 第 6/5 代）。
- **iPhone / iPad 分区切换**：两个列表互斥，切到 iPad 自动清空 iPhone 选择，切回 iPhone 自动清空 iPad 选择；支持全选 / 全不选并即时刷新。
- **横竖屏预览**：iPad 全系与 iPhone Duo 内屏支持竖屏 / 横屏切换；iPhone Duo 外屏按一边直角、一边圆角的 D 型屏渲染。
- **壁纸三态与动画**：解析 `.tendies` 与加密 `.tendiex`（按提示输入密码）；切换 Locked / Unlock / Sleep 三态并播放 / 暂停动画；滚动页面、拖动窗口时动画不中断。
- **配套转换器**：附带 `tendies转换器.exe`，支持 `.tendies` → `.tendiex` 加密与 `.tendiex` → `.tendies` 解密；拖放 / 批量选择文件，加密时密码可留空自动生成 10 位随机密码，生成后可直接在模拟器中打开测试（详见下方「tendies ↔ tendiex 转换器」）。
- **模拟锁屏界面**：叠加模拟时间、日期、状态栏、信号 / Wi-Fi / 苹果样式电量图标、灵动岛、刘海、iPad 状态栏等。
- **拖放与导入**：支持直接把文件拖进窗口，或通过按钮打开 `.tendies`、`.tendiex`、PNG / JPG 预览图。
- **对比与导出**：可设置原画尺寸、裁切重心（居中 / 靠上 / 靠下）、是否叠加模拟锁屏界面，并一键导出多机型对比图。
- **GPU 渲染**：Windows 版使用 OpenGL 直绘渲染，核显与独显均可使用（需要显卡驱动支持 OpenGL）；OpenGL 不可用时自动回退到 Tk 图片模式。macOS 版使用 Tk 控制面板 + pyglet 离屏 OpenGL 合成。
- **只保留可升级到 iOS / iPadOS 18+ 的机型**，启动时按需加载 `.tendiex` 解密库，降低启动开销。

## 下载与运行

所有可执行文件统一放在 GitHub 的 **[Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest)** 中（当前版本 `v1.0.0`）。

### Windows

| 版本 | 发行包文件 | 说明 |
| --- | --- | --- |
| 完整版（单文件） | [`WallpaperSimulator-v1.0.0-Windows-x64.exe`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.0.0-Windows-x64.exe) | 下载后双击即可运行，免安装；单文件启动稍慢 |
| 快速版（推荐） | [`WallpaperSimulator-v1.0.0-Windows-x64-fast.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.0.0-Windows-x64-fast.zip) | 解压整个文件夹后运行里面的 `壁纸机型模拟器.exe`，启动更快 |
| 配套转换器 | [`TendiesConverter-v1.0.0-Windows-x64.exe`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/TendiesConverter-v1.0.0-Windows-x64.exe) | 把 `.tendies` 加密成 `.tendiex`，或把 `.tendiex` 解密回 `.tendies`（免安装） |

> Windows 版未做代码签名，首次运行可能被 SmartScreen 或杀毒软件提示。请确认文件来自本项目的 Releases 后，选择「更多信息 → 仍要运行」。

### macOS（Apple Silicon）

- [`WallpaperSimulator-v1.0.0-macOS-arm64.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.0.0-macOS-arm64.zip)
- 仅支持 Apple Silicon（M1 / M2 / M3 / M4 等 arm64）Mac，Intel 芯片需从源码构建。
- 预编译包为 ad-hoc 本地签名，**未做 Apple 公证**。首次打开请右键点 `.app` → 「打开」→「仍要打开」；如果提示「已损坏，无法打开」，在终端执行：

```bash
xattr -dr com.apple.quarantine "/Applications/壁纸机型模拟器.app"
```

### 文件校验

`v1.0.0` 发行页附带 [`SHA256SUMS.txt`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/SHA256SUMS.txt)，仓库根目录也保留一份 [`SHA256SUMS.txt`](SHA256SUMS.txt) 供核对。

## 使用方法

1. 启动软件后，左侧切换到 **iPhone** 或 **iPad** 分区；在竖屏 / 横屏选项中选择方向。
2. 勾选需要对比的机型，或用列表下方的「全选 / 全不选」批量选择。
3. 把 `.tendies` / `.tendiex` / 预览图直接拖进窗口，或点「打开预览图片」「打开 .tendies 包」；打开 `.tendiex` 时按提示输入密码。如果手里只有 `.tendies`、想测试 `.tendiex` 的密码流程，可先用下方的转换器加密成 `.tendiex`。
4. 在状态下拉框切换 **Locked / Unlock / Sleep**，点击「播放动画」预览动态效果；可调整原画尺寸、裁切重心和「叠加模拟锁屏界面」。
5. 点击「导出对比图…」保存当前所有已选机型的对比图。

## tendies ↔ tendiex 转换器

Windows 免安装工具：[`TendiesConverter-v1.0.0-Windows-x64.exe`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/TendiesConverter-v1.0.0-Windows-x64.exe)（在 Releases 发行页下载；即原来的 `tendies转换器.exe`）；源码在 [`converter/tendies_convert.py`](converter/tendies_convert.py)，更详细说明见 [`converter/使用说明.txt`](converter/使用说明.txt)。

1. 双击打开转换器（Releases 下载的文件名为 `TendiesConverter-v1.0.0-Windows-x64.exe`，即原来的 `tendies转换器.exe`）。
2. 把 `.tendies` 或 `.tendiex` 文件直接拖进窗口，或点击拖放区 /「选择 / 上传文件…」（支持一次选多个）。
3. 列表会自动识别方向：`.tendies` → 加密为 `.tendiex`，`.tendiex` → 解密为 `.tendies`。
4. 填写密码：**加密**时留空会自动生成 10 位随机密码并显示出来；**解密** `.tendiex` 时必须填写当时加密用的密码。
5. 点击「开始生成」，输出文件保存在原文件同目录，不覆盖已有文件。
6. 回到壁纸模拟器打开生成的 `.tendiex`，在弹窗里输入生成时使用的密码（或自动生成的密码）即可预览。

命令行用法（可选）：

```bat
tendies转换器.exe encrypt 输入.tendies 输出.tendiex 密码
tendies转换器.exe decrypt 输入.tendiex 输出.tendies 密码
```

转换器生成的是标准 WinZip AES-256（PBKDF2-HMAC-SHA1×1000、AES-CTR、AE-2、HMAC-SHA1-80）加密 ZIP，与 `.tendiex` 使用同一底层格式；只对包内文件做加密 / 解密，不修改包内文件内容。请只转换自己拥有合法使用权的内容。

## 从源码运行

要求 Python 3.10+。

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python src\windows\壁纸机型模拟器.py
```

### macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 src/mac/壁纸机型模拟器_mac.py
```

> macOS 上建议使用 python.org 安装的 Python 3.12 / 3.13（自带 tkinter）；Xcode 命令行工具自带的 python3 可能缺少 tkinter。

## 构建可执行文件

### Windows（PyInstaller）

- 单文件版：运行 `build_windows.bat`，产物输出到 `dist\壁纸机型模拟器.exe`。
- 快速目录版：运行 `build_windows_fast.bat`，产物输出到 `dist_fast\壁纸机型模拟器_快速版\`。
- 转换器：运行 `build_converter.bat`，产物输出到 `dist\tendies转换器.exe`。

### macOS（PyInstaller）

在 `src/mac` 目录下运行：

```bash
chmod +x build_mac.command
bash build_mac.command
```

脚本会检查带 tkinter 的 Python、安装依赖并生成 `dist_mac/壁纸机型模拟器.app`，最后执行 ad-hoc 签名。详细说明见 [`src/mac/使用说明_mac.txt`](src/mac/使用说明_mac.txt)。

## 目录结构

```text
.
├── README.md
├── LICENSE
├── requirements.txt
├── build_windows.bat
├── build_windows_fast.bat
├── build_converter.bat
├── SHA256SUMS.txt
├── docs/
│   └── preview.jpg
├── converter/
│   ├── tendies_convert.py
│   └── 使用说明.txt
└── src/
    ├── windows/
    │   └── 壁纸机型模拟器.py
    └── mac/
        ├── 壁纸机型模拟器_mac.py
        ├── build_mac.command
        └── 使用说明_mac.txt
```

> 编译好的 `.exe` / `.zip` 不提交进 Git 仓库，统一放在 GitHub Releases 发行页；本地打包时由上述脚本生成到 `dist/` 等输出目录。

## 说明与已知限制

- 模拟器仅用于预览壁纸裁切、锁屏叠加和动画效果，**不是真机截图**；锁屏 UI（时钟、状态栏、电池图标、灵动岛等）为近似绘制，机型和尺寸按公开资料整理，可能与实际设备存在细微差异。
- `.tendiex` 为加密壁纸包，需要提供正确密码才能解析；本工具不提供破解或绕过密码的功能。如需自己打包测试用 `.tendiex`，可使用 Releases 中附带的 `TendiesConverter-v1.0.0-Windows-x64.exe`（原 `tendies转换器.exe`）把 `.tendies` 加密转换。
- macOS 预编译包仅支持 Apple Silicon，且未公证；Intel Mac 请用源码构建。Windows 预编译包未签名，可能出现系统或杀软误报。
- 仓库不提供任何壁纸资源；请自行准备拥有合法使用权的 `.tendies` / `.tendiex` 或图片进行测试。

## 第三方依赖与许可

本项目使用以下开源组件，版权归各自作者所有，具体条款以其发布仓库为准：

- [Python](https://www.python.org/) / Tkinter — PSF License
- [Pillow](https://github.com/python-pillow/Pillow) — HPND License
- [pyglet](https://github.com/pyglet/pyglet) — BSD-3-Clause
- [tkinterdnd2](https://github.com/Eliav2/tkinterdnd2) — MIT License
- [PyCryptodome](https://github.com/Legrandin/pycryptodome) — BSD-2-Clause / Public Domain
- [PyInstaller](https://github.com/pyinstaller/pyinstaller) — GPL-2.0-or-later with bootloader exception

## 许可

本项目采用 [MIT License](LICENSE)。