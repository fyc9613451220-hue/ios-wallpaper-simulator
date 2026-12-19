# 壁纸机型模拟器

一个跨平台（Windows / macOS）的 iOS 壁纸多机型预览工具：把 `.tendies` / `.tendiex` 动态壁纸包或普通锁屏图片，按 38 款 iPhone 与 30 款 iPad 的逻辑分辨率等比铺满、裁切，并叠加模拟锁屏界面，方便检查同一张壁纸在不同屏幕上的实际显示效果。

> 配套的 `tendies ↔ tendiex` 转换器已拆分到独立仓库维护：[**tendies-converter**](https://github.com/fyc9613451220-hue/tendies-converter)。

> **软件安装包请到 [Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases) 下载**；仓库中只保留源码、构建脚本、说明文档和校验文件。

> 非 Apple 官方工具，与 Apple 无关；iPhone、iPad 是 Apple Inc. 的商标。  
> 本仓库只包含软件源码、说明文档与校验文件，**不包含 `.tendies` / `.tendiex` 壁纸包文件**；下方界面截图使用用户自行制作的 `Tokyo_Ghoul.tendies`（东京喰种 / 金木）壁纸包作功能展示，壁纸素材版权归原作者所有。

## 软件界面截图

以下截图均来自本软件实际运行，导入用户自制壁纸包 `Tokyo_Ghoul.tendies`（东京喰种 / 金木，390×844 pt，7 条动画）后截取：

| Windows 三态预览（单机型自动放大） | macOS 三态预览（单机型自动放大） |
| --- | --- |
| ![Windows 三态预览](docs/screenshot-windows-triple.jpg) | ![macOS 三态预览](docs/screenshot-macos-triple.jpg) |
| **macOS 多机型三态（标签只显示一次）** | **macOS 单张状态卡放大预览** |
| ![macOS 多机型三态](docs/screenshot-macos-multi.jpg) | ![macOS 放大预览](docs/screenshot-macos-zoom.jpg) |
| **Windows 单张状态卡放大预览** | **Windows 多机型三态** |
| ![Windows 放大预览](docs/screenshot-windows-zoom.jpg) | ![Windows 多机型三态](docs/screenshot-windows-multi.jpg) |

## 功能特性

- **68 款机型**：38 款 iPhone（含 iPhone 18 / 17 / 16 / 15 / 14 / 13 / 12 / 11 / XS / XR / SE、iPhone Air、iPhone Duo 外屏与内屏）+ 30 款 iPad（iPad Pro M5/M4/M2/M1、iPad Air M4/M3/M2/Air 5/4/3、iPad A16 / 第 10/9/8/7 代、iPad mini A20 Pro / A17 Pro / 第 6/5 代）。
- **iPhone / iPad 分区切换**：两个列表互斥，切到 iPad 自动清空 iPhone 选择，切回 iPhone 自动清空 iPad 选择；支持全选 / 全不选并即时刷新。
- **横竖屏预览**：iPad 全系与 iPhone Duo 内屏支持竖屏 / 横屏切换。
- **壁纸三态与动画**：解析 `.tendies` 与加密 `.tendiex`（按提示输入密码）；用 **Locked / Unlock / Sleep** 三个分段按钮切换状态帧并播放 / 暂停动画，播放中也能直接切换；滚动页面、拖动窗口时动画不中断。状态帧一栏还提供 **「三态」** 选项：同时并排查看每个已选机型的 Locked / Unlock / Sleep 三帧；初始/暂停时直接显示载入壁纸包缓存的高清三帧，点「播放动画」后三列按同一时间轴同步播放动画（放大预览也能同步播放）。
- **单机型放大预览**：在网格里点击任意机型卡片即可放大查看单机型细节（原画高清重新渲染），支持滚轮 1×–3× 缩放、按住拖动平移、双击复位，按 Esc 或点右上角按钮退出；放大状态下也能切换状态帧、播放动画。
- **状态动画**：状态帧一栏新增 **「状态动画」** 选项，按 `.tendies` / `.tendiex` 包内的 `stateTransitions` 规则循环播放「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」完整过渡动画（含弹簧缓动与全天候减暗），任意壁纸包都能直接预览。
- **单机型状态动画批量导出**：只勾选 1 个机型后，点击 **「🎬 单机型状态动画（可批量）…」** 可一次选择多个 `.tendies` / `.tendiex` 壁纸包，为每个包分别导出一段「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」循环视频（MP4，后台线程渲染并显示进度；缺少视频编码库时回退 GIF）。
- **配套转换器**：`tendies ↔ tendiex` 转换器已拆分到独立仓库 [tendies-converter](https://github.com/fyc9613451220-hue/tendies-converter)，可把 `.tendies` 加密成 `.tendiex`，或把 `.tendiex` 解密回 `.tendies`，生成的 `.tendiex` 可直接在本模拟器中打开测试。
- **模拟锁屏界面**：叠加模拟时间、日期、状态栏、信号 / Wi-Fi / 苹果样式电量图标、灵动岛、刘海、iPad 状态栏等；iPhone 18 Pro / 18 Pro Max 使用更小的新尺寸灵动岛（15.66 × 6.07 mm，约 95 × 37 pt）。
- **拖放与导入**：支持直接把文件拖进窗口，或通过按钮打开 `.tendies`、`.tendiex`、PNG / JPG 预览图。
- **对比与导出**：可设置原画尺寸、裁切重心（居中 / 靠上 / 靠下）、是否叠加模拟锁屏界面，并一键导出多机型对比图；只勾选 1 个机型时还可导出该机型的 Locked / Unlock / Sleep 三态并排对比图，以及**三态并排同步动画视频**（Locked / Unlock / Sleep 三列同时间轴播放，原画高清渲染，H.264 MP4，最长 15 秒；缺少视频编码库时回退 GIF）。三态动画在后台线程渲染，导出期间界面不卡顿并显示进度。
- **软件内三态帧同看**：点状态帧一栏的 **「三态」** 选项，主预览会为每个已勾选机型显示一组 Locked / Unlock / Sleep 三张状态卡，机型名与规格只显示一次、三列并排，多机型按宽度流式排布（只勾选 1 个机型时自动放大显示）；初始/暂停直接使用载入时生成的高清缓存帧，播放时三列按同一时间轴同步渲染动画；点击任意一张状态卡可放大查看该状态帧并同步播放。
- **GPU 渲染**：Windows 版使用 OpenGL 直绘渲染，核显与独显均可使用（需要显卡驱动支持 OpenGL）；OpenGL 不可用时自动回退到 Tk 图片模式。macOS 版使用 Tk 控制面板 + pyglet 离屏 OpenGL 合成。
- **只保留可升级到 iOS / iPadOS 18+ 的机型**，启动时按需加载 `.tendiex` 解密库，降低启动开销。

## 下载与运行

所有可执行文件统一放在 GitHub 的 **[Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest)** 中（当前版本 `v1.3.4`）。

### Windows

| 版本 | 发行包文件 | 说明 |
| --- | --- | --- |
| 完整版（单文件） | [`WallpaperSimulator-v1.3.4-Windows-x64.exe`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.3.4-Windows-x64.exe) | 下载后双击即可运行，免安装；单文件启动稍慢 |
| 快速版（推荐） | [`WallpaperSimulator-v1.3.4-Windows-x64-fast.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.3.4-Windows-x64-fast.zip) | 解压整个文件夹后运行里面的 `壁纸机型模拟器_快速版.exe`，启动更快 |

> 需要把 `.tendies` 加密成 `.tendiex` 或反向解密？请到独立仓库 [tendies-converter](https://github.com/fyc9613451220-hue/tendies-converter) 的 [Releases](https://github.com/fyc9613451220-hue/tendies-converter/releases) 下载转换器。

> Windows 版未做代码签名，首次运行可能被 SmartScreen 或杀毒软件提示。请确认文件来自本项目的 Releases 后，选择「更多信息 → 仍要运行」。

### macOS（Apple Silicon）

- [`WallpaperSimulator-v1.3.4-macOS-arm64.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/WallpaperSimulator-v1.3.4-macOS-arm64.zip)
- 仅支持 Apple Silicon（M1 / M2 / M3 / M4 等 arm64）Mac，Intel 芯片需从源码构建。
- 预编译包为 ad-hoc 本地签名，**未做 Apple 公证**。首次打开请右键点 `.app` → 「打开」→「仍要打开」；如果提示「已损坏，无法打开」，在终端执行：

```bash
xattr -dr com.apple.quarantine "/Applications/壁纸机型模拟器.app"
```

- **不用自己的 Mac 也能拿到新包**：仓库已配置 GitHub Actions 云端构建（[`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml)）。在 Windows 上改完 `src/mac/` 的代码并 push 到 `main`，GitHub 的 Apple Silicon 云端机器会自动打包、ad-hoc 签名并更新到 Releases 的预发布页 [`mac-latest`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/tag/mac-latest)，直接下载 [`WallpaperSimulator-macOS-arm64.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/mac-latest/WallpaperSimulator-macOS-arm64.zip) 即可（测试包，可能比正式版新）；推送 `v*` 标签时则自动生成 `WallpaperSimulator-vX.Y.Z-macOS-arm64.zip` 并上传到对应的正式 Release。

### 文件校验

`v1.3.4` 发行页附带 [`SHA256SUMS.txt`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest/download/SHA256SUMS.txt)，仓库根目录也保留一份 [`SHA256SUMS.txt`](SHA256SUMS.txt) 供核对。

## 更新日志

### v1.3.4（2026-12-19，正式版：导出过渡与预览一致 / 弹窗触控与拖入闪退修复 / Mac 静止景深）

版本号由 `v1.3.0` 升级为 **`v1.3.4`**，汇总 v1.3.1～v1.3.4 的修复：

- **修复导出背景切出动画与预览不一致**：软件内 GPU 预览一直正常，问题出在导出走 CPU 绘制时，旋转后的长条背景图仍按旋转前左上角粘贴，导致旋转中心偏移几百像素、背景长条横扫屏幕和大块重影。现恢复预览原本的过渡动画，只修正导出旋转后的粘贴中心坐标并改用双三次重采样，导出视频与预览逐帧一致。
- **修复导出弹窗抢触控**：点「导出」后主窗口会把置顶抢回去，导致弹窗里的「确定」经常点不到；现在同进程弹窗打开期间主窗口不再置顶，预览区点击抬升也只在真正点中预览区时触发。
- **修复拖入壁纸后立即拖动窗口闪退**：导入完成后立刻拖窗不再因后台缩略图/预览缓存竞争而崩溃。
- **修复 Mac 静止状态景深不生效**：不播放动画时，锁屏时钟/日期同样位于 Floating 人物图层下方，人物可正常遮挡时钟。
- **锁屏时钟可见度与窗口置顶体验**：提升较亮壁纸下时钟的可见度；窗口不在最上层时点击预览区即可回到最上层，不必再点标题栏。
- **发行包更新**：重新打包 `WallpaperSimulator-v1.3.4-Windows-x64.exe`、`WallpaperSimulator-v1.3.4-Windows-x64-fast.zip`，并由 GitHub Actions 构建 `WallpaperSimulator-v1.3.4-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.0（2026-12-19，正式版：真机级锁屏时钟可见度 / 人物景深遮挡 / 点击预览抬升窗口）

版本号由 `v1.2.0` 升级为 **`v1.3.0`**，主要更新：

- **锁屏时钟可见度接近真机**：对比真机录屏与软件导出视频发现，两者时钟字号基本一致（约 72pt），但旧版软件直接贴细字形截图、几乎没有暗影，在亮色背景上白字缺少轮廓。现对锁屏大时钟做 3× 超采样字重加粗并叠加两层柔和暗影（字芯保持纯白不虚化），日期改为半粗体并加强双层暗影，亮底壁纸下清晰度明显提升。
- **真机景深遮挡**：锁屏日期与大时钟改到 Floating 人物图层下方合成，人物可自然遮挡时钟；桌面状态栏、锁屏按钮、状态栏、灵动岛、底部横条等前景 UI 仍在人物上层。全天候（Sleep）改为只压暗壁纸与人物图层，时钟保持亮白；CPU 渲染、GPU 缩略渲染与 GPU 直绘三条路径统一按「背景 → 时钟/日期 → Floating 人物 → 前景 UI」顺序合成。
- **修复点击预览区不抬升窗口**：模拟器被其他窗口挡住时，以前点击右侧预览页面无法回到最上层，只有点标题栏才行；现在鼠标在本程序窗口任意处按下且主窗口未激活时，会自动激活并置顶主窗口。
- **macOS 源码同步**：Mac 版同步时钟加粗/暗影与景深分层改动；推送 `v1.3.0` 标签后由 GitHub Actions 自动构建并附带 macOS Apple Silicon 包。
- **发行包更新**：重新打包 `WallpaperSimulator-v1.3.0-Windows-x64.exe`、`WallpaperSimulator-v1.3.0-Windows-x64-fast.zip` 并更新 `SHA256SUMS.txt`。

### v1.2.0（2026-12-18，正式版：状态动画 / 单机型状态动画批量导出 / 真机锁屏 UI / 画质增强 / Mac 自适应网格）

版本号由 `v1.1.0` 升级为 **`v1.2.0`**，汇总发布此前多轮更新：

- **新增「状态动画」状态帧**：状态帧一栏新增第 5 个选项 **「状态动画」**，按壁纸包 `stateTransitions` 定义的弹簧参数与时长，循环播放「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」完整过渡；锁定界面透明度、解锁桌面状态栏与全天候减暗随过渡进度平滑变化。任意壁纸包（即使没有显式 `stateTransitions`）都会用默认弹簧时长合成过渡，保证可直接播放。
- **新增「🎬 单机型状态动画（可批量）…」导出**：只勾选 1 个机型时，可一次多选多个 `.tendies` / `.tendiex` 壁纸包，为每个包各导出一段「锁屏 → 解锁 → 回锁 → 全天候 → 回锁」循环视频（MP4 H.264，后台线程渲染并显示进度；缺少编码库时回退 GIF；加密包逐个提示密码、取消即跳过，同名文件自动加 `_2`）。
- **锁屏 / 状态栏 UI 更接近真机**：锁屏大时钟改为直接贴内嵌的真机截图抠出字形；状态栏信号 / Wi-Fi / 电池、手电筒与相机按钮改用真机图标与矢量绘制（电池保留真机绿色，按机型适配刘海 / 灵动岛）；日期自动显示中文月日星期；按真机样式去掉锁屏小锁头；全天候（Sleep）只减暗壁纸、锁屏文字保持清晰。
- **画质增强（v8 / v9）**：缓存缩放只允许「由大图缩小」并用 LANCZOS 收尾，旋转/缩放不再越画越糊；OpenGL 动态图层加入 Catmull-Rom 双三次采样（4×4 texel），缩放、旋转与亚像素位移保持线条锐利；灵动岛胶囊、刘海与听筒条改为 4× 超采样绘制后 LANCZOS 缩回，消除边缘锯齿。
- **macOS 预览区自适应网格（v10 / v11）**：按实际字体宽度测量每张卡片的机型名与规格，自动选择能铺满预览区的列数；列数 ≥ 3 时用等宽 grid 铺满整个预览区，左右不再留大片黑边；只选 1~2 个机型时居中紧凑排布并自动放大。全选 38 个机型等一屏放不下、需要滚动时，优先选择多列（缩短滚动），不再退化成单列超长列表；横屏模式同样适用。
- **运行日志与崩溃捕获**：新增 `app.log`（Windows：`%LOCALAPPDATA%\壁纸机型模拟器\logs\app.log`；macOS：`~/Library/Logs/壁纸机型模拟器/app.log`，超过 2 MB 自动轮转），记录启动、GPU、导出等关键信息，并捕获主线程 / 子线程 / Tk 回调未处理异常，方便排查闪退问题。
- **发行包更新**：`WallpaperSimulator-v1.2.0-Windows-x64.exe`、`WallpaperSimulator-v1.2.0-Windows-x64-fast.zip`、`WallpaperSimulator-v1.2.0-macOS-arm64.zip` 与 `SHA256SUMS.txt` 全部基于 v1.2.0 源码重新打包；README 截图同步更新为 `Tokyo_Ghoul.tendies`（东京喰种 / 金木）壁纸包实拍。

### v1.1.0 覆盖更新（2026-12-18，第六轮：三态缩略/放大裁切坐标修复 + 软件实拍截图入 README）

- **修复三态预览只剩放大的背景、看不到人物的问题**：壁纸载入时三态高清缓存帧按 **3× 分辨率**（如 iPhone 390×844 → 1170×2532）生成，但缩略图与放大预览函数 `fast_thumb` / `_fast_thumb` 仍按 **1× 原画坐标**（390×844）裁切，等于只截取了高清帧的左上角 1/3 再放大成卡片，导致 Locked / Sleep 只剩半截漫画、Unlock 只剩放大的拼贴背景，前景人物完全被裁掉。现在按「实际帧尺寸 ÷ 原画尺寸」换算裁切框后再裁切，三态卡片与放大预览都能完整显示人物与背景（macOS 与 Windows 的回退界面同步修复）。
- **README 加入软件实际运行截图**：使用用户自制的 `Tokyo_Ghoul.tendies`（东京喰种 / 金木，390×844 pt，7 条动画）壁纸包，Windows 与 macOS 实际导入后截取三态预览、多机型三态、单卡放大预览等界面图（见上方「软件界面截图」），替换此前脚本生成的抽象预览图说明。
- **Windows / macOS 同步重新打包**：`WallpaperSimulator-v1.1.0-Windows-x64.exe`、`WallpaperSimulator-v1.1.0-Windows-x64-fast.zip`、`WallpaperSimulator-v1.1.0-macOS-arm64.zip` 与 `SHA256SUMS.txt` 全部覆盖更新（版本号仍为 v1.1.0）。

### v1.1.0 覆盖更新（2026-12-18，第五轮：Mac 机型列表「全选 / 全不选」按钮修复）

- **修复 Mac 版看不到「iPhone / iPad 全选 / 全不选」按钮**：上一轮压缩左栏时把机型列表区域固定为较矮的高度，列表卡先占满了全部空间，把下面两个按钮挤出了可见区域。现在改为按钮行优先固定在列表底部，并适当加高列表区域，Mac 版 iPhone / iPad 两个分页都能直接看到并使用「全选 / 全不选」按钮（列表仍可滚动）。
- **仅 Mac 版源码变化并重新打包**：`WallpaperSimulator-v1.1.0-macOS-arm64.zip` 与 `SHA256SUMS.txt` 已覆盖更新（版本号仍为 v1.1.0）；Windows 两个包内容不变，无需重新下载。

### v1.1.0 覆盖更新（2026-12-18，第四轮：三态同步动画播放 / Windows 三态分组布局修复）

- **软件内「三态」不再是静态帧，支持同步动画播放**：Windows 与 macOS 在状态帧选「三态」后，「⏸ 播放动画 / ▶ 播放动画」按钮恢复可用；Locked / Unlock / Sleep 三列使用同一时间轴同步渲染动画，初始/暂停时仍直接显示载入时缓存的高清三帧，点播放后开始逐帧刷新；播放中切换三态或从三态切回单状态都不会中断动画。
- **修复 Windows 版三态分组布局**：每个机型只显示一次机型名（白色加粗）与规格行（绿色），下面并排 Locked / Unlock / Sleep 三列状态标题与卡片；不再像之前那样每列重复显示设备名、每台机型强行独占一行。多机型按可用宽度流式排布（一行可放两组并居中），与 macOS 版三态布局一致；单机型仍自动放大，iPad / Duo 横屏不超出窗口。
- **三态放大预览同步动画**：点击三态卡片放大后，放大预览直接按对应状态（Locked / Unlock / Sleep）高清渲染；播放中放大也会跟随同一时间轴动态刷新（Windows 与 macOS 均已支持）。
- **Windows / macOS 同步重新打包**：`WallpaperSimulator-v1.1.0-Windows-x64.exe`、`WallpaperSimulator-v1.1.0-Windows-x64-fast.zip`、`WallpaperSimulator-v1.1.0-macOS-arm64.zip` 与 `SHA256SUMS.txt` 全部覆盖更新（版本号仍为 v1.1.0）。
- **说明**：第二轮加入三态同看时暂时把三态做成静态帧（禁用播放按钮）以复用缓存帧；本轮按需求改为真正同步动画播放，同时保留暂停/初始时的高清缓存即时显示。

### v1.1.0 覆盖更新（2026-12-18，第三轮：三态高清 / 单机型三态放大 / Mac 字号与 Esc 退出 / 横屏适配）

- **三态预览（小图与放大）全面高清**：载入 `.tendies` / `.tendiex` 时，Locked / Unlock / Sleep 三态缓存帧改为按 **3× 分辨率** 渲染（`STATE_CACHE_SCALE = 3.0`），缩略图与放大预览在缩小显示时使用 LANCZOS 重采样；Windows 与 macOS 的三态小图和放大查看都明显更清晰，不再是低分辨率糊图。
- **单机型三态自动放大**：只勾选 1 个机型并选「三态」时，该机型的三张状态卡会自动放大显示（最高约 560px 高）；多机型时保持紧凑网格。Windows 版网格改为动态行高，放大后不再与下一行重叠。
- **iPad 与 iPhone Duo 内屏横屏不再超出窗口**：单机型三态与多机型三态都按可用宽度自动限制卡片高度，iPad Pro 13″、iPhone Duo 内屏等宽机型横屏时完整显示在窗口内。
- **macOS 界面字号加大并适配 13 寸屏**：macOS 版全局字号放大到 1.25×，左侧面板加宽到 380px 并收紧行距与间距，默认窗口高度 980px，13 寸 MacBook 上左栏（含底部导出区）完整可见。
- **修复 macOS 退出放大预览白屏/残留**：按 Esc 或点退出按钮时不再拆掉整块画布重排，改为只重建画布内层窗口 item 强制立即重绘；退出后界面立即恢复，不白屏一闪、也不留下残留的放大画面。
- **Windows / macOS 同步重新打包**：`WallpaperSimulator-v1.1.0-Windows-x64.exe`、`WallpaperSimulator-v1.1.0-Windows-x64-fast.zip`、`WallpaperSimulator-v1.1.0-macOS-arm64.zip` 与 `SHA256SUMS.txt` 全部覆盖更新（版本号仍为 v1.1.0）。

### v1.1.0 覆盖更新（2026-12-18，第二轮：三态动画 / 软件内三态帧 / 抗锯齿 / 线程导出）

- **软件内「三态」同看**：状态帧一栏新增第 4 个选项 **「三态」**（位于 Locked / Unlock / Sleep 旁边），选中后主预览为每个已勾选机型并排显示 Locked / Unlock / Sleep 三张状态卡；直接复用壁纸包载入时已缓存的帧做缩略展示，不重新渲染；三态下「播放动画」按钮禁用（三态为静态帧），切回 Locked / Unlock / Sleep 即恢复；点击三态卡片同样可放大预览。导出区保持「🖼 三态图… / 🎬 视频…」两个按钮，导出动画期间临时禁用。
- **「动画视频」升级为三态对比高清动画**：单机型「🎬 动画视频…」改为 Locked / Unlock / Sleep 三列并排、同一时间轴同步播放（每列带状态标题、分辨率与缩放说明），直接从原画素材按 1100px 高度重新渲染（不再从 1× 逻辑分辨率缩略图放大）；默认一轮动画最长 15 秒、最高 24 fps，H.264 MP4（crf 16，preset veryfast），无编码库或保存为 `.gif` 时回退 GIF。
- **导出视频时界面不再无响应**：三态动画改为后台线程渲染，主界面保持可操作，状态栏实时显示「正在渲染三态动画 i/n（xx%）…」，导出期间三个导出按钮临时禁用，完成后恢复并提示文件信息。
- **机型圆角抗锯齿**：屏幕圆角遮罩（`device_mask`）改为 4× 超采样生成后 LANCZOS 缩小，主预览、放大预览、对比图与导出视频/动图中的机型边缘都有多级半透明过渡，消除锯齿。
- **导出去掉机型描边（白边）**：三态对比图、三态对比动画与多机型对比图不再在机型圆角处绘制浅色描边线，避免导出后圆角看起来有一圈白边。
- **`--selftest` 升级为真实冒烟测试**：用合成的 1 秒动画壁纸包自动验证三态对比图、三态对比 MP4（PyAV/libx264）与圆角抗锯齿，GitHub Actions 的 macOS 云端构建会运行；macOS 工作流同步加入 `av` 依赖与 `--collect-all av`。
- **Windows 与 macOS 同步**：两端源码均已更新并重新打包（`WallpaperSimulator-v1.1.0-Windows-x64.exe`、`WallpaperSimulator-v1.1.0-Windows-x64-fast.zip`、`WallpaperSimulator-v1.1.0-macOS-arm64.zip`），`SHA256SUMS.txt` 同步更新。

### v1.1.0 覆盖更新（2026-12-18，第一轮：三态对比图 / 小号灵动岛 / 侧栏布局）

- **新增单机型「三态对比图」导出**：只勾选 1 个机型时，点击「🖼 三态对比图…」即可导出该机型的 Locked / Unlock / Sleep 三态并排对比图（含标题、机型、分辨率、缩放比例和页脚说明）。
- **新增单机型「动画视频」导出**：只勾选 1 个机型时，点击「🎬 动画视频…」可把当前状态帧的一轮动画导出为 MP4（H.264，最长 15 秒 / 360 帧，帧率按时长自动匹配）；环境里没有视频编码库或保存为 `.gif` 时自动回退为 GIF 动图。
- **修复 iPhone 18 Pro / 18 Pro Max 灵动岛尺寸**：按苹果官方尺寸图改为 15.66 × 6.07 mm（约 95 × 37 pt），比 17 Pro 的 20.76 mm（126 × 37 pt）窄约 25%；此前误用了旧款的大号灵动岛。
- **左侧面板布局收紧**：合并提示文字、压缩行距、显卡信息缩短为一行，新增的导出按钮在默认窗口大小下即可看到；默认窗口高度由 880 调整为 900。
- **依赖新增 PyAV（`av`）**：用于导出 H.264 MP4；`requirements.txt`、`build_windows.bat`、`build_windows_fast.bat` 与 macOS 云端构建工作流同步加入。
- **Windows 版重新打包**：`WallpaperSimulator-v1.1.0-Windows-x64.exe`（单文件）与 `WallpaperSimulator-v1.1.0-Windows-x64-fast.zip`（快速版，解压后运行 `壁纸机型模拟器_快速版.exe`）均已基于最新源码构建；`SHA256SUMS.txt` 同步更新。

### v1.1.0（Windows + macOS）

- **新增「单机型放大预览」**：在网格里点击任意机型卡片即可放大查看单机型细节（按原画高清重新渲染），支持滚轮 1×–3× 缩放、按住拖动平移、双击复位，按 Esc 或点右上角「× 退出放大」返回；放大状态下也能切换状态帧、播放动画。Windows 版与 macOS 版均已支持。
- **macOS 版打开加密 `.tendiex` 的报错提示更清楚**：以前输错密码或文件损坏时可能弹出难以理解的 `Error -3 while decompressing data: incorrect header check`；现在统一提示「密码不正确，请重新输入」，并允许重新输入。打开文件出错时还会把详细信息写入日志 `~/Library/Logs/壁纸机型模拟器.log`，方便反馈问题。
- **macOS 版放大预览缩放更流畅**：触控板缩放改为按滚动量连续缩放（去掉原来的 150px 累积阈值，慢速滑动也即时跟手、快速滑动不必等松手才生效）；缩放 / 拖动时改用快速重采样并节流重绘（连续滑动只按最新状态出帧），停手约 0.2 秒后再补一帧 LANCZOS 高质量画面。
- **macOS 版恢复三态分段按钮**：左下「状态帧」恢复为 **Locked / Unlock / Sleep** 三个分段按钮（此前移植放大预览时被旧版下拉框覆盖）；播放动画时也能直接切换三态，不再重建卡片造成跳动和切换延迟；放大预览状态下同样可以切换。
- **Windows 版恢复三态分段按钮**：Windows 版「状态帧」同样由下拉框改为 **Locked / Unlock / Sleep** 三个分段按钮；播放动画与放大预览时都能直接切换，不再重建卡片造成跳动和切换延迟。
- **macOS 版同步更新**：macOS 源码、使用说明与 Windows 版同步至同一版本，重新打包 `WallpaperSimulator-v1.1.0-macOS-arm64.zip`。
- **Windows 版重新打包**：单文件版 `WallpaperSimulator-v1.1.0-Windows-x64.exe` 与快速版 `WallpaperSimulator-v1.1.0-Windows-x64-fast.zip` 均基于最新源码构建，包含放大预览与三态分段按钮。
- 下载文件名中的版本号由 `v1.0.0` 更新为 `v1.1.0`，`SHA256SUMS.txt` 同步更新。

### v1.0.0

- 首个公开版本：68 款 iPhone / iPad 机型多机型预览、横竖屏切换、`.tendies` / `.tendiex` 三态与动画预览、锁屏叠加、对比图导出。

## 使用方法

1. 启动软件后，左侧切换到 **iPhone** 或 **iPad** 分区；在竖屏 / 横屏选项中选择方向。
2. 勾选需要对比的机型，或用列表下方的「全选 / 全不选」批量选择。
3. 把 `.tendies` / `.tendiex` / 预览图直接拖进窗口，或点「打开预览图片」「打开 .tendies 包」；打开 `.tendiex` 时按提示输入密码。如果手里只有 `.tendies`、想测试 `.tendiex` 的密码流程，可先用配套的 [tendies 转换器](https://github.com/fyc9613451220-hue/tendies-converter) 加密成 `.tendiex`。
4. 点「状态帧」的 **Locked / Unlock / Sleep** 分段按钮切换三态（Windows 版与 macOS 版一致），点击「播放动画」预览动态效果；选 **「三态」** 可同时并排查看每个已选机型的三帧（复用缓存帧，无需重新渲染）。可调整原画尺寸、裁切重心和「叠加模拟锁屏界面」。
5. 点击任意机型卡片可进入**单机型放大预览**（滚轮缩放、按住拖动平移、双击复位，Esc 或右上角「退出放大」返回）。
6. 点击「导出对比图…」保存当前所有已选机型的对比图。
7. 只勾选 1 个机型时：点击「🖼 三态图…」导出该机型的 Locked / Unlock / Sleep 三态对比图；点击「🎬 视频…」导出三态并排的同步对比动画（MP4，最长 15 秒，后台渲染有进度提示；缺少视频编码时会存为 GIF）；软件内同看三态请用状态帧一栏的「三态」选项。

## 配套工具：tendies ↔ tendiex 转换器

`.tendies` ↔ `.tendiex` 格式转换器已拆分到独立仓库维护：[**fyc9613451220-hue/tendies-converter**](https://github.com/fyc9613451220-hue/tendies-converter)。

- **下载**：[`TendiesConverter-v1.0.0-Windows-x64.exe`](https://github.com/fyc9613451220-hue/tendies-converter/releases/latest/download/TendiesConverter-v1.0.0-Windows-x64.exe)（Windows 免安装，即原来的 `tendies转换器.exe`）
- **功能**：拖放 / 批量转换；`.tendies` 加密为 `.tendiex`（标准 WinZip AES-256），`.tendiex` 解密回 `.tendies`；加密时密码可留空自动生成 10 位随机密码。
- **配合使用**：用转换器生成 `.tendiex` 后，回到本模拟器打开，在弹窗中输入生成时使用的密码即可预览。
- 源码、构建脚本和详细说明请见该仓库的 [README](https://github.com/fyc9613451220-hue/tendies-converter#readme)。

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

### macOS（PyInstaller）

在 `src/mac` 目录下运行：

```bash
chmod +x build_mac.command
bash build_mac.command
```

脚本会检查带 tkinter 的 Python、安装依赖并生成 `dist_mac/壁纸机型模拟器.app`，最后执行 ad-hoc 签名。详细说明见 [`src/mac/使用说明_mac.txt`](src/mac/使用说明_mac.txt)。

**云端自动构建（不需要本地 Mac）**：仓库里的 [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml) 在 GitHub 托管的 Apple Silicon macOS 机器上执行与 `build_mac.command` 相同的 PyInstaller 参数，随后 ad-hoc 签名、跑一遍 `--selftest` 冒烟测试，再用 `ditto` 打成 ZIP 并附上 SHA256。触发方式：

- 推送到 `main` 且改动包含 `src/mac/**` 或该 workflow 文件（自动运行）；
- 在仓库 **Actions → Build macOS App → Run workflow** 手动触发；
- 推送 `v*` 标签：自动上传 `WallpaperSimulator-vX.Y.Z-macOS-arm64.zip` 到对应的 GitHub Release。

日常（非标签）构建的产物会上传到 Actions 的 Artifacts，并同步更新到 Releases 的预发布页 [`mac-latest`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/tag/mac-latest)（文件名固定为 `WallpaperSimulator-macOS-arm64.zip`，每次覆盖更新）。

## 目录结构

```text
.
├── .github/
│   └── workflows/
│       └── build-macos.yml
├── README.md
├── LICENSE
├── requirements.txt
├── build_windows.bat
├── build_windows_fast.bat
├── SHA256SUMS.txt
├── docs/
│   └── preview.jpg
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
- `.tendiex` 为加密壁纸包，需要提供正确密码才能解析；本工具不提供破解或绕过密码的功能。如需自己打包测试用 `.tendiex`，可使用独立仓库 [tendies-converter](https://github.com/fyc9613451220-hue/tendies-converter) 中的转换器把 `.tendies` 加密转换。
- macOS 预编译包仅支持 Apple Silicon，且未公证；Intel Mac 请用源码构建。Windows 预编译包未签名，可能出现系统或杀软误报。
- 仓库不提供任何壁纸资源；请自行准备拥有合法使用权的 `.tendies` / `.tendiex` 或图片进行测试。

## 第三方依赖与许可

本项目使用以下开源组件，版权归各自作者所有，具体条款以其发布仓库为准：

- [Python](https://www.python.org/) / Tkinter — PSF License
- [Pillow](https://github.com/python-pillow/Pillow) — HPND License
- [pyglet](https://github.com/pyglet/pyglet) — BSD-3-Clause
- [tkinterdnd2](https://github.com/Eliav2/tkinterdnd2) — MIT License
- [PyCryptodome](https://github.com/Legrandin/pycryptodome) — BSD-2-Clause / Public Domain
- [PyAV](https://github.com/PyAV-Org/PyAV) / 内置 FFmpeg 动态库 — BSD-3-Clause / LGPL-2.1+
- [PyInstaller](https://github.com/pyinstaller/pyinstaller) — GPL-2.0-or-later with bootloader exception

## 许可

本项目采用 [MIT License](LICENSE)。