# 壁纸机型模拟器 v2.0.0 · macOS 专属版

> **版本号说明**：`2.0.0` 是 **macOS 专属版本号**（本次更新了液态玻璃与原生显示）。Windows 版独立维护，当前仍为 `v1.3.31`，本次不涉及 Windows 变更。

## 本次更新

### 原生 Core Animation 预览
- 新增基于 AppKit / QuartzCore / CoreImage / CoreText 的原生渲染引擎：`libnative_ca_embed.dylib` 进程内嵌入主窗口，`native_ca_preview` 独立助手备用。
- 支持图层、遮罩、CoreImage 滤镜、3D 变换、`CAEmitterLayer` 粒子、`AVPlayerLayer` 视频、`CAGradientLayer` / `CAShapeLayer` / 文字图层。
- 支持 Locked / Unlock / Sleep / 状态动画 四种状态的原生场景导出与预览；仅在「单机型 + 竖屏 + v2 结构壁纸包」时自动启用，其余情况回退 Python 预览。

### 系统原生液态玻璃（macOS 26+）
- 锁屏时钟、手电筒 / 相机按钮、桌面 Dock、搜索胶囊与下拉锁屏整页玻璃卡片改用系统原生 `NSGlassEffectView(.clear)`，带高光与棱镜光边缘。
- 支持玻璃卡片 / 时钟随动、Dock 与搜索胶囊按真机录屏实测节奏（底边 ≥46% 屏高起滑、t^1.85 加速滑出 0.20H、(1-t)^1.6 淡出、约 0.14s）下滑退出。
- 系统不支持 `NSGlassEffectView` 时自动回退到烘焙 UI 素材。

### iPad 原生预览适配
- 修复 iPad（无锁屏手电筒 / 相机按钮）在原生导出时被强制要求锁屏按钮素材而报「缺少分层锁屏 UI 素材」、无法进入原生预览的问题。
- iPad 的 Locked / Unlock / Sleep / 状态动画 四种状态均可进入原生预览；玻璃时钟 / Dock / 搜索胶囊 / 下拉玻璃卡片与 Python 预览同源，不显示灵动岛与锁屏按钮。
- iPhone SE 等无底部横条机型的判断一并修正。

### 其他修复
- 锁屏下滑 / 回锁时的玻璃卡片与小白条过渡、时间图层与灵动岛层级、玻璃时钟亮度与高光、iPhone 锁屏日期无阴影、Dock 圆角等多项视觉与动效调校。
- 原生导出缓存键升级到 v34，避免复用旧版缓存场景。

## 安装
- 下载 `WallpaperSimulator-v2.0.0-macOS-arm64.zip`，解压后把「壁纸机型模拟器.app」拖进「应用程序」。
- 仅支持 Apple Silicon（M1 / M2 / M3 / M4 等 arm64）Mac；ad-hoc 本地签名、未做 Apple 公证，首次打开请右键 → 打开 → 仍要打开；如提示「已损坏，无法打开」：

```bash
xattr -dr com.apple.quarantine "/Applications/壁纸机型模拟器.app"
```

## 校验
- 发行页附 `SHA256SUMS-macOS.txt`，与 zip 同目录，下载后可用 `shasum -a 256 -c SHA256SUMS-macOS.txt` 核对。

## 已知限制
- macOS 原生预览目前仅支持单机型、竖屏、v2 结构壁纸包；多机型 / 横屏 / 放大预览 / 旧版结构包自动回退 Python 预览。
- 未知的自定义 `.tendies` 文件结构仍可能出现显示差异，不代表所有壁纸包都能 100% 还原。
- 原生 Core Animation 预览与液态玻璃需要 Apple Silicon；系统原生液态玻璃仅在 macOS 26 及以上生效，较低系统自动回退烘焙 UI。