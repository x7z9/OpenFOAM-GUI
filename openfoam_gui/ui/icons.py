"""Runtime-painted line icons (no external asset dependencies)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

ACCENT = QColor("#0e7490")
MUTED = QColor("#64748b")


def _pixmap(draw, color=MUTED, size=20) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    path = QPainterPath()
    draw(painter, path, size)
    painter.end()
    return pm


def _poly(painter, path, color=None):
    painter.setPen(QPen(color or ACCENT, 1.7, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(path)


def _draw_environment(p, path, s):
    # CPU / chip outline with pins
    m = s * 0.30
    path.addRoundedRect(m, m, s - 2 * m, s - 2 * m, 2.5, 2.5)
    inner = s * 0.42
    path.addRoundedRect(inner, inner, s - 2 * inner, s - 2 * inner, 1.5, 1.5)
    for i in range(3):
        t = s * (0.36 + i * 0.14)
        path.moveTo(t, s * 0.18)
        path.lineTo(t, s * 0.30)
        path.moveTo(t, s * 0.70)
        path.lineTo(t, s * 0.82)
        path.moveTo(s * 0.18, t)
        path.lineTo(s * 0.30, t)
        path.moveTo(s * 0.70, t)
        path.lineTo(s * 0.82, t)
    _poly(p, path)


def _draw_case(p, path, s):
    # folder
    path.moveTo(s * 0.12, s * 0.78)
    path.lineTo(s * 0.12, s * 0.28)
    path.lineTo(s * 0.38, s * 0.28)
    path.lineTo(s * 0.46, s * 0.36)
    path.lineTo(s * 0.88, s * 0.36)
    path.lineTo(s * 0.88, s * 0.78)
    path.closeSubpath()
    _poly(p, path)


def _draw_mesh(p, path, s):
    # grid of hex-ish cells
    step = s * 0.21
    origin = s * 0.19
    for r in range(3):
        y = origin + r * step
        path.moveTo(s * 0.14, y)
        path.lineTo(s * 0.86, y)
        path.moveTo(origin + r * step * 0.5, y - step * 0.8)
    for c in range(3):
        x = origin + c * step + (0 if c else 0)
        path.moveTo(x, s * 0.14)
        path.lineTo(x, s * 0.86)
    _poly(p, path)


def _draw_models(p, path, s):
    # sliders
    for row, t in enumerate((0.30, 0.50, 0.70)):
        y = s * t
        path.moveTo(s * 0.16, y)
        path.lineTo(s * 0.84, y)
        knob = s * (0.30 + 0.2 * row + 0.12 * (1 if row == 1 else 0))
        path.moveTo(knob, y - s * 0.07)
        path.lineTo(knob, y + s * 0.07)
    _poly(p, path)


def _draw_validation(p, path, s):
    # shield with check
    path.moveTo(s * 0.5, s * 0.14)
    path.lineTo(s * 0.80, s * 0.26)
    path.lineTo(s * 0.80, s * 0.52)
    path.cubicTo(s * 0.80, s * 0.74, s * 0.66, s * 0.86, s * 0.5, s * 0.90)
    path.cubicTo(s * 0.34, s * 0.86, s * 0.20, s * 0.74, s * 0.20, s * 0.52)
    path.lineTo(s * 0.20, s * 0.26)
    path.closeSubpath()
    _poly(p, path)
    path2 = QPainterPath()
    path2.moveTo(s * 0.38, s * 0.52)
    path2.lineTo(s * 0.47, s * 0.61)
    path2.lineTo(s * 0.64, s * 0.42)
    _poly(p, path2, QColor("#047857"))


def _draw_run(p, path, s):
    path.moveTo(s * 0.34, s * 0.24)
    path.lineTo(s * 0.76, s * 0.50)
    path.lineTo(s * 0.34, s * 0.76)
    path.closeSubpath()
    p.fillPath(path, ACCENT)


def _draw_monitor(p, path, s):
    path.moveTo(s * 0.16, s * 0.80)
    path.lineTo(s * 0.84, s * 0.80)
    path.moveTo(s * 0.16, s * 0.80)
    path.lineTo(s * 0.16, s * 0.18)
    p.drawPath(path)
    line = QPainterPath()
    line.moveTo(s * 0.24, s * 0.62)
    line.lineTo(s * 0.40, s * 0.48)
    line.lineTo(s * 0.55, s * 0.56)
    line.lineTo(s * 0.80, s * 0.28)
    _poly(p, line, ACCENT)


def _draw_post(p, path, s):
    # stacked layers
    for dy in (0.30, 0.47, 0.64):
        path.moveTo(s * 0.16, s * dy)
        path.lineTo(s * 0.50, s * (dy - 0.12))
        path.lineTo(s * 0.84, s * dy)
        path.lineTo(s * 0.50, s * (dy + 0.12))
        path.closeSubpath()
    _poly(p, path)


def _draw_settings(p, path, s):
    p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.16, s * 0.16)
    for k in range(8):
        import math

        angle = k * math.pi / 4
        x1 = s * 0.5 + math.cos(angle) * s * 0.26
        y1 = s * 0.5 + math.sin(angle) * s * 0.26
        x2 = s * 0.5 + math.cos(angle) * s * 0.36
        y2 = s * 0.5 + math.sin(angle) * s * 0.36
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
    _poly(p, path)


def _draw_tools(p, path, s):
    # wrench: open-end crescent + handle (painterly outline)
    path.addEllipse(s * 0.16, s * 0.16, s * 0.36, s * 0.36)
    path.moveTo(s * 0.42, s * 0.42)
    path.lineTo(s * 0.80, s * 0.80)
    path.moveTo(s * 0.62, s * 0.84)
    path.lineTo(s * 0.84, s * 0.62)
    _poly(p, path)


def _draw_reports(p, path, s):
    # page with a bar chart inside
    path.addRoundedRect(s * 0.18, s * 0.10, s * 0.64, s * 0.80, 2.5, 2.5)
    path.moveTo(s * 0.30, s * 0.62)
    path.lineTo(s * 0.30, s * 0.46)
    path.moveTo(s * 0.45, s * 0.62)
    path.lineTo(s * 0.45, s * 0.52)
    path.moveTo(s * 0.60, s * 0.62)
    path.lineTo(s * 0.60, s * 0.36)
    path.moveTo(s * 0.75, s * 0.62)
    path.lineTo(s * 0.75, s * 0.28)
    _poly(p, path)


def _draw_predict(p, path, s):
    # trend line rising with two points
    path.moveTo(s * 0.14, s * 0.78)
    path.lineTo(s * 0.36, s * 0.55)
    path.lineTo(s * 0.54, s * 0.66)
    path.lineTo(s * 0.84, s * 0.26)
    path.moveTo(s * 0.66, s * 0.24)
    path.lineTo(s * 0.86, s * 0.24)
    path.lineTo(s * 0.86, s * 0.44)
    _poly(p, path)


def _draw_terminal(p, path, s):
    # rounded frame with a chevron prompt and an underscore
    path.addRoundedRect(s * 0.12, s * 0.16, s * 0.76, s * 0.68, 3.5, 3.5)
    path.moveTo(s * 0.27, s * 0.37)
    path.lineTo(s * 0.41, s * 0.50)
    path.lineTo(s * 0.27, s * 0.63)
    path.moveTo(s * 0.47, s * 0.63)
    path.lineTo(s * 0.68, s * 0.63)
    _poly(p, path)


def _draw_ai(p, path, s):
    # spark inside a rounded square — "agent"
    path.addRoundedRect(s * 0.16, s * 0.16, s * 0.68, s * 0.68, 4.0, 4.0)
    c = s * 0.5
    path.moveTo(c, s * 0.28)
    path.lineTo(c, s * 0.44)
    path.moveTo(c, s * 0.56)
    path.lineTo(c, s * 0.72)
    path.moveTo(s * 0.28, c)
    path.lineTo(s * 0.44, c)
    path.moveTo(s * 0.56, c)
    path.lineTo(s * 0.72, c)
    _poly(p, path)


def _draw_generator(p, path, s):
    # rounded square with a lightning bolt — "instant generation"
    path.addRoundedRect(s * 0.16, s * 0.16, s * 0.68, s * 0.68, 4.0, 4.0)
    path.moveTo(s * 0.57, s * 0.26)
    path.lineTo(s * 0.41, s * 0.55)
    path.lineTo(s * 0.53, s * 0.55)
    path.lineTo(s * 0.43, s * 0.76)
    path.lineTo(s * 0.63, s * 0.45)
    path.lineTo(s * 0.51, s * 0.45)
    _poly(p, path)


def _draw_notifications(p, path, s):
    # bell with a clapper — unmistakable at 18px
    body = QPainterPath()
    body.moveTo(s * 0.30, s * 0.62)
    body.lineTo(s * 0.30, s * 0.46)
    body.cubicTo(s * 0.30, s * 0.30, s * 0.40, s * 0.24, s * 0.50, s * 0.24)
    body.cubicTo(s * 0.60, s * 0.24, s * 0.70, s * 0.30, s * 0.70, s * 0.46)
    body.lineTo(s * 0.70, s * 0.62)
    body.lineTo(s * 0.76, s * 0.68)
    body.lineTo(s * 0.24, s * 0.68)
    body.closeSubpath()
    _poly(p, body)
    clapper = QPainterPath()
    clapper.addEllipse(s * 0.44, s * 0.72, s * 0.12, s * 0.09)
    _poly(p, clapper)


def _draw_windows(p, path, s):
    # 2x2 window panes — the Windows mark, drawn as plain geometry
    for dx, dy in ((0.20, 0.20), (0.53, 0.20), (0.20, 0.53), (0.53, 0.53)):
        pane = QPainterPath()
        pane.addRoundedRect(s * dx, s * dy, s * 0.27, s * 0.27, 1.5, 1.5)
        _poly(p, pane)


def _draw_logo(p, path, s):
    # hexagonal foam cell cluster with wave
    import math

    cx, cy, r = s / 2, s / 2, s * 0.30
    for k in range(6):
        angle = math.pi / 6 + k * math.pi / 3
        x, y = cx + math.cos(angle) * r, cy + math.sin(angle) * r
        if k == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
        if k == 5:
            path.closeSubpath()
    _poly(p, path, ACCENT)
    wave = QPainterPath()
    wave.moveTo(s * 0.28, s * 0.55)
    wave.quadTo(s * 0.40, s * 0.40, s * 0.52, s * 0.55)
    wave.quadTo(s * 0.64, s * 0.70, s * 0.76, s * 0.55)
    _poly(p, wave, ACCENT)


ICON_BUILDERS = {
    "environment": _draw_environment,
    "case": _draw_case,
    "mesh": _draw_mesh,
    "models": _draw_models,
    "validation": _draw_validation,
    "run": _draw_run,
    "monitor": _draw_monitor,
    "post": _draw_post,
    "settings": _draw_settings,
    "tools": _draw_tools,
    "reports": _draw_reports,
    "predict": _draw_predict,
    "ai": _draw_ai,
    "terminal": _draw_terminal,
    "generator": _draw_generator,
    "notifications": _draw_notifications,
    "windows": _draw_windows,
    "logo": _draw_logo,
}


def icon(name: str, color: str | QColor = MUTED, size: int = 20) -> QIcon:
    builder = ICON_BUILDERS[name]
    qcolor = QColor(color) if isinstance(color, str) else color
    return QIcon(_pixmap(builder, qcolor, size))
