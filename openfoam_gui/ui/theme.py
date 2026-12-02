"""Light, minimal, spacious theme for OpenFOAM GUI.

Palette
-------
Background  #f6f8fc   (soft blue-grey canvas)
Surface     #ffffff   (cards)
Border      #e3e8f0   (hairline)
Text        #1f2937   (slate-800)
Muted       #64748b   (slate-500)
Accent      #0e7490   (teal-700 — reads "engineering", calm, prints well)
Accent soft #ecfeff
Success     #047857   Warning #b45309   Danger #b91c1c
"""

from __future__ import annotations

from pathlib import Path

_ASSETS = Path(__file__).with_name("assets")

# Qt renders into device pixels; declaring this keeps text/icons crisp when the
# display is scaled (Windows 125%/150%, GNOME fractional scaling).
# The application must not use raster pixmaps above their natural size, so the
# theme also avoids fixed pixel sizes for text-heavy widgets.

APP_STYLE = """
* { font-family: "Segoe UI", "Ubuntu", "Noto Sans", "DejaVu Sans", sans-serif; }
QMainWindow, QWidget#root { background: #f6f8fc; }

/* ---------- top bar ---------- */
QFrame#topbar { background: #ffffff; border-bottom: 1px solid #e3e8f0; }
QLabel#appTitle { font-size: 17px; font-weight: 650; color: #0f172a; }
QLabel#appSubtitle { font-size: 11px; color: #64748b; letter-spacing: 0.04em; text-transform: uppercase; }

/* ---------- sidebar ---------- */
QFrame#sidebar { background: #ffffff; border-right: 1px solid #e3e8f0; }
QPushButton#navItem {
    background: transparent; border: none; border-radius: 10px;
    padding: 11px 12px; text-align: left; font-size: 13px; color: #334155;
    outline: none;
}
QPushButton#navItem:hover { background: #f1f5fb; }
QPushButton#navItem:checked { background: #ecfeff; color: #0e7490; font-weight: 650; }
QPushButton#navItem:focus { background: #f1f5fb; }
QLabel#navCaption {
    font-size: 10px; font-weight: 700; color: #94a3b8;
    letter-spacing: 0.09em; padding: 0 14px;
}

/* ---------- cards ---------- */
QFrame.card, QFrame#card {
    background: #ffffff; border: 1px solid #e3e8f0; border-radius: 12px;
}
QLabel.cardTitle { font-size: 14px; font-weight: 650; color: #0f172a; }
QLabel.cardSub { font-size: 12px; color: #64748b; }
QLabel.pageTitle { font-size: 22px; font-weight: 700; color: #0f172a; }
QLabel.pageSub { font-size: 13px; color: #475569; }

/* ---------- buttons ---------- */
QPushButton {
    background: #ffffff; border: 1px solid #d6dee9; border-radius: 9px;
    padding: 9px 16px; font-size: 13px; color: #1e293b; outline: none;
}
QPushButton:hover { border-color: #0e7490; color: #0e7490; }
QPushButton:pressed { background: #ecfeff; }
QPushButton:disabled { color: #a8b3c4; border-color: #e3e8f0; background: #f8fafc; }
QPushButton#primary {
    background: #0e7490; border: 1px solid #0e7490; color: #ffffff; font-weight: 650;
}
QPushButton#primary:hover { background: #155e75; border-color: #155e75; color: #ffffff; }
QPushButton#primary:disabled { background: #a5c8d1; border-color: #a5c8d1; }
QPushButton#danger {
    background: #ffffff; border: 1px solid #dc2626; color: #b91c1c; font-weight: 600;
}
QPushButton#danger:hover { background: #fef2f2; }
QPushButton#success { background: #047857; border: 1px solid #047857; color: #ffffff; font-weight: 650; }
QPushButton#success:hover { background: #065f46; border-color: #065f46; }
QPushButton#link { border: none; color: #0e7490; background: transparent; padding: 4px 2px; }
QPushButton#link:hover { color: #155e75; text-decoration: underline; }

/* ---------- inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background: #ffffff; border: 1px solid #d6dee9; border-radius: 8px;
    padding: 8px 10px; font-size: 13px; color: #0f172a; selection-background-color: #bae6fd;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QPlainTextEdit:focus, QTextEdit:focus { border-color: #0e7490; }
QComboBox::drop-down { border: none; width: 26px; }

/* ---------- spin boxes ----------
   QSS cannot draw triangles (no transform, no triangle borders), so the
   arrows ship as painted SVG-less PNG assets at 1x and 2x for HiDPI screens.
   Styling the sub-controls also gives a predictable hit area at any scale;
   leaving them native produced glyph-size artifacts at some DPI settings. */
QSpinBox, QDoubleSpinBox { padding-right: 26px; }
/* QSS has no percentage sizing: "height: 50%" silently collapses the
   up-button and the down-arrow ends up painted in its place (which looked like
   two identical "v" arrows). Use a fixed height that fits the control. */
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 22px; height: 14px;
    border: none; border-left: 1px solid #e3e8f0;
    border-top-right-radius: 7px; background: #ffffff;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: padding; subcontrol-position: bottom right;
    width: 22px; height: 14px;
    border: none; border-left: 1px solid #e3e8f0;
    border-bottom-right-radius: 7px; background: #ffffff;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background: #ecfeff; }
QSpinBox::up-arrow { image: url("@SPIN_UP@"); width: 10px; height: 10px; }
QDoubleSpinBox::up-arrow { image: url("@SPIN_UP@"); width: 10px; height: 10px; }
QSpinBox::down-arrow { image: url("@SPIN_DOWN@"); width: 10px; height: 10px; }
QDoubleSpinBox::down-arrow { image: url("@SPIN_DOWN@"); width: 10px; height: 10px; }

/* ---------- scroll areas ---------- */
QScrollArea#pageScroll { background: transparent; }
QScrollArea#pageScroll > QWidget > QWidget { background: transparent; }
QScrollBar:vertical {
    background: transparent; width: 11px; margin: 2px 2px 2px 0;
}
QScrollBar::handle:vertical {
    background: #cbd5e1; border-radius: 4px; min-height: 32px;
}
QScrollBar::handle:vertical:hover { background: #94a3b8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; border: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal {
    background: transparent; height: 11px; margin: 0 2px 2px 2px;
}
QScrollBar::handle:horizontal {
    background: #cbd5e1; border-radius: 4px; min-width: 32px;
}
QScrollBar::handle:horizontal:hover { background: #94a3b8; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; border: none; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QStatusBar { background: #ffffff; border-top: 1px solid #e3e8f0; color: #475569; font-size: 11px; }

/* ---------- tabs ---------- */
QTabWidget::pane { border: 1px solid #e3e8f0; border-radius: 10px; background: #ffffff; top: -1px; }
QTabBar::tab {
    background: transparent; padding: 9px 18px; border-radius: 8px;
    margin-right: 4px; font-size: 12px; color: #475569;
}
QTabBar::tab:selected { background: #ecfeff; color: #0e7490; font-weight: 650; }

/* ---------- group boxes ---------- */
QGroupBox {
    border: 1px solid #e3e8f0; border-radius: 10px; margin-top: 12px;
    padding-top: 12px; background: #ffffff; font-weight: 600; color: #1e293b;
}
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #334155; }
"""

def stylesheet() -> str:
    """APP_STYLE with asset URLs resolved to absolute paths.

    QSS ``url()`` is relative to the *process* working directory, not to this
    module, so relative paths broke as soon as the app was launched from
    anywhere else (and every icon silently disappeared).
    """
    return (
        APP_STYLE
        .replace("@SPIN_UP@", (_ASSETS / "spin-up.png").as_posix())
        .replace("@SPIN_DOWN@", (_ASSETS / "spin-down.png").as_posix())
    )
