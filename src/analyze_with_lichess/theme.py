"""Approved neutral Light/Dark interface colors."""


def stylesheet(dark=False):
    if dark:
        bg, surface, control, text, secondary, hover, focus = "#202020", "#2A2A2A", "#353535", "#F5F5F5", "#D2D2D2", "#424242", "#75BAFF"
        disabled_text, disabled_bg, disabled_border, danger = "#A3A3A3", "#262626", "#555555", "#FFB7B7"
    else:
        bg, surface, control, text, secondary, hover, focus = "#F2F2F2", "#FFFFFF", "#FFFFFF", "#171717", "#484848", "#E6E6E6", "#005FCC"
        disabled_text, disabled_bg, disabled_border, danger = "#696969", "#E6E6E6", "#B8B8B8", "#A51B1B"
    return f"""
        QWidget {{ background: {bg}; color: {text}; font-family: 'Segoe UI'; font-size: 11pt; }}
        QLabel#title {{ font-size: 21pt; font-weight: 650; }}
        QLabel#subtitle, QLabel#hint {{ color: {secondary}; }}
        QLabel#error {{ color: {danger}; }}
        QPushButton {{ background: {control}; border: 1px solid #858585; border-radius: 5px; padding: 8px 14px; }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:focus, QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 2px solid {focus}; }}
        QPushButton#primary {{ background: #007BFF; color: #FFFFFF; font-weight: 600; }}
        QPushButton#primary:hover {{ background: #0069D9; }}
        QPushButton:checked {{ border: 2px solid {focus}; }}
        QPushButton:disabled, QPushButton#primary:disabled, QLineEdit:disabled, QComboBox:disabled {{ color: {disabled_text}; background: {disabled_bg}; border-color: {disabled_border}; }}
        QLineEdit, QComboBox, QPlainTextEdit {{ background: {control}; padding: 7px; border: 1px solid #858585; border-radius: 4px; }}
        QTableView {{ background: {surface}; alternate-background-color: {bg}; gridline-color: #858585; border: 1px solid #858585; selection-background-color: #007BFF; selection-color: white; }}
        QHeaderView::section {{ background: {control}; color: {text}; padding: 8px; border: 0; border-bottom: 1px solid #858585; }}
        QGroupBox {{ background: {surface}; border: 1px solid #858585; border-radius: 6px; margin-top: 12px; padding-top: 14px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; }}
        QProgressBar {{ border: 1px solid #858585; border-radius: 4px; text-align: center; min-height: 18px; }}
        QProgressBar::chunk {{ background: #007BFF; }}
        QCheckBox::indicator {{ width: 17px; height: 17px; }}
        QToolTip {{ background: {surface}; color: {text}; border: 1px solid #858585; }}
    """
