import csv
from html import escape
import hashlib
import json
import sqlite3
import sys
import unicodedata
import uuid
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtGui import QImage, QPainter, QPixmap, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QMainWindow, QMessageBox, QProgressDialog,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from engine import H, W, LETTERS, connect, layout, pages, paint, save_sheet, scan, score

AR = Qt.LayoutDirection.RightToLeft
LTR = Qt.LayoutDirection.LeftToRight
HEADERS = ['رقم الطالب', 'الاسم', 'الصحيحة', 'الدرجة', 'من', 'النسبة %', 'الحالة', 'المصدر']
STATE = {'': 'فارغ', '?': 'تظليل غير واضح', '*': 'اختيارات متعددة'}
STYLE = '''
QWidget { color: #172c35; font-size: 14px; font-family: "Segoe UI", "Noto Sans Arabic", sans-serif; }
QMainWindow, QDialog { background: #f0f5f4; }
QFrame#rail { background: #103c40; border-radius: 14px; }
QFrame#rail QLabel { color: #ffffff; }
QLabel#brand { font-size: 25px; font-weight: bold; }
QLabel#heading { font-size: 22px; font-weight: bold; }
QLabel#muted { color: #426369; }
QLabel#stats { background: #dceee9; color: #154c48; padding: 12px; border-radius: 8px; }
QPushButton { background: white; border: 1px solid #b7d0cc; border-radius: 7px; padding: 7px 14px; }
QPushButton:hover { background: #e4f3ef; }
QPushButton:disabled { color: #687c7b; background: #e7eeee; }
QPushButton[primary="true"] { color: white; background: #087469; border: 1px solid #087469; }
QPushButton[primary="true"]:hover { background: #095b54; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: white; border: 1px solid #b7d0cc; border-radius: 6px; padding: 5px; }
QTableWidget, QListWidget, QScrollArea { background: white; border: 1px solid #cfdfdd; border-radius: 7px; }
QHeaderView::section { background: #dceee9; padding: 7px; border: 0; }
QTableWidget { alternate-background-color: #f1f8f6; selection-background-color: #087469; selection-color: white; }
QListWidget::item { padding: 8px; }
QListWidget::item:selected { background: #087469; color: white; }
QTabWidget::pane { border: 1px solid #cfdfdd; border-radius: 6px; background: #f9fbfa; }
QTabBar::tab { padding: 10px 20px; background: #e4efed; }
QTabBar::tab:selected { background: #087469; color: white; }
'''


def button(label, action, primary=False):
    widget = QPushButton(label)
    widget.setProperty('primary', primary)
    widget.clicked.connect(action)
    return widget


def label(value, role='muted'):
    widget = QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def spin(low, high, value, decimal=False):
    widget = QDoubleSpinBox() if decimal else QSpinBox()
    widget.setLayoutDirection(LTR)
    widget.setRange(low, high)
    widget.setValue(value)
    if decimal:
        widget.setDecimals(2)
    return widget


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.setAlternatingRowColors(True)
    widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def default_exam():
    return dict(title='امتحان جديد', token=uuid.uuid4().hex, questions=30, choices=4,
                digits=6, key=[], weights=[], penalty=0.0)


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.exam = None
        self.setMinimumSize(250, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, event):
        if self.exam is None:
            return
        painter = QPainter(self)
        scale = min((self.width()-20)/W, (self.height()-20)/H)
        painter.translate((self.width()-W*scale)/2, (self.height()-H*scale)/2)
        painter.scale(scale, scale)
        paint(painter, self.exam)


class Review(QDialog):
    def __init__(self, parent, exam, row):
        super().__init__(parent)
        self.setWindowTitle('مراجعة ورقة الإجابة')
        self.resize(940, 690)
        self.exam = exam
        self.saved = None
        self.positions = layout(exam)
        self.image = QImage.fromData(row['image']) if row and row['image'] else QImage()
        answers = json.loads(row['answers']) if row else [''] * exam['questions']
        outer = QVBoxLayout(self)
        form = QFormLayout()
        self.student = QLineEdit(row['student'] if row else '')
        self.student.setLayoutDirection(LTR)
        self.name = QLineEdit(row['name'] if row else '')
        form.addRow('رقم الطالب', self.student)
        form.addRow('اسم الطالب', self.name)
        outer.addLayout(form)
        outer.addWidget(label('اختر السؤال لرؤية التظليل في الصورة. اعتمد الورقة بعد حسم الحالات الملتبسة وإدخال رقم الطالب.'))
        split = QSplitter()
        self.grid = table(['السؤال', 'الإجابة', 'المفتاح'])
        self.grid.setRowCount(len(answers))
        self.choices = []
        for i, answer in enumerate(answers):
            self.grid.setItem(i, 0, QTableWidgetItem(str(i+1)))
            choice = QComboBox()
            for value in ['', *LETTERS[:exam['choices']], '?', '*']:
                choice.addItem(STATE.get(value, value), value)
            choice.setCurrentIndex(choice.findData(answer))
            self.choices.append(choice)
            self.grid.setCellWidget(i, 1, choice)
            self.grid.setItem(i, 2, QTableWidgetItem(exam['key'][i]))
        split.addWidget(self.grid)
        box = QWidget()
        images = QVBoxLayout(box)
        self.crop = QLabel()
        self.crop.setAlignment(Qt.AlignmentFlag.AlignCenter)
        images.addWidget(self.crop)
        scroll = QScrollArea()
        pict = QLabel('إدخال يدوي')
        pict.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self.image.isNull():
            pict.setPixmap(QPixmap.fromImage(self.image).scaledToWidth(360, Qt.TransformationMode.SmoothTransformation))
        scroll.setWidget(pict)
        scroll.setWidgetResizable(True)
        images.addWidget(scroll)
        split.addWidget(box)
        split.setSizes([480, 400])
        outer.addWidget(split, 1)
        self.grid.currentCellChanged.connect(self.show_crop)
        first = next((i for i, a in enumerate(answers) if a in ('?', '*')), 0)
        self.grid.setCurrentCell(first, 0)
        actions = QHBoxLayout()
        actions.addWidget(button('اعتماد وحفظ', lambda: self.finish(True), True))
        actions.addWidget(button('حفظ للمراجعة', lambda: self.finish(False)))
        actions.addStretch()
        actions.addWidget(button('إلغاء', self.reject))
        outer.addLayout(actions)

    def show_crop(self, row, *_):
        if row < 0 or self.image.isNull():
            return
        pts = self.positions[row]
        x, y = pts[0]
        crop = self.image.copy(round(x)-17, round(y)-12, round(pts[-1][0]-x)+34, 25)
        self.crop.setPixmap(QPixmap.fromImage(crop).scaledToHeight(50, Qt.TransformationMode.SmoothTransformation))

    def finish(self, approved):
        answers = [choice.currentData() for choice in self.choices]
        student = ''.join(str(unicodedata.decimal(c)) if c.isdecimal() else c
                          for c in self.student.text().strip())
        if approved and (not student or any(a in ('?', '*') for a in answers)):
            QMessageBox.warning(self, 'المراجعة', 'أدخل رقم الطالب واختر إجابة أو «فارغ» لكل حالة ملتبسة.')
            return
        self.saved = student, self.name.text().strip(), json.dumps(answers), int(approved)
        self.accept()


class Main(QMainWindow):
    def __init__(self, database):
        super().__init__()
        self.db_path = Path(database)
        self.db = connect(database)
        self.exam = None
        self.exam_id = None
        self.setWindowTitle('مصحّح | أوراق الإجابة والدرجات')
        self.resize(1220, 780)
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(15)
        rail = QFrame()
        rail.setObjectName('rail')
        rail.setFixedWidth(220)
        side = QVBoxLayout(rail)
        side.setContentsMargins(14, 20, 14, 14)
        side.addWidget(label('مصحّح', 'brand'))
        side.addWidget(label('أوراق الإجابة والدرجات'))
        side.addSpacing(14)
        side.addWidget(button('＋ امتحان جديد', self.new_exam, True))
        side.addWidget(label('الامتحانات المحفوظة'))
        self.exams = QListWidget()
        self.exams.currentRowChanged.connect(self.select_exam)
        side.addWidget(self.exams, 1)
        side.addWidget(button('نسخ احتياطي', self.backup))
        side.addWidget(button('استيراد نسخة احتياطية', self.restore))
        outer.addWidget(rail)
        body = QVBoxLayout()
        self.heading = label('', 'heading')
        body.addWidget(self.heading)
        self.tabs = QTabWidget()
        body.addWidget(self.tabs, 1)
        outer.addLayout(body, 1)
        self.build_design()
        self.build_key()
        self.build_results()
        self.refresh_exams()
        if not self.ids:
            self.new_exam()

    def build_design(self):
        page = QWidget()
        split = QHBoxLayout(page)
        formbox = QWidget()
        formbox.setMaximumWidth(370)
        formbox.setMinimumWidth(280)
        stack = QVBoxLayout(formbox)
        stack.addWidget(label('تصميم ورقة الإجابة', 'heading'))
        stack.addWidget(label('حدّد عدد الأسئلة والخيارات. يظهر النموذج على ورقة A4 مع رمز الامتحان وعلامات المحاذاة.'))
        form = QFormLayout()
        self.title = QLineEdit()
        self.questions = spin(1, 102, 30)
        self.options = spin(2, 6, 4)
        self.digits = spin(0, 8, 6)
        form.addRow('عنوان الامتحان', self.title)
        form.addRow('عدد الأسئلة', self.questions)
        form.addRow('الخيارات لكل سؤال', self.options)
        form.addRow('خانات رقم الطالب', self.digits)
        stack.addLayout(form)
        stack.addWidget(label('اختر ٠ للإدخال اليدوي لرقم الطالب.'))
        self.lock_hint = label('بعد استيراد الأوراق تُثبّت أبعاد النموذج.')
        stack.addWidget(self.lock_hint)
        stack.addWidget(button('حفظ التصميم', self.save_design, True))
        stack.addWidget(button('تصدير ورقة الإجابة PDF', self.export_sheet))
        stack.addStretch()
        split.addWidget(formbox)
        self.preview = Preview()
        split.addWidget(self.preview, 1)
        self.title.textChanged.connect(self.update_preview)
        for item in (self.questions, self.options, self.digits):
            item.valueChanged.connect(self.update_preview)
        self.tabs.addTab(page, '١. تصميم الورقة')

    def build_key(self):
        page = QWidget()
        stack = QVBoxLayout(page)
        stack.addWidget(label('مفتاح التصحيح', 'heading'))
        stack.addWidget(label('اختر الإجابة الصحيحة ووزن كل سؤال. يُخصم المقدار المحدد من الإجابات الخاطئة وتبدأ الدرجة النهائية من صفر.'))
        toolbar = QHBoxLayout()
        toolbar.addWidget(label('خصم لكل إجابة خاطئة'))
        self.penalty = spin(0, 100, 0, True)
        toolbar.addWidget(self.penalty)
        toolbar.addStretch()
        toolbar.addWidget(button('لصق مفتاح', self.paste_key))
        toolbar.addWidget(button('حفظ المفتاح', self.save_key, True))
        stack.addLayout(toolbar)
        self.key_grid = table(['السؤال', 'الإجابة الصحيحة', 'الوزن'])
        stack.addWidget(self.key_grid, 1)
        self.tabs.addTab(page, '٢. مفتاح التصحيح')

    def build_results(self):
        page = QWidget()
        stack = QVBoxLayout(page)
        stack.addWidget(label('التصحيح وإصدار الدرجات', 'heading'))
        stack.addWidget(label('استورد صور الأوراق أو ملفات PDF، ثم افتح أي صف لمراجعة الإجابات واعتمادها.'))
        top = QHBoxLayout()
        top.addWidget(button('استيراد الأوراق', self.import_scans, True))
        top.addWidget(button('إدخال يدوي', lambda: self.review(None)))
        top.addWidget(label('عتبة التظليل %'))
        self.threshold = spin(20, 85, 42)
        top.addWidget(self.threshold)
        top.addStretch()
        stack.addLayout(top)
        self.stats = label('', 'stats')
        stack.addWidget(self.stats)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('بحث برقم الطالب أو الاسم')
        self.search.textChanged.connect(self.populate_results)
        filters.addWidget(self.search, 1)
        self.filter = QComboBox()
        self.filter.addItems(['جميع الأوراق', 'بانتظار المراجعة', 'معتمدة'])
        self.filter.currentIndexChanged.connect(self.populate_results)
        filters.addWidget(self.filter)
        filters.addWidget(button('مراجعة المحدد', self.review_selected))
        filters.addWidget(button('اعتماد الأوراق الواضحة', self.approve_clear))
        filters.addWidget(button('حذف المحدد', self.delete_selected))
        stack.addLayout(filters)
        self.results = table(HEADERS)
        self.results.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.results.cellDoubleClicked.connect(lambda *_: self.review_selected())
        stack.addWidget(self.results, 1)
        export = QHBoxLayout()
        export.addWidget(button('إصدار الدرجات Excel', lambda: self.export_results('xlsx'), True))
        export.addWidget(button('تصدير CSV', lambda: self.export_results('csv')))
        export.addWidget(button('كشف PDF', lambda: self.export_results('pdf')))
        export.addStretch()
        stack.addLayout(export)
        self.tabs.addTab(page, '٣. التصحيح والدرجات')

    def note(self, text):
        self.statusBar().showMessage(text, 7000)

    def warning(self, text):
        QMessageBox.warning(self, 'مصحّح', str(text))

    def refresh_exams(self, target=None):
        rows = self.db.execute('SELECT * FROM exams ORDER BY id DESC').fetchall()
        self.ids = [row['id'] for row in rows]
        self.exams.blockSignals(True)
        self.exams.clear()
        self.exams.addItems([json.loads(row['config'])['title'] for row in rows])
        self.exams.blockSignals(False)
        if rows:
            self.exams.setCurrentRow(self.ids.index(target) if target in self.ids else 0)

    def new_exam(self):
        with self.db:
            cursor = self.db.execute('INSERT INTO exams(config) VALUES (?)', (json.dumps(default_exam()),))
        self.refresh_exams(cursor.lastrowid)
        self.tabs.setCurrentIndex(0)

    def select_exam(self, index):
        if index < 0:
            return
        self.exam_id = self.ids[index]
        self.exam = json.loads(self.db.execute('SELECT config FROM exams WHERE id=?', (self.exam_id,)).fetchone()[0])
        self.title.setText(self.exam['title'])
        self.questions.setValue(self.exam['questions'])
        self.options.setValue(self.exam['choices'])
        self.digits.setValue(self.exam['digits'])
        self.update_preview()
        self.load_key()
        self.populate_results()

    def draft(self):
        return dict(self.exam, title=self.title.text().strip(), questions=self.questions.value(),
                    choices=self.options.value(), digits=self.digits.value())

    def update_preview(self, *_):
        if self.exam:
            self.preview.exam = self.draft()
            self.preview.update()

    def update_exam(self, data):
        with self.db:
            self.db.execute('UPDATE exams SET config=? WHERE id=?', (json.dumps(data), self.exam_id))
        self.exam = data

    def save_design(self):
        data = self.draft()
        if not data['title']:
            self.warning('أدخل عنوان الامتحان.')
            return False
        if any(data[k] != self.exam[k] for k in ('questions', 'choices', 'digits')):
            if self.paper_rows():
                self.warning('أبعاد النموذج مثبتة لوجود أوراق محفوظة.')
                return False
            data['key'] = []
            data['weights'] = []
        self.update_exam(data)
        item = self.exams.currentItem()
        if item:
            item.setText(data['title'])
        self.heading.setText(data['title'])
        if self.key_grid.rowCount() != data['questions'] or any(
                combo.count() != data['choices']+1 for combo, _ in self.key_controls):
            self.load_key()
        self.note('تم حفظ التصميم')
        return True

    def export_sheet(self):
        if not self.save_design():
            return
        path, _ = QFileDialog.getSaveFileName(self, 'تصدير ورقة الإجابة', 'answer-sheet.pdf', 'PDF (*.pdf)')
        if path:
            try:
                save_sheet(path, self.exam)
                self.note('تم إنشاء ورقة الإجابة للطباعة')
            except (OSError, RuntimeError) as exc:
                self.warning(exc)

    def load_key(self):
        exam = self.exam
        self.key_grid.clearContents()
        self.key_grid.setRowCount(exam['questions'])
        self.penalty.setValue(exam['penalty'])
        self.key_controls = []
        for i in range(exam['questions']):
            item = QTableWidgetItem(str(i+1))
            self.key_grid.setItem(i, 0, item)
            combo = QComboBox()
            combo.addItems(['—', *LETTERS[:exam['choices']]])
            if exam['key']:
                combo.setCurrentText(exam['key'][i])
            weight = spin(.01, 1000, exam['weights'][i] if exam['weights'] else 1, True)
            self.key_grid.setCellWidget(i, 1, combo)
            self.key_grid.setCellWidget(i, 2, weight)
            self.key_controls.append((combo, weight))

    def paste_key(self):
        from PySide6.QtWidgets import QInputDialog
        value, ok = QInputDialog.getMultiLineText(self, 'لصق مفتاح', 'أدخل الإجابات مثل A B C D')
        if not ok:
            return
        values = value.upper().replace(',', '').replace('،', '')
        values = ''.join(values.split())
        if len(values) != len(self.key_controls) or any(v not in LETTERS[:self.exam['choices']] for v in values):
            self.warning('يجب أن يطابق عدد الحروف عدد الأسئلة، وأن تكون من خيارات النموذج.')
            return
        for (combo, _), answer in zip(self.key_controls, values):
            combo.setCurrentText(answer)

    def save_key(self):
        answers = [combo.currentText() for combo, _ in self.key_controls]
        if '—' in answers:
            self.warning('أكمل الإجابات الصحيحة لكل الأسئلة قبل حفظ المفتاح.')
            return
        updated = dict(self.exam, key=answers, weights=[w.value() for _, w in self.key_controls],
                       penalty=self.penalty.value())
        if updated != self.exam and self.paper_rows():
            reply = QMessageBox.question(self, 'تحديث الدرجات', 'سيعاد احتساب الدرجات بالمفتاح الجديد. هل تريد الحفظ؟')
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.update_exam(updated)
        self.populate_results()
        self.note('تم حفظ المفتاح وحساب الدرجات')

    def paper_rows(self):
        return self.db.execute('SELECT id, student, name, answers, source, approved FROM papers WHERE exam=? ORDER BY id', (self.exam_id,)).fetchall()

    def values(self, row):
        correct, grade, maximum = score(self.exam, json.loads(row['answers']))
        return [row['student'], row['name'], correct, grade, maximum,
                round(100*grade/maximum, 2) if maximum else 0,
                'معتمدة' if row['approved'] else 'بانتظار المراجعة', row['source']]

    def populate_results(self, *_):
        if self.exam is None:
            return
        self.heading.setText(self.exam['title'])
        rows = self.paper_rows()
        approved = [row for row in rows if row['approved']]
        grades = [self.values(row)[5] for row in approved]
        average = f'   •   متوسط المعتمدة {sum(grades)/len(grades):.2f}%' if grades else ''
        self.stats.setText(f'{len(rows)} ورقة   •   {len(approved)} معتمدة   •   {len(rows)-len(approved)} للمراجعة{average}')
        for widget in (self.questions, self.options, self.digits):
            widget.setEnabled(not rows)
        match = self.search.text().strip().casefold()
        status = self.filter.currentIndex()
        shown = [r for r in rows if (status == 0 or bool(r['approved']) == (status == 2))
                 and (match in r['student'].casefold() or match in r['name'].casefold())]
        self.results.clearContents()
        self.results.setRowCount(len(shown))
        self.result_rows = shown
        for i, row in enumerate(shown):
            for j, value in enumerate(self.values(row)):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.results.setItem(i, j, item)

    def require_key(self):
        if self.exam['key']:
            return True
        self.warning('احفظ مفتاح التصحيح لهذا الامتحان أولاً.')
        self.tabs.setCurrentIndex(1)
        return False

    def import_scans(self):
        if not self.require_key():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, 'اختيار الصور أو ملفات PDF', '',
                                               'صور ومستندات (*.pdf *.png *.jpg *.jpeg *.bmp *.webp)')
        if not paths:
            return
        progress = QProgressDialog('قراءة أوراق الإجابة', 'إيقاف', 0, len(paths), self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        added, duplicates, failures = 0, 0, []
        for i, path in enumerate(paths):
            if progress.wasCanceled():
                break
            progress.setValue(i)
            filename = Path(path).name
            try:
                for page, gray in pages(path):
                    QApplication.processEvents()
                    if progress.wasCanceled():
                        break
                    source = f'{filename} [{page}]'
                    try:
                        fingerprint = hashlib.sha256(str(gray.shape).encode() + gray.tobytes()).hexdigest()
                        if self.db.execute('SELECT 1 FROM papers WHERE exam=? AND fingerprint=?',
                                           (self.exam_id, fingerprint)).fetchone():
                            duplicates += 1
                            continue
                        student, answers, image = scan(gray, self.exam, self.threshold.value()/100)
                        if student and self.db.execute('SELECT 1 FROM papers WHERE exam=? AND student=?',
                                                       (self.exam_id, student)).fetchone():
                            student = ''
                            failures.append(f'{source} — رقم طالب مكرر. حُفظت الورقة للمراجعة.')
                        with self.db:
                            self.db.execute(
                                'INSERT INTO papers(exam, student, answers, source, image, fingerprint) VALUES (?,?,?,?,?,?)',
                                (self.exam_id, student, json.dumps(answers), source, image, fingerprint))
                        added += 1
                    except (ValueError, RuntimeError, sqlite3.Error) as exc:
                        failures.append(f'{source} — {exc}')
            except Exception as exc:
                failures.append(f'{filename} — {exc}')
        progress.close()
        self.populate_results()
        dialog = QMessageBox(self)
        dialog.setWindowTitle('استيراد الأوراق')
        dialog.setText(f'تم حفظ {added} ورقة للمراجعة، وتجاوز {duplicates} نسخة مطابقة.')
        if failures:
            dialog.setInformativeText(f'{len(failures)} ملاحظة أو خطأ. افتح التفاصيل للاطلاع عليها.')
            dialog.setDetailedText('\n'.join(failures))
        dialog.exec()

    def review_selected(self):
        index = self.results.currentRow()
        if 0 <= index < len(self.result_rows):
            row = self.db.execute('SELECT * FROM papers WHERE id=?', (self.result_rows[index]['id'],)).fetchone()
            self.review(row)

    def review(self, row):
        if not self.require_key():
            return
        dialog = Review(self, self.exam, row)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                with self.db:
                    if row:
                        self.db.execute('UPDATE papers SET student=?,name=?,answers=?,approved=? WHERE id=?',
                                        (*dialog.saved, row['id']))
                    else:
                        self.db.execute('INSERT INTO papers(exam,student,name,answers,approved,source) VALUES(?,?,?,?,?,?)',
                                        (self.exam_id, *dialog.saved, 'إدخال يدوي'))
                self.populate_results()
                self.note('تم حفظ الورقة والدرجة')
                return
            except sqlite3.IntegrityError:
                self.warning('رقم الطالب مستخدم في ورقة أخرى في هذا الامتحان.')

    def approve_clear(self):
        ready = [row for row in self.paper_rows() if not row['approved'] and row['student']
                 and all(a not in ('?', '*') for a in json.loads(row['answers']))]
        if not ready:
            self.warning('لا توجد أوراق معلّقة تحمل أرقام طلاب وتخلو من حالات الالتباس المكتشفة.')
            return
        answer = QMessageBox.question(
            self, 'اعتماد دفعة أوراق',
            f'سيتم اعتماد {len(ready)} ورقة لها رقم طالب وتخلو من حالات الالتباس المكتشفة. '
            'هل تريد اعتمادها دفعة واحدة؟'
        )
        if answer == QMessageBox.StandardButton.Yes:
            with self.db:
                self.db.executemany('UPDATE papers SET approved=1 WHERE id=?', [(r['id'],) for r in ready])
            self.populate_results()
            self.note(f'تم اعتماد {len(ready)} ورقة')

    def delete_selected(self):
        index = self.results.currentRow()
        if not 0 <= index < len(self.result_rows):
            return
        answer = QMessageBox.question(self, 'حذف الورقة', 'هل تريد حذف الورقة والدرجة المحفوظة؟')
        if answer == QMessageBox.StandardButton.Yes:
            with self.db:
                self.db.execute('DELETE FROM papers WHERE id=?', (self.result_rows[index]['id'],))
            self.populate_results()

    def export_results(self, ext):
        rows = [self.values(r) for r in self.paper_rows() if r['approved']]
        if not rows:
            self.warning('اعتمد ورقة واحدة على الأقل لإصدار الدرجات.')
            return
        path, _ = QFileDialog.getSaveFileName(self, 'إصدار الدرجات', f'grades.{ext}', f'{ext.upper()} (*.{ext})')
        if not path:
            return
        try:
            if ext == 'xlsx':
                book = Workbook()
                sheet = book.active
                sheet.title = 'الدرجات'
                sheet.sheet_view.rightToLeft = True
                sheet.freeze_panes = 'A2'
                sheet.append(HEADERS)
                for row in rows:
                    sheet.append(row)
                    for cell in sheet[sheet.max_row]:
                        if isinstance(cell.value, str):
                            cell.data_type = 's'
                sheet.auto_filter.ref = sheet.dimensions
                for cell, width in zip(sheet[1], [17, 28, 14, 14, 12, 15, 18, 36]):
                    cell.font = Font(color='FFFFFF', bold=True)
                    cell.fill = PatternFill('solid', fgColor='087469')
                    sheet.column_dimensions[cell.column_letter].width = width
                book.save(path)
            elif ext == 'pdf':
                self.export_grade_pdf(path, rows)
            else:
                with open(path, 'w', encoding='utf-8-sig', newline='') as stream:
                    writer = csv.writer(stream)
                    writer.writerow(HEADERS)
                    for row in rows:
                        writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '-', '+', '@')) else v
                                         for v in row])
            self.note(f'تم إصدار {len(rows)} درجة')
        except (OSError, ValueError) as exc:
            self.warning(exc)

    def export_grade_pdf(self, path, rows):
        writer = QPdfWriter(str(path))
        writer.setResolution(96)
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setTitle(self.exam['title'])
        headings = ''.join(f'<th>{escape(v)}</th>' for v in HEADERS[:6])
        entries = ''.join('<tr>' + ''.join(f'<td>{escape(str(v))}</td>' for v in row[:6]) + '</tr>'
                          for row in rows)
        document = QTextDocument()
        document.setHtml(
            '<html><body style="font-size:11pt"><div dir="rtl" align="right">'
            f'<h2>كشف الدرجات</h2><p>{escape(self.exam["title"])}</p></div>'
            '<table dir="rtl" border="1" cellspacing="0" cellpadding="6" width="100%">'
            f'<thead><tr>{headings}</tr></thead><tbody>{entries}</tbody></table></body></html>'
        )
        document.print_(writer)
        if not Path(path).is_file() or Path(path).stat().st_size == 0:
            raise OSError('تعذر إنشاء كشف الدرجات.')

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, 'حفظ نسخة احتياطية', 'bubble-backup.sqlite3', 'SQLite (*.sqlite3)')
        if path:
            if Path(path).resolve() == self.db_path.resolve():
                self.warning('اختر ملفاً مختلفاً عن قاعدة البيانات الحالية.')
                return
            try:
                target = sqlite3.connect(path)
                try:
                    self.db.backup(target)
                finally:
                    target.close()
                self.note('تم حفظ النسخة الاحتياطية')
            except sqlite3.Error as exc:
                self.warning(exc)

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, 'استيراد نسخة احتياطية', '', 'SQLite (*.sqlite3)')
        if not path or Path(path).resolve() == self.db_path.resolve():
            return
        source = None
        try:
            source = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
            exams = source.execute('SELECT id, config FROM exams').fetchall()
            source.execute('SELECT id, exam, student, name, answers, source, image, approved, fingerprint FROM papers LIMIT 1')
            if source.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('النسخة الاحتياطية تالفة.')
            for _, config in exams:
                config = json.loads(config)
                if not default_exam().keys() <= config.keys():
                    raise ValueError('بيانات الامتحان غير متوافقة.')
            result = QMessageBox.question(self, 'استيراد نسخة احتياطية',
                                          'ستستبدل النسخة الاحتياطية جميع بيانات التطبيق الحالية. هل تريد المتابعة؟')
            if result != QMessageBox.StandardButton.Yes:
                return
            source.backup(self.db)
            self.refresh_exams()
            if not self.ids:
                self.new_exam()
            self.note('تم استيراد النسخة الاحتياطية')
        except (sqlite3.Error, OSError, ValueError) as exc:
            self.warning(exc)
        finally:
            if source:
                source.close()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('BubbleCorrector')
    app.setLayoutDirection(AR)
    app.setStyleSheet(STYLE)
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    folder.mkdir(parents=True, exist_ok=True)
    window = Main(folder / 'grades.sqlite3')
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
