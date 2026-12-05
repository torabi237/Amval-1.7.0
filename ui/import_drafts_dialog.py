"""Review and repair uploaded incomplete rows inside the application."""
from copy import deepcopy
import sqlite3

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QScrollArea,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from core.asset_catalog import ASSET_GROUPS, class_label
from core.depreciation import METHOD_LABELS, METHOD_SL
from core.presentation import fa_text
from services import io_service as io
from ui.widgets import PersianLineEdit, action_button, fit_to_screen, page_header, section_card

ASSET_FIELDS = [('title','شرح دارایی'), ('account_code','حساب'), ('tag_number','شماره اموال'),
    ('reserve_account_code','کد حساب ذخیره'), ('purchase_date','تاریخ خرید کامل شمسی'),
    ('cost','قیمت خرید — ریال'), ('prior_depreciation','ذخیره پایان ۱۴۰۴ — ریال'),
    ('useful_life','مدت سال استهلاک'), ('rate','نرخ استهلاک — درصد'), ('prior_months','مدت به ماه')]
COST_EDIT_FIELDS = [('parent_code','شناسه ورود دارایی مادر'), ('entry_id','شناسه هزینه'),
    ('title','شرح هزینه'), ('purchase_date','تاریخ خرید کامل شمسی'), ('cost','مبلغ هزینه — ریال'),
    ('prior_depreciation','ذخیره پایان ۱۴۰۴ — ریال'), ('useful_life','مدت سال استهلاک'),
    ('rate','نرخ استهلاک — درصد'), ('prior_months','مدت به ماه'), ('salvage','ارزش اسقاط — ریال')]


class DraftEditorDialog(QDialog):
    def __init__(self, service, draft_id, parent=None):
        super().__init__(parent)
        self.service, self.draft_id = service, draft_id
        self.record = service.get(draft_id)
        self.original = self.record['payload']
        self.revision = self.record['revision']
        self.setWindowTitle('اصلاح اطلاعات بارگذاری‌شده')
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(780, 800)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        header, _ = page_header(
            'اصلاح اطلاعات بارگذاری‌شده',
            fa_text(f"{self.record['source_name']} — {self.record['sheet_name']} — سطر {self.record['row_number']}"),
            'edit')
        layout.addWidget(header)
        self.error = QLabel(fa_text(self.record['error']))
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color: #b45309;')
        layout.addWidget(self.error)
        tabs = QTabWidget()
        page = QWidget()
        form = QFormLayout(page)
        self.edits = {}
        fields = self.original['fields']
        cost = self.original['kind'] == 'cost'
        labels = list(COST_EDIT_FIELDS if cost else ASSET_FIELDS)
        if not cost and not self.original.get('accounting'):
            labels.insert(0, ('asset_code','شناسه ورود'))
            labels.extend([('operation_date','تاریخ بهره‌برداری'), ('salvage','ارزش اسقاط — ریال'),
                ('account_name','نام حساب'), ('custody_kind','وضعیت تحویل — عمومی یا شخص'),
                ('custodian','تحویل‌گیرنده'), ('custody_date','تاریخ تحویل')])
        for key, label in labels:
            edit = PersianLineEdit(str(fields.get(key,'')))
            if key.endswith('date'):
                edit.setPlaceholderText('مانند ۱۴۰۴/۰۲/۱۵')
            self.edits[key] = edit
            form.addRow(label, edit)
        self.group = QComboBox()
        for key, (_, label, _) in ASSET_GROUPS.items():
            self.group.addItem(label,key)
        raw_group = fields.get('asset_group') or self.original.get('choices',{}).get('group','unclassified')
        try:
            group = io._group(raw_group)
        except ValueError:
            group = raw_group
            self.group.addItem('نیازمند اصلاح: '+fa_text(raw_group),raw_group)
        self.group.setCurrentIndex(self.group.findData(group))
        if not cost:
            form.addRow('گروه دارایی',self.group)
        self.method = QComboBox()
        for key, label in METHOD_LABELS.items():
            self.method.addItem(label,key)
        raw_method = fields.get('method') or self.original.get('choices',{}).get('method',METHOD_SL)
        try:
            method = io._method(raw_method)
        except ValueError:
            method = raw_method
            self.method.addItem('نیازمند اصلاح: '+fa_text(raw_method),raw_method)
        self.method.setCurrentIndex(self.method.findData(method))
        form.addRow('روش استهلاک',self.method)
        self.overwrite = QCheckBox('اگر دارایی یا هزینه قبلاً ثبت شده، اطلاعات موجود به‌روزرسانی شود')
        form.addRow(self.overwrite)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        tabs.addTab(scroll,'تکمیل اطلاعات')
        original = QPlainTextEdit()
        original.setReadOnly(True)
        original.setPlainText('\n'.join(f'{key}: {value}' for key,value in self.original['raw'].items()))
        tabs.addTab(original,'اطلاعات اصلی فایل')
        layout.addWidget(tabs)
        hint = QLabel('ذخیره موقت با اطلاعات ناقص هم ممکن است. پس از «تکمیل و ثبت»، ردیف وارد اموال و محاسبات می‌شود.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QHBoxLayout()
        buttons.addWidget(action_button('ذخیره موقت اصلاحات',self.save_temporary))
        buttons.addWidget(action_button('تکمیل و ثبت',self.complete))
        buttons.addWidget(action_button('بستن',self.reject))
        layout.addLayout(buttons)
        fit_to_screen(self)

    def payload(self):
        result = deepcopy(self.original)
        for key, edit in self.edits.items():
            result['fields'][key] = edit.text().strip()
        if result['kind'] != 'cost':
            group = self.group.currentData()
            result['fields']['asset_group'] = group
            if 'asset_class' in result['fields'] and group in ASSET_GROUPS:
                result['fields']['asset_class'] = class_label(group)
        result['fields']['method'] = self.method.currentData()
        return result

    def save_temporary(self):
        try:
            message = self.service.save(self.draft_id,self.payload(),expected_revision=self.revision)
            self.revision = self.service.get(self.draft_id)['revision']
            self.error.setText(fa_text('اصلاحات ذخیره شد. '+message))
        except (ValueError,sqlite3.Error) as error:
            self.error.setText(fa_text(error))

    def complete(self):
        try:
            self.service.complete(self.draft_id,self.payload(),overwrite=self.overwrite.isChecked(),
                                  expected_revision=self.revision)
        except (ValueError,io.ImportFormatError,sqlite3.Error) as error:
            message = 'شماره برچسب یا شناسه ورود قبلاً ثبت شده است.' if isinstance(error,sqlite3.IntegrityError) else str(error)
            self.error.setText(fa_text(message))
            return
        self.accept()


class ImportDraftsDialog(QDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service, self.page_number, self.rows = service, 0, []
        self.setWindowTitle('نواقص ورود — اصلاح پس از بارگذاری')
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(1150, 780)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        header, _ = page_header(
            'نواقص ورود',
            'تمام ردیف‌های ناقص فایل در برنامه نگهداری شده‌اند و با خروج از برنامه باقی می‌مانند. '
            'برای اصلاح، ردیف را باز کنید. ردیف نیازمند بررسی تا تکمیل و ثبت، در جمع اموال و استهلاک وارد نمی‌شود.', 'file')
        layout.addWidget(header)
        tools = QHBoxLayout()
        self.search = PersianLineEdit()
        self.search.setPlaceholderText('جستجوی شرح، حساب یا نام فایل…')
        tools.addWidget(self.search)
        self.status = QComboBox()
        for label, value in (('نیازمند بررسی','open'),('تکمیل‌شده','resolved'),('بایگانی‌شده','archived')):
            self.status.addItem(label,value)
        tools.addWidget(self.status)
        layout.addLayout(tools)
        self.table = QTableWidget(0,6)
        self.table.setHorizontalHeaderLabels(['فایل','سطر اکسل','شرح','حساب / شناسه مادر','نقص اطلاعات','شناسه ثبت‌شده'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for col, width in ((0,115),(1,70),(2,180),(3,115),(5,110)):
            self.table.setColumnWidth(col,width)
        self.table.horizontalHeader().setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        card, card_layout = section_card('ردیف‌های ناقص', name='file')
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)
        paging = QHBoxLayout()
        paging.addWidget(action_button('صفحه قبل',lambda:self.move(-1)))
        self.counter = QLabel()
        paging.addWidget(self.counter)
        paging.addWidget(action_button('صفحه بعد',lambda:self.move(1)))
        layout.addLayout(paging)
        actions = QHBoxLayout()
        actions.addWidget(action_button('باز کردن و اصلاح',self.edit_selected))
        actions.addWidget(action_button('بایگانی / بازگردانی برای بررسی',self.archive_selected))
        actions.addWidget(action_button('بستن',self.reject))
        layout.addLayout(actions)
        self.table.doubleClicked.connect(self.edit_selected)
        self.search.textChanged.connect(self.reset_page)
        self.status.currentIndexChanged.connect(self.reset_page)
        self.refresh()
        fit_to_screen(self)

    def reset_page(self,*_):
        self.page_number=0
        self.refresh()

    def refresh(self):
        search = self.search.text().strip()
        status = self.status.currentData()
        self.table.setColumnHidden(5,status!='resolved')
        total = self.service.count(search,status)
        self.page_number=min(self.page_number,max(0,(total-1)//100))
        self.rows=self.service.page(search,status,self.page_number*100,100)
        self.table.setRowCount(len(self.rows))
        for index,row in enumerate(self.rows):
            for col,key in enumerate(('source_name','row_number','display_title','account_code','error','resolved_code')):
                item=QTableWidgetItem(fa_text(row[key]))
                item.setToolTip(fa_text(row[key]))
                self.table.setItem(index,col,item)
            self.table.setRowHeight(index,60)
        self.counter.setText(fa_text(f'صفحه {self.page_number+1} از {max(1,(total+99)//100)} — {total} ردیف'))

    def move(self,direction):
        self.page_number=max(0,self.page_number+direction)
        self.refresh()

    def selected(self):
        row=self.table.currentRow()
        return self.rows[row] if 0<=row<len(self.rows) else None

    def edit_selected(self,*_):
        row=self.selected()
        if not row or row['status']!='open':
            return
        DraftEditorDialog(self.service,row['id'],self).exec()
        self.refresh()

    def archive_selected(self):
        row=self.selected()
        if not row or row['status']=='resolved':
            return
        try:
            self.service.archive(row['id'],reopen=row['status']=='archived')
        except ValueError as error:
            QMessageBox.warning(self,'نواقص ورود',fa_text(error))
        self.refresh()
