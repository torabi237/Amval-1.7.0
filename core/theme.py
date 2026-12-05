from PySide6.QtGui import QFontDatabase, QFont

def apply_theme(app):
    # تلاش برای بارگذاری فونت (در صورت وجود در پوشه assets)
    font_path = "assets/fonts/Vazirmatn-Regular.ttf"
    if os.path.exists(font_path):
        QFontDatabase.addApplicationFont(font_path)
        app.setFont(QFont("Vazirmatn", 10))

    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    
    app.setStyleSheet("""
        QMainWindow { background-color: #f1f5f9; }
        QWidget { font-family: 'Vazirmatn', 'Tahoma'; color: #334155; }
        
        /* هدر و منوها */
        QMenuBar { background-color: #ffffff; color: #1e293b; padding: 5px; }
        QMenuBar::item:selected { background-color: #e2e8f0; border-radius: 4px; }
        
        /* دکمه‌ها */
        QPushButton {
            background-color: #3b82f6; color: white; border: none;
            padding: 8px 16px; border-radius: 6px; font-weight: bold;
        }
        QPushButton:hover { background-color: #2563eb; }
        
        /* جداول و لیست‌ها */
        QTableWidget {
            background-color: white; border: 1px solid #cbd5e1;
            gridline-color: #e2e8f0; border-radius: 8px;
        }
        QHeaderView::section {
            background-color: #f8fafc; color: #475569;
            padding: 10px; border-bottom: 2px solid #e2e8f0;
        }
    """)
