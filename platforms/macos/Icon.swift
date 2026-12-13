import AppKit

let directory = CommandLine.arguments[1]
let image = NSImage(size: NSSize(width: 1024, height: 1024))
image.lockFocus()
// Original ledger/routing mark. No system symbol or emoji forms the app identity.
let background = NSBezierPath(roundedRect: NSRect(x: 64, y: 64, width: 896, height: 896), xRadius: 205, yRadius: 205)
NSColor(calibratedRed: 0.075, green: 0.205, blue: 0.172, alpha: 1).setFill()
background.fill()
let inner = NSBezierPath(roundedRect: NSRect(x: 81, y: 81, width: 862, height: 862), xRadius: 192, yRadius: 192)
NSColor(calibratedRed: 0.15, green: 0.31, blue: 0.25, alpha: 1).setStroke()
inner.lineWidth = 3
inner.stroke()
let page = NSBezierPath()
page.move(to: NSPoint(x: 262, y: 758))
page.line(to: NSPoint(x: 645, y: 758))
page.curve(to: NSPoint(x: 770, y: 633), controlPoint1: NSPoint(x: 718, y: 758), controlPoint2: NSPoint(x: 770, y: 706))
page.line(to: NSPoint(x: 770, y: 266))
page.line(to: NSPoint(x: 660, y: 266))
NSColor(calibratedRed: 0.85, green: 0.89, blue: 0.79, alpha: 0.45).setStroke()
page.lineWidth = 24
page.lineCapStyle = .round
page.lineJoinStyle = .round
page.stroke()
// Two broad opposing paths communicate incoming and outgoing flow.
let incoming = NSBezierPath()
incoming.move(to: NSPoint(x: 286, y: 652))
incoming.line(to: NSPoint(x: 360, y: 652))
incoming.curve(to: NSPoint(x: 430, y: 582), controlPoint1: NSPoint(x: 405, y: 652), controlPoint2: NSPoint(x: 430, y: 627))
incoming.line(to: NSPoint(x: 430, y: 322))
incoming.move(to: NSPoint(x: 355, y: 397))
incoming.line(to: NSPoint(x: 430, y: 322))
incoming.line(to: NSPoint(x: 505, y: 397))
let outgoing = NSBezierPath()
outgoing.move(to: NSPoint(x: 720, y: 352))
outgoing.line(to: NSPoint(x: 646, y: 352))
outgoing.curve(to: NSPoint(x: 576, y: 422), controlPoint1: NSPoint(x: 601, y: 352), controlPoint2: NSPoint(x: 576, y: 377))
outgoing.line(to: NSPoint(x: 576, y: 682))
outgoing.move(to: NSPoint(x: 501, y: 607))
outgoing.line(to: NSPoint(x: 576, y: 682))
outgoing.line(to: NSPoint(x: 651, y: 607))
for path in [incoming, outgoing] {
    NSColor(calibratedRed: 0.98, green: 0.96, blue: 0.86, alpha: 1).setStroke()
    path.lineWidth = 48
    path.lineCapStyle = .round
    path.lineJoinStyle = .round
    path.stroke()
}
image.unlockFocus()
try FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        image.draw(in: NSRect(x: 0, y: 0, width: pixels, height: pixels))
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: directory).appendingPathComponent(name))
    }
}
