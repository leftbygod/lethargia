CSS="""
* {font-family:'Nunito','Segoe UI';font-size:14px;color:#e8e8ec;outline:0;}
QWidget {background:transparent;}
#matte{background:transparent;}
QDialog,#overlay,QMessageBox {background:#151618;}
#bar {background:rgba(1,5,15,12);border:0;}
QStackedWidget {border:0;border-left:1px solid #323337;border-top:1px solid #323337;}
#sidebar {background:rgba(1,5,15,12);border:0;}
#workspace {border-top:1px solid #636469;border-left:1px solid #636469;}
#sideList {background:rgba(50,51,54,30);border-right:1px solid #323337;}
#detail {background:rgba(50,51,55,34);}
QLabel {border:none;}
QToolTip,QMenu,QComboBox QAbstractItemView {background:#242529;color:#eeeef1;border:1px solid #404147;padding:6px;selection-background-color:#393c45;}
QMenu::item {padding:7px 14px;} QMenu::item:selected {background:#383941;}
QPushButton,QLineEdit,QComboBox {background:rgba(255,255,255,11);border:1px solid rgba(255,255,255,24);border-radius:6px;padding:5px 11px;}
QPushButton {font-weight:600;text-align:center;}
QLineEdit,QComboBox {background:#202124;border:1px solid #303136;}
QComboBox::drop-down {width:0;border:0;}
#bar QComboBox,#bar #go {font-size:13px;padding:0 10px;}
#bar #go {padding:0 12px;}
QPushButton:hover,QComboBox:hover,#quiet:hover,#row:hover {background:#33353a;border-color:#494b52;}
QPushButton:pressed {background:#3a3b42;}
QPushButton:disabled {color:#797b84;}
QLineEdit:focus {border:1px solid #79869f;}
#tool,#win,#exit {background:transparent;border:none;padding:0;border-radius:6px;font-size:17px;}
#tool:hover,#win:hover {background:#303136;}
#tool:checked,#quiet:checked,#row:checked {background:#333640;color:#e6e9f9;}
#exit:hover {background:#af3941;}
#go {color:#dae2ff;background:rgba(152,175,250,32);border-color:rgba(177,192,247,60);}
#go:hover {background:rgba(157,181,255,57);border-color:rgba(178,197,252,95);}
#go:disabled {color:#9396a4;}
#row {text-align:center;background:transparent;border:1px solid transparent;}
#box {border-left:1px solid #323337;}
#card {background:#1d1e21;border:1px solid transparent;border-radius:6px;}
#card:hover {background:#26272b;border-color:#404249;}
#enabledCard,#disabledCard {background:#1d1e21;border:1px solid #313236;border-radius:6px;}
#enabledCard {background:#1c2423;border-color:#344540;}
#disabledCard:hover,#enabledCard:hover {border-color:#646871;}
#hot {border-bottom:1px solid rgba(255,255,255,20);}
#title {font-size:23px;font-weight:700;}
#h2 {font-size:17px;font-weight:700;}
#strong {font-size:14px;font-weight:700;}
#dim {font-size:13px;color:#a8a9b0;}
#cap {font-size:11px;font-weight:700;letter-spacing:1px;color:#a4a6ae;}
#mint {font-size:13px;color:#a1dbbf;font-weight:600;}
#rose {font-size:13px;color:#cfabae;}
#warn {font-size:13px;color:#e7bf8c;}
#key {color:#d7deee;background:#303238;border-radius:4px;padding:4px 8px;font-weight:600;font-size:13px;}
QCheckBox {min-height:25px;}
QScrollArea {border:none;}
QScrollBar:vertical {width:5px;background:transparent;} QScrollBar::handle:vertical {background:#45474d;border-radius:2px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
"""


CSS+='\nQDialog#notice {background:#171b23;border:1px solid #444d61;} QSpinBox {color:white;background:#20232b;border:1px solid #414659;padding:5px;}'
