"""Малює аватарку бота (assets/bot-avatar.png): лупа з галочкою на градієнті. Потрібен AppKit (є в .venv):
    .venv/bin/python tools/make_avatar.py"""
import os
import sys

from AppKit import (NSBezierPath, NSBitmapImageRep, NSColor, NSGradient, NSGraphicsContext, NSPNGFileType,
                    NSLineCapStyleRound, NSLineJoinStyleRound)
from Foundation import NSMakeRect, NSMakePoint

SIZE = 640


def color(r, g, b, a=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r / 255.0, g / 255.0, b / 255.0, a)


def render(path):
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, SIZE, SIZE, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    ctx = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(ctx)
    # фон: діагональний градієнт індиго -> бірюзовий (Telegram сам обріже квадрат до кола)
    grad = NSGradient.alloc().initWithStartingColor_endingColor_(color(67, 56, 202), color(20, 184, 166))
    grad.drawInRect_angle_(NSMakeRect(0, 0, SIZE, SIZE), -45)
    white = color(255, 255, 255)
    cx, cy, r = 285, 345, 150
    # скло лупи
    lens = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(cx - r, cy - r, 2 * r, 2 * r))
    color(255, 255, 255, 0.16).setFill()
    lens.fill()
    white.setStroke()
    lens.setLineWidth_(34)
    lens.stroke()
    # ручка
    handle = NSBezierPath.bezierPath()
    handle.moveToPoint_(NSMakePoint(cx + r * 0.72, cy - r * 0.72))
    handle.lineToPoint_(NSMakePoint(cx + r * 1.55, cy - r * 1.55))
    handle.setLineWidth_(46)
    handle.setLineCapStyle_(NSLineCapStyleRound)
    handle.stroke()
    # галочка всередині
    tick = NSBezierPath.bezierPath()
    tick.moveToPoint_(NSMakePoint(cx - 66, cy - 4))
    tick.lineToPoint_(NSMakePoint(cx - 18, cy - 54))
    tick.lineToPoint_(NSMakePoint(cx + 74, cy + 52))
    tick.setLineWidth_(34)
    tick.setLineCapStyle_(NSLineCapStyleRound)
    tick.setLineJoinStyle_(NSLineJoinStyleRound)
    tick.stroke()
    NSGraphicsContext.restoreGraphicsState()
    data = rep.representationUsingType_properties_(NSPNGFileType, None)
    data.writeToFile_atomically_(path, True)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "bot-avatar.png")
    render(out)
    print(out)
