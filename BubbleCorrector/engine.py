import hashlib
import json
import sqlite3
from pathlib import Path

import cv2
import pypdfium2 as pdfium
import numpy as np
from PySide6.QtCore import QRectF, QPointF, QSizeF, QMarginsF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPageSize, QPageLayout, QPdfWriter

W, H = 840, 1188
MARKERS = [(42, 42), (798, 42), (798, 1146), (42, 1146)]
LETTERS = 'ABCDEF'
RADIUS = 8


def layout(exam):
    rows = min(exam['questions'], 34)
    columns = (exam['questions'] + rows - 1) // rows
    width = 732 / columns
    return [[(54 + (q // rows) * width + 49 + i * 29, 329 + (q % rows) * 23)
             for i in range(exam['choices'])] for q in range(exam['questions'])]


def id_layout(exam):
    return [[(140 + digit * 34, 187 + i * 11) for i in range(10)]
            for digit in range(exam['digits'])]


def signature(exam):
    identifier = [exam['token'], exam['questions'], exam['choices'], exam['digits']]
    return [int(bit) for byte in hashlib.sha256(json.dumps(identifier).encode()).digest()[:5]
            for bit in f'{byte:08b}']


def paint(painter, exam):
    p = painter
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(QRectF(0, 0, W, H), Qt.GlobalColor.white)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(Qt.GlobalColor.black)
    for x, y in MARKERS:
        p.drawRect(QRectF(x - 13, y - 13, 26, 26))
    for i, bit in enumerate(signature(exam)):
        if bit:
            p.drawRect(QRectF(220 + i * 10, 33, 8, 16))

    def label(x, y, w, h, value, size, align=Qt.AlignmentFlag.AlignRight, bold=False):
        font = QFont('Arial')
        font.setPixelSize(size)
        font.setBold(bold)
        p.setFont(font)
        p.setPen(Qt.GlobalColor.black)
        p.drawText(QRectF(x, y, w, h), align | Qt.AlignmentFlag.AlignVCenter, str(value))

    label(70, 61, 700, 42, exam['title'], 27, bold=True)
    label(70, 110, 700, 29, 'الاسم ...........................................................    الصف ...........................', 17)
    label(70, 140, 700, 29, 'ظلّل دائرة واحدة لكل سؤال بقلم داكن، وحافظ على وضوح المربعات الأربع في الزوايا.', 16)
    if exam['digits']:
        label(420, 178, 350, 34, 'رقم الطالب', 20, bold=True)
        label(420, 216, 350, 32, 'ظلّل رقماً واحداً في كل عمود، من اليسار إلى اليمين.', 15)
        for i in range(10):
            label(84, 181 + i * 11, 35, 12, i, 10)
        for column in id_layout(exam):
            for x, y in column:
                p.setPen(QPen(Qt.GlobalColor.black, 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), 4.3, 4.3)
    else:
        label(70, 182, 700, 35, 'رقم الطالب ...........................................................', 18)
    for q, positions in enumerate(layout(exam), 1):
        x, y = positions[0]
        if y == 329:
            for i, (bx, _) in enumerate(positions):
                label(bx - 11, 300, 22, 19, LETTERS[i], 12, Qt.AlignmentFlag.AlignHCenter, True)
        label(x - 50, y - 10, 31, 20, q, 12)
        for bx, by in positions:
            p.setPen(QPen(Qt.GlobalColor.black, 1.15))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(bx, by), RADIUS, RADIUS)


def save_sheet(path, exam):
    writer = QPdfWriter(str(path))
    writer.setResolution(144)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    writer.setTitle(exam['title'])
    p = QPainter(writer)
    if not p.isActive():
        raise OSError('تعذر إنشاء ملف PDF')
    p.scale(writer.width() / W, writer.height() / H)
    paint(p, exam)
    p.end()


def pages(path):
    if Path(path).suffix.lower() == '.pdf':
        doc = pdfium.PdfDocument(str(path))
        try:
            for i, page in enumerate(doc, 1):
                try:
                    bitmap = page.render(scale=160 / 72, grayscale=True)
                    try:
                        gray = bitmap.to_numpy().squeeze(axis=-1).copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
                yield i, gray
        finally:
            doc.close()
    else:
        data = np.fromfile(path, np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError('ملف الصورة غير قابل للقراءة')
        yield 1, image


def disk_darkness(binary, x, y, radius):
    x, y = round(x), round(y)
    yy, xx = np.ogrid[-radius:radius+1, -radius:radius+1]
    region = binary[y-radius:y+radius+1, x-radius:x+radius+1]
    return float(region[xx**2 + yy**2 <= radius**2].mean())


def align(gray, exam):
    h, w = gray.shape
    if min(h, w) < 400:
        raise ValueError('دقة الصورة منخفضة. أعد المسح بدقة أعلى.')
    if max(h, w) > 2100:
        gray = cv2.resize(gray, None, fx=2100/max(h,w), fy=2100/max(h,w), interpolation=cv2.INTER_AREA)
    mask = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 51, 12)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not gray.size * .00010 <= area <= gray.size * .003:
            continue
        box = cv2.minAreaRect(contour)
        a, b = box[1]
        if min(a, b) and .68 <= a/b <= 1.47 and area/(a*b) >= .78:
            candidates.append(box[0])
    if len(candidates) < 4:
        raise ValueError('تعذر العثور على مربعات المحاذاة الأربعة.')
    points = np.array(candidates, dtype=np.float32)
    lo, hi = points.min(axis=0), points.max(axis=0)
    targets = [lo, (hi[0], lo[1]), hi, (lo[0], hi[1])]
    corners = np.array([points[np.argmin(np.sum((points-target)**2,axis=1))] for target in targets])
    if len(np.unique(corners, axis=0)) < 4 or cv2.contourArea(corners) < gray.size * .25:
        raise ValueError('تعذر ضبط حدود الورقة.')
    # The signature establishes both the template and the page orientation.
    expected = signature(exam)
    for rotate in range(4):
        matrix = cv2.getPerspectiveTransform(np.roll(corners, -rotate, axis=0), np.float32(MARKERS))
        warped = cv2.warpPerspective(gray, matrix, (W, H), borderValue=255)
        bw = cv2.adaptiveThreshold(warped, 1, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 39, 11)
        if all((disk_darkness(bw, 224+i*10, 41, 2) > .62) == bool(bit) for i, bit in enumerate(expected)):
            return warped, bw
    raise ValueError('رمز النموذج غير مطابق. تحقق من الامتحان أو أعد مسح أعلى الورقة.')


def classify(ratios, options, threshold):
    strong = [i for i, coverage in enumerate(ratios) if coverage >= threshold]
    faint = [i for i, coverage in enumerate(ratios) if coverage >= threshold * .50]
    if len(strong) > 1:
        return '*'
    if len(strong) == 1 and len(faint) == 1:
        return options[strong[0]]
    return '?' if faint else ''


def scan(gray, exam, threshold):
    warped, bw = align(gray, exam)
    answers = [classify([disk_darkness(bw, x, y, 5) for x, y in row], LETTERS, threshold)
               for row in layout(exam)]
    digits = [classify([disk_darkness(bw, x, y, 2) for x, y in col], '0123456789', threshold)
              for col in id_layout(exam)]
    sid = ''.join(digits) if all(d and d.isascii() and d.isdigit() for d in digits) else ''
    good, data = cv2.imencode('.jpg', warped, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not good:
        raise ValueError('تعذر حفظ صورة الورقة')
    return sid, answers, data.tobytes()


def score(exam, answers):
    correct = sum(a == k for a, k in zip(answers, exam['key']))
    maximum = sum(exam['weights'])
    total = sum(weight if a == k else -exam['penalty'] if a not in ('', '?', '*') else 0
                for a, k, weight in zip(answers, exam['key'], exam['weights']))
    return correct, round(max(0, total), 2), round(maximum, 2)


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript("""
        CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, config TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS papers(
            id INTEGER PRIMARY KEY, exam INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            student TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', answers TEXT NOT NULL,
            source TEXT NOT NULL, image BLOB, approved INTEGER NOT NULL DEFAULT 0,
            fingerprint TEXT, UNIQUE(exam, fingerprint));
        CREATE UNIQUE INDEX IF NOT EXISTS unique_student
            ON papers(exam, student) WHERE student <> '';
    """)
    return db
