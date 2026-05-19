from math import hypot

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


def format_time(seconds):
    total = max(0, int(seconds or 0))
    return f"{total // 60}:{total % 60:02d}"


class TimelineWidget(QWidget):
    seek_requested = Signal(float)

    COLORS = {
        "helmet": QColor("#dc2626"),
        "vest": QColor("#d97706"),
        "zone": QColor("#7c3aed"),
    }
    TYPE_ORDER = ("helmet", "vest", "zone")
    LANE_HEIGHT = 5
    LANE_GAP = 1
    TYPE_GAP = 2
    MAX_LANES_PER_TYPE = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.current_time = 0.0
        self.violations = []
        self.lane_y = {}
        self.hover_time = -1.0
        self.setMinimumHeight(72)
        self.setMouseTracking(True)

    def set_duration(self, duration):
        self.duration = max(0.0, float(duration or 0))
        self.update()

    def set_violations(self, violations):
        self.violations = violations or []
        self.compute_lanes()
        self.update()

    def set_current_time(self, seconds):
        self.current_time = max(0.0, float(seconds or 0))
        self.update()

    def compute_lanes(self):
        self.lane_y = {}
        y = 2

        for violation_type in self.TYPE_ORDER:
            same_type_violations = sorted(
                [v for v in self.violations if v.get("type") == violation_type],
                key=lambda v: float(v.get("start_time_sec") or 0),
            )
            if not same_type_violations:
                continue

            lanes_end = []
            for violation in same_type_violations:
                start = float(violation.get("start_time_sec") or 0)
                end = float(violation.get("end_time_sec") or start)

                placed = False
                for i, lane_end in enumerate(lanes_end):
                    if start >= lane_end - 0.01:
                        lanes_end[i] = end
                        self.lane_y[id(violation)] = y + i * (self.LANE_HEIGHT + self.LANE_GAP)
                        placed = True
                        break

                if not placed:
                    if len(lanes_end) < self.MAX_LANES_PER_TYPE:
                        self.lane_y[id(violation)] = y + len(lanes_end) * (self.LANE_HEIGHT + self.LANE_GAP)
                        lanes_end.append(end)
                    else:
                        last_lane = self.MAX_LANES_PER_TYPE - 1
                        self.lane_y[id(violation)] = y + last_lane * (self.LANE_HEIGHT + self.LANE_GAP)
                        lanes_end[last_lane] = max(lanes_end[last_lane], end)

            y += len(lanes_end) * (self.LANE_HEIGHT + self.LANE_GAP) + self.TYPE_GAP

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.fillRect(self.rect(), QColor("#f8fafc"))

        rect = self.bar_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e5e7eb"))
        painter.drawRoundedRect(rect, 4, 4)

        if self.duration <= 0:
            return

        for violation in self.violations:
            color = self.COLORS.get(violation.get("type", ""))
            if color is None:
                continue
            start = max(0.0, float(violation.get("start_time_sec") or 0))
            end = max(start, float(violation.get("end_time_sec") or start))
            y = rect.top() + self.lane_y.get(id(violation), 2)
            x1 = rect.left() + rect.width() * start / self.duration
            x2 = rect.left() + rect.width() * end / self.duration
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x1, y, max(2.5, x2 - x1), self.LANE_HEIGHT), 1, 1)

        play_x = rect.left() + rect.width() * min(self.current_time, self.duration) / self.duration
        painter.setPen(QPen(QColor("#111827"), 2))
        painter.drawLine(int(play_x), rect.top() - 4, int(play_x), rect.bottom() + 4)

        painter.setPen(QColor("#374151"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(QPoint(rect.left(), rect.bottom() + 18), format_time(self.current_time))
        painter.drawText(
            QRect(rect.right() - 72, rect.bottom() + 6, 72, 18),
            Qt.AlignmentFlag.AlignRight,
            format_time(self.duration),
        )

        if self.hover_time >= 0:
            hover_x = rect.left() + rect.width() * self.hover_time / self.duration
            painter.setPen(QPen(QColor(17, 24, 39, 100), 1))
            painter.drawLine(int(hover_x), rect.top() - 3, int(hover_x), rect.bottom() + 3)

    def mousePressEvent(self, event):
        if self.duration <= 0:
            return
        rect = self.bar_rect()
        x = min(max(event.position().x(), rect.left()), rect.right())
        seconds = (x - rect.left()) / max(1, rect.width()) * self.duration
        self.seek_requested.emit(seconds)

    def mouseMoveEvent(self, event):
        if self.duration <= 0:
            return
        rect = self.bar_rect()
        x = min(max(event.position().x(), rect.left()), rect.right())
        self.hover_time = (x - rect.left()) / max(1, rect.width()) * self.duration
        self.update()

    def leaveEvent(self, _event):
        self.hover_time = -1.0
        self.update()

    def bar_rect(self):
        return QRect(12, 10, max(20, self.width() - 24), max(24, self.height() - 30))


class PosterLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pixmap = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(380)
        self.setObjectName("videoPoster")
        self.setText("Įkelkite vaizdo įrašą")

    def set_poster(self, path):
        self.pixmap = QPixmap(str(path)) if path else QPixmap()
        if self.pixmap.isNull():
            self.clear_poster()
            return
        self.setText("")
        self.rescale()

    def clear_poster(self):
        self.pixmap = QPixmap()
        self.clear()
        self.setText("Įkelkite vaizdo įrašą")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.rescale()

    def rescale(self):
        if self.pixmap.isNull() or self.width() <= 0 or self.height() <= 0:
            return
        self.setPixmap(
            self.pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class ZoneCanvas(QWidget):
    changed = Signal()

    def __init__(self, frame_path, original_width, original_height, zones=None, parent=None):
        super().__init__(parent)
        self.pixmap = QPixmap(str(frame_path))
        self.original_width = max(1, int(original_width or self.pixmap.width() or 1))
        self.original_height = max(1, int(original_height or self.pixmap.height() or 1))
        self.zones = [[p[:] for p in z] for z in (zones or [])]
        self.current_points = []
        self.hover_point = None
        self.setMinimumSize(800, 500)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)

    def undo_point(self):
        if self.current_points:
            self.current_points.pop()
            self.changed.emit()
            self.update()

    def delete_last_zone(self):
        if self.zones:
            self.zones.pop()
            self.changed.emit()
            self.update()

    def clear_all(self):
        self.zones = []
        self.current_points = []
        self.changed.emit()
        self.update()

    def complete_polygon(self):
        if len(self.current_points) < 3:
            return
        self.zones.append([p[:] for p in self.current_points])
        self.current_points = []
        self.changed.emit()
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#111827"))

        target = self.image_rect()
        if not self.pixmap.isNull():
            painter.drawPixmap(target, self.pixmap)
        painter.setClipRect(target)

        for index, zone in enumerate(self.zones, start=1):
            points = [self.to_display(p) for p in zone]
            if len(points) < 3:
                continue
            painter.setPen(QPen(QColor("#dc2626"), 2))
            painter.setBrush(QColor(220, 38, 38, 58))
            painter.drawPolygon(points)
            center_x = sum(p.x() for p in points) / len(points)
            center_y = sum(p.y() for p in points) / len(points)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            painter.drawText(
                QRect(int(center_x - 42), int(center_y - 12), 84, 24),
                Qt.AlignmentFlag.AlignCenter,
                f"Zona {index}",
            )

        if self.current_points:
            points = [self.to_display(p) for p in self.current_points]
            painter.setPen(QPen(QColor("#2563eb"), 2, Qt.PenStyle.DashLine))
            for a, b in zip(points, points[1:], strict=False):
                painter.drawLine(a, b)
            if self.hover_point and points:
                painter.drawLine(points[-1], self.hover_point)

            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.setBrush(QColor("#2563eb"))
            for point in points:
                painter.drawEllipse(point, 5, 5)

            if points:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#2563eb"), 2))
                painter.drawEllipse(points[0], 10, 10)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.undo_point()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        click_point = event.position().toPoint()
        original = self.from_display(click_point)
        if original is None:
            return

        if len(self.current_points) >= 3:
            first = self.to_display(self.current_points[0])
            if hypot(click_point.x() - first.x(), click_point.y() - first.y()) < 16:
                self.complete_polygon()
                return

        self.current_points.append(original)
        self.changed.emit()
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.complete_polygon()

    def mouseMoveEvent(self, event):
        self.hover_point = event.position().toPoint()
        self.update()

    def image_rect(self):
        available = self.rect().adjusted(10, 10, -10, -10)
        image_ratio = self.original_width / self.original_height
        available_ratio = available.width() / max(1, available.height())

        if available_ratio > image_ratio:
            height = available.height()
            width = int(height * image_ratio)
        else:
            width = available.width()
            height = int(width / image_ratio)

        x = available.left() + (available.width() - width) // 2
        y = available.top() + (available.height() - height) // 2
        return QRect(x, y, width, height)

    def to_display(self, point):
        rect = self.image_rect()
        x = rect.left() + point[0] * rect.width() / self.original_width
        y = rect.top() + point[1] * rect.height() / self.original_height
        return QPoint(int(x), int(y))

    def from_display(self, point):
        rect = self.image_rect()
        if not rect.contains(point):
            return None
        x = round((point.x() - rect.left()) * self.original_width / max(1, rect.width()))
        y = round((point.y() - rect.top()) * self.original_height / max(1, rect.height()))
        return [
            int(max(0, min(self.original_width, x))),
            int(max(0, min(self.original_height, y))),
        ]


class ZoneDialog(QDialog):
    def __init__(self, frame_path, original_width, original_height, zones=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pavojingų zonų žymėjimas")
        self.setWindowIcon(QIcon())
        self.resize(1280, 860)

        self.canvas = ZoneCanvas(frame_path, original_width, original_height, zones, self)
        self.canvas.changed.connect(self.refresh_list)

        self.zone_list = QListWidget()
        self.zone_list.setMaximumHeight(110)

        self.zone_count_label = QLabel("")
        self.zone_count_label.setObjectName("zoneCountLbl")

        undo_btn = QPushButton("Pašalinti tašką")
        undo_btn.setObjectName("zoneActionBtn")
        undo_btn.clicked.connect(self.canvas.undo_point)

        delete_btn = QPushButton("Ištrinti paskutinę")
        delete_btn.setObjectName("zoneDelBtn")
        delete_btn.clicked.connect(self.canvas.delete_last_zone)

        clear_btn = QPushButton("Ištrinti visas")
        clear_btn.setObjectName("zoneDelBtn")
        clear_btn.clicked.connect(self.canvas.clear_all)

        tool_row = QHBoxLayout()
        tool_row.addWidget(undo_btn)
        tool_row.addWidget(delete_btn)
        tool_row.addWidget(clear_btn)
        tool_row.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if save_btn:
            save_btn.setText("Išsaugoti")
            save_btn.setObjectName("zoneSaveBtn")
        if cancel_btn:
            cancel_btn.setText("Atšaukti")
            cancel_btn.setObjectName("zoneCancelBtn")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)

        hint = QLabel(
            "Kairysis pelės mygtukas – prideda tašką  ·  "
            "Paspauskite pirmą tašką arba du kartus spustelėkite – užbaigia zoną  ·  "
            "Dešinysis mygtukas – šalina paskutinį tašką"
        )
        hint.setObjectName("zoneHint")
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(hint)
        layout.addLayout(tool_row)
        layout.addWidget(self.zone_count_label)
        layout.addWidget(self.zone_list)
        layout.addWidget(buttons)

        self.apply_style()
        self.refresh_list()

    def selected_zones(self):
        return [[p[:] for p in z] for z in self.canvas.zones]

    def save(self):
        if len(self.canvas.current_points) >= 3:
            self.canvas.complete_polygon()
        self.accept()

    def refresh_list(self):
        self.zone_list.clear()
        count = len(self.canvas.zones)
        if count == 0:
            self.zone_list.addItem("Pažymėtų zonų nėra")
            self.zone_count_label.setText("")
            return
        self.zone_count_label.setText(f"Pažymėtos zonos: {count}")
        for i, zone in enumerate(self.canvas.zones, start=1):
            self.zone_list.addItem(f"Zona {i}  –  {len(zone)} taškai")

    def apply_style(self):
        self.setStyleSheet("""
            * { font-family: "Segoe UI", Arial, sans-serif; font-size: 10pt; }
            QDialog { background: #f0f2f5; }

            #zoneHint { color: #6b7280; font-size: 9pt; padding: 4px 0; }
            #zoneCountLbl { color: #374151; font-size: 9.5pt; font-weight: 600; }

            QPushButton {
                min-height: 32px; border: 1px solid #e5e7eb; border-radius: 6px;
                padding: 5px 16px; background: #ffffff; color: #374151;
                font-weight: 600; font-size: 9.5pt;
            }
            QPushButton:hover   { background: #f9fafb; border-color: #d1d5db; }
            QPushButton:pressed { background: #f3f4f6; }

            #zoneActionBtn { background: #f0f9ff; border-color: #bae6fd; color: #0369a1; }
            #zoneActionBtn:hover { background: #e0f2fe; border-color: #7dd3fc; }

            #zoneDelBtn { background: #fff1f2; border-color: #fecdd3; color: #be123c; }
            #zoneDelBtn:hover { background: #ffe4e6; }

            #zoneSaveBtn {
                background: #2E5280; color: #ffffff; border: none;
                min-width: 96px; min-height: 34px; border-radius: 6px;
                font-weight: 700; font-size: 9.5pt;
            }
            #zoneSaveBtn:hover   { background: #234168; }
            #zoneSaveBtn:pressed { background: #1a3254; }

            #zoneCancelBtn {
                background: #ffffff; color: #2E5280; border: 1px solid #c0cedf;
                min-width: 96px; min-height: 34px; border-radius: 6px;
                font-weight: 600; font-size: 9.5pt;
            }
            #zoneCancelBtn:hover { background: #eaf0f8; border-color: #2E5280; }

            QListWidget {
                border: 1px solid #e5e7eb; border-radius: 6px;
                background: #ffffff; font-size: 9.5pt; color: #374151;
            }
            QListWidget::item { padding: 4px 8px; }
            QListWidget::item:selected { background: #dbeafe; color: #111827; }
        """)
