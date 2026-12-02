"""Application identity and the logo, in one place.

The app had three disconnected identities: a vector logo drawn inline by
``ui/icons.py``, a packaged ``.ico`` for the installer, and a ``.desktop`` file
whose ``Icon=`` name had to be supplied by the packaging step. Nothing set the
*window* icon at runtime, so the taskbar showed a generic Python icon on Linux
and the default Qt icon on Windows.

This module makes the mark a single source of truth:

* :func:`logo_pixmap` renders the mark at any size from one description, so it
  stays crisp at 16px (title bar) and 512px (installer) with no asset drift.
* :func:`app_icon` builds a multi-resolution ``QIcon`` (16/24/32/48/64/128/256)
  for the window and taskbar.
* :func:`write_icon_assets` regenerates the committed PNG/ICO files so packaging
  and the app can never disagree about what the product looks like.

The mark itself: a teal rounded tile with the OpenFOAM "swirl" suggestion — a
pair of nested arcs around a solid core — plus the mesh diagonal that reads as
"structured CFD mesh" even at 16px.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

# Brand palette (matches ui/theme.py accents).
INK = QColor("#0f172a")
TEAL_DEEP = QColor("#0e7490")
TEAL = QColor("#0891b2")
CYAN = QColor("#22d3ee")
PAPER = QColor("#ffffff")

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)

APP_NAME = "OpenFOAM GUI"
APP_ID = "openfoam-gui"
APP_DESKTOP_ID = "openfoam-gui"  # StartupWMClass / .desktop Icon name


def draw_mark(painter: QPainter, size: int, *, tile: bool = True) -> None:
    """Paint the brand mark into a ``size``×``size`` square.

    Everything is proportional to ``size`` so the same code produces a legible
    16px favicon and a 512px installer image.
    """
    s = float(size)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if tile:
        radius = s * 0.24
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, s, s), radius, radius)
        gradient = QLinearGradient(QPointF(0, 0), QPointF(s, s))
        gradient.setColorAt(0.0, TEAL_DEEP)
        gradient.setColorAt(1.0, TEAL)
        painter.fillPath(path, gradient)

    # Colours depend on the surface: on the teal tile the strokes are light; on
    # a bare (transparent) surface they must be dark or they vanish, which is
    # what happened to the first version of this mark on white backgrounds.
    outer_color = CYAN if tile else TEAL_DEEP
    inner_color = PAPER if tile else TEAL
    core_color = PAPER if tile else INK
    mesh_color = QColor(255, 255, 255, 190) if tile else QColor(14, 116, 144, 150)

    # Stroke widths are capped so the mark stays elegant when rendered large.
    stroke = min(0.085, 10.0 / max(s, 1.0)) * s
    painter.setBrush(Qt.BrushStyle.NoBrush)

    outer_pen = QPen(outer_color)
    outer_pen.setWidthF(max(1.4, stroke))
    outer_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(outer_pen)
    painter.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 40 * 16, 250 * 16)

    inner_pen = QPen(inner_color)
    inner_pen.setWidthF(max(1.2, stroke * 0.82))
    inner_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(inner_pen)
    painter.drawArc(QRectF(s * 0.335, s * 0.335, s * 0.33, s * 0.33), 220 * 16, 230 * 16)

    # Core.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(core_color)
    painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.075, s * 0.075)

    # Mesh diagonal: the structured-grid hint, only when there is room for it.
    if s >= 24:
        mesh_pen = QPen(mesh_color)
        mesh_pen.setWidthF(max(0.8, s * 0.022))
        painter.setPen(mesh_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(s * 0.28, s * 0.72), QPointF(s * 0.72, s * 0.28))
        painter.drawLine(QPointF(s * 0.28, s * 0.60), QPointF(s * 0.60, s * 0.28))


def logo_image(size: int, tile: bool = True) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        draw_mark(painter, size, tile=tile)
    finally:
        painter.end()
    return image


def logo_pixmap(size: int, ratio: float = 1.0, tile: bool = True) -> QPixmap:
    """A pixmap at ``size`` logical pixels for the given device pixel ratio."""
    target = max(1, int(round(size * ratio)))
    image = logo_image(target, tile=tile)
    image.setDevicePixelRatio(ratio)
    return QPixmap.fromImage(image)


def app_icon() -> QIcon:
    """Multi-resolution icon for the window, taskbar and dock."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(logo_pixmap(size))
    return icon


def brand_name(version: str | None = None) -> str:
    """Window title: product name, runtime family, and version when known."""
    if version:
        return f"{APP_NAME} — Foundation v14  ·  v{version}"
    return APP_NAME


# ------------------------------------------------------------- asset pipeline
def assets_dir() -> Path:
    """Where committed brand assets live (``openfoam_gui/ui/assets``)."""
    return Path(__file__).resolve().parent.parent / "ui" / "assets"


def write_icon_assets(directory: Path | None = None) -> list[Path]:
    """Regenerate PNG + ICO assets from the vector mark.

    Keeps the shipped installer icon, the Linux hicolor sizes and the in-app
    mark byte-identical, so a change to the brand is one edit plus this call.
    """
    from PySide6.QtGui import QGuiApplication  # local: needs an application

    if QGuiApplication.instance() is None:
        raise RuntimeError("write_icon_assets() needs a QGuiApplication")

    target = Path(directory) if directory else assets_dir()
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        path = target / f"app-{size}.png"
        logo_image(size).save(str(path))
        written.append(path)

    # ICO container: Qt writes .ico when the image list is supplied via QIcon?
    # It does not, so build the ICO by hand (PNG-compressed entries are valid
    # since Vista and are read by every supported Windows version).
    ico = target / "openfoam-gui.ico"
    _write_ico(ico, [16, 24, 32, 48, 64, 128, 256])
    written.append(ico)
    return written


def _write_ico(path: Path, sizes: list[int]) -> None:
    import struct

    pngs: list[tuple[int, bytes]] = []
    for size in sizes:
        image = logo_image(size)
        from PySide6.QtCore import QBuffer, QByteArray

        buffer = QBuffer()
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        pngs.append((size, bytes(QByteArray(buffer.data()))))

    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = len(header) + 16 * len(pngs)
    entries = b""
    payload = b""
    for size, data in pngs:
        entries += struct.pack(
            "<BBBBHHII",
            0 if size >= 256 else size,  # width (0 means 256)
            0 if size >= 256 else size,
            0,  # palette
            0,  # reserved
            1,  # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        payload += data
        offset += len(data)
    path.write_bytes(header + entries + payload)


__all__ = [
    "APP_DESKTOP_ID",
    "APP_ID",
    "APP_NAME",
    "ICON_SIZES",
    "app_icon",
    "assets_dir",
    "brand_name",
    "draw_mark",
    "logo_image",
    "logo_pixmap",
    "write_icon_assets",
]
