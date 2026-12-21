// native_ca_preview.swift
// 壁纸机型模拟器 · Mac 原生 Core Animation 预览渲染器
// 以无边框覆盖窗口嵌入主模拟器右侧预览区，图层由 Core Animation 在 GPU 上直接合成。
// 协议：stdin 逐行 JSON（show/frame/play/pause/hide/quit），由 Wallpaper Simulator 主进程驱动。
import AppKit
import QuartzCore
import CoreText
import CoreImage
import Darwin

struct SceneFile: Decodable {
    let version: Int?
    let W: Double
    let H: Double
    let period: Double?
    let fps: Double?
    let frames: Int?
    let corner_radius: Double?
    let ui: String?
    let dim: Double?
    let layers: [SceneLayer]
    let glass: [GlassItem]?
}

// v1.3.42: macOS 26+ 液态玻璃覆盖元素（锁屏时钟 / 手电筒相机按钮 / 桌面 Dock）。
// 坐标与尺寸都在场景设备像素坐标（左上原点）里；samples 是相对场景宽高的偏移与透明度关键帧。
struct GlassItem: Decodable {
    let id: String?
    let kind: String
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let r: Double?
    let asset: String
    let rim: String?
    let style: String?
    let samples: [GlassSample]?
}

struct GlassSample: Decodable {
    let dx: Double
    let dy: Double
    let op: Double
}

struct SceneLayer: Decodable {
    let meta: LayerMeta
    let samples: [LayerSample]
}

struct LayerMeta: Decodable {
    let name: String?
    let asset: String?
    let mask: String?
    let blend: String?
    let filters: [LayerFilter]?
    let kind: String?
    let ui: Bool?
    let maskAnim: Bool?
    let maskFilters: [LayerFilter]?
    let maskSamples: [LayerSample]?
    let emitter: EmitterMeta?
    let video: VideoMeta?
    let flipX: Bool?
}

struct VideoMeta: Decodable {
    let frames: [String]
    let fps: Double?
    let count: Int?
    let autoRev: Bool?
    let speed: Double?
    let timeOffset: Double?
    let duration: Double?
}

struct EmitterMeta: Decodable {
    let position: [Double]?
    let size: [Double]?
    let shape: String?
    let mode: String?
    let render: String?
    let birthRate: Double?
    let lifetime: Double?
    let velocity: Double?
    let spin: Double?
    let scale: Double?
    let preRoll: Double?
    let cells: [EmitterCellMeta]?
}

struct EmitterCellMeta: Decodable {
    let asset: String
    let contentsScale: Double?
    let birthRate: Double?
    let lifetime: Double?
    let lifetimeRange: Double?
    let velocity: Double?
    let velocityRange: Double?
    let emissionRange: Double?
    let emissionLongitude: Double?
    let emissionLatitude: Double?
    let spin: Double?
    let spinRange: Double?
    let scale: Double?
    let scaleRange: Double?
    let scaleSpeed: Double?
    let alphaRange: Double?
    let alphaSpeed: Double?
    let xAcceleration: Double?
    let yAcceleration: Double?
    let zAcceleration: Double?
    let color: [Double]?
    let redRange: Double?
    let greenRange: Double?
    let blueRange: Double?
    let redSpeed: Double?
    let greenSpeed: Double?
    let blueSpeed: Double?
    let enabled: Bool?
}

struct LayerFilter: Decodable {
    let type: String
    let radius: Double?
    let matrix: [Double]?
}

struct LayerSample: Decodable {
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let rot: Double
    let op: Double
    let color: [Double]?
}

func logLine(_ s: String) {
    let line = "[native_ca] " + s + "\n"
    if let d = line.data(using: .utf8) { FileHandle.standardError.write(d) }
}

func emitterShapeFrom(_ s: String?) -> CAEmitterLayerEmitterShape {
    switch (s ?? "").lowercased() {
    case "line": return .line
    case "rectangle", "rect": return .rectangle
    case "circle": return .circle
    case "cuboid": return .cuboid
    case "sphere": return .sphere
    default: return .point
    }
}

func emitterModeFrom(_ s: String?) -> CAEmitterLayerEmitterMode {
    switch (s ?? "").lowercased() {
    case "points": return .points
    case "outline": return .outline
    case "surface": return .surface
    default: return .volume
    }
}

func emitterRenderFrom(_ s: String?) -> CAEmitterLayerRenderMode {
    switch (s ?? "").lowercased() {
    case "additive": return .additive
    case "oldestfirst": return .oldestFirst
    case "oldestlast": return .oldestLast
    case "backtofront": return .backToFront
    default: return .unordered
    }
}

func loadCGImage(_ path: String) -> CGImage? {
    guard let img = NSImage(contentsOfFile: path) else { return nil }
    var rect = NSRect(origin: .zero, size: img.size)
    return img.cgImage(forProposedRect: &rect, context: nil, hints: nil)
}

func ciBlendFilterName(_ blend: String?) -> String? {
    guard let b = blend?.lowercased(), !b.isEmpty else { return nil }
    if b.contains("overlay") { return "CIOverlayBlendMode" }
    if b.contains("softlight") { return "CISoftLightBlendMode" }
    if b.contains("screen") { return "CIScreenBlendMode" }
    if b.contains("multiply") { return "CIMultiplyBlendMode" }
    if b.contains("lighten") { return "CILightenBlendMode" }
    if b.contains("colordodge") { return "CIColorDodgeBlendMode" }
    if b.contains("darken") { return "CIDarkenBlendMode" }
    if b.contains("pluslighter") || b.contains("addition") || b == "plusl" { return "CIAdditionCompositing" }
    return nil
}

func makeCIFilters(_ filters: [LayerFilter]?) -> [CIFilter] {
    var out: [CIFilter] = []
    for f in filters ?? [] {
        let t = f.type.lowercased()
        if t == "gaussianblur", let r = f.radius, r > 0.01 {
            if let fl = CIFilter(name: "CIGaussianBlur") {
                // CALayer contentsScale = 2，CA 滤镜半径按 backing 像素计，这里换算回半分辨率观感
                fl.setValue(NSNumber(value: r * 0.5), forKey: kCIInputRadiusKey)
                out.append(fl)
            }
        } else if t == "colormatrix", let m = f.matrix, m.count == 20 {
            if let fl = CIFilter(name: "CIColorMatrix") {
                fl.setValue(CIVector(x: m[0], y: m[1], z: m[2], w: m[3]), forKey: "inputRVector")
                fl.setValue(CIVector(x: m[5], y: m[6], z: m[7], w: m[8]), forKey: "inputGVector")
                fl.setValue(CIVector(x: m[10], y: m[11], z: m[12], w: m[13]), forKey: "inputBVector")
                fl.setValue(CIVector(x: m[15], y: m[16], z: m[17], w: m[18]), forKey: "inputAVector")
                fl.setValue(CIVector(x: m[4], y: m[9], z: m[14], w: m[19]), forKey: "inputBiasVector")
                out.append(fl)
            }
        }
    }
    return out
}

func samplesDiffer(_ s: [LayerSample]) -> Bool {
    guard s.count > 1, let a = s.first else { return false }
    for b in s.dropFirst() {
        if abs(a.x - b.x) > 0.02 || abs(a.y - b.y) > 0.02 ||
            abs(a.w - b.w) > 0.02 || abs(a.h - b.h) > 0.02 ||
            abs(a.rot - b.rot) > 0.0002 || abs(a.op - b.op) > 0.002 {
            return true
        }
    }
    return false
}

func makeSampleTimes(_ n: Int) -> [NSNumber] {
    return (0..<n).map { NSNumber(value: Double($0) / Double(max(1, n - 1))) }
}

func addSampleAnimations(to layer: CALayer, samples: [LayerSample], period: Double, H: CGFloat) {
    guard period > 0.01, samples.count > 1, samplesDiffer(samples) else { return }
    let n = samples.count
    let d = max(0.01, period)
    let times = makeSampleTimes(n)
    let linear = CAMediaTimingFunction(name: .linear)
    let tfs: [CAMediaTimingFunction] = Array(repeating: linear, count: max(0, n - 1))

    let posVals: [NSValue] = samples.map { v in
        NSValue(point: CGPoint(x: CGFloat(v.x), y: H - CGFloat(v.y)))
    }
    let pa = CAKeyframeAnimation(keyPath: "position")
    pa.values = posVals; pa.keyTimes = times; pa.timingFunctions = tfs
    pa.duration = d; pa.repeatCount = .infinity; pa.isRemovedOnCompletion = false
    pa.beginTime = 1e-9
    layer.add(pa, forKey: "native_pos")

    let bVals: [NSValue] = samples.map { v in
        NSValue(rect: CGRect(x: 0, y: 0, width: CGFloat(max(0.01, v.w)), height: CGFloat(max(0.01, v.h))))
    }
    let ba = CAKeyframeAnimation(keyPath: "bounds")
    ba.values = bVals; ba.keyTimes = times; ba.timingFunctions = tfs
    ba.duration = d; ba.repeatCount = .infinity; ba.isRemovedOnCompletion = false
    ba.beginTime = 1e-9
    layer.add(ba, forKey: "native_bounds")

    let rVals: [NSNumber] = samples.map { v in NSNumber(value: Double(v.rot)) }
    let ra = CAKeyframeAnimation(keyPath: "transform.rotation.z")
    ra.values = rVals; ra.keyTimes = times; ra.timingFunctions = tfs
    ra.duration = d; ra.repeatCount = .infinity; ra.isRemovedOnCompletion = false
    ra.beginTime = 1e-9
    layer.add(ra, forKey: "native_rot")

    let oVals: [NSNumber] = samples.map { v in NSNumber(value: Double(v.op)) }
    let oa = CAKeyframeAnimation(keyPath: "opacity")
    oa.values = oVals; oa.keyTimes = times; oa.timingFunctions = tfs
    oa.duration = d; oa.repeatCount = .infinity; oa.isRemovedOnCompletion = false
    oa.beginTime = 1e-9
    layer.add(oa, forKey: "native_opacity")
}

func makeCGColor(_ c: [Double]?, fallback: CGColor) -> CGColor {
    guard let c = c, c.count >= 3 else { return fallback }
    let cs = CGColorSpaceCreateDeviceRGB()
    let a = c.count > 3 ? c[3] : 1.0
    let comps: [CGFloat] = [CGFloat(max(0.0, min(1.0, c[0]))),
                            CGFloat(max(0.0, min(1.0, c[1]))),
                            CGFloat(max(0.0, min(1.0, c[2]))),
                            CGFloat(max(0.0, min(1.0, a)))]
    return CGColor(colorSpace: cs, components: comps) ?? fallback
}

func addColorAnimation(to layer: CALayer, samples: [LayerSample], period: Double, fallback: CGColor) {
    guard period > 0.01, samples.count > 1 else { return }
    let cols = samples.map { makeCGColor($0.color, fallback: fallback) }
    var differs = false
    if let a = samples.first?.color, let b = samples.last?.color, a.count >= 3, b.count >= 3 {
        for i in 0..<3 { if abs(a[i] - b[i]) > 0.001 { differs = true; break } }
    }
    if !differs {
        if let a = samples.first?.color {
            for s in samples.dropFirst() {
                guard let b = s.color, b.count >= 3 else { continue }
                for i in 0..<3 { if abs(a[i] - b[i]) > 0.001 { differs = true; break } }
                if differs { break }
            }
        }
    }
    guard differs else { return }
    let n = samples.count
    let times = makeSampleTimes(n)
    let linear = CAMediaTimingFunction(name: .linear)
    let tfs: [CAMediaTimingFunction] = Array(repeating: linear, count: max(0, n - 1))
    let ca = CAKeyframeAnimation(keyPath: "backgroundColor")
    ca.values = cols; ca.keyTimes = times; ca.timingFunctions = tfs
    ca.duration = max(0.01, period); ca.repeatCount = .infinity; ca.isRemovedOnCompletion = false
    ca.beginTime = 1e-9
    layer.add(ca, forKey: "native_bgcolor")
}

final class NativeCanvasView: NSView {
    // v1.3.37: 高清静态卡片覆盖模式（三态/多机型静止网格）下画布要透明，露出下层的 Tk 文字与卡片边框
    var transparentBg = false {
        didSet { needsDisplay = true }
    }
    override var isOpaque: Bool { !transparentBg }
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        if transparentBg {
            layer?.backgroundColor = NSColor.clear.cgColor
        } else {
            layer?.backgroundColor = NSColor(calibratedRed: 0x12 / 255.0,
                                             green: 0x14 / 255.0,
                                             blue: 0x1a / 255.0, alpha: 1).cgColor
        }
    }
    // v1.3.36: 嵌入主窗口后点击要透传给 Tk 画布（与原浮窗 ignoresMouseEvents 行为一致）
    override func hitTest(_ point: NSPoint) -> NSView? { return nil }
}

final class VideoLayerState {
    let layer: CALayer
    let paths: [String]
    let fps: Double
    let autoRev: Bool
    let speed: Double
    let timeOffset: Double
    var lastIndex: Int = -1

    init(layer: CALayer, paths: [String], fps: Double, autoRev: Bool, speed: Double, timeOffset: Double) {
        self.layer = layer
        self.paths = paths
        self.fps = max(0.1, fps)
        self.autoRev = autoRev
        self.speed = speed
        self.timeOffset = timeOffset
    }
}

final class PreviewController: NSObject {
    // v1.3.36: 支持两种模式——独立浮窗（旧 helper 进程）与嵌入主窗口（进程内 dylib，视图挂进 Tk 窗口）
    var window: NSWindow?
    // v1.3.35: 换场景时整块画布视图会重建（见 rebuildCanvasForNewScene），所以这里改为 var
    var view: NativeCanvasView
    let parentPID: pid_t
    let embedded: Bool
    weak var hostWindow: NSWindow?
    var lastContentRect: NSRect = .zero

    var scene: SceneFile?
    var scenePath: String = ""
    var sceneDir: String = ""
    var videoLayers: [VideoLayerState] = []
    var videoTimer: Timer?
    var deviceRoot: CALayer?
    var uiLayer: CALayer?
    var uiLayers: [CALayer] = []
    var uiLayerMap: [String: CALayer] = [:]
    var dimLayer: CALayer?
    // v1.3.42: 液态玻璃覆盖视图（NSGlassEffectView，macOS 26+）
    struct GlassOverlay {
        let item: GlassItem
        let view: NSView          // v1.3.47: 容器视图；位置/透明度交给 Core Animation 关键帧，与 CA 图层同帧
        var glassView: NSView?    // 真正的 NSGlassEffectView（填满容器）
        var maskLayer: CALayer?
    }
    var glassOverlays: [GlassOverlay] = []
    // v1.3.51: 玻璃覆盖层的裁剪容器——与手机屏幕同尺寸/同圆角，避免解锁/回锁时时钟、按钮等
    // AppKit 玻璃视图滑出屏幕圆角之外（显示到手机外面、压到标题文字上）。
    var glassClipView: NSView?
    // v1.3.52: 灵动岛覆盖层（叠在玻璃层之上，保证时钟/按钮滑过灵动岛时是从黑岛下面穿过）
    var glassIslandView: NSImageView?
    var glassTimer: Timer?
    var glassLink: CADisplayLink?
    var lastGlassLog: CFTimeInterval = 0
    var titleLayer: CATextLayer
    var specLayer: CATextLayer
    var footerLayer: CATextLayer
    var badgeLayer: CATextLayer

    var shouldShow = false
    var appActive = true
    var playing = false
    var currentTime: Double = 0
    var showUI = true
    var titleText = "原生 Core Animation"
    var specText = ""

    // v1.3.37: 高清静态卡片覆盖模式——Python 把 2× 分辨率渲染好的三态/多机型静态帧路径与位置发过来，
    // 这里用 1:1 像素的 CALayer 直接贴到主窗口（Tk 的 PhotoImage 在 Retina 上只能 1 图素=1pt 最近邻放大 2×，会发虚）。
    struct StaticImageItem {
        let path: String
        let x: Double      // Tk 全局屏幕坐标（左上原点，单位 pt）
        let yTop: Double
        let w: Double
        let h: Double
    }
    var imageItems: [StaticImageItem] = []
    var imageLayers: [CALayer] = []
    var imagesMode = false

    init(parentPID: pid_t, embedded: Bool = false) {
        self.parentPID = parentPID
        self.embedded = embedded
        if !embedded {
            let bg = NSColor(calibratedRed: 0x12 / 255.0, green: 0x14 / 255.0, blue: 0x1a / 255.0, alpha: 1)
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 640, height: 720),
                             styleMask: [.borderless], backing: .buffered, defer: false)
            w.isOpaque = true
            w.backgroundColor = bg
            w.hasShadow = false
            w.level = .floating
            w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            w.ignoresMouseEvents = true
            w.isMovable = false
            w.isReleasedWhenClosed = false
            w.hidesOnDeactivate = false
            window = w
            view = PreviewController.makeCanvasView(frame: NSRect(x: 0, y: 0, width: 640, height: 720))
            w.contentView = view
        } else {
            // v1.3.36 嵌入模式：不建任何窗口，等主模拟器发 show/frame 时再把子视图挂进 Tk 主窗口的 contentView
            window = nil
            view = PreviewController.makeCanvasView(frame: NSRect(x: 0, y: 0, width: 640, height: 720))
            view.isHidden = true
        }

        titleLayer = CATextLayer()
        specLayer = CATextLayer()
        footerLayer = CATextLayer()
        badgeLayer = CATextLayer()
        super.init()
        for l in [titleLayer, specLayer, footerLayer, badgeLayer] {
            l.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
            l.alignmentMode = .center
            l.truncationMode = .end
            view.layer?.addSublayer(l)
        }
        titleLayer.fontSize = 15
        titleLayer.font = CTFontCreateWithName("PingFangTC-Semibold" as CFString, 15, nil)
        titleLayer.foregroundColor = NSColor(calibratedRed: 0xe8 / 255.0, green: 0xeb / 255.0, blue: 0xf2 / 255.0, alpha: 1).cgColor
        specLayer.fontSize = 11
        specLayer.font = CTFontCreateWithName("PingFangTC-Regular" as CFString, 11, nil)
        specLayer.foregroundColor = NSColor(calibratedRed: 0x7f / 255.0, green: 0xc7 / 255.0, blue: 0x9a / 255.0, alpha: 1).cgColor
        footerLayer.fontSize = 10.5
        footerLayer.font = CTFontCreateWithName("PingFangTC-Regular" as CFString, 10.5, nil)
        footerLayer.foregroundColor = NSColor(calibratedRed: 0x98 / 255.0, green: 0xa1 / 255.0, blue: 0xb3 / 255.0, alpha: 1).cgColor
        footerLayer.string = "Core Animation 原生合成 · 播放与状态由左侧面板控制"

        if !embedded {
            // v1.3.35: NSWorkspace 的激活通知只会发到 NSWorkspace.shared.notificationCenter，
            // 之前挂在 NotificationCenter.default 上永远收不到 —— 助手启动时若模拟器正好在前台，
            // appActive 就一直是 true，预览浮窗会永远压在其他应用（如豆包）窗口上面。
            NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(onActivate(_:)),
                                                              name: NSWorkspace.didActivateApplicationNotification, object: nil)
            appActive = (NSWorkspace.shared.frontmostApplication?.processIdentifier == parentPID) || parentPID == 0
            layoutOverlay()
            if parentPID > 0 {
                // 主模拟器异常退出时自动收尾，避免桌面上残留浮窗/孤儿进程；
                // v1.3.35: 顺便每秒兜底校对一次前台应用，防止通知漏收时浮窗又压到别的应用上。
                Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in
                    guard let self = self else { return }
                    if kill(self.parentPID, 0) != 0 {
                        self.controllerExit()
                        return
                    }
                    let frontNow = NSWorkspace.shared.frontmostApplication?.processIdentifier
                    if frontNow == getpid() {
                        // 系统把激活状态转给了助手自己（见 onActivate 注释），交还给主模拟器
                        self.yieldBackToParent()
                    }
                    let activeNow = (frontNow == self.parentPID || frontNow == getpid())
                    if activeNow != self.appActive {
                        self.appActive = activeNow
                        self.syncVisibility()
                    }
                }
            }
        }
    }

    static func makeCanvasView(frame: NSRect) -> NativeCanvasView {
        let bg = NSColor(calibratedRed: 0x12 / 255.0, green: 0x14 / 255.0, blue: 0x1a / 255.0, alpha: 1)
        let v = NativeCanvasView(frame: frame)
        v.wantsLayer = true
        // v1.3.34: 启用 Core Image 图层滤镜（若关闭，多层 compositingFilter + mask 时
        // Core Animation 会把遮罩渲染成硬边/丢渐变，LilUzi 的底部模糊层就会出现横带）。
        v.layerUsesCoreImageFilters = true
        v.layer?.backgroundColor = bg.cgColor
        v.layer?.masksToBounds = true
        v.autoresizingMask = [.width, .height]
        return v
    }

    /// v1.3.35: 在已经上屏的旧图层树里直接删掉 root、再挂一个新 root（或者清空旧 root 的子层重建）时，
    /// macOS 的 Core Animation 会把新场景当成静态快照，动画时间轴完全不推进 ——
    /// 实测先看 Locked 再切「状态动画」/切状态后画面就一直卡在第一帧（Python 侧显示 5.3s 循环在播放）。
    /// 换场景时重建整块画布视图（拿到全新的 backing layer），新场景的动画才能正常跑起来。
    func rebuildCanvasForNewScene() {
        removeGlassOverlays()
        let frame = view.frame
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("rebuildCanvas frame=\(frame) superview=\(view.superview != nil)")
        }
        let nv = PreviewController.makeCanvasView(frame: frame)
        if embedded {
            if let sv = view.superview {
                sv.addSubview(nv, positioned: .above, relativeTo: view)
            }
        } else {
            let b = window?.contentView?.bounds ?? view.bounds
            nv.frame = b
            window?.contentView = nv
        }
        view.removeFromSuperview()
        view = nv
        let cs = nv.window?.backingScaleFactor ?? NSScreen.main?.backingScaleFactor ?? 2.0
        for l in [titleLayer, specLayer, footerLayer, badgeLayer] {
            l.contentsScale = cs
            nv.layer?.addSublayer(l)
        }
        deviceRoot = nil
        uiLayer = nil
        uiLayers = []
        dimLayer = nil
    }

    func controllerExit() {
        shouldShow = false
        removeGlassOverlays()
        if embedded {
            clearImageLayers()
            imagesMode = false
            view.isHidden = true
            view.removeFromSuperview()
            deviceRoot?.removeFromSuperlayer()
            deviceRoot = nil
            hostWindow = nil
            return
        }
        window?.orderOut(nil)
        NSApp.terminate(nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { Darwin.exit(0) }
    }

    // MARK: - v1.3.37 高清静态卡片覆盖层

    func clearImageLayers() {
        for l in imageLayers { l.removeFromSuperlayer() }
        imageLayers = []
        imageItems = []
    }

    /// 退出高清静态覆盖模式，恢复原生 CA 场景画布（透明底 / 隐藏的场景层 / 标题层全部还原）。
    func exitImagesMode() {
        if !imagesMode { return }
        removeGlassOverlays()
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("exitImagesMode root=\(deviceRoot != nil) super=\(deviceRoot?.superlayer != nil) viewLayerSub=\(view.layer?.sublayers?.count ?? -1)")
        }
        imagesMode = false
        clearImageLayers()
        view.transparentBg = false
        let bg = NSColor(calibratedRed: 0x12 / 255.0, green: 0x14 / 255.0, blue: 0x1a / 255.0, alpha: 1)
        view.layer?.backgroundColor = bg.cgColor
        view.needsDisplay = true
        // 覆盖模式用的画布是重建过的空画布（旧 deviceRoot 已丢弃）；清空 scenePath，
        // 让紧接着的 show 命令必然重新 loadScene 建出全新的 deviceRoot（否则会停在空画布）
        scenePath = ""
        deviceRoot?.isHidden = false
        for l in [titleLayer, specLayer, footerLayer, badgeLayer] { l.isHidden = false }
        layoutOverlay()
    }

    func showImages(_ arr: [[String: Any]], frame: [String: Any]?) {
        removeGlassOverlays()
        if let f = frame,
           let x = f["x"] as? Double, let y = f["y"] as? Double,
           let w = f["w"] as? Double, let h = f["h"] as? Double {
            updateFrame(x: x, yTop: y, w: w, h: h,
                        rx: f["rx"] as? Double, ry: f["ry"] as? Double,
                        rw: f["rw"] as? Double, rh: f["rh"] as? Double)
        }
        if !imagesMode {
            // 进入覆盖模式：换一块全新的画布视图（旧 deviceRoot 图层树整个丢弃）。
            // 原因：直接对 deviceRoot 设 isHidden=true 在带图层动画的树上不可靠（实测仍会透出单机画面），
            // 而 rebuild 后的全新 backing layer 实测干净、无残影。
            rebuildCanvasForNewScene()
        }
        imagesMode = true
        deviceRoot?.isHidden = true
        // 透明画布：图片层只盖住手机矩形，底下 Tk 画的机型名/规格/列标题仍可见
        view.transparentBg = true
        view.layer?.backgroundColor = NSColor.clear.cgColor
        view.needsDisplay = true
        deviceRoot?.isHidden = true
        for l in [titleLayer, specLayer, footerLayer, badgeLayer] { l.isHidden = true }
        clearImageLayers()
        let cs = hostWindow?.backingScaleFactor ?? view.window?.backingScaleFactor
            ?? NSScreen.main?.backingScaleFactor ?? 2.0
        for it in arr {
            guard let p = it["path"] as? String,
                  let x = it["x"] as? Double, let y = it["y"] as? Double,
                  let w = it["w"] as? Double, let h = it["h"] as? Double else { continue }
            guard let cg = loadCGImage(p) else { continue }
            let l = CALayer()
            l.anchorPoint = .zero
            l.contents = cg
            l.contentsGravity = .resize
            l.contentsScale = cs
            l.minificationFilter = .linear
            l.magnificationFilter = .linear
            l.frame = CGRect(x: 0, y: 0, width: 1, height: 1)
            view.layer?.addSublayer(l)
            imageLayers.append(l)
            imageItems.append(StaticImageItem(path: p, x: x, yTop: y, w: w, h: h))
        }
        layoutImageLayers()
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("showImages n=\(imageItems.count) viewFrame=\(view.frame) viewBounds=\(view.bounds) hostWin=\(hostWindow != nil) items=\(imageItems.map { "(\($0.x),\($0.yTop),\($0.w),\($0.h))" })")
        }
    }

    func layoutImageLayers() {
        guard imagesMode, let win = hostWindow else { return }
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("layoutImageLayers deviceRootHidden=\(deviceRoot?.isHidden as Any) superlayerChildren=\(view.layer?.sublayers?.count ?? -1) rootSuper=\(deviceRoot?.superlayer != nil) inTree=\(deviceRoot?.superlayer === view.layer)")
            for (i, sl) in (view.layer?.sublayers ?? []).enumerated() {
                logLine("  sub[\(i)] class=\(type(of: sl)) hidden=\(sl.isHidden) frame=\(sl.frame) bounds=\(sl.bounds) subcount=\(sl.sublayers?.count ?? 0) z=\(sl.zPosition) isDeviceRoot=\(sl === deviceRoot)")
            }
        }
        let sh = NSScreen.screens.first?.frame.height ?? 0
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for (i, it) in imageItems.enumerated() where i < imageLayers.count {
            let scr = NSPoint(x: it.x, y: sh - it.yTop)
            let wp = win.convertPoint(fromScreen: scr)
            let vp = view.convert(wp, from: nil)
            imageLayers[i].frame = CGRect(x: vp.x, y: vp.y - it.h,
                                          width: max(1, it.w), height: max(1, it.h))
            if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
                logLine("layer i=\(i) vp=\(vp) frame=\(imageLayers[i].frame) contents=\(imageLayers[i].contents != nil) cs=\(imageLayers[i].contentsScale)")
            }
        }
        CATransaction.commit()
    }

    deinit {
        videoTimer?.invalidate()
        glassTimer?.invalidate()
        glassLink?.invalidate()
        NSWorkspace.shared.notificationCenter.removeObserver(self)
        NotificationCenter.default.removeObserver(self)
    }

    @objc func onActivate(_ note: Notification) {
        let pid = (note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication)?.processIdentifier
            ?? NSWorkspace.shared.frontmostApplication?.processIdentifier
        if pid == getpid() {
            // v1.3.35: 主模拟器在前台时，助手作为它的子进程，窗口 orderFrontRegardless 上屏后
            // 系统会把"前台 App"连带转给助手自己（lsappinfo front 变成 native_ca_preview）。
            // 此时不能当成"模拟器不在前台"去隐藏浮窗，而是立刻把激活交还给主模拟器。
            yieldBackToParent()
            DispatchQueue.main.async { [weak self] in
                guard let self = self else { return }
                self.appActive = true
                self.syncVisibility()
            }
            return
        }
        let active = (pid == parentPID) || parentPID == 0
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.appActive = active
            self.syncVisibility()
        }
    }

    func yieldBackToParent() {
        guard parentPID > 0, let papp = NSRunningApplication(processIdentifier: parentPID) else { return }
        if #available(macOS 14.0, *) {
            NSApp.yieldActivation(to: papp)
        }
        papp.activate(options: [.activateIgnoringOtherApps])
    }

    func syncVisibility() {
        if embedded {
            // v1.3.36 嵌入模式：只是主窗口里的一个子视图，跟随主窗口层级/拖动/调度中心动画，不再有置顶/抢激活/闪现问题
            if shouldShow {
                if view.superview == nil { ensureAttached() }
                view.isHidden = false
            } else {
                view.isHidden = true
            }
            return
        }
        if shouldShow && appActive {
            // 已经可见时不再重复 orderFrontRegardless，避免每次激活都触发一次"被系统连带激活→交还"
            if window?.isVisible != true {
                window?.orderFrontRegardless()
            }
        } else {
            window?.orderOut(nil)
        }
    }

    // MARK: - v1.3.36 嵌入主窗口辅助

    /// 在主应用的窗口列表里找出 Tk 主窗口：按 Python 传来的根窗口屏幕矩形（左上原点）匹配 contentView 的屏幕区域。
    func findHostWindow(expected: NSRect) -> NSWindow? {
        var best: NSWindow? = nil
        var bestScore = CGFloat.greatestFiniteMagnitude
        for w in NSApp.windows {
            guard w.isVisible, let cv = w.contentView, cv.bounds.width > 50, cv.bounds.height > 50 else { continue }
            if w === window { continue }
            let rInWin = cv.convert(cv.bounds, to: nil)
            let rScr = w.convertToScreen(rInWin)
            let d = abs(rScr.minX - expected.minX) + abs(rScr.minY - expected.minY)
                + abs(rScr.width - expected.width) + abs(rScr.height - expected.height)
            let cn = String(cString: object_getClassName(cv))
            let bonus: CGFloat = cn.contains("TK") ? -3.0 : 0.0
            let score = d + bonus
            if score < bestScore { bestScore = score; best = w }
        }
        if let b = best, bestScore < 40 { return b }
        return bestScore < 400 ? best : nil
    }

    func ensureAttached() {
        if view.superview != nil { return }
        if hostWindow == nil || hostWindow?.contentView == nil {
            let exp = lastContentRect
            if exp.width > 1 { hostWindow = findHostWindow(expected: exp) }
        }
        guard let cv = hostWindow?.contentView else { return }
        cv.addSubview(view)
    }

    func updateFrame(x: Double, yTop: Double, w: Double, h: Double,
                     rx: Double? = nil, ry: Double? = nil, rw: Double? = nil, rh: Double? = nil) {
        // Python 传来的是 Tk 全局坐标（主屏左上角为原点）；NSWindow 用左下角为原点
        let sh = NSScreen.screens.first?.frame.height ?? 0
        if embedded {
            let expRoot = NSRect(x: rx ?? x, y: sh - (ry ?? yTop) - (rh ?? h),
                                 width: max(10, rw ?? w), height: max(10, rh ?? h))
            if hostWindow == nil || hostWindow?.contentView == nil || lastContentRect != expRoot {
                lastContentRect = expRoot
                if let hw = findHostWindow(expected: expRoot) {
                    hostWindow = hw
                }
            }
            guard let win = hostWindow, let cv = win.contentView else { return }
            if view.superview !== cv {
                view.removeFromSuperview()
                cv.addSubview(view)
            }
            // 把 Tk 逻辑坐标的预览区矩形换算到 contentView 自己的坐标系（翻转与否由 AppKit 处理）
            let scrTopLeft = NSPoint(x: x, y: sh - yTop)
            let inWin = win.convertPoint(fromScreen: scrTopLeft)
            let p = cv.convert(inWin, from: nil)
            let ww = CGFloat(max(10, w)), hh = CGFloat(max(10, h))
            let rect = cv.isFlipped
                ? NSRect(x: p.x, y: p.y, width: ww, height: hh)
                : NSRect(x: p.x, y: p.y - hh, width: ww, height: hh)
            view.frame = rect
            if imagesMode { layoutImageLayers() }
            layoutOverlay()
            return
        }
        let rect = NSRect(x: x, y: sh - yTop - h, width: max(10, w), height: max(10, h))
        window?.setFrame(rect, display: true)
        layoutOverlay()
    }

    func layoutOverlay() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let bounds = view.bounds
        let w = bounds.width, h = bounds.height
        let headerH: CGFloat = 58
        let footerH: CGFloat = 28
        let padX: CGFloat = 24
        titleLayer.frame = CGRect(x: 16, y: h - 32, width: w - 32, height: 22)
        specLayer.frame = CGRect(x: 16, y: h - 50, width: w - 32, height: 16)
        footerLayer.frame = CGRect(x: 16, y: 8, width: w - 32, height: 15)
        if let root = deviceRoot, let sc = scene {
            let W = CGFloat(sc.W), H = CGFloat(sc.H)
            let availW = max(20, w - padX * 2)
            let availH = max(20, h - headerH - footerH)
            let scale = min(availW / W, availH / H)
            let t = CATransform3DMakeScale(scale, scale, 1)
            root.transform = t
            root.position = CGPoint(x: w / 2, y: footerH + availH / 2)
            root.borderWidth = 1.0 / max(0.1, scale)
        }
        CATransaction.commit()
        updateGlassOverlays()
    }

    func applyUIVisibility() {
        for l in uiLayers { l.isHidden = !showUI }
        uiLayer?.isHidden = !showUI
        if !glassOverlays.isEmpty {
            // 玻璃接管这些 UI：隐藏原本烘焙好的整层素材，改用 NSGlassEffectView + 分开的日期层
            for nm in ["time", "time_top", "lock_btn", "home_dock"] {
                uiLayerMap[nm]?.isHidden = true
            }
            if glassOverlays.contains(where: { $0.item.kind == "search" }) {
                uiLayerMap["home_search"]?.isHidden = true
            }
            if glassOverlays.contains(where: { $0.item.kind == "card" }) {
                // v1.3.54: 原生玻璃卡片接管后隐藏烘焙的卡片贴图（不再有任何自绘亮边/柔光）
                uiLayerMap["lock_card_glass"]?.isHidden = true
            }
            if let d = uiLayerMap["time_date"] {
                d.isHidden = !showUI
            }
        } else if let d = uiLayerMap["time_date"] {
            // macOS < 26 或未启用玻璃：继续显示原来的整层 time
            d.isHidden = true
        }
        updateGlassOverlays()
    }

    func applyTime(playing: Bool, time: Double) {
        self.playing = playing
        self.currentTime = time
        guard let root = deviceRoot else { return }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if playing {
            root.speed = 1.0
            root.timeOffset = 0
            root.beginTime = CACurrentMediaTime() - time
        } else {
            root.speed = 0.0
            root.timeOffset = time
        }
        CATransaction.commit()
        updateVideoFrames()
        updateGlassOverlays()
    }

    func updateVideoFrames() {
        guard shouldShow, !imagesMode, !videoLayers.isEmpty, let root = deviceRoot else { return }
        if let win = view.window, !win.occlusionState.contains(.visible) { return }
        let local = root.convertTime(CACurrentMediaTime(), from: nil)
        for v in videoLayers {
            let count = v.paths.count
            guard count > 0 else { continue }
            var tt = local * v.speed + v.timeOffset
            if !tt.isFinite { tt = 0 }
            var idx = Int(floor(tt * v.fps))
            if v.autoRev && count > 1 {
                let per = 2 * (count - 1)
                idx = ((idx % per) + per) % per
                if idx >= count { idx = per - idx }
            } else {
                idx = ((idx % count) + count) % count
            }
            if idx != v.lastIndex {
                if let cg = loadCGImage(v.paths[idx]) {
                    CATransaction.begin()
                    CATransaction.setDisableActions(true)
                    v.layer.contents = cg
                    CATransaction.commit()
                    v.lastIndex = idx
                }
            }
        }
    }

    // MARK: - v1.3.42 液态玻璃覆盖层（NSGlassEffectView，macOS 26+）

    func removeGlassOverlays() {
        stopGlassTimer()
        for ov in glassOverlays {
            ov.view.removeFromSuperview()
        }
        glassOverlays.removeAll()
        glassClipView?.removeFromSuperview()
        glassClipView = nil
        glassIslandView?.removeFromSuperview()
        glassIslandView = nil
    }

    @available(macOS 26.0, *)
    func makeGlassView(_ it: GlassItem) -> NSView? {
        let path = (sceneDir as NSString).appendingPathComponent(it.asset)
        // v1.3.49: Dock / 搜索胶囊 / 手电筒 / 相机 / 时钟全部恢复 macOS 原生 NSGlassEffectView(.clear) 液态玻璃；
        // 不再用自绘淡色板代替 Dock（v1.3.48 的淡色板被用户指出「液态玻璃没了」），
        // Dock 仅把圆角从 h/2 胶囊改为 0.32h 圆角矩形（scene.json 里的 r）。
        let g = NSGlassEffectView(frame: .zero)
        // v1.3.45: iOS 27 纯透明液态玻璃——一律清玻璃，去掉 .regular 乳白磨砂，也不加白色亮边/白描边；
        // 只保留壁纸原色透射 + 很淡的折射轮廓，贴近真机录屏里「几乎全透」的观感。
        g.style = .clear
        g.tintColor = nil
        g.cornerRadius = CGFloat(it.r ?? 0.0)
        // macOS 27 SDK 新增 effectIsInteractive；用运行时检测设置，兼容用 macOS 26 SDK 的云端构建（旧 SDK 也能编译）
        if g.responds(to: Selector(("setEffectIsInteractive:"))) {
            g.setValue(false, forKey: "effectIsInteractive")
        }
        g.isHidden = false
        if it.kind == "card" {
            // v1.3.54: 下拉/回锁的整页锁屏卡片改用系统原生 NSGlassEffectView(.clear) 液态玻璃；
            // 不加任何内容视图/自绘亮边，折射、透射、边缘高光全部由系统玻璃材质自己完成。
            // v1.3.57: 整页玻璃卡片 = 一块固定尺寸（满屏宽、向上加长、圆角 R = iPhone 屏幕 R 角）的原生玻璃页，
            // 跟着原动画轨迹整体上下平移：页面顶边/顶部圆角永远在屏幕上方，屏幕里只露出底边和左右边。
            // v1.3.58: 页面向上加长（E = R + 0.12*屏高），顶部圆角再也不会切进屏幕顶角；
            // 并用深色低透明度 tintColor 把玻璃整体压暗一点（减弱过亮、保留原生折射与高光）。
            g.tintColor = NSColor(white: 0.0, alpha: 0.12)
            g.contentView = nil
            return g
        }
        if it.kind == "clock" {
            // v1.3.51: 用系统 NSGlassEffectView.tintColor 单独给时钟玻璃加一点白色调，
            // 降低时钟的透明度（更实、不再和背景糊在一起）。
            g.tintColor = NSColor(white: 1.0, alpha: 0.16)
            guard let cg = loadCGImage(path) else {
                logLine("missing glass clock mask \(path)")
                return nil
            }
            g.wantsLayer = true
            let ml = CALayer()
            ml.contents = cg
            ml.contentsGravity = .resize
            ml.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
            ml.backgroundColor = NSColor.clear.cgColor
            g.layer?.mask = ml
            // v1.3.50: 在原生玻璃字形上叠加 clock_rim 高光层（提亮主体 + 顶部/底部内缘高光 + 底部柔光，
            // 不再有暗描边），解决 v1.3.49 时钟太透明、与背景混在一起、没有高光的问题。
            if let rimRel = it.rim, !rimRel.isEmpty,
               let img = NSImage(contentsOfFile: (sceneDir as NSString).appendingPathComponent(rimRel)) {
                let iv = NSImageView(frame: .zero)
                iv.image = img
                iv.imageScaling = .scaleAxesIndependently
                iv.alphaValue = 1.0
                iv.isEditable = false
                iv.wantsLayer = true
                iv.layer?.backgroundColor = NSColor.clear.cgColor
                g.contentView = iv
            }
        } else {
            guard let img = NSImage(contentsOfFile: path) else {
                logLine("missing glass icon asset \(path)")
                return nil
            }
            let iv = NSImageView(frame: .zero)
            iv.image = img
            iv.imageScaling = .scaleAxesIndependently
            iv.imageAlignment = .alignCenter
            iv.isEditable = false
            iv.wantsLayer = true
            iv.layer?.backgroundColor = NSColor.clear.cgColor
            g.contentView = iv
            // 按钮圆钮 / Dock 胶囊 / 搜索胶囊：全部靠 .clear 自身的折射边缘，不加白边或乳白底。
        }
        return g
    }

    func buildGlassOverlays(_ sc: SceneFile) {
        removeGlassOverlays()
        guard #available(macOS 26.0, *), !imagesMode, let items = sc.glass, !items.isEmpty else { return }
        // v1.3.51: 所有玻璃视图放进与手机屏幕同圆角的裁剪容器，超出屏幕的玻璃元素（滑动中的时钟/按钮）被裁掉
        let clip = NSView(frame: .zero)
        clip.wantsLayer = true
        clip.layer?.backgroundColor = NSColor.clear.cgColor
        clip.layer?.masksToBounds = true
        clip.layer?.cornerCurve = .continuous
        view.addSubview(clip, positioned: .above, relativeTo: nil)
        glassClipView = clip
        for it in items {
            guard let gv = makeGlassView(it) else { continue }
            // v1.3.47: 用普通容器视图包住 NSGlassEffectView；播放动画时只给容器 layer 加 CAKeyframeAnimation，
            // 不再每个 displayLink 回调里改 NSView.frame（旧做法会让玻璃按钮比卡片慢 1~2 帧并掉帧）。
            let holder = NSView(frame: .zero)
            holder.wantsLayer = true
            holder.layer?.backgroundColor = NSColor.clear.cgColor
            gv.frame = holder.bounds
            gv.autoresizingMask = [.width, .height]
            holder.addSubview(gv)
            clip.addSubview(holder)
            glassOverlays.append(GlassOverlay(item: it, view: holder, glassView: gv,
                                              maskLayer: gv.layer?.mask))
        }
        // v1.3.52: 灵动岛（hw 层）单独叠在玻璃层之上——时钟/按钮滑到灵动岛位置时被黑岛遮住，
        // 不再出现「时间图层压在灵动岛之上」。
        if let hwRel = sc.layers.compactMap({ $0.meta.name == "hw" ? $0.meta.asset : nil }).first, !hwRel.isEmpty {
            let hwPath = (sceneDir as NSString).appendingPathComponent(hwRel)
            if let img = NSImage(contentsOfFile: hwPath) {
                let iv = NSImageView(frame: .zero)
                iv.image = img
                iv.imageScaling = .scaleAxesIndependently
                iv.imageAlignment = .alignCenter
                iv.isEditable = false
                iv.wantsLayer = true
                iv.layer?.backgroundColor = NSColor.clear.cgColor
                view.addSubview(iv, positioned: .above, relativeTo: clip)
                glassIslandView = iv
            }
        }
        if !glassOverlays.isEmpty {
            updateGlassOverlays()
        }
    }

    func stopGlassTimer() {
        glassTimer?.invalidate()
        glassTimer = nil
        glassLink?.invalidate()
        glassLink = nil
    }

    @objc func glassTick(_ link: CADisplayLink) {
        updateGlassOverlays()
    }

    func startGlassTimer() {
        stopGlassTimer()
        guard !glassOverlays.isEmpty else { return }
        // 跟随显示器刷新（M2 60Hz）逐帧同步玻璃层，避免 30Hz 定时器在状态动画里发顿。
        if #available(macOS 14.0, *) {
            let link = view.displayLink(target: self, selector: #selector(glassTick(_:)))
            link.add(to: .main, forMode: .common)
            glassLink = link
            return
        }
        let t = Timer(timeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            self?.updateGlassOverlays()
        }
        RunLoop.main.add(t, forMode: .common)
        glassTimer = t
    }

        func updateGlassOverlays() {
        guard !glassOverlays.isEmpty else { return }
        guard !imagesMode, shouldShow, let root = deviceRoot, let sc = scene, let vlayer = view.layer else {
            for ov in glassOverlays { ov.view.isHidden = true }
            glassIslandView?.isHidden = true
            return
        }
        let W = CGFloat(sc.W), H = CGFloat(sc.H)
        let period = max(0.001, Double(sc.period ?? 0.0))
        let scale = max(0.0001, root.transform.m11)
        let now = CACurrentMediaTime()
        let local = root.convertTime(now, from: nil)
        let playingAnim = playing && period > 0.01
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        // v1.3.51: 裁剪容器 = 手机屏幕在 view 坐标系里的矩形 + 圆角；玻璃 holder 坐标改为相对容器左上角
        let screenRect = root.convert(root.bounds, to: vlayer)
        if let clip = glassClipView {
            clip.frame = screenRect
            clip.layer?.cornerRadius = max(0.0, CGFloat(sc.corner_radius ?? (sc.W * 0.115)) * scale)
        }
        if let isl = glassIslandView {
            isl.frame = screenRect
            isl.isHidden = !showUI
            isl.alphaValue = 1.0
        }
        let clipOX = screenRect.minX
        let clipOY = screenRect.minY
        for ov in glassOverlays {
            let it = ov.item
            // 玻璃基准几何在 root 坐标系里的中心（root: y 向上）
            let baseX = CGFloat(it.x + it.w / 2.0)
            let baseY = H - CGFloat(it.y + it.h / 2.0)
            let sw = CGFloat(it.w) * scale
            let sh = CGFloat(it.h) * scale
            let ss = it.samples ?? []
            // v1.3.47: 直接使用烘焙场景里与 CA 图层完全相同的 samples（dx/dy/op），
            // 不再读取 presentation()（旧方式会慢 1 帧）也不再每个 tick 重设 NSView.frame。
            var frames: [(CGPoint, CGFloat)] = []
            if ss.isEmpty {
                let pv = root.convert(CGPoint(x: baseX, y: baseY), to: vlayer)
                frames.append((CGPoint(x: pv.x - clipOX - sw / 2.0, y: pv.y - clipOY - sh / 2.0), 1.0))
            } else {
                for s in ss {
                    let rx = baseX + CGFloat(s.dx) * W
                    let ry = baseY - CGFloat(s.dy) * H
                    let pv = root.convert(CGPoint(x: rx, y: ry), to: vlayer)
                    frames.append((CGPoint(x: pv.x - clipOX - sw / 2.0, y: pv.y - clipOY - sh / 2.0),
                                   CGFloat(max(0.0, min(1.0, s.op)))))
                }
            }
            let n = frames.count
            var posDiff = false
            var opDiff = false
            if n > 1 {
                let p0 = frames[0].0, o0 = frames[0].1
                for f in frames.dropFirst() {
                    if abs(f.0.x - p0.x) > 0.05 || abs(f.0.y - p0.y) > 0.05 { posDiff = true }
                    if abs(f.1 - o0) > 0.002 { opDiff = true }
                }
            }
            let anyVisible = frames.contains { $0.1 > 0.002 }
            ov.view.isHidden = !(showUI && anyVisible)
            let layer = ov.view.layer
            layer?.bounds = CGRect(x: 0, y: 0, width: sw, height: sh)
            // 静态 / 暂停帧：按 root 当前时间取 samples 线性插值
            func staticFrame() -> (CGPoint, CGFloat) {
                guard n > 1 else { return frames[0] }
                var u = local.truncatingRemainder(dividingBy: period) / period
                if u < 0 { u += 1.0 }
                let f = u * Double(n - 1)
                let i0 = min(n - 1, max(0, Int(floor(f))))
                let i1 = min(n - 1, i0 + 1)
                let fr = CGFloat(f - Double(i0))
                let x = frames[i0].0.x + (frames[i1].0.x - frames[i0].0.x) * fr
                let y = frames[i0].0.y + (frames[i1].0.y - frames[i0].0.y) * fr
                let o = frames[i0].1 + (frames[i1].1 - frames[i0].1) * fr
                return (CGPoint(x: x, y: y), o)
            }
            if playingAnim && n > 1 && (posDiff || opDiff) {
                // 直接交给 Core Animation，与 root 下的 CA 图层共用同一时基逐帧合成（零滞后、不占主线程）
                let origin = frames[0].0
                let op0 = frames[0].1
                ov.view.frame = CGRect(origin: origin, size: CGSize(width: sw, height: sh))
                ov.view.alphaValue = op0
                let times: [NSNumber] = (0..<n).map { NSNumber(value: Double($0) / Double(max(1, n - 1))) }
                let tfs: [CAMediaTimingFunction] = Array(repeating: CAMediaTimingFunction(name: .linear),
                                                         count: max(0, n - 1))
                let begin = now - local
                if posDiff {
                    let pa = CAKeyframeAnimation(keyPath: "position")
                    pa.values = frames.map { NSValue(point: $0.0) }
                    pa.keyTimes = times
                    pa.timingFunctions = tfs
                    pa.duration = period
                    pa.repeatCount = .infinity
                    pa.isRemovedOnCompletion = false
                    pa.beginTime = begin
                    layer?.add(pa, forKey: "glass_pos")
                } else {
                    layer?.removeAnimation(forKey: "glass_pos")
                }
                if opDiff {
                    let oa = CAKeyframeAnimation(keyPath: "opacity")
                    oa.values = frames.map { NSNumber(value: Double($0.1)) }
                    oa.keyTimes = times
                    oa.timingFunctions = tfs
                    oa.duration = period
                    oa.repeatCount = .infinity
                    oa.isRemovedOnCompletion = false
                    oa.beginTime = begin
                    layer?.add(oa, forKey: "glass_op")
                } else {
                    layer?.removeAnimation(forKey: "glass_op")
                    layer?.opacity = Float(op0)
                }
            } else {
                layer?.removeAnimation(forKey: "glass_pos")
                layer?.removeAnimation(forKey: "glass_op")
                let (origin, op) = staticFrame()
                ov.view.frame = CGRect(origin: origin, size: CGSize(width: sw, height: sh))
                ov.view.alphaValue = CGFloat(max(0.0, min(1.0, op)))
            }
            if let gv = ov.glassView {
                gv.frame = ov.view.bounds
                if #available(macOS 26.0, *), let gg = gv as? NSGlassEffectView {
                    gg.cornerRadius = max(0.0, CGFloat(it.r ?? 0.0) * scale)
                } else {
                    // v1.3.48: Dock / 搜索的淡玻璃圆角板（普通图层）
                    gv.layer?.cornerRadius = max(0.0, CGFloat(it.r ?? 0.0) * scale)
                    gv.layer?.borderWidth = max(0.75, 1.0 * scale)
                }
            }
            if let ml = ov.maskLayer {
                ml.frame = CGRect(origin: .zero, size: CGSize(width: sw, height: sh))
            }
        }
        CATransaction.commit()
    }

    func startVideoTimer() {
        videoTimer?.invalidate()
        videoTimer = nil
        guard !videoLayers.isEmpty else { return }
        let t = Timer(timeInterval: 1.0 / 30.0, repeats: true) { [weak self] _ in
            self?.updateVideoFrames()
        }
        RunLoop.main.add(t, forMode: .common)
        videoTimer = t
    }

    func loadScene(path: String, showUI: Bool, playing: Bool, time: Double) {
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("loadScene \(path) same=\(path == scenePath) hasRoot=\(deviceRoot != nil) imagesMode=\(imagesMode)")
        }
        guard let data = try? Data(contentsOf: URL(fileURLWithPath: path)),
              let sc = try? JSONDecoder().decode(SceneFile.self, from: data) else {
            logLine("loadScene failed \(path)")
            return
        }
        let dir = (path as NSString).deletingLastPathComponent
        scene = sc
        scenePath = path
        sceneDir = dir
        self.showUI = showUI
        videoTimer?.invalidate()
        videoTimer = nil
        videoLayers.removeAll()

        // v1.3.35: 换场景前重建画布视图，否则新场景的动画在旧图层树里不会推进（画面卡在第一帧）
        if deviceRoot != nil {
            rebuildCanvasForNewScene()
        }

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        deviceRoot?.removeFromSuperlayer()
        let root = CALayer()
        let W = CGFloat(sc.W), H = CGFloat(sc.H)
        root.bounds = CGRect(x: 0, y: 0, width: W, height: H)
        root.anchorPoint = CGPoint(x: 0.5, y: 0.5)
        root.position = CGPoint(x: view.bounds.width / 2, y: view.bounds.height / 2)
        root.backgroundColor = NSColor.black.cgColor
        root.cornerRadius = CGFloat(sc.corner_radius ?? (sc.W * 0.115))
        root.masksToBounds = true
        root.borderColor = NSColor(calibratedWhite: 1.0, alpha: 0.14).cgColor
        root.borderWidth = 1.0
        root.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
        root.minificationFilter = .linear
        root.magnificationFilter = .linear
        root.sublayers?.forEach { $0.removeFromSuperlayer() }
        deviceRoot = root
        view.layer?.addSublayer(root)

        let period = max(0.0, sc.period ?? 0.0)
        uiLayers = []
        uiLayerMap = [:]
        uiLayer = nil
        dimLayer = nil
        var hasExplicitDim = false
        for sl in sc.layers {
            let meta = sl.meta
            let kind = meta.kind ?? "image"
            let samples = sl.samples
            guard let s0 = samples.first else { continue }

            if kind == "dim" {
                hasExplicitDim = true
                let dl = CALayer()
                dl.anchorPoint = CGPoint(x: 0.5, y: 0.5)
                dl.bounds = CGRect(x: 0, y: 0, width: W, height: H)
                dl.position = CGPoint(x: W / 2, y: H / 2)
                dl.backgroundColor = NSColor.black.cgColor
                dl.opacity = Float(s0.op)
                root.addSublayer(dl)
                addSampleAnimations(to: dl, samples: samples, period: period, H: H)
                dimLayer = dl
                continue
            }

            if kind == "fill" {
                let fl = CALayer()
                fl.anchorPoint = CGPoint(x: 0.5, y: 0.5)
                fl.bounds = CGRect(x: 0, y: 0, width: CGFloat(max(0.01, s0.w)), height: CGFloat(max(0.01, s0.h)))
                fl.position = CGPoint(x: CGFloat(s0.x), y: H - CGFloat(s0.y))
                fl.transform = CATransform3DMakeRotation(CGFloat(s0.rot), 0, 0, 1)
                let c0 = makeCGColor(s0.color, fallback: NSColor.black.cgColor)
                fl.backgroundColor = c0
                fl.opacity = Float(s0.op)
                root.addSublayer(fl)
                addSampleAnimations(to: fl, samples: samples, period: period, H: H)
                addColorAnimation(to: fl, samples: samples, period: period, fallback: c0)
                if meta.ui == true {
                    uiLayers.append(fl)
                    if let nm = meta.name, !nm.isEmpty { uiLayerMap[nm] = fl }
                }
                continue
            }

            if kind == "emitter" {
                // v1.3.39: 粒子层（CAEmitterLayer）直接交给 Core Animation 在 GPU 上模拟与合成，
                // 不再回退 Python 逐帧绘制（Snoopy 的云朵就是这种结构）。
                let el = CAEmitterLayer()
                el.anchorPoint = CGPoint(x: 0.5, y: 0.5)
                el.bounds = CGRect(x: 0, y: 0, width: CGFloat(max(0.01, s0.w)), height: CGFloat(max(0.01, s0.h)))
                el.position = CGPoint(x: CGFloat(s0.x), y: H - CGFloat(s0.y))
                el.transform = CATransform3DMakeRotation(CGFloat(s0.rot), 0, 0, 1)
                el.opacity = Float(s0.op)
                el.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
                if let em = meta.emitter {
                    el.emitterShape = emitterShapeFrom(em.shape)
                    el.emitterMode = emitterModeFrom(em.mode)
                    el.renderMode = emitterRenderFrom(em.render)
                    el.birthRate = Float(em.birthRate ?? 1.0)
                    el.lifetime = Float(em.lifetime ?? 1.0)
                    el.velocity = Float(em.velocity ?? 1.0)
                    el.spin = Float(em.spin ?? 1.0)
                    el.scale = Float(em.scale ?? 1.0)
                    let pp = em.position ?? [0.0, 0.0]
                    el.emitterPosition = CGPoint(x: pp.count > 0 ? CGFloat(pp[0]) : 0.0,
                                                 y: pp.count > 1 ? CGFloat(pp[1]) : 0.0)
                    let ss = em.size ?? [0.0, 0.0]
                    el.emitterSize = CGSize(width: ss.count > 0 ? CGFloat(ss[0]) : 0.0,
                                            height: ss.count > 1 ? CGFloat(ss[1]) : 0.0)
                    var cells: [CAEmitterCell] = []
                    for cm in em.cells ?? [] {
                        let pth = (dir as NSString).appendingPathComponent(cm.asset)
                        guard let cg = loadCGImage(pth) else {
                            logLine("missing emitter asset \(pth)")
                            continue
                        }
                        let c = CAEmitterCell()
                        c.contents = cg
                        c.contentsScale = CGFloat(max(0.01, cm.contentsScale ?? 1.0))
                        c.birthRate = Float(cm.birthRate ?? 1.0)
                        c.lifetime = Float(cm.lifetime ?? 1.0)
                        c.lifetimeRange = Float(cm.lifetimeRange ?? 0.0)
                        c.velocity = CGFloat(cm.velocity ?? 0.0)
                        c.velocityRange = CGFloat(cm.velocityRange ?? 0.0)
                        c.emissionRange = CGFloat(cm.emissionRange ?? 0.0)
                        c.emissionLongitude = CGFloat(cm.emissionLongitude ?? 0.0)
                        c.emissionLatitude = CGFloat(cm.emissionLatitude ?? 0.0)
                        c.spin = CGFloat(cm.spin ?? 0.0)
                        c.spinRange = CGFloat(cm.spinRange ?? 0.0)
                        c.scale = CGFloat(cm.scale ?? 1.0)
                        c.scaleRange = CGFloat(cm.scaleRange ?? 0.0)
                        c.scaleSpeed = CGFloat(cm.scaleSpeed ?? 0.0)
                        c.alphaRange = Float(cm.alphaRange ?? 0.0)
                        c.alphaSpeed = Float(cm.alphaSpeed ?? 0.0)
                        c.xAcceleration = CGFloat(cm.xAcceleration ?? 0.0)
                        c.yAcceleration = CGFloat(cm.yAcceleration ?? 0.0)
                        c.zAcceleration = CGFloat(cm.zAcceleration ?? 0.0)
                        c.redRange = Float(cm.redRange ?? 0.0)
                        c.greenRange = Float(cm.greenRange ?? 0.0)
                        c.blueRange = Float(cm.blueRange ?? 0.0)
                        c.redSpeed = Float(cm.redSpeed ?? 0.0)
                        c.greenSpeed = Float(cm.greenSpeed ?? 0.0)
                        c.blueSpeed = Float(cm.blueSpeed ?? 0.0)
                        c.color = makeCGColor(cm.color, fallback: NSColor.white.cgColor)
                        c.minificationFilter = "linear"
                        c.magnificationFilter = "linear"
                        c.isEnabled = cm.enabled ?? true
                        cells.append(c)
                    }
                    el.emitterCells = cells
                    // 预跑一个完整寿命：静止帧/暂停在 t=0 时也能看到稳态云朵，而不是空画面。
                    if let pr = em.preRoll, pr > 0.01 {
                        el.beginTime = -pr
                    }
                }
                root.addSublayer(el)
                addSampleAnimations(to: el, samples: samples, period: period, H: H)
                continue
            }

            if kind == "video" {
                // v1.3.41: 逐帧序列视频层（Frieren 的头发 webp 序列等）用根时钟驱动 contents 切换。
                guard let vm = meta.video, let firstRel = vm.frames.first, !firstRel.isEmpty else { continue }
                let firstPath = (dir as NSString).appendingPathComponent(firstRel)
                guard let cg = loadCGImage(firstPath) else {
                    logLine("missing video frame \(firstPath)")
                    continue
                }
                let content = CALayer()
                content.anchorPoint = CGPoint(x: 0.5, y: 0.5)
                content.bounds = CGRect(x: 0, y: 0, width: CGFloat(max(0.01, s0.w)), height: CGFloat(max(0.01, s0.h)))
                content.position = CGPoint(x: CGFloat(s0.x), y: H - CGFloat(s0.y))
                content.contents = cg
                content.contentsGravity = .resize
                content.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
                content.minificationFilter = .linear
                content.magnificationFilter = .linear
                content.opacity = Float(s0.op)
                content.transform = CATransform3DMakeRotation(CGFloat(s0.rot), 0, 0, 1)
                root.addSublayer(content)
                addSampleAnimations(to: content, samples: samples, period: period, H: H)
                if meta.ui == true {
                    uiLayers.append(content)
                    if let nm = meta.name, !nm.isEmpty { uiLayerMap[nm] = content }
                }
                let absPaths = vm.frames.map { (dir as NSString).appendingPathComponent($0) }
                videoLayers.append(VideoLayerState(layer: content, paths: absPaths,
                                                   fps: vm.fps ?? 25.0,
                                                   autoRev: vm.autoRev ?? false,
                                                   speed: vm.speed ?? 1.0,
                                                   timeOffset: vm.timeOffset ?? 0.0))
                continue
            }

            guard let assetRel = meta.asset, !assetRel.isEmpty else { continue }
            let assetPath = (dir as NSString).appendingPathComponent(assetRel)
            guard let cg = loadCGImage(assetPath) else {
                logLine("missing asset \(assetPath)")
                continue
            }
            guard let first = samples.first else { continue }

            let content = CALayer()
            content.anchorPoint = CGPoint(x: 0.5, y: 0.5)
            content.bounds = CGRect(x: 0, y: 0, width: CGFloat(max(0.01, first.w)), height: CGFloat(max(0.01, first.h)))
            content.position = CGPoint(x: CGFloat(first.x), y: H - CGFloat(first.y))
            content.contents = cg
            content.contentsGravity = .resize
            content.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
            content.minificationFilter = .linear
            content.magnificationFilter = .linear
            content.opacity = Float(first.op)
            var baseTf = CATransform3DMakeRotation(CGFloat(first.rot), 0, 0, 1)
            if meta.flipX == true {
                baseTf = CATransform3DConcat(baseTf, CATransform3DMakeScale(-1, 1, 1))
            }
            content.transform = baseTf

            let cifl = makeCIFilters(meta.filters)
            if !cifl.isEmpty { content.filters = cifl }

            var maskLayer: CALayer? = nil
            if let maskRel = meta.mask, !maskRel.isEmpty {
                let maskPath = (dir as NSString).appendingPathComponent(maskRel)
                if let mcg = loadCGImage(maskPath) {
                    let ml = CALayer()
                    if meta.maskAnim == true, let ms = meta.maskSamples, let m0 = ms.first {
                        // 动态遮罩：遮罩素材是局部像素形状，自身做 position/bounds/rotation 关键帧，
                        // 随壁纸图层在 GPU 上同步运动/缩放。
                        ml.anchorPoint = CGPoint(x: 0.5, y: 0.5)
                        ml.bounds = CGRect(x: 0, y: 0, width: CGFloat(max(0.01, m0.w)), height: CGFloat(max(0.01, m0.h)))
                        ml.position = CGPoint(x: CGFloat(m0.x), y: H - CGFloat(m0.y))
                        ml.transform = CATransform3DMakeRotation(CGFloat(m0.rot), 0, 0, 1)
                        ml.contents = mcg
                        ml.contentsGravity = .resize
                        ml.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
                        ml.minificationFilter = .linear
                        ml.magnificationFilter = .linear
                        ml.opacity = Float(m0.op)
                        let mf = makeCIFilters(meta.maskFilters)
                        if !mf.isEmpty { ml.filters = mf }
                        addSampleAnimations(to: ml, samples: ms, period: period, H: H)
                    } else {
                        ml.anchorPoint = .zero
                        ml.position = .zero
                        ml.bounds = CGRect(x: 0, y: 0, width: W, height: H)
                        ml.contents = mcg
                        ml.contentsGravity = .resize
                        ml.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
                        ml.minificationFilter = .linear
                        ml.magnificationFilter = .linear
                    }
                    maskLayer = ml
                }
            }

            var target: CALayer = content
            if let ml = maskLayer {
                let wrapper = CALayer()
                wrapper.anchorPoint = .zero
                wrapper.position = .zero
                wrapper.bounds = CGRect(x: 0, y: 0, width: W, height: H)
                wrapper.mask = ml
                wrapper.masksToBounds = false
                wrapper.addSublayer(content)
                target = wrapper
            }
            if let bf = ciBlendFilterName(meta.blend), let f = CIFilter(name: bf) {
                target.compositingFilter = f
            }
            root.addSublayer(target)
            addSampleAnimations(to: content, samples: samples, period: period, H: H)
            if meta.ui == true {
                uiLayers.append(target)
                if let nm = meta.name, !nm.isEmpty { uiLayerMap[nm] = target }
            }
        }

        // 兼容旧版 scene.json 的全屏减暗层（新版减暗层已作为 kind=dim 图层按 z 序写入）
        if !hasExplicitDim {
            let dimV = CGFloat(max(0.0, min(1.0, sc.dim ?? 0.0)))
            if dimV > 0.001 {
                let dl = CALayer()
                dl.anchorPoint = .zero; dl.position = .zero
                dl.bounds = CGRect(x: 0, y: 0, width: W, height: H)
                dl.backgroundColor = NSColor.black.cgColor
                dl.opacity = Float(dimV)
                root.addSublayer(dl)
                dimLayer = dl
            }
        }

        // 兼容旧版 scene.json 的单一 ui.png 叠加层（新版 UI 已拆成多个 meta.ui=true 图层）
        if let uiRel = sc.ui, !uiRel.isEmpty {
            let uiPath = (dir as NSString).appendingPathComponent(uiRel)
            if let ucg = loadCGImage(uiPath) {
                let ul = CALayer()
                ul.anchorPoint = .zero; ul.position = .zero
                ul.bounds = CGRect(x: 0, y: 0, width: W, height: H)
                ul.contents = ucg
                ul.contentsGravity = .resize
                ul.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
                ul.minificationFilter = .linear
                ul.magnificationFilter = .linear
                root.addSublayer(ul)
                uiLayer = ul
            }
        }
        CATransaction.commit()
        buildGlassOverlays(sc)
        applyUIVisibility()
        layoutOverlay()
        applyTime(playing: playing, time: time)
        startVideoTimer()
    }

    func handleCommand(_ obj: [String: Any]) {
        guard let cmd = obj["cmd"] as? String else { return }
        if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
            logLine("CMD \(cmd) imagesMode=\(imagesMode) deviceRootSuper=\(deviceRoot?.superlayer != nil) hidden=\(deviceRoot?.isHidden as Any) viewFrame=\(view.frame) superview=\(view.superview != nil) hostWin=\(hostWindow != nil)")
        }
        switch cmd {
        case "show":
            // v1.3.37: 切回原生 CA 场景前先退出高清静态覆盖模式
            exitImagesMode()
            if let f = obj["frame"] as? [String: Any],
               let x = f["x"] as? Double, let y = f["y"] as? Double,
               let w = f["w"] as? Double, let h = f["h"] as? Double {
                updateFrame(x: x, yTop: y, w: w, h: h,
                            rx: f["rx"] as? Double, ry: f["ry"] as? Double,
                            rw: f["rw"] as? Double, rh: f["rh"] as? Double)
            }
            if let t = obj["title"] as? String { titleText = t }
            if let s = obj["spec"] as? String { specText = s }
            titleLayer.string = titleText
            specLayer.string = specText
            let sp = obj["scene"] as? String ?? ""
            let showUI = (obj["show_ui"] as? Bool) ?? true
            let playing = (obj["playing"] as? Bool) ?? false
            let time = (obj["time"] as? Double) ?? 0.0
            self.showUI = showUI
            if !sp.isEmpty && (sp != scenePath || scene == nil) {
                loadScene(path: sp, showUI: showUI, playing: playing, time: time)
            } else {
                applyUIVisibility()
                if scenePath == sp {
                    applyTime(playing: playing, time: time)
                }
            }
            shouldShow = true
            syncVisibility()
            updateVideoFrames()
            // v1.3.47: 静态场景（Locked/Unlock/Sleep）没有后续 play 命令；show 完成前 shouldShow=false 时
            // updateGlassOverlays 会把玻璃层隐藏，这里必须在 shouldShow 置真后再同步一次，否则时钟/按钮玻璃不显示。
            updateGlassOverlays()
            if ProcessInfo.processInfo.environment["WALLSIM_DEBUG_IMAGES"] != nil {
                logLine("after show: viewHidden=\(view.isHidden) super=\(view.superview != nil) rootSuper=\(deviceRoot?.superlayer != nil) rootHidden=\(deviceRoot?.isHidden as Any) rootFrame=\(deviceRoot?.frame as Any) viewBounds=\(view.bounds)")
            }
        case "images":
            // v1.3.37: 高清静态卡片覆盖（items 为 Tk 屏幕坐标里的手机矩形 + 2× PNG 路径）
            showImages(obj["items"] as? [[String: Any]] ?? [], frame: obj["frame"] as? [String: Any])
            shouldShow = true
            syncVisibility()
        case "frame":
            if let f = obj["frame"] as? [String: Any],
               let x = f["x"] as? Double, let y = f["y"] as? Double,
               let w = f["w"] as? Double, let h = f["h"] as? Double {
                updateFrame(x: x, yTop: y, w: w, h: h,
                            rx: f["rx"] as? Double, ry: f["ry"] as? Double,
                            rw: f["rw"] as? Double, rh: f["rh"] as? Double)
            }
            if imagesMode { layoutImageLayers() }
        case "play":
            let playing = (obj["playing"] as? Bool) ?? true
            let time = (obj["time"] as? Double) ?? 0.0
            applyTime(playing: playing, time: time)
        case "show_ui":
            showUI = (obj["show_ui"] as? Bool) ?? true
            applyUIVisibility()
        case "hide":
            shouldShow = false
            syncVisibility()
            updateGlassOverlays()
        case "quit":
            controllerExit()
        default:
            break
        }
    }
}

// ---------------- main ----------------
#if NCA_EMBED_LIB
// v1.3.36 进程内嵌入版（libnative_ca_embed.dylib）：由主程序（Python）通过 ctypes 直接加载，
// 原生预览画布作为 Tk 主窗口的子视图嵌入，不再单开浮窗进程。
private var gController: PreviewController?

@_cdecl("nca_init")
public func nca_init() -> Int32 {
    func _do() -> Int32 {
        if gController != nil { return 1 }
        guard NSApp != nil else { return 0 }
        gController = PreviewController(parentPID: 0, embedded: true)
        logLine("embedded init ok")
        return 1
    }
    if Thread.isMainThread { return _do() }
    return DispatchQueue.main.sync { _do() }
}

@_cdecl("nca_alive")
public func nca_alive() -> Int32 {
    return gController != nil ? 1 : 0
}

@_cdecl("nca_cmd_json")
public func nca_cmd_json(_ cstr: UnsafePointer<CChar>?) -> Int32 {
    guard let cstr = cstr else { return 0 }
    let line = String(cString: cstr)
    guard let data = line.data(using: .utf8),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return 0 }
    func _do() -> Int32 {
        guard let c = gController else { return 0 }
        c.handleCommand(obj)
        return 1
    }
    if Thread.isMainThread { return _do() }
    return DispatchQueue.main.sync { _do() }
}

@_cdecl("nca_shutdown")
public func nca_shutdown() -> Int32 {
    func _do() -> Int32 {
        gController?.controllerExit()
        gController = nil
        return 1
    }
    if Thread.isMainThread { return _do() }
    return DispatchQueue.main.sync { _do() }
}
#else
@main
struct NativeCAPreviewMain {
    static func main() {
        var parentPID: pid_t = 0
        let args = CommandLine.arguments
        if let idx = args.firstIndex(of: "--parent-pid"), idx + 1 < args.count {
            parentPID = pid_t(args[idx + 1]) ?? 0
        }

        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let controller = PreviewController(parentPID: parentPID)

        DispatchQueue.global(qos: .userInitiated).async {
            while let line = readLine(strippingNewline: true) {
                if line.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { continue }
                guard let data = line.data(using: .utf8),
                      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                DispatchQueue.main.async {
                    controller.handleCommand(obj)
                }
            }
            DispatchQueue.main.async {
                controller.controllerExit()
            }
        }

        app.run()
    }
}
#endif
