"""Obsidian and electric-cobalt desktop theme."""

CYBER_THEME = r"""
* { font-family: "Segoe UI"; font-size: 13px; }
QWidget { background: #090B10; color: #E8EEF8; }
QMainWindow { background: #090B10; }
QLabel { background: transparent; }
QLabel#pageTitle { color: #F7FAFF; font-size: 27px; font-weight: 700; }
QLabel#muted { color: #8C9AAF; }
QWidget#sidebar { background: #0C1018; border-right: 1px solid #1E293B; }
QWidget#topbar { background: #0D1119; border-bottom: 1px solid #1E293B; }
QPushButton {
 color: #F3F7FC; background: #151B27; border: 1px solid #273449;
 border-radius: 9px; min-height: 36px; padding: 8px 18px; font-weight: 600;
}
QPushButton:hover { background: #192A45; border-color: #38BDF8; color: #FFFFFF; }
QPushButton:pressed { background: #183774; border-color: #60A5FA; }
QPushButton:disabled { background: #11151D; color: #64748B; border-color: #1B2432; }
QPushButton#primaryButton {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1D4ED8, stop:1 #2563EB);
 border: 1px solid #38BDF8; color: white; min-height: 36px; padding: 8px 18px;
}
QPushButton#primaryButton:hover {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #2563EB, stop:1 #38BDF8);
}
QPushButton#successButton {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #047857, stop:1 #1D4ED8);
 border: 1px solid #38BDF8; min-height: 36px; padding: 8px 18px;
}
QPushButton#warningButton {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #92400E, stop:1 #9F1239);
 border: 1px solid #FBBF24; min-height: 36px; padding: 8px 18px;
}
QPushButton#dangerButton {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #991B1B, stop:1 #BE123C);
 border: 1px solid #FB7185; min-height: 36px; padding: 8px 18px;
}
QPushButton#compactButton { min-height: 36px; padding: 6px 9px; }
QPushButton#filmstripActionButton { min-height: 36px; padding: 2px 0; font-size: 9px; }
QPushButton#aiActionButton {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #1D4ED8, stop:1 #2563EB);
 border: 1px solid #38BDF8; color: white; min-height: 36px; padding: 6px 8px;
 font-size: 12px;
}
QPushButton#navButton {
 background: transparent; border: 1px solid transparent; text-align: left;
 min-height: 36px; padding: 8px 12px; color: #A7B4CA;
}
QPushButton#navButton:hover { background: #111B2B; border-color: #26364D; color: #EAF7FF; }
QPushButton#navButton[active="true"] {
 background: #111E34; border-left: 3px solid #2563EB; color: #EAF7FF;
}
QFrame#card, QFrame#glassCard {
 background: #11151F; border: 1px solid #1E293B; border-radius: 12px;
}
QFrame#glassCard:hover, QFrame#card:hover { border-color: #2563EB; }
QFrame#heroBanner {
 background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #101827, stop:0.6 #111B2D, stop:1 #142443);
 border: 1px solid #263B5B; border-radius: 16px;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
 background: #0D121B; border: 1px solid #253247; border-radius: 8px; padding: 7px;
 selection-background-color: #2563EB;
}
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox QAbstractItemView { background: #11151F; border: 1px solid #27364B; selection-background-color: #173A70; }
QSlider::groove:horizontal { height: 5px; background: #253247; border-radius: 2px; }
QSlider::handle:horizontal { background: #38BDF8; width: 14px; margin: -5px 0; border-radius: 7px; }
QProgressBar { background: #101620; border: 1px solid #253247; border-radius: 6px; height: 10px; text-align: center; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2563EB, stop:1 #38BDF8); border-radius: 5px; }
QProgressBar#aiProgress { height: 14px; font-size: 10px; }
QTabWidget::pane { background: #0D1119; border: 1px solid #1E293B; border-radius: 9px; }
QTabBar::tab { background: #11151F; color: #9BAAC1; padding: 8px 10px; border: 1px solid #1E293B; border-bottom: 0; }
QTabBar::tab:selected { background: #15223A; color: #F1F7FF; border-color: #2563EB; }
QTabWidget#compactTabs QTabBar::tab { padding: 7px 6px; }
QTabWidget#compactTabs QTabBar { qproperty-usesScrollButtons: false; }
QListWidget, QTreeWidget, QTableWidget, QScrollArea { background: #0D1119; border: 1px solid #1E293B; border-radius: 8px; }
QScrollBar:vertical { width: 8px; background: #090B10; margin: 3px; }
QScrollBar::handle:vertical { background: #334155; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #2563EB; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 8px; background: #090B10; margin: 3px; }
QScrollBar::handle:horizontal { background: #334155; border-radius: 4px; min-width: 28px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QWidget#filmstripItem { background: #11151F; border: 1px solid #1E293B; border-radius: 10px; }
QStatusBar { background: #0D1119; border-top: 1px solid #1E293B; color: #9BB0C8; }
"""
