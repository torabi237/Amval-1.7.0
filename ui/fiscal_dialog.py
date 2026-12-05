"""Review year closing, make a safety backup and close on a cancellable worker."""
from PyQt6.QtCore import QThread, pyqtSignal, Qt
from PyQt6.QtWidgets import (QDialog, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QProgressBar, QMessageBox, QHeaderView)
from core.presentation import fa_text, fa_number
from database.db_manager import DatabaseManager
from services.fiscal_service import FiscalService, FiscalError, BASELINE_YEAR, closed_at_label
from services.backup_service import BackupService, BackupError
from ui.widgets import action_button, page_header, section_card


class FiscalCloseJob(QThread):
    progress = pyqtSignal(int,int)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, path, year, username, parent=None):
        super().__init__(parent)
        self.path,self.year,self.username = path,year,username

    def advance(self, done, total):
        if self.isInterruptionRequested():
            raise FiscalError('بستن سال لغو شد؛ هیچ مانده‌ای تثبیت نشد.')
        self.progress.emit(done,total)

    def run(self):
        db = None
        try:
            db = DatabaseManager(self.path)
            if self.username:
                row = db.conn.execute('SELECT role,is_active,must_change_password FROM users WHERE username=?',
                                      (self.username,)).fetchone()
                if not row or row['role']!='admin' or not row['is_active'] or row['must_change_password']:
                    raise FiscalError('حساب مدیر برای بستن سال معتبر نیست.')
            result = FiscalService(db).close_year(self.year,username=self.username,progress=self.advance)
        except Exception as error:
            self.failed.emit(str(error))
        else:
            self.succeeded.emit(result)
        finally:
            if db:
                db.close()


class FiscalDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.service = FiscalService(window.db,window.auth)
        self.job = None
        self.changed = False
        self.setWindowTitle('بستن سال مالی و سوابق سنوات')
        self.resize(1060, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        header, _ = page_header(
            'بستن سال مالی و سوابق سنوات',
            'مبلغ و تاریخ هزینه‌ها و ذخیره ثبت‌شده پس از بستن قفل می‌شوند و مانده به سال بعد منتقل می‌شود. '
            'گزارش سال بسته‌شده محفوظ می‌ماند و تغییر نرخ و روش روی آن اثر ندارد.', 'check')
        layout.addWidget(header)
        self.table = QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(['سال مالی','تعداد دارایی','بهای تمام‌شده','استهلاک سال',
                                             'ذخیره پایان سال','ارزش دفتری','ثبت‌کننده / زمان بستن'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        card, card_layout = section_card('سال‌های مالی ثبت‌شده', name='file')
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName('Muted')
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        actions = QHBoxLayout()
        self.report_button = action_button('گزارش سال انتخاب‌شده',self.show_year)
        self.close_year_button = action_button('',self.close_year,role='primary')
        self.exit_button = action_button('بستن پنجره',self.reject)
        actions.addWidget(self.report_button)
        actions.addStretch()
        actions.addWidget(self.close_year_button)
        actions.addWidget(self.exit_button)
        footer = QFrame()
        footer.setObjectName('DialogFooter')
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addLayout(actions)
        layout.addWidget(footer)
        self.reload()

    def reload(self):
        self.records = self.service.periods()
        self.next_year = self.records[-1]['fiscal_year']+1 if self.records else BASELINE_YEAR
        self.table.setRowCount(len(self.records))
        for i,row in enumerate(self.records):
            values = [row['fiscal_year'],row['asset_count'],row['total_cost'],
                      'جزئیات در فایل افتتاحیه موجود نیست' if row['kind']=='baseline' else row['total_depreciation'],
                      row['total_accumulated'],row['total_book_value'],
                      f"{row['closed_by'] or 'مدیر'}\n{closed_at_label(row['closed_at'])}"]
            for j,value in enumerate(values):
                self.table.setItem(i,j,QTableWidgetItem(fa_number(value,0,j in (2,3,4,5)) if isinstance(value,(int,float)) else fa_text(value)))
        self.table.resizeRowsToContents()
        if self.records:
            self.table.selectRow(len(self.records)-1)
        self.close_year_button.setText('تثبیت مانده پایان ۱۴۰۴' if self.next_year==BASELINE_YEAR
                                     else f'بستن سال {fa_number(self.next_year)} و انتقال مانده')
        allowed = not self.window.auth or bool(self.window.auth.current_user and self.window.auth.current_user.is_admin)
        self.close_year_button.setEnabled(allowed and self.next_year<=1600 and self.job is None)
        self.report_button.setEnabled(bool(self.records) and self.job is None)
        self.status.setText('تا پیش از تکمیل فایل نهایی، مانده ۱۴۰۴ را نبندید.' if not self.records else
                            f'سال بعدی قابل بستن: {fa_number(self.next_year)} — گزارش سنوات از نسخه قطعی خوانده می‌شود.')

    def show_year(self):
        if self.job:
            return
        row = self.table.currentRow()
        if row>=0:
            self.window.year.setValue(self.records[row]['fiscal_year'])
            self.accept()

    def close_year(self):
        if self.job:
            return
        if not self.window._ensure_session():
            return
        try:
            username = self.service.require_admin()
            if self.window.db.path==':memory:':
                raise FiscalError('بستن سال در بانک آزمایشی حافظه‌ای از این فرم پشتیبانی نمی‌شود.')
        except FiscalError as error:
            QMessageBox.warning(self,'بستن سال',fa_text(error))
            return
        year = self.next_year
        message = (f'سال {fa_number(year)} بسته و مانده آن به {fa_number(year+1)} منتقل شود؟\n'
                   'همه دارایی‌ها و هزینه‌های این سال بررسی شده‌اند؟ مبلغ و تاریخ هزینه‌ها و ذخیره ثبت‌شده قفل می‌شوند.\n'
                   'گزارش‌ها محفوظ می‌مانند. پیش از بستن نسخه پشتیبان تهیه می‌شود.')
        if QMessageBox.question(self,'تأیید بستن سال',message,
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        try:
            backup = self.window.backup_service or BackupService(self.window.db,self.window.auth)
            self.backup_path = backup.create_manual_backup(backup.auto_directory/backup.filename(f'before_close_{year}'))
        except BackupError as error:
            QMessageBox.warning(self,'بستن سال انجام نشد',fa_text(error))
            return
        self.close_year_button.setEnabled(False)
        self.report_button.setEnabled(False)
        self.exit_button.setText('لغو عملیات')
        self.progress.setRange(0,0)
        self.progress.show()
        self.status.setText('ثبت نسخه قطعی اطلاعات و محاسبات به‌صورت دسته‌ای…')
        self.job = FiscalCloseJob(self.window.db.path,year,username,self)
        self.job.progress.connect(self.advance)
        self.job.succeeded.connect(self.succeeded)
        self.job.failed.connect(self.failed)
        self.job.finished.connect(self.finished)
        self.job.start()

    def advance(self, done, total):
        self.progress.setRange(0,max(1,total))
        self.progress.setValue(done)
        self.status.setText(f'ثبت {fa_number(done)} از {fa_number(total)} دارایی')

    def succeeded(self, record):
        self.changed = True
        if self.window.year.value()==record['fiscal_year']:
            self.window.refresh()
        else:
            self.window.year.setValue(record['fiscal_year'])
        self.reload()
        self.status.setText(f"سال {fa_number(record['fiscal_year'])} بسته شد؛ مانده برای سال بعد محفوظ است.\n"
                            f'بک‌آپ پیش از بستن: {self.backup_path}')

    def failed(self, error):
        self.reload()
        self.status.setText(fa_text(error))
        QMessageBox.warning(self,'بستن سال انجام نشد',fa_text(error))

    def finished(self):
        job,self.job = self.job,None
        if job:
            job.deleteLater()
        self.progress.hide()
        self.exit_button.setText('بستن پنجره')
        message = self.status.text()
        self.reload()
        self.status.setText(message)

    def reject(self):
        if self.job:
            self.job.requestInterruption()
            self.status.setText('در حال لغو و بازگرداندن عملیات؛ لطفاً منتظر بمانید…')
            return
        super().reject()

    def closeEvent(self,event):
        if self.job:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
