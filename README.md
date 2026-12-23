# 壁纸机型模拟器

一个跨平台（Windows / macOS）的 iOS 壁纸多机型预览工具：把 `.tendies` / `.tendiex` 动态壁纸包或普通锁屏图片，按 38 款 iPhone 与 30 款 iPad 的逻辑分辨率等比铺满、裁切，并叠加模拟锁屏界面，方便检查同一张壁纸在不同屏幕上的实际显示效果。

> 配套的 `tendies ↔ tendiex` 转换器已拆分到独立仓库维护：[**tendies-converter**](https://github.com/fyc9613451220-hue/tendies-converter)。

> **软件安装包请到 [Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases) 下载**；仓库中只保留源码、构建脚本、说明文档和校验文件。

> 非 Apple 官方工具，与 Apple 无关；iPhone、iPad 是 Apple Inc. 的商标。  
> 本仓库只包含软件源码、说明文档与校验文件，**不包含 `.tendies` / `.tendiex` 壁纸包文件**；下方界面截图使用用户自行制作的 `Tokyo_Ghoul.tendies`（东京喰种 / 金木）壁纸包作功能展示，壁纸素材版权归原作者所有。

> **兼容性说明（请先阅读）：** 本工具目前只对已知、已验证的 `.tendies` / `.tendiex` 文件结构做适配；遇到尚未见过的**未知文件结构**（新的 CAML 字段、特殊图层或动画、私有扩展、非标准打包等）时，**可能会出现显示问题**，例如图层错位、比例不对、画面元素缺失、动画异常或黑屏等。这不一定代表壁纸包本身损坏，也不代表所有壁纸包都能 100% 还原。如果遇到显示异常的壁纸包，欢迎在 Issues 附上壁纸包名称、来源和文件结构信息，方便后续补充适配。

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
- **GIF 导出（动态照片，v2.1.0）**：macOS 版在左侧「状态动画(批量)…」下方新增「📷 GIF 导出(动态照片)…」：只勾选 1 个机型后可多选 `.tendies` / `.tendiex` 壁纸包，每个包导出一个只有手机屏幕内容（像真机录屏、没有标题 / 状态标签 / 页脚文字）的循环 GIF，循环顺序为「锁屏 → 上滑解锁 → 桌面 → 回锁 → 全天候 → 回锁」。采用 Gifski 风格编码（首帧 256 色灰阶 / 彩色分开量化、逐帧小调色板 + 透明增量帧 + bbox 裁剪 + 小码长 LZW + 精确帧时延）、2 MB 严格体积上限与「分辨率优先」自适应；含透明索引残影修复。
- **配套转换器**：`tendies ↔ tendiex` 转换器已拆分到独立仓库 [tendies-converter](https://github.com/fyc9613451220-hue/tendies-converter)，可把 `.tendies` 加密成 `.tendiex`，或把 `.tendiex` 解密回 `.tendies`，生成的 `.tendiex` 可直接在本模拟器中打开测试。
- **模拟锁屏界面**：叠加模拟时间、日期、状态栏、信号 / Wi-Fi / 苹果样式电量图标、灵动岛、刘海、iPad 状态栏等；iPhone 18 Pro / 18 Pro Max 使用更小的新尺寸灵动岛（15.66 × 6.07 mm，约 95 × 37 pt）。
- **拖放与导入**：支持直接把文件拖进窗口，或通过按钮打开 `.tendies`、`.tendiex`、PNG / JPG 预览图。
- **对比与导出**：可设置原画尺寸、裁切重心（居中 / 靠上 / 靠下）、是否叠加模拟锁屏界面，并一键导出多机型对比图；只勾选 1 个机型时还可导出该机型的 Locked / Unlock / Sleep 三态并排对比图，以及**三态并排同步动画视频**（Locked / Unlock / Sleep 三列同时间轴播放，原画高清渲染，H.264 MP4，最长 15 秒；缺少视频编码库时回退 GIF）。三态动画在后台线程渲染，导出期间界面不卡顿并显示进度。
- **软件内三态帧同看**：点状态帧一栏的 **「三态」** 选项，主预览会为每个已勾选机型显示一组 Locked / Unlock / Sleep 三张状态卡，机型名与规格只显示一次、三列并排，多机型按宽度流式排布（只勾选 1 个机型时自动放大显示）；初始/暂停直接使用载入时生成的高清缓存帧，播放时三列按同一时间轴同步渲染动画；点击任意一张状态卡可放大查看该状态帧并同步播放。
- **GPU 渲染**：Windows 版使用 OpenGL 直绘渲染，核显与独显均可使用（需要显卡驱动支持 OpenGL）；OpenGL 不可用时自动回退到 Tk 图片模式。macOS 版使用 Tk 控制面板 + pyglet 离屏 OpenGL 合成。
- **macOS 原生 Core Animation 预览与液态玻璃（v2.0.0）**：macOS 版在「单机型 + 竖屏 + v2 结构壁纸包」时自动启用 AppKit / QuartzCore 原生渲染（图层、遮罩、CoreImage 滤镜、3D 变换、CAEmitterLayer 粒子、AVPlayerLayer 视频、渐变 / 形状 / 文字图层）；macOS 26 及以上系统的锁屏时钟、手电筒 / 相机按钮、Dock、搜索胶囊与下拉锁屏玻璃卡片使用系统原生 `NSGlassEffectView` 液态玻璃，较低系统自动回退到烘焙 UI；iPhone 与 iPad 均支持原生预览。
- **只保留可升级到 iOS / iPadOS 18+ 的机型**，启动时按需加载 `.tendiex` 解密库，降低启动开销。

## 下载与运行

所有可执行文件统一放在 GitHub 的 **[Releases 发行页](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/latest)** 中。**当前 Windows 最新版本为 `v1.3.38`；macOS 最新版本为 `v2.1.0`（Mac 专属版本号：延续原生 Core Animation 预览 / 系统原生液态玻璃 / iPad 原生预览，并新增 GIF 导出（动态照片），详见下方更新日志）。**

> 再次提醒：**未知文件结构可能会出现显示问题**（错位、比例异常、缺图层、动画异常或黑屏等）；请先确认壁纸包结构是否在已验证范围内，再判断是否为渲染故障。

### Windows（v1.3.38）

| 版本 | 发行包文件 | 说明 |
| --- | --- | --- |
| 快速版（推荐） | [`WallpaperSimulator-v1.3.38-Windows-x64-fast.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/windows-v1.3.38/WallpaperSimulator-v1.3.38-Windows-x64-fast.zip) | 解压整个文件夹后运行里面的 `壁纸机型模拟器_快速版.exe`，启动更快；含 GIF 导出（动态照片）Gifski 风格编码器 + 2 MB 上限 + 残影修复 |
| 完整版（单文件，上一版） | [`WallpaperSimulator-v1.3.31-Windows-x64.exe`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/windows-v1.3.31/WallpaperSimulator-v1.3.31-Windows-x64.exe) | 下载后双击即可运行，免安装；单文件启动稍慢（v1.3.38 本次仅发布快速版） |

> 需要把 `.tendies` 加密成 `.tendiex` 或反向解密？请到独立仓库 [tendies-converter](https://github.com/fyc9613451220-hue/tendies-converter) 的 [Releases](https://github.com/fyc9613451220-hue/tendies-converter/releases) 下载转换器。

> Windows 版未做代码签名，首次运行可能被 SmartScreen 或杀毒软件提示。请确认文件来自本项目的 Releases 后，选择「更多信息 → 仍要运行」。

### macOS（Apple Silicon）

- 当前 macOS 发行包：[`WallpaperSimulator-v2.1.0-macOS-arm64.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/v2.1.0/WallpaperSimulator-v2.1.0-macOS-arm64.zip)（**v2.1.0 为 macOS 专属版本号**：新增「GIF 导出（动态照片）」，使用 Gifski 风格编码器 + 2 MB 严格体积上限，详见下方更新日志）
- 版本号说明：macOS 的 `v2.x` 与 Windows 的 `v1.3.x` 各自独立演进；Windows 版当前为 `v1.3.38`，不随 macOS v2.1.0 变更。
- 液态玻璃使用 macOS 26 起提供的系统原生 `NSGlassEffectView`；系统不支持原生液态玻璃时会自动回退到烘焙 UI 素材（其余原生预览功能不受影响）。
- 仅支持 Apple Silicon（M1 / M2 / M3 / M4 等 arm64）Mac，Intel 芯片需从源码构建。
- 预编译包为 ad-hoc 本地签名，**未做 Apple 公证**。首次打开请右键点 `.app` → 「打开」→「仍要打开」；如果提示「已损坏，无法打开」，在终端执行：

```bash
xattr -dr com.apple.quarantine "/Applications/壁纸机型模拟器.app"
```

- **不用自己的 Mac 也能拿到新包**：仓库已配置 GitHub Actions 云端构建（[`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml)）。在 Windows 上改完 `src/mac/` 的代码并 push 到 `main`，GitHub 的 Apple Silicon 云端机器会自动打包、ad-hoc 签名并更新到 Releases 的预发布页 [`mac-latest`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/tag/mac-latest)，直接下载 [`WallpaperSimulator-macOS-arm64.zip`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/mac-latest/WallpaperSimulator-macOS-arm64.zip) 即可（测试包，可能比正式版新）；推送 `v*` 标签时则自动生成 `WallpaperSimulator-vX.Y.Z-macOS-arm64.zip` 并上传到对应的正式 Release。

### 文件校验

`windows-v1.3.38` 发行页附带 [`SHA256SUMS.txt`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/download/windows-v1.3.38/SHA256SUMS.txt)，仓库根目录也保留一份 [`SHA256SUMS.txt`](SHA256SUMS.txt) 供核对。
macOS `v2.1.0` 发行页附带 `SHA256SUMS-macOS.txt`（与 `WallpaperSimulator-v2.1.0-macOS-arm64.zip` 同目录），下载后可用 `shasum -a 256 -c SHA256SUMS-macOS.txt` 核对。

## 更新日志

### v2.1.0（2026-12-23，macOS 专属版：GIF 导出 / 动态照片）

**版本号说明**：`2.1.0` 是 macOS 专属版本号（延续 v2.0.0 的液态玻璃与原生显示）；Windows 版独立维护，不随本版变更。

- **新增「GIF 导出（动态照片）…」**：左侧「状态动画(批量)…」下方新增按钮；导出只有手机屏幕内容的循环 GIF（像真机录屏，没有标题 / 状态标签 / 页脚文字），循环顺序：锁屏 → 上滑解锁（桌面）→ 下滑回锁 → 锁屏 → 全天候 → 回锁。
- **Gifski 风格 GIF 编码器（与 Windows 版 GIF 导出一致）**：首帧 256 色（灰阶 / 彩色分开量化，保护彩色 Dock 图标），后续帧只重写变化像素（透明增量帧）并按变更区域裁剪 bbox；逐帧小调色板（4/8/16/32/64/128/256 色自适应）+ 小码长 LZW + 精确帧时延；含透明索引残影修复（避免暗部被当透明而露出上一帧白色残影）。
- **2 MB 严格体积上限**：超出时「分辨率优先」自动等比缩分辨率（长边下限 240），到下限还超再按比例降帧；压完预算未用满时把分辨率涨回一点。实测 touka / juzo 三个组合均 ≤ 2 MB。
- **测试**：`--selftest` 新增 GIF 与体积上限自测，源码与打包 .app 均通过；打包后 GUI 批量导出实测通过，逐帧与干净渲染比对无残影、图标颜色正常、无多余文字。

### v2.0.0（2026-12-21，macOS 专属版：原生 Core Animation 预览 / 液态玻璃 / iPad 原生预览）

**版本号说明**：`2.0.0` 是 macOS 专属版本号（本次更新了液态玻璃与原生显示）；Windows 版独立维护，当前仍为 `v1.3.31`。

- **原生 Core Animation 预览**：macOS 版新增基于 AppKit / QuartzCore / CoreImage / CoreText 的原生渲染引擎（`libnative_ca_embed.dylib` 进程内嵌入主窗口，`native_ca_preview` 独立助手作为备用），支持图层、遮罩、CoreImage 滤镜、3D 变换、`CAEmitterLayer` 粒子、`AVPlayerLayer` 视频、`CAGradientLayer` / `CAShapeLayer` / 文字图层，以及 Locked / Unlock / Sleep / 状态动画 四种状态的原生场景导出与预览；仅在「单机型 + 竖屏 + v2 结构壁纸包」时自动启用，其余情况回退 Python 预览。
- **系统原生液态玻璃（macOS 26+）**：锁屏时钟、手电筒 / 相机按钮、桌面 Dock、搜索胶囊与下拉锁屏整页玻璃卡片改用 `NSGlassEffectView(.clear)`，支持高光与棱镜光边缘、玻璃卡片 / 时钟随动、Dock 与搜索胶囊按真机录屏实测节奏（底边 ≥46% 屏高起滑、t^1.85 加速滑出 0.20H、(1-t)^1.6 淡出、约 0.14s）下滑退出；macOS 26 以下自动回退到烘焙 UI。
- **iPad 原生预览适配**：修复 iPad（无锁屏手电筒 / 相机按钮）在原生导出时被强制要求锁屏按钮素材而报「缺少分层锁屏 UI 素材」、无法进入原生预览的问题；iPad 的 Locked / Unlock / Sleep / 状态动画 四种状态均可导出并进入原生预览，玻璃时钟 / Dock / 搜索胶囊 / 下拉玻璃卡片与 Python 预览同源，不显示灵动岛与锁屏按钮；iPhone SE 等无底部横条机型的判断一并修正。
- **其他修复**：锁屏下滑 / 回锁时的玻璃卡片与小白条过渡、Dock 下滑退出节奏、时间图层与灵动岛层级、玻璃时钟亮度与高光、iPhone 锁屏日期无阴影、Dock 圆角等多项视觉与动效调校；原生导出缓存键升级到 v34，避免复用旧版缓存场景。
- **发行包**：macOS 专属 `WallpaperSimulator-v2.0.0-macOS-arm64.zip`，由 GitHub Actions 在 Apple Silicon 云端构建并运行 `--selftest` 冒烟测试；Windows 版 `v1.3.31` 发行包不变。

### v1.3.38（2026-12-23，Windows 版：GIF 导出 / 动态照片）

- **新增「GIF 导出（动态照片）…」**：位于「状态动画(批量)…」下方；只导出手机屏幕内容（像真机录屏，没有标题 / 状态标签 / 页脚文字），循环顺序：锁屏 → 上滑解锁（桌面）→ 下滑回锁 → 锁屏 → 全天候 → 回锁；2 MB 严格体积上限，超出时「分辨率优先」自适应（长边下限 240，仍超再降帧）。
- **Gifski 风格 GIF 编码器**：首帧 256 色（灰阶 / 彩色分开量化，Dock 图标不掉色），后续帧透明增量帧 + bbox 裁剪 + 逐帧小调色板（4–256 色自适应）+ 小码长 LZW + 精确帧时延；含透明索引残影修复（避免暗部被当透明而露出上一帧白色横条残影）。
- **实测**（iPhone 18 Pro / 17 Pro）：touka 245×532 / 61 帧 / 12.09 fps / 1.94 MB；juzo（18 Pro）272×591 / 1.95 MB；juzo（17 Pro）271×590 / 1.93 MB。
- **发行包**：本次发布 `WallpaperSimulator-v1.3.38-Windows-x64-fast.zip`（快速版）；单文件 exe 仍为 v1.3.31。

### v1.3.31（2026-12-20：Windows 版——修复复杂包播放卡顿与像素画放大发糊）

- **修复高分辨率 / 多动画包播放卡顿**：例如 3176×3176 的 `AnimalCrossingSeasons` 这类多图层包，旧版每帧重复计算全部图层；新版对平铺图层只渲染屏幕可见窗口（像素画最近邻采样），毛玻璃 / 锁屏 UI 合成改用 OpenCV 并缓存玻璃遮罩与底色 LUT，整屏 UI 图层按画布尺寸跨机型共享，静态图层 / 节点参数 / 本地矩阵 / 调色结果按状态缓存复用。本机打包版 7 机型网格状态动画中位帧间隔由约 52ms 降到约 32ms（约 31fps）。
- **修复小图 / 像素画放大播放发糊与比例异常**：进入放大预览时按当前机型实际显示高度自动标定播放分辨率（从约 480px 起逐档试探，只要单帧 ≤21ms 就继续提档），不再固定使用低分辨率预算。`SuperMarioBros`（390×844）放大播放纹理由约 510px 提升到约 2363px，像素边缘清晰、比例与原画一致，中位帧间隔约 23ms（约 43fps）。
- **兼容性说明**：本工具只针对已知 / 已验证的壁纸包文件结构做适配；**未知文件结构可能出现显示问题**（错位、比例不对、图层缺失、动画异常或黑屏等），遇到异常请附壁纸包信息反馈，不代表所有壁纸包都能 100% 还原。
- **发行包**：本版本仅发布 Windows 版（`WallpaperSimulator-v1.3.31-Windows-x64-fast.zip` 与 `WallpaperSimulator-v1.3.31-Windows-x64.exe`），macOS 版暂未同步。

### v1.3.15（2026-12-19：兼容网上新下载的 CAPlayground / PosterKit `.tendies` 包）

- **修复大图只显示中间一条横幅**：支持 CAML 图层静态 `transform` 里的 `scale(...)` 与状态里的 `transform.scale.xy`，像 iPhone_Duo 这类靠静态缩放铺满的壁纸现在能正常铺满全屏。
- **兼容 iPad 专属包与新版目录**：iPhone 包优先，找不到时自动回退 `~ipad` 包；画布尺寸改读 CAML 根层 bounds，不再被文件名/方形画布误导。
- **支持 CAPlayground 矢量与文字图层**：纯 `backgroundColor` 圆角形状、`CATextLayer` 文字会栅格化为内存素材（不落盘、不改用户包），PurpleShapes 这类没有位图素材的包不再灰屏。
- **补齐嵌套 sublayers 与坐标语义**：支持 `<contents type="CGImage" src=...>` 平铺写法、嵌套父层位移/旋转/缩放累积、`anchorPoint`、负 bounds origin、`geometryFlipped` 的 y 轴方向、`hidden` 状态；catvolleyball-lite 这类 iPad 包的猫、球、阴影位置正确显示。
- **旧包零回归**：用 5 个旧壁纸包逐像素对比，渲染结果与 v1.3.14 完全一致；CPU / GPU / 导出共用同一解析结果。
- **发行包更新**：Windows 单文件 / 快速版与 macOS arm64 包同步重建，更新 `SHA256SUMS.txt`。

### v1.3.14（2026-12-19：去掉 Dock / 搜索框 3D 凸起感，恢复平面薄层毛玻璃）

- **去掉立体效果**：对照参考绿幕图，Dock 与搜索胶囊本来只是“薄薄一层”平面毛玻璃；移除它们外侧的白色亮边（rim）和底部柔和投影，不再出现凸起/浮雕/3D 质感。
- **保留真模糊与自适应磨砂**：仍对背后画面做强高斯模糊（sigma 30）+ 提饱和 1.45，白底按背景亮度在约 6%–18% 之间自适应；Windows/macOS 的 CPU、GPU 着色器与导出视频同步。
- **发行包更新**：`WallpaperSimulator-v1.3.14-Windows-x64.exe`、`WallpaperSimulator-v1.3.14-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.14-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.13（2026-12-19：毛玻璃改为可见的真背景模糊 + 自适应白底）

- **真正做成“模糊”而不是降低透明度**：Dock、搜索胶囊继续对背后画面做双遍高斯模糊（CPU/GPU 同参数），sigma 从 v1.3.12 的 48 调到 30——强模糊仍把漫画线条化成柔和色块，但不会把整块背景平均成一片平灰，模糊层次肉眼可见。
- **白底改为随背景亮度自适应**：浅色区域约 18% 白色磨砂，深色区域自动降到约 6%，让背景的模糊明暗真正透出来，不再像一块灰色半透明塑料板；同时提饱和 1.45 增加 iOS vibrancy 质感。
- **三端同步**：Windows CPU、Windows GPU 着色器、macOS CPU、macOS GPU 直绘与导出视频全部使用同一套模糊与自适应材质参数；锁屏手电筒/相机保持深色玻璃底 + 白色图标。
- **发行包更新**：`WallpaperSimulator-v1.3.13-Windows-x64.exe`、`WallpaperSimulator-v1.3.13-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.13-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.12（2026-12-19：按真实 iOS 18 材质重做毛玻璃）

- **Dock / 搜索胶囊改为 iOS 18 浅色磨砂材质**：不再用黑色蒙层压暗，改为“强高斯模糊 → 提饱和 1.30 → 约 24% 白色半透明叠加”，深色壁纸上会像真机一样提亮成灰雾，浅色壁纸上保持自然的雾面玻璃感；同时补上很淡的玻璃亮边轮廓与原有柔和投影。
- **背景模糊强度提升到真机级别**：参考画面 884×1920 下的高斯模糊 sigma 从 10 提升到 48（约 22pt 级别），Dock、搜索胶囊与锁屏手电筒/相机按钮背后的漫画线条被压成柔和色雾；锁屏按钮继续保留深色玻璃底 + 白色图标，与真机锁屏一致。
- **三端渲染同步**：Windows CPU、Windows GPU 直绘着色器、macOS CPU、macOS GPU 直绘与导出视频全部使用同一套材质参数，预览与导出一致。
- **开源调研说明**：iOS 18 系统 Material 本身为 Apple 私有实现，无官方开源代码；本次参考了公开的 `CustomBlurKit`（iOS 18+ 磨砂玻璃参数）与 `react-native-parity-blur` 的 blur → 饱和度矩阵 → 半透明 overlay 管线，并比对真机 iOS 18 截图取色标定参数。
- **发行包更新**：`WallpaperSimulator-v1.3.12-Windows-x64.exe`、`WallpaperSimulator-v1.3.12-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.12-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.11（2026-12-19：毛玻璃 UI 更不透明 / 显示版本号）

- **UI 毛玻璃加深**：Dock、底部搜索胶囊、锁屏手电筒/相机按钮统一从约 33% 黑玻璃提高到约 51% 黑玻璃（GLASS_ALPHA 84 → 130），保留背景模糊与清晰图标层，浅色壁纸上不再显得过于透明；CPU 预览、GPU 着色器与导出视频同步生效。
- **新增版本号显示**：窗口标题栏与左侧标题旁显示 `v1.3.11`，点击版本号可弹出「版本信息」（软件名、版本号、平台）；Windows 与 macOS 同步。
- **发行包更新**：`WallpaperSimulator-v1.3.11-Windows-x64.exe`、`WallpaperSimulator-v1.3.11-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.11-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.10（2026-12-19：18 系统毛玻璃 / UI 原生清晰度 / 日期减细）

- **UI 原生分辨率重绘**：状态栏、运营商、电池图标、时间与日期等全部按目标像素分辨率直接绘制/缩放，不再“1× 逻辑尺寸绘制后再放大”，修复“中国广电”、电池、时间等文字边缘发糊的问题。
- **日期字重减细**：锁屏日期描边加粗从 0.055×字号降到 0.010×字号（1080p 下仅约 1px 极轻加粗，缩略图为 0px），不再像上一版那么粗。
- **iOS 18 风格毛玻璃**：Dock、底部搜索胶囊、锁屏手电筒/相机按钮拆分玻璃底 + 清晰图标两层，运行时对胶囊背后的真实画面做高斯模糊（轻微提饱和）再叠加 33% 深色玻璃；CPU 预览、GPU 直绘与导出视频全部支持。
- **发行包更新**：`WallpaperSimulator-v1.3.10-Windows-x64.exe`、`WallpaperSimulator-v1.3.10-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.10-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.9（2026-12-19：解锁动画按新参考重标 / 玻璃 UI 统一加深 / 日期加粗 / 修复点击放大）

- **解锁动画按新参考视频逐帧重标**：锁屏整层约 0.23s 快速上滑离屏，桌面状态栏约 0.217s 瞬时出现；底部搜索胶囊 + Dock 从 0.233s 起上滑，约 0.583s 归位并带约 7px 轻微过冲回落，解锁段总长 0.80s。
- **锁屏快捷键 / Dock / 搜索框统一深色玻璃**：三者统一为约 33% 黑色玻璃（alpha=84），锁屏手电筒与相机按钮加深，浅色壁纸上更清晰；Dock 胶囊圆角由全胶囊改为约 86px 并整体下移，四个无角标图标同步下移；搜索胶囊重画为深色玻璃底 + 清晰白色放大镜与“搜索”。
- **锁屏日期加粗**：日期文字加同色描边增粗，Windows / macOS 保持一致。
- **修复点击放大失效**：Windows 预览区命中测试改为接受 GL 子窗口，并补充极快点击兜底，单击机型卡片恢复放大预览；弹窗在前台时不抢触控的逻辑保持不变。
- **发行包更新**：`WallpaperSimulator-v1.3.9-Windows-x64.exe`、`WallpaperSimulator-v1.3.9-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.9-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.8（2026-12-19：Dock 无角标重抠 / 移除 Folia / 调整解锁节奏 / 恢复锁屏到全天候过渡）

- **Dock 按新绿幕图重新抠图**：四个图标按用户提供的绿幕截图重新抠出，消息图标去掉红色 260 角标，配色与边缘同步更新。
- **移除桌面 Folia**：按用户要求去掉桌面右上角的 Folia 图标、名称及其斜滑入动画，桌面只保留搜索胶囊与 Dock。
- **解锁节奏放慢**：锁屏 → 桌面整体从 0.88s 调整为 1.10s（放慢 1.25×，逐帧表按比例拉伸），锁屏整层上滑与 Dock/搜索胶囊上滑更协调。
- **恢复锁屏 ↔ 全天候过渡动画**：修复 GPU 渲染路径（软件内预览与直绘）在 Locked ↔ Sleep 阶段丢失壁纸/人物图层弹簧过渡的问题；CPU、GPU 与导出视频重新同步。
- **发行包更新**：`WallpaperSimulator-v1.3.8-Windows-x64.exe`、`WallpaperSimulator-v1.3.8-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.8-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.7（2026-12-19：按参考视频重写状态动画并替换真实桌面 UI）

- **按参考视频逐帧实测重写解锁/回锁运动**：不再使用上滑叠加透明度淡化，锁屏时钟/日期/状态栏/手电筒相机按钮/横条整层刚性上滑离屏（约 0.55s），桌面状态栏瞬时切换；底部搜索胶囊 + Dock 整组随后上滑入位（约 0.37s），Folia 图标与名称从右上角斜滑入并带 2px 轻微回弹；回锁时锁屏整层从屏顶刚性降落（约 0.75s），底部组快速下滑出屏，Folia 斜滑回右上角离场。
- **真实桌面 UI 素材**：Folia 图标与标签、搜索胶囊、Dock（电话 / Safari / 信息含 260 角标 / 音乐）直接从参考绿幕视频静止帧 chroma-key 抠出透明 PNG 并内嵌到程序，替换原先手绘图标，并按机型高度等比缩放、叠加柔和投影适配浅色漫画背景。
- **预览与导出同步**：Windows 与 macOS 的 CPU / GPU 预览、单机型导出与批量导出全部走同一套逐帧运动表，导出的状态动画与软件内预览一致。
- **发行包更新**：`WallpaperSimulator-v1.3.7-Windows-x64.exe`、`WallpaperSimulator-v1.3.7-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.7-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

### v1.3.6（2026-12-19：解锁动画并入状态动画并加速）

- **解锁动画并入「状态动画」**：状态帧栏只保留「三态 / 状态动画」；点击「状态动画」直接播放 锁屏 → 上滑解锁（锁屏时钟/日期/状态栏/手电筒相机按钮/横条上滑淡出，桌面状态栏/搜索胶囊/Folia 图标/Dock 滑入）→ 下滑回锁 → 全天候 → 回锁，不再需要单独切换「解锁动画」。
- **节奏整体加快**：一轮完整循环压缩到约 4.4s；解锁/回锁/息屏/回锁的弹簧过渡统一加速 1.75×（原本 0.8s 的解锁缩短到约 0.46s），各段停留时间同步缩短，上滑更干脆。
- **导出同步合并**：单机型导出与批量导出只保留「状态动画」一个入口，导出的 MP4 直接包含上滑解锁、桌面图标/Dock 与全天候全流程；Windows / macOS 两端一致。
- **修复**：没有显式 `stateTransitions` 的壁纸包现在也能直接播放/导出状态动画（自动复用默认弹簧时长）。

### v1.3.5（2026-12-19：新增上滑解锁动画）

- **新增「解锁动画」状态**：在状态帧栏的「三态 / 状态动画 / 解锁动画」中一键切换，循环演示真实 iPhone 上滑解锁过程——锁屏大时钟、日期、运营商、状态栏、手电筒 / 相机按钮与底部横条上滑淡出，桌面状态栏、搜索胶囊、Folia 图标与 Dock（含角标）由小变大淡入，随后回到锁屏；锁屏时钟同样位于人物图层下方，保留景深遮挡。
- **全入口支持**：软件内主预览、单机型放大预览、单机型导出与批量导出均支持解锁动画；支持当前 `.tendies` / `.tendiex` 壁纸包直接套用，状态栏自适应已选机型（灵动岛 / 刘海 / iPad）。
- **Windows / macOS 同步**：两端源码均已更新，并各自完成 CPU / GPU 渲染与 MP4 导出验证。
- **发行包更新**：`WallpaperSimulator-v1.3.5-Windows-x64.exe`、`WallpaperSimulator-v1.3.5-Windows-x64-fast.zip`、`WallpaperSimulator-v1.3.5-macOS-arm64.zip`，同步更新 `SHA256SUMS.txt`。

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
>
> 若要启用 v2.0.0 的原生 Core Animation 预览，请先按下一节运行 `bash src/mac/build_mac.command`（需要 Xcode Command Line Tools 的 `swiftc`，脚本会编译 `native_ca_preview` 与 `libnative_ca_embed.dylib` 并安装 numpy / opencv-python-headless / pillow-heif 等依赖）；直接运行源码且缺少原生库时会自动回退到 Python 预览，不影响其他功能。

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

脚本会检查带 tkinter 的 Python、安装依赖（`pillow pillow-heif numpy pyglet tkinterdnd2 pycryptodome pyinstaller av opencv-python-headless`），再用 `swiftc` 编译原生 Core Animation 助手 `native_ca_preview` 与嵌入库 `libnative_ca_embed.dylib`，随后用 PyInstaller 生成 `dist_mac/壁纸机型模拟器.app` 并执行 ad-hoc 签名。详细说明见 [`src/mac/使用说明_mac.txt`](src/mac/使用说明_mac.txt)。

**云端自动构建（不需要本地 Mac）**：仓库里的 [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml) 在 GitHub 托管的 Apple Silicon macOS 机器上执行与 `build_mac.command` 相同的依赖安装、Swift 编译（`native_ca_preview` / `libnative_ca_embed.dylib`）与 PyInstaller 参数，随后 ad-hoc 签名、跑一遍 `--selftest` 冒烟测试，再用 `ditto` 打成 ZIP 并附上 SHA256。触发方式：

- 推送到 `main` 且改动包含 `src/mac/**` 或该 workflow 文件（自动运行）；
- 在仓库 **Actions → Build macOS App → Run workflow** 手动触发；
- 推送 `v*` 标签：自动上传 `WallpaperSimulator-vX.Y.Z-macOS-arm64.zip` 到对应的 GitHub Release。

日常（非标签）构建的产物会上传到 Actions 的 Artifacts，并同步更新到 Releases 的预发布页 [`mac-latest`](https://github.com/fyc9613451220-hue/ios-wallpaper-simulator/releases/tag/mac-latest)（文件名固定为 `WallpaperSimulator-macOS-arm64.zip`，每次覆盖更新）；当 `src/mac/壁纸机型模拟器_mac.py` 的 `APP_VERSION` 为 `2.1.0` 时，工作流还会在 `main` 推送后自动创建/更新正式 Release `v2.1.0` 并上传 `WallpaperSimulator-v2.1.0-macOS-arm64.zip` 与 `SHA256SUMS.txt`。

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
        ├── native_ca_export.py      # 原生 Core Animation 场景导出（v2.0.0）
        ├── native_ca_preview.swift  # 原生预览 AppKit / QuartzCore 渲染引擎（嵌入库 + 独立助手）
        ├── build_mac.command
        └── 使用说明_mac.txt
```

> 编译好的 `.exe` / `.zip` 不提交进 Git 仓库，统一放在 GitHub Releases 发行页；本地打包时由上述脚本生成到 `dist/` 等输出目录。

## 说明与已知限制

- 模拟器仅用于预览壁纸裁切、锁屏叠加和动画效果，**不是真机截图**；锁屏 UI（时钟、状态栏、电池图标、灵动岛等）为近似绘制，机型和尺寸按公开资料整理，可能与实际设备存在细微差异。
- macOS 原生 Core Animation 预览与系统液态玻璃需要 Apple Silicon；Swift 原生预览引擎按构建机的 macOS SDK 编译，系统原生液态玻璃（`NSGlassEffectView`）仅在 macOS 26 及以上系统生效，较低系统自动回退到烘焙 UI。macOS 原生预览目前仅支持单机型、竖屏、v2 结构壁纸包，其他情况自动回退 Python 预览（功能不受影响）。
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
- [NumPy](https://numpy.org/) — BSD-3-Clause
- [OpenCV](https://opencv.org/)（opencv-python-headless）— Apache-2.0
- [pillow-heif](https://github.com/bigcat88/pillow_heif) — BSD-3-Clause
- macOS 原生预览使用系统自带 AppKit / QuartzCore / CoreImage / CoreText 框架（无额外第三方依赖）
- [PyInstaller](https://github.com/pyinstaller/pyinstaller) — GPL-2.0-or-later with bootloader exception

## 许可

本项目采用 [MIT License](LICENSE)。