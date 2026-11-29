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
QComboBox QAbstractItemView {
    border: 1px solid #d6dee9; border-radius: 8px; background: #ffffff;
    selection-background-color: #ecfeff; selection-color: #0e7490;
}
QLabel#fieldLabel { font-size: 12px; font-weight: 600; color: #334155; }
QLabel#hintLabel { font-size: 11px; color: #64748b; }

/* ---------- tables ---------- */
QTableWidget, QTableView {
    background: #ffffff; border: 1px solid #e3e8f0; border-radius: 10px;
    gridline-color: #eef1f6; selection-background-color: #ecfeff; selection-color: #0e7490;
    font-size: 12px;
}
QHeaderView::section {
    background: #f8fafc; border: none; border-bottom: 1px solid #e3e8f0;
    padding: 8px 10px; font-weight: 650; font-size: 11px;
    color: #475569; letter-spacing: 0.03em;
}

/* ---------- console ---------- */
QPlainTextEdit#console {
    background: #f8fafc; border: 1px solid #e3e8f0; border-radius: 10px;
    font-family: "JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px; color: #1e293b; padding: 10px;
}

/* ---------- status chips ---------- */
QFrame#chip { border-radius: 12px; padding: 0px; }
QLabel#chipOk { color: #047857; font-weight: 650; font-size: 12px; }
QLabel#chipBad { color: #b91c1c; font-weight: 650; font-size: 12px; }
QLabel#chipInfo { color: #0e7490; font-weight: 600; font-size: 12px; }

/* ---------- progress ---------- */
QProgressBar {
    background: #eef1f6; border: none; border-radius: 4px; height: 8px;
    text-align: center; font-size: 10px; color: transparent;
}
QProgressBar::chunk { background: #0e7490; border-radius: 4px; }

/* ---------- splitter / scroll ---------- */
QSplitter::handle { background: #e3e8f0; width: 1px; }
QScrollArea { border: none; background: transparent; }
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
