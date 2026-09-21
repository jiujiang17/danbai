"""集中保存样式，避免在页面构造代码中夹杂大量 QSS。"""

APP_STYLE = """
QMainWindow, QWidget#root {
    background: #eef2f7;
    color: #172033;
    font-size: 14px;
}
QFrame#sidebar {
    background: #172033;
    border: 0;
}
QLabel#brand {
    color: white;
    font-size: 20px;
    font-weight: 800;
    padding: 8px;
}
QPushButton#navButton {
    background: transparent;
    color: #cbd5e1;
    border: 0;
    border-radius: 7px;
    padding: 11px 14px;
    text-align: left;
}
QPushButton#navButton:hover, QPushButton#navButton:checked {
    color: white;
    background: #2a3955;
}
QPushButton {
    background: #2563eb;
    color: white;
    border: 0;
    border-radius: 7px;
    padding: 8px 14px;
}
QPushButton:hover { background: #1d4ed8; }
QPushButton:checked { background: #b45309; }
QLabel#pageTitle { font-size: 25px; font-weight: 800; }
QLabel#panelTitle, QLabel#cardTitle { font-size: 15px; font-weight: 700; }
QLabel#mutedText { color: #667085; }
QFrame#cameraPanel, QFrame#tubeCard, QFrame#settingsCard {
    background: white;
    border: 1px solid #d8e0ea;
    border-radius: 10px;
}
QFrame#tubeCard[lowLevel="true"] { border: 2px solid #ef8354; }
QProgressBar {
    border: 0;
    border-radius: 6px;
    background: #e7edf4;
    height: 12px;
    text-align: center;
}
QProgressBar::chunk { background: #2f80ed; border-radius: 6px; }
QSpinBox, QSlider { min-height: 28px; }
QSplitter::handle { background: #d8e0ea; }
"""

