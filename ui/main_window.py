from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QWidget, QLabel, 
                               QListWidget, QStackedWidget, QPushButton)
from PySide6.QtCore import Qt

class Ui_MainWindow:
    def setup_ui(self, window):
        window.setWindowTitle("سامانه اموال | نسخه ۱.۷.۰")
        window.resize(1200, 800)
        
        central_widget = QWidget()
        window.setCentralWidget(central_widget)
        layout = QHBoxLayout(central_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # سایدبار سمت راست
        sidebar = self.create_sidebar()
        layout.addWidget(sidebar)
        
        # محتوای اصلی
        self.content_area = QStackedWidget()
        self.content_area.setStyleSheet("background-color: white; border-radius: 10px; margin: 15px;")
        self.init_pages()
        layout.addWidget(self.content_area, 1)
        
    def create_sidebar(self):
        sidebar = QWidget()
        sidebar.setFixedWidth(250)
        sidebar.setStyleSheet("background-color: #1e293b; color: white;")
        v_layout = QVBoxLayout(sidebar)
        
        title = QLabel("مدیریت اموال")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: bold; margin: 20px 0; color: #60a5fa;")
        v_layout.addWidget(title)
        
        self.menu_list = QListWidget()
        self.menu_list.addItems(["داشبورد", "ثبت دارایی جدید", "محاسبه استهلاک", "گزارشات سالانه"])
        self.menu_list.setStyleSheet("background: transparent; border: none; color: #cbd5e1;")
        self.menu_list.currentRowChanged.connect(self.change_page)
        v_layout.addWidget(self.menu_list)
        
        return sidebar

    def init_pages(self):
        # صفحه داشبورد
        dashboard = QWidget()
        d_layout = QVBoxLayout(dashboard)
        d_layout.addWidget(QLabel("به سامانه مدیریت استهلاک خوش آمدید"))
        self.content_area.addWidget(dashboard)
        
        # صفحات دیگر را اینجا اضافه کنید...
        for i in range(3):
            placeholder = QWidget()
            self.content_area.addWidget(placeholder)

    def change_page(self, index):
        self.content_area.setCurrentIndex(index)
