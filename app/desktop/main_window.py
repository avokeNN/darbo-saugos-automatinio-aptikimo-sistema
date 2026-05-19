import time
from datetime import timezone
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.database.db import init_db
from app.desktop.data import (
    delete_analysis,
    get_analysis_details,
    get_analysis_status,
    import_video,
    list_analyses,
    start_analysis_record,
)
from app.desktop.widgets import PosterLabel, TimelineWidget, ZoneDialog, format_time

ASSETS_DIR = Path(__file__).parent.parent.parent / "ikonos"


class PlayPauseBtn(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.playing = False
        self.hovered = False
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_playing(self, playing):
        if playing != self.playing:
            self.playing = playing
            self.update()

    def enterEvent(self, event):
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        blue = QColor("#2E5280")

        if self.isDown():
            background = QColor("#d4e4f2")
        elif self.hovered:
            background = QColor("#eaf0f8")
        else:
            background = QColor("#ffffff")

        painter.setPen(QPen(blue, 2))
        painter.setBrush(QBrush(background))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 5, 5)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(blue))

        if self.playing:
            bar_width = max(4, round(w * 0.14))
            bar_height = round(h * 0.50)
            bar_y = (h - bar_height) // 2
            gap = (w - 2 * bar_width) / 3.0
            painter.drawRoundedRect(round(gap), bar_y, bar_width, bar_height, 2, 2)
            painter.drawRoundedRect(round(gap + bar_width + gap), bar_y, bar_width, bar_height, 2, 2)
        else:
            margin = round(min(w, h) * 0.25)
            path = QPainterPath()
            path.moveTo(margin, margin)
            path.lineTo(w - margin, h // 2)
            path.lineTo(margin, h - margin)
            path.closeSubpath()
            painter.drawPath(path)


class VolumeIcon(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#5a7490")
        w, h = self.width(), self.height()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))

        body_x, body_w, body_h = int(w * 0.06), int(w * 0.26), int(h * 0.38)
        body_y = (h - body_h) // 2
        painter.drawRect(body_x, body_y, body_w, body_h)

        cone = QPainterPath()
        cone.moveTo(body_x + body_w, body_y)
        cone.lineTo(int(w * 0.54), int(h * 0.12))
        cone.lineTo(int(w * 0.54), int(h * 0.88))
        cone.lineTo(body_x + body_w, body_y + body_h)
        cone.closeSubpath()
        painter.drawPath(cone)

        painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        center_y = h // 2
        for i, (arc_w, arc_h) in enumerate([(int(w * 0.14), int(h * 0.24)), (int(w * 0.20), int(h * 0.36))]):
            arc_x = int(w * 0.55) + i * int(w * 0.12)
            painter.drawArc(QRect(arc_x, center_y - arc_h, arc_w, arc_h * 2), -60 * 16, 120 * 16)


class VolumeSlider(QSlider):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            ratio = event.position().x() / max(1, self.width())
            value = round(self.minimum() + ratio * (self.maximum() - self.minimum()))
            self.setValue(value)
        super().mousePressEvent(event)


class ZoneSpinBox(QSpinBox):
    def stepBy(self, steps):
        super().stepBy(steps)
        self.lineEdit().deselect()


class TitleBar(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("titleBar")
        self.setFixedHeight(46)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.drag_pos = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(26, 26)
        icon_path = ASSETS_DIR / "logo.png"
        if not icon_path.exists():
            icon_path = ASSETS_DIR / "app.ico"
        if icon_path.exists():
            icon_label.setPixmap(
                QPixmap(str(icon_path)).scaled(
                    26,
                    26,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        layout.addWidget(icon_label)

        title = QLabel("Darbo saugos pažeidimų automatinio aptikimo sistema")
        title.setObjectName("appTitle")
        layout.addWidget(title)
        layout.addStretch(1)

        window = parent
        for symbol, obj_name, action in [
            ("─", "winBtn", window.showMinimized),
            ("□", "winBtn", lambda: window.showNormal() if window.isMaximized() else window.showMaximized()),
            ("✕", "winCloseBtn", window.close),
        ]:
            btn = QPushButton(symbol)
            btn.setObjectName(obj_name)
            btn.setFixedSize(46, 46)
            btn.clicked.connect(action)
            layout.addWidget(btn)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.window().isMaximized():
            self.drag_pos = event.globalPosition().toPoint() - self.window().pos()

    def mouseMoveEvent(self, event):
        if self.drag_pos and event.buttons() == Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self.drag_pos)

    def mouseReleaseEvent(self, event):
        if self.drag_pos is None:
            return
        self.drag_pos = None

        window = self.window()
        screen = QApplication.primaryScreen().availableGeometry()
        cursor_pos = event.globalPosition().toPoint()
        if cursor_pos.y() <= screen.top() + 4:
            window.showMaximized()
        elif cursor_pos.x() <= screen.left() + 4:
            window.showNormal()
            window.setGeometry(screen.left(), screen.top(), screen.width() // 2, screen.height())
        elif cursor_pos.x() >= screen.right() - 4:
            window.showNormal()
            window.setGeometry(screen.right() - screen.width() // 2, screen.top(), screen.width() // 2, screen.height())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()


class ViolationCard(QFrame):
    seek_requested = Signal(float)

    COLORS = {"helmet": "#dc2626", "vest": "#d97706", "zone": "#7c3aed"}
    LABELS = {"helmet": "Šalmas", "vest": "Liemenė", "zone": "Zona"}

    def __init__(self, violation, parent=None):
        super().__init__(parent)
        self.setObjectName("violationCard")
        self.start = float(violation.get("start_time_sec") or 0)

        kind = violation.get("type", "")
        color = self.COLORS.get(kind, "#2E5280")
        label = self.LABELS.get(kind, kind.capitalize())

        self.setStyleSheet(
            f"QFrame#violationCard {{"
            f" border: 2px solid {color}; border-radius: 7px; background: #ffffff;"
            f"}}"
            f'QFrame#violationCard[hovered="true"] {{ background: #f8fafc; }}'
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(3)

        row = QHBoxLayout()
        type_label = QLabel(f"<b>{label}</b>  ·  ID {violation.get('track_id', '-')}")
        type_label.setObjectName("vcType")
        duration_label = QLabel(f"{violation.get('duration_sec', 0):.1f} s")
        duration_label.setStyleSheet(f"color:{color}; font-weight:700; font-size:10pt;")
        row.addWidget(type_label, 1)
        row.addWidget(duration_label)

        time_label = QLabel(
            f"{format_time(violation.get('start_time_sec'))}  –  {format_time(violation.get('end_time_sec'))}"
        )
        time_label.setObjectName("vcTime")

        layout.addLayout(row)
        layout.addWidget(time_label)

        desc = violation.get("description", "")
        if desc:
            desc_label = QLabel(desc)
            desc_label.setObjectName("vcDesc")
            desc_label.setWordWrap(True)
            layout.addWidget(desc_label)

    def mouseDoubleClickEvent(self, _event):
        self.seek_requested.emit(self.start)

    def enterEvent(self, _event):
        self.setProperty("hovered", True)
        self.style().unpolish(self)
        self.style().polish(self)

    def leaveEvent(self, _event):
        self.setProperty("hovered", False)
        self.style().unpolish(self)
        self.style().polish(self)


class HistoryCard(QFrame):
    open_clicked = Signal(int)
    delete_clicked = Signal(int)

    STATUS_STYLE = {
        "completed": ("#15803d", "Baigta"),
        "failed": ("#dc2626", "Klaida"),
        "processing": ("#1d4ed8", "Vykdoma"),
        "pending": ("#7c3aed", "Laukiama"),
    }

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setObjectName("historyCard")

        analysis_id = item["id"]
        status = item.get("status", "pending")
        status_color, status_label = self.STATUS_STYLE.get(status, ("#475569", status))
        violations_count = item.get("total_violations", 0)

        created = item.get("created_at")
        if created is not None:
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            date_str = created.astimezone().strftime("%d.%m.%Y  %H:%M")
        else:
            date_str = "-"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(3)

        name_label = QLabel(item.get("video_name", "-"))
        name_label.setObjectName("hcName")
        name_label.setToolTip(item.get("video_name", "-"))

        meta_label = QLabel(
            f"<span style='color:{status_color};font-weight:700'>{status_label}</span>"
            f"<span style='color:#9ab0c8'> · </span>"
            f"<span style='color:#5a7490'>{violations_count} paz. · {date_str}</span>"
        )
        meta_label.setObjectName("hcMeta")

        open_btn = QPushButton("Atidaryti")
        open_btn.setObjectName("hcOpenBtn")
        open_btn.setEnabled(status == "completed")
        open_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        open_btn.clicked.connect(lambda: self.open_clicked.emit(analysis_id))

        delete_btn = QPushButton("Ištrinti")
        delete_btn.setObjectName("hcDelBtn")
        delete_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        delete_btn.clicked.connect(lambda: self.delete_clicked.emit(analysis_id))

        button_row = QHBoxLayout()
        button_row.setSpacing(6)
        button_row.setContentsMargins(0, 2, 0, 0)
        button_row.addWidget(open_btn, 1)
        button_row.addWidget(delete_btn, 1)

        layout.addWidget(name_label)
        layout.addWidget(meta_label)
        layout.addLayout(button_row)


class AnalysisOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("analysisOverlay")

        self.title_label = QLabel("Analizuojama...")
        self.title_label.setObjectName("overlayTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setObjectName("overlayBar")
        self.progress_bar.setFixedHeight(8)

        self.percent_label = QLabel("0 %")
        self.percent_label.setObjectName("overlayPct")
        self.percent_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("")
        self.status_label.setObjectName("overlayStatus")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(16)
        layout.setContentsMargins(80, 0, 80, 0)
        layout.addWidget(self.title_label)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.percent_label)
        layout.addWidget(self.status_label)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        init_db()

        self.current_video = None
        self.current_analysis_id = None
        self.current_analysis = None
        self.zones = []
        self.showing_annotated = False
        self.duration_ms = 0
        self.history_signature = None

        self.play_wall_t0 = 0.0
        self.play_pos_t0_ms = 0
        self.should_show_video = False

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Darbo saugos pažeidimų automatinio aptikimo sistema")
        self.resize(1380, 840)
        self.setMinimumSize(1100, 680)

        icon_path = ASSETS_DIR / "logo.png"
        if not icon_path.exists():
            icon_path = ASSETS_DIR / "app.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.build_media()
        self.build_ui()
        self.connect_media()
        self.apply_style()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(1200)
        self.poll_timer.timeout.connect(self.poll_analysis)

        self.smooth_timer = QTimer(self)
        self.smooth_timer.setInterval(16)
        self.smooth_timer.timeout.connect(self.smooth_tick)

        self.progress_anim = QPropertyAnimation(self.overlay.progress_bar, b"value", self)
        self.progress_anim.setDuration(300)
        self.progress_anim.setEasingCurve(QEasingCurve.Type.Linear)

        self.refresh_history(force=True)
        self.update_validation()

    def build_media(self):
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.audio.setVolume(0.8)

    def build_ui(self):
        root = QWidget()
        root.setObjectName("appRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(TitleBar(self))

        sep = QFrame()
        sep.setObjectName("titleSep")
        sep.setFixedHeight(1)
        root_layout.addWidget(sep)

        columns = QWidget()
        columns.setObjectName("columnsRow")
        columns_layout = QHBoxLayout(columns)
        columns_layout.setContentsMargins(0, 0, 0, 0)
        columns_layout.setSpacing(0)

        left = self.build_left_panel()
        left.setFixedWidth(300)
        center = self.build_center_panel()
        right = self.build_right_panel()
        right.setFixedWidth(300)

        columns_layout.addWidget(left)
        columns_layout.addWidget(center, 1)
        columns_layout.addWidget(right)
        root_layout.addWidget(columns, 1)

        self.setCentralWidget(root)

        action = QAction("Įkelti vaizdo įrašą", self)
        action.triggered.connect(self.choose_video)
        self.addAction(action)

    def build_left_panel(self):
        panel = QWidget()
        panel.setObjectName("sidePanel")

        scroll = QScrollArea()
        scroll.setObjectName("sidePanelScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        inner = QWidget()
        inner.setObjectName("sidePanelInner")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(12)

        header = QLabel("Analizės nustatymai")
        header.setObjectName("panelTitle")
        layout.addWidget(header)

        video_section, video_layout = self.make_section("Vaizdo įrašas")
        self.upload_btn = QPushButton("Įkelti vaizdo įrašą")
        self.upload_btn.setObjectName("uploadBtn")
        self.upload_btn.clicked.connect(self.choose_video)
        self.upload_info = QLabel("Failas nepasirinktas")
        self.upload_info.setObjectName("uploadInfo")
        self.upload_info.setWordWrap(True)
        video_layout.addWidget(self.upload_btn)
        video_layout.addWidget(self.upload_info)
        layout.addWidget(video_section)

        checks_section, checks_layout = self.make_section("Tikrinimai")
        self.check_helmet = QCheckBox("Šalmas")
        self.check_vest = QCheckBox("Liemenė")
        self.check_zone = QCheckBox("Pavojingos zonos")
        for cb in (self.check_helmet, self.check_vest, self.check_zone):
            cb.stateChanged.connect(self.update_validation)
            checks_layout.addWidget(cb)

        self.zone_panel = QFrame()
        self.zone_panel.setObjectName("zoneSubPanel")
        zone_layout = QVBoxLayout(self.zone_panel)
        zone_layout.setContentsMargins(0, 6, 0, 0)
        zone_layout.setSpacing(8)

        self.mark_zones_btn = QPushButton("Žymėti zonas")
        self.mark_zones_btn.setObjectName("zoneMarkBtn")
        self.mark_zones_btn.clicked.connect(self.mark_zones)

        time_label = QLabel("Leistinas buvimo zonoje laikas (s):")
        time_label.setObjectName("fieldLabel")
        time_label.setWordWrap(True)

        self.zone_spinbox = ZoneSpinBox()
        self.zone_spinbox.setObjectName("zoneSpinBox")
        self.zone_spinbox.setRange(1, 180)
        self.zone_spinbox.setValue(2)
        self.zone_spinbox.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.zone_count_label = QLabel("")
        self.zone_count_label.setObjectName("zoneCountLbl")

        zone_layout.addWidget(self.mark_zones_btn)
        zone_layout.addWidget(time_label)
        zone_layout.addWidget(self.zone_spinbox)
        zone_layout.addWidget(self.zone_count_label)
        checks_layout.addWidget(self.zone_panel)
        layout.addWidget(checks_section)

        output_section, output_layout = self.make_section("Išvestis")
        self.save_annotated = QCheckBox("Išsaugoti anotuotą vaizdo įrašą")
        output_layout.addWidget(self.save_annotated)
        layout.addWidget(output_section)

        self.start_btn = QPushButton("Pradėti analizę")
        self.start_btn.setObjectName("startBtn")
        self.start_btn.clicked.connect(self.start_analysis)
        layout.addWidget(self.start_btn)

        self.validation_label = QLabel("")
        self.validation_label.setObjectName("validationLbl")
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)

        layout.addStretch(1)
        scroll.setWidget(inner)

        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll)
        return panel

    def build_center_panel(self):
        panel = QWidget()
        panel.setObjectName("mainPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        title = QLabel("Vaizdo peržiūra")
        title.setObjectName("panelTitle")
        self.video_meta_label = QLabel("Pasirinkite vaizdo įrašą")
        self.video_meta_label.setObjectName("metaNote")
        header_row.addWidget(title)
        header_row.addStretch(1)
        header_row.addWidget(self.video_meta_label)
        layout.addLayout(header_row)

        self.video_stack = QStackedWidget()
        self.video_stack.setObjectName("videoSurface")
        self.video_stack.setMinimumHeight(380)

        self.poster_label = PosterLabel()
        self.poster_label.mousePressEvent = lambda _e: self.toggle_play()

        self.video_widget = QVideoWidget()
        self.video_widget.setMinimumHeight(380)
        self.video_widget.mousePressEvent = lambda _e: self.toggle_play()
        self.player.setVideoOutput(self.video_widget)

        self.overlay = AnalysisOverlay()

        self.video_stack.addWidget(self.poster_label)
        self.video_stack.addWidget(self.video_widget)
        self.video_stack.addWidget(self.overlay)
        self.video_stack.setCurrentIndex(0)
        layout.addWidget(self.video_stack, 1)

        transport = QFrame()
        transport.setObjectName("transportBar")
        transport_layout = QHBoxLayout(transport)
        transport_layout.setContentsMargins(12, 8, 12, 8)
        transport_layout.setSpacing(10)

        self.play_btn = PlayPauseBtn()
        self.play_btn.clicked.connect(self.toggle_play)

        self.time_label = QLabel("0:00  /  0:00")
        self.time_label.setObjectName("timeLabel")

        self.timeline = TimelineWidget()
        self.timeline.seek_requested.connect(lambda s: self.player.setPosition(int(s * 1000)))

        volume_icon = VolumeIcon()
        self.vol_slider = VolumeSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setObjectName("volSlider")
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(80)
        self.vol_slider.setFixedWidth(88)
        self.vol_slider.valueChanged.connect(lambda v: self.audio.setVolume(v / 100.0))

        transport_layout.addWidget(self.play_btn)
        transport_layout.addWidget(self.time_label)
        transport_layout.addWidget(self.timeline, 1)
        transport_layout.addWidget(volume_icon)
        transport_layout.addWidget(self.vol_slider)
        layout.addWidget(transport)

        return panel

    def build_right_panel(self):
        panel = QWidget()
        panel.setObjectName("rightPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(12)

        tab_row = QHBoxLayout()
        self.tab_results_btn = QPushButton("Rezultatai")
        self.tab_history_btn = QPushButton("Istorija")
        self.tab_results_btn.setObjectName("tabPillActive")
        self.tab_history_btn.setObjectName("tabPill")
        self.tab_results_btn.clicked.connect(lambda: self.switch_tab(0))
        self.tab_history_btn.clicked.connect(lambda: self.switch_tab(1))
        tab_row.addWidget(self.tab_results_btn)
        tab_row.addWidget(self.tab_history_btn)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)

        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self.build_results_page())
        self.right_stack.addWidget(self.build_history_page())
        self.right_stack.setCurrentIndex(0)
        layout.addWidget(self.right_stack, 1)
        return panel

    def build_results_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        summary_header = QLabel("SANTRAUKA")
        summary_header.setObjectName("miniHeader")
        layout.addWidget(summary_header)

        summary_grid = QFrame()
        summary_grid.setObjectName("summaryGrid")
        grid_layout = QGridLayout(summary_grid)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setSpacing(6)

        self.summary_labels = {}
        metrics = [
            ("total_violations", "Viso pažeidimų"),
            ("helmet_violations", "Šalmas"),
            ("vest_violations", "Liemenė"),
            ("zone_violations", "Zona"),
            ("analysis_duration_sec", "Trukmė"),
            ("checks", "Tikrinimai"),
        ]
        for i, (key, label) in enumerate(metrics):
            tile, value_label = self.make_metric_tile(label)
            self.summary_labels[key] = value_label
            if i < 4:
                grid_layout.addWidget(tile, i // 2, i % 2)
            else:
                grid_layout.addWidget(tile, 2 + (i - 4), 0, 1, 2)
        layout.addWidget(summary_grid)

        self.annotated_results_btn = QPushButton("Rodyti anotuotą vaizdo įrašą")
        self.annotated_results_btn.setObjectName("uploadBtn")
        self.annotated_results_btn.clicked.connect(self.toggle_annotated)
        self.annotated_results_btn.setEnabled(False)
        layout.addWidget(self.annotated_results_btn)

        violations_header = QLabel("PAŽEIDIMAI")
        violations_header.setObjectName("miniHeader")
        layout.addWidget(violations_header)

        self.violations_scroll = QScrollArea()
        self.violations_scroll.setWidgetResizable(True)
        self.violations_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.violations_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.violations_container = QWidget()
        self.violations_layout = QVBoxLayout(self.violations_container)
        self.violations_layout.setContentsMargins(0, 0, 2, 0)
        self.violations_layout.setSpacing(5)
        self.violations_layout.addStretch(1)
        self.violations_scroll.setWidget(self.violations_container)
        layout.addWidget(self.violations_scroll, 1)
        return page

    def build_history_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(0)

        self.history_scroll = QScrollArea()
        self.history_scroll.setWidgetResizable(True)
        self.history_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.history_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history_container = QWidget()
        self.history_layout = QVBoxLayout(self.history_container)
        self.history_layout.setContentsMargins(0, 0, 2, 0)
        self.history_layout.setSpacing(4)
        self.history_layout.addStretch(1)
        self.history_scroll.setWidget(self.history_container)
        layout.addWidget(self.history_scroll, 1)
        return page

    def make_section(self, title):
        frame = QFrame()
        frame.setObjectName("section")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        title_label = QLabel(title)
        title_label.setObjectName("sectionTitle")
        layout.addWidget(title_label)
        return frame, layout

    def make_metric_tile(self, title):
        tile = QFrame()
        tile.setObjectName("metricTile")
        layout = QVBoxLayout(tile)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("metricLabel")
        value_label = QLabel("–")
        value_label.setObjectName("metricValue")
        value_label.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(value_label)
        return tile, value_label

    def switch_tab(self, index):
        self.right_stack.setCurrentIndex(index)
        self.tab_results_btn.setObjectName("tabPillActive" if index == 0 else "tabPill")
        self.tab_history_btn.setObjectName("tabPillActive" if index == 1 else "tabPill")
        for btn in (self.tab_results_btn, self.tab_history_btn):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 1:
            self.refresh_history()

    def connect_media(self):
        self.player.durationChanged.connect(self.on_duration_changed)
        self.player.positionChanged.connect(self.on_position_changed)
        self.player.playbackStateChanged.connect(self.on_playback_changed)

    def set_video_source(self, path, poster_path=None):
        self.smooth_timer.stop()
        self.should_show_video = False
        self.play_wall_t0 = 0.0
        self.play_pos_t0_ms = 0
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(Path(path))))
        if poster_path:
            self.poster_label.set_poster(poster_path)
        else:
            self.poster_label.clear_poster()
        self.video_stack.setCurrentIndex(0)
        self.timeline.set_current_time(0)
        self.update_time_label(0)
        self.play_btn.set_playing(False)

    def toggle_play(self):
        if self.video_stack.currentIndex() == 2:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.should_show_video = True
            self.player.play()

    def seek_to_and_play(self, seconds):
        self.should_show_video = True
        self.player.setPosition(int(seconds * 1000))
        self.player.play()

    def smooth_tick(self):
        elapsed = time.monotonic() - self.play_wall_t0
        ms = int(self.play_pos_t0_ms + elapsed * 1000)
        ms = max(0, min(ms, self.duration_ms))
        self.timeline.set_current_time(ms / 1000)
        self.update_time_label(ms)

    def on_duration_changed(self, ms):
        self.duration_ms = max(0, ms)
        self.update_time_label(self.player.position())

    def on_position_changed(self, ms):
        if self.smooth_timer.isActive():
            self.play_wall_t0 = time.monotonic()
            self.play_pos_t0_ms = ms

        if self.should_show_video and ms > 0 and self.video_stack.currentIndex() == 0:
            self.video_stack.setCurrentIndex(1)

        if not self.smooth_timer.isActive():
            self.timeline.set_current_time(ms / 1000)
            self.update_time_label(ms)

    def on_playback_changed(self, state):
        is_playing = state == QMediaPlayer.PlaybackState.PlayingState
        if is_playing:
            self.play_wall_t0 = time.monotonic()
            self.play_pos_t0_ms = self.player.position()
            self.smooth_timer.start()
        else:
            self.smooth_timer.stop()
            ms = self.player.position()
            self.timeline.set_current_time(ms / 1000)
            self.update_time_label(ms)
            if state == QMediaPlayer.PlaybackState.StoppedState:
                self.should_show_video = False
                if self.video_stack.currentIndex() == 1:
                    self.video_stack.setCurrentIndex(0)
        self.play_btn.set_playing(is_playing)

    def update_time_label(self, ms):
        self.time_label.setText(f"{format_time(ms / 1000)}  /  {format_time(self.duration_ms / 1000)}")

    def toggle_annotated(self):
        if not self.current_analysis:
            return
        video = self.current_analysis.get("video") or {}
        annotated = self.current_analysis.get("annotated_video_path")
        if not video.get("filepath") or not annotated:
            return

        position = self.player.position()
        if self.showing_annotated:
            self.set_video_source(video["filepath"], video.get("first_frame_path"))
            self.annotated_results_btn.setText("Rodyti anotuotą vaizdo įrašą")
            self.showing_annotated = False
        else:
            self.set_video_source(str(annotated), video.get("first_frame_path"))
            self.annotated_results_btn.setText("Rodyti originalą vaizdo įrašą")
            self.showing_annotated = True

        if position > 0:
            self.should_show_video = True
            self.player.setPosition(position)

    def choose_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Pasirinkite vaizdo įrašą",
            str(Path.home()),
            "Video failai (*.mp4 *.avi *.mov *.mkv *.webm)",
        )
        if not path:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.current_video = import_video(path)
        except Exception as exc:
            QMessageBox.critical(self, "Įkėlimo klaida", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()

        self.zones = []
        self.current_analysis = None
        self.current_analysis_id = None
        self.showing_annotated = False

        self.set_video_source(self.current_video.filepath, self.current_video.first_frame_path)
        self.upload_info.setText(
            f"{self.current_video.original_name}\n"
            f"{self.current_video.width}×{self.current_video.height}  ·  "
            f"{self.current_video.duration_sec:.1f} s"
        )
        self.video_meta_label.setText(
            f"{self.current_video.width}×{self.current_video.height}  |  {self.current_video.duration_sec:.1f} s"
        )
        self.zone_count_label.setText("")
        self.clear_results()
        self.update_validation()

    def mark_zones(self):
        if not self.current_video or not self.current_video.first_frame_path:
            return
        dialog = ZoneDialog(
            self.current_video.first_frame_path,
            self.current_video.width,
            self.current_video.height,
            self.zones,
            self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.zones = dialog.selected_zones()
            self.zone_count_label.setText(f"Pažymėtos zonos: {len(self.zones)}" if self.zones else "")
            self.update_validation()

    def start_analysis(self):
        if not self.current_video:
            return
        try:
            analysis_id = start_analysis_record(
                video_id=self.current_video.id,
                check_helmet=self.check_helmet.isChecked(),
                check_vest=self.check_vest.isChecked(),
                check_zone=self.check_zone.isChecked(),
                zone_time_limit=self.zone_spinbox.value(),
                save_annotated=self.save_annotated.isChecked(),
                zones=self.zones,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Analizės klaida", str(exc))
            return

        self.current_analysis_id = analysis_id
        self.overlay.progress_bar.setValue(0)
        self.overlay.percent_label.setText("0 %")
        self.overlay.status_label.setText("Ruošiama...")
        self.overlay.title_label.setText("Analizuojama...")
        self.video_stack.setCurrentIndex(2)
        self.start_btn.setEnabled(False)
        self.poll_timer.start()

    def poll_analysis(self):
        if self.current_analysis_id is None:
            self.poll_timer.stop()
            return
        try:
            status = get_analysis_status(self.current_analysis_id)
        except Exception as exc:
            self.poll_timer.stop()
            QMessageBox.warning(self, "Analizės klaida", str(exc))
            self.update_validation()
            return

        progress = int(status["progress"])
        self.overlay.percent_label.setText(f"{progress} %")
        self.overlay.status_label.setText(status["status_message"])
        self.progress_anim.stop()
        self.progress_anim.setStartValue(self.overlay.progress_bar.value())
        self.progress_anim.setEndValue(progress)
        self.progress_anim.start()

        if status["status"] == "completed":
            self.poll_timer.stop()
            self.progress_anim.stop()
            self.overlay.progress_bar.setValue(100)
            self.overlay.percent_label.setText("100 %")
            analysis_id = self.current_analysis_id
            QTimer.singleShot(300, lambda: self.finish_analysis(analysis_id))
        elif status["status"] == "failed":
            self.poll_timer.stop()
            self.progress_anim.stop()
            self.overlay.percent_label.setText("–")
            self.overlay.status_label.setText(f"Klaida: {status.get('error_message', '')}")
            self.refresh_history(force=True)
            self.update_validation()

    def finish_analysis(self, analysis_id):
        if analysis_id is None:
            return
        self.load_analysis(analysis_id)
        self.refresh_history(force=True)
        self.update_validation()

    def load_analysis(self, analysis_id):
        try:
            details = get_analysis_details(analysis_id)
        except Exception as exc:
            QMessageBox.warning(self, "Rezultatų klaida", str(exc))
            return

        self.current_analysis_id = analysis_id
        self.current_analysis = details

        video = details.get("video")
        if video and video.get("filepath"):
            self.set_video_source(video["filepath"], video.get("first_frame_path"))
            self.video_meta_label.setText(
                f"{video.get('width', 0)}×{video.get('height', 0)}  |  {video.get('duration_sec', 0):.1f} s"
            )

        self.showing_annotated = False
        annotated = details.get("annotated_video_path")
        has_annotated = bool(annotated and Path(annotated).exists())
        self.annotated_results_btn.setEnabled(has_annotated)
        self.annotated_results_btn.setText("Rodyti anotuotą vaizdo įrašą")

        self.display_results(details)
        self.switch_tab(0)

    def display_results(self, details):
        checks = []
        if details["check_helmet"]:
            checks.append("Šalmas")
        if details["check_vest"]:
            checks.append("Liemenė")
        if details["check_zone"]:
            checks.append("Zonos")

        self.summary_labels["total_violations"].setText(str(details["total_violations"]))
        self.summary_labels["helmet_violations"].setText(str(details["helmet_violations"]))
        self.summary_labels["vest_violations"].setText(str(details["vest_violations"]))
        self.summary_labels["zone_violations"].setText(str(details["zone_violations"]))

        duration = details.get("analysis_duration_sec")
        self.summary_labels["analysis_duration_sec"].setText(f"{duration:.1f} s" if duration else "–")
        self.summary_labels["checks"].setText(", ".join(checks) or "–")

        self.clear_violation_cards()
        violations = details.get("violations") or []
        if not violations:
            placeholder = QLabel("Pažeidimų nerasta")
            placeholder.setObjectName("noItemsLbl")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.violations_layout.insertWidget(0, placeholder)
        else:
            for violation in violations:
                card = ViolationCard(violation, self.violations_container)
                card.seek_requested.connect(self.seek_to_and_play)
                self.violations_layout.insertWidget(self.violations_layout.count() - 1, card)

        video = details.get("video") or {}
        self.timeline.set_duration(video.get("duration_sec") or 0)
        self.timeline.set_violations(violations)

    def clear_violation_cards(self):
        while self.violations_layout.count() > 1:
            item = self.violations_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def refresh_history(self, force=False):
        try:
            rows = list_analyses()
        except Exception:
            return

        signature = tuple((r["id"], r["status"], r["total_violations"], r["created_at"]) for r in rows)
        if not force and signature == self.history_signature:
            return
        self.history_signature = signature

        while self.history_layout.count() > 1:
            item = self.history_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not rows:
            empty_label = QLabel("Analizių istorija tuščia")
            empty_label.setObjectName("noItemsLbl")
            empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.history_layout.insertWidget(0, empty_label)
            return

        for item in rows:
            card = HistoryCard(item, self.history_container)
            card.open_clicked.connect(self.load_analysis)
            card.delete_clicked.connect(self.delete_analysis)
            self.history_layout.insertWidget(self.history_layout.count() - 1, card)

    def delete_analysis(self, analysis_id):
        confirmed = (
            QMessageBox.question(
                self,
                "Ištrinti analizę",
                "Ar tikrai norite ištrinti šią analizę?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )

        if not confirmed:
            return

        try:
            delete_analysis(analysis_id)
        except Exception as exc:
            QMessageBox.warning(self, "Ištrynimo klaida", str(exc))
            return

        if analysis_id == self.current_analysis_id:
            self.current_analysis_id = None
            self.current_analysis = None
            self.showing_annotated = False
            self.smooth_timer.stop()
            self.player.stop()
            self.player.setSource(QUrl())
            self.video_stack.setCurrentIndex(0)
            self.poster_label.clear_poster()
            self.video_meta_label.setText("Pasirinkite vaizdo įrašą")
            self.timeline.set_duration(0)
            self.timeline.set_violations([])
            self.update_time_label(0)
            self.clear_results()
            self.update_validation()

        self.refresh_history(force=True)

    def update_validation(self):
        self.zone_panel.setVisible(self.check_zone.isChecked())
        self.mark_zones_btn.setEnabled(bool(self.current_video))

        has_video = self.current_video is not None
        has_check = self.check_helmet.isChecked() or self.check_vest.isChecked() or self.check_zone.isChecked()
        has_zones = bool(self.zones)

        can_start = has_video and has_check and (not self.check_zone.isChecked() or has_zones)
        if self.poll_timer.isActive():
            can_start = False
        self.start_btn.setEnabled(can_start)

        if not has_video:
            self.validation_label.setText("Įkelkite vaizdo įrašą")
        elif not has_check:
            self.validation_label.setText("Pasirinkite bent vieną tikrinimą")
        elif self.check_zone.isChecked() and not has_zones:
            self.validation_label.setText("Pažymėkite pavojingas zonas")
        else:
            self.validation_label.setText("")

    def clear_results(self):
        for label in self.summary_labels.values():
            label.setText("–")
        self.clear_violation_cards()
        self.annotated_results_btn.setEnabled(False)
        self.annotated_results_btn.setText("Rodyti anotuotą vaizdo įrašą")

    def apply_style(self):
        check_svg = str((ASSETS_DIR / "check.svg").resolve()).replace("\\", "/")
        arrow_up = str((ASSETS_DIR / "arrow_up.svg").resolve()).replace("\\", "/")
        arrow_down = str((ASSETS_DIR / "arrow_down.svg").resolve()).replace("\\", "/")

        self.setStyleSheet(f"""
            * {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 10.5pt; }}
            QWidget {{ color: #1a2744; background: transparent; }}

            #appRoot {{ background: #EDF1F5; }}

            #titleBar  {{ background: #2E5280; }}
            #titleSep  {{ background: #203d63; }}
            #appTitle  {{ color: #ffffff; font-size: 10pt; font-weight: 600; }}

            #winBtn {{
                background: transparent; border: none;
                color: #a8c4e0; font-size: 13pt; border-radius: 0;
            }}
            #winBtn:hover   {{ background: rgba(255,255,255,0.13); color: #ffffff; }}
            #winBtn:pressed {{ background: rgba(255,255,255,0.22); }}
            #winCloseBtn {{
                background: transparent; border: none;
                color: #a8c4e0; font-size: 11pt; border-radius: 0;
            }}
            #winCloseBtn:hover   {{ background: #c0392b; color: #ffffff; }}
            #winCloseBtn:pressed {{ background: #96281b; }}

            #sidePanel   {{ background: #EDF1F5; border-right: 1px solid #c0cedf; }}
            #rightPanel  {{ background: #EDF1F5; border-left:  1px solid #c0cedf; }}
            #mainPanel   {{ background: #f4f6f9; }}
            #sidePanelInner {{ background: transparent; }}
            QScrollArea {{ background: transparent; border: none; }}
            #panelTitle {{ color: #1a2744; font-size: 11pt; font-weight: 700; }}

            #section {{ background: #ffffff; border: 1px solid #c0cedf; border-radius: 8px; }}
            #sectionTitle {{
                color: #2E5280; font-size: 8pt; font-weight: 700;
                text-transform: uppercase; letter-spacing: 1px;
            }}

            #uploadBtn {{
                background: #2E5280; color: #ffffff; font-weight: 600;
                min-height: 34px; border-radius: 6px; border: none;
                padding: 6px 14px; font-size: 10pt;
            }}
            #uploadBtn:hover    {{ background: #234168; }}
            #uploadBtn:pressed  {{ background: #1a3254; }}
            #uploadBtn:disabled {{ background: #8aaac4; color: #ffffff; }}

            #uploadInfo {{
                color: #3d5470; font-size: 9.5pt;
                background: #f0f4f9; border: 1px solid #c0cedf;
                border-radius: 6px; padding: 7px 9px;
            }}

            QCheckBox {{ spacing: 10px; color: #1a2744; min-height: 28px; font-size: 10.5pt; }}
            QCheckBox::indicator {{
                width: 18px; height: 18px;
                border: 2px solid #8aaac4; border-radius: 5px; background: #ffffff;
            }}
            QCheckBox::indicator:hover   {{ border-color: #2E5280; background: #eaf0f8; }}
            QCheckBox::indicator:checked {{
                background: #2E5280; border-color: #2E5280;
                image: url({check_svg});
            }}

            #zoneSubPanel {{ background: transparent; }}
            #zoneMarkBtn {{
                background: #2E5280; color: #ffffff; font-weight: 600;
                min-height: 32px; border-radius: 6px; border: none;
                padding: 5px 14px; font-size: 10pt;
            }}
            #zoneMarkBtn:hover    {{ background: #234168; }}
            #zoneMarkBtn:pressed  {{ background: #1a3254; }}
            #zoneMarkBtn:disabled {{ background: #8aaac4; color: #ffffff; }}
            #zoneCountLbl {{ color: #2E5280; font-size: 9.5pt; font-weight: 600; }}
            #fieldLabel   {{ color: #5a7490; font-size: 9.5pt; }}

            QSpinBox#zoneSpinBox {{
                background: #ffffff; color: #1a2744;
                font-size: 10.5pt; font-weight: 700;
                border: 1px solid #c0cedf; border-radius: 6px;
                padding: 4px 6px; min-height: 32px;
                selection-background-color: #dbeafe;
            }}
            QSpinBox#zoneSpinBox:focus {{ border-color: #2E5280; }}
            QSpinBox#zoneSpinBox::up-button {{
                background: #2E5280; width: 24px;
                border-left: 1px solid #1a3254;
                border-top-right-radius: 5px;
                border-bottom: 1px solid #1e4270;
                subcontrol-origin: border; subcontrol-position: top right;
            }}
            QSpinBox#zoneSpinBox::down-button {{
                background: #2E5280; width: 24px;
                border-left: 1px solid #1a3254;
                border-bottom-right-radius: 5px;
                subcontrol-origin: border; subcontrol-position: bottom right;
            }}
            QSpinBox#zoneSpinBox::up-button:hover,
            QSpinBox#zoneSpinBox::down-button:hover {{ background: #234168; }}
            QSpinBox#zoneSpinBox::up-button:pressed,
            QSpinBox#zoneSpinBox::down-button:pressed {{ background: #1a3254; }}
            QSpinBox#zoneSpinBox::up-arrow {{
                image: url({arrow_up}); width: 10px; height: 6px;
            }}
            QSpinBox#zoneSpinBox::down-arrow {{
                image: url({arrow_down}); width: 10px; height: 6px;
            }}

            #startBtn {{
                background: #2E5280; color: #ffffff; font-weight: 700;
                min-height: 38px; border-radius: 7px; border: none; font-size: 10.5pt;
            }}
            #startBtn:hover    {{ background: #234168; }}
            #startBtn:pressed  {{ background: #1a3254; }}
            #startBtn:disabled {{ background: #8aaac4; color: #ffffff; }}
            #validationLbl {{ color: #c0832a; font-size: 9.5pt; font-weight: 600; }}

            #videoSurface {{ background: #0d1520; border-radius: 10px; border: none; }}
            #videoPoster  {{
                background: #0d1520; border-radius: 10px;
                color: #3d5878; font-size: 12pt; font-weight: 500;
            }}

            #analysisOverlay {{ background: #0d1520; border-radius: 10px; }}
            #overlayTitle  {{ color: #a8c4e0; font-size: 14pt; font-weight: 600; }}
            #overlayPct    {{ color: #ffffff;  font-size: 26pt; font-weight: 700; }}
            #overlayStatus {{ color: #6888a8; font-size: 10pt; }}
            #overlayBar {{
                background: #1a3050; border: none; border-radius: 4px;
                max-height: 8px; min-height: 8px;
            }}
            #overlayBar::chunk {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #2E5280, stop:1 #4a9eff);
                border-radius: 4px;
            }}

            #transportBar {{
                background: #ffffff; border: 1px solid #c0cedf; border-radius: 8px;
            }}
            #timeLabel {{ color: #3d5470; font-size: 9.5pt; font-weight: 600; min-width: 106px; }}

            QSlider#volSlider::groove:horizontal {{
                background: #d1d9e6; border-radius: 2px; height: 4px; margin: 0;
            }}
            QSlider#volSlider::handle:horizontal {{
                background: #2E5280; border: none; border-radius: 5px;
                width: 10px; height: 10px; margin: -3px 0;
            }}
            QSlider#volSlider::sub-page:horizontal {{
                background: #2E5280; border-radius: 2px;
            }}

            #tabPill {{
                background: transparent; border: 1px solid #c0cedf;
                color: #5a7490; border-radius: 6px;
                padding: 5px 16px; font-weight: 600; font-size: 10pt; min-height: 30px;
            }}
            #tabPill:hover {{ background: #dde7f3; color: #2E5280; border-color: #2E5280; }}
            #tabPillActive {{
                background: #2E5280; border: 1px solid #2E5280; color: #ffffff;
                border-radius: 6px; padding: 5px 16px;
                font-weight: 700; font-size: 10pt; min-height: 30px;
            }}

            #summaryGrid {{ background: transparent; }}
            #metricTile {{
                background: #ffffff; border: 1px solid #c0cedf;
                border-radius: 8px; min-height: 54px;
            }}
            #metricLabel {{
                color: #5a7490; font-size: 8pt; font-weight: 700;
                text-transform: uppercase; letter-spacing: 0.6px;
            }}
            #metricValue {{ color: #1a2744; font-size: 13pt; font-weight: 700; }}

            #miniHeader {{ color: #2E5280; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
            #metaNote   {{ color: #5a7490; font-size: 9.5pt; }}

            #vcType {{ color: #1a2744; font-size: 10pt; font-weight: 600; }}
            #vcTime {{ color: #5a7490; font-size: 9.5pt; }}
            #vcDesc {{ color: #4a6080; font-size: 9pt; }}

            #historyCard {{
                background: #ffffff; border: 1px solid #c0cedf; border-radius: 7px;
            }}
            #hcName {{ color: #1a2744; font-size: 9pt; font-weight: 600; }}
            #hcMeta {{ color: #5a7490; font-size: 8pt; }}
            #hcOpenBtn {{
                background: #EDF1F5; border: 1px solid #c0cedf; color: #2E5280;
                font-weight: 600; min-height: 28px; border-radius: 5px;
                padding: 3px 4px; font-size: 8.5pt;
            }}
            #hcOpenBtn:hover    {{ background: #dde7f3; border-color: #2E5280; }}
            #hcOpenBtn:pressed  {{ background: #c8d9ed; }}
            #hcOpenBtn:disabled {{ color: #9ab0c8; border-color: #dce5ef; background: #f5f7fa; }}
            #hcDelBtn {{
                background: #fff1f2; border: 1px solid #fecdd3; color: #be123c;
                font-weight: 600; min-height: 28px; border-radius: 5px;
                padding: 3px 4px; font-size: 8.5pt;
            }}
            #hcDelBtn:hover  {{ background: #ffe4e6; border-color: #fca5a5; }}
            #hcDelBtn:pressed {{ background: #fecdd3; }}

            #columnsRow {{ background: transparent; }}
            #noItemsLbl {{ color: #9ab0c8; font-size: 10pt; padding: 24px; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
            QScrollBar::handle:vertical {{
                background: #c0cedf; border-radius: 4px; min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{ background: #8aaac4; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
            QMessageBox {{ background: #ffffff; }}
            QMessageBox QLabel {{ color: #1a2744; font-size: 10.5pt; }}
            QMessageBox QPushButton {{
                min-width: 80px; min-height: 30px; background: #EDF1F5;
                border: 1px solid #c0cedf; color: #2E5280;
                border-radius: 6px; font-weight: 600; padding: 4px 12px;
            }}
            QMessageBox QPushButton:hover {{ background: #dde7f3; }}
            QToolTip {{
                background: #1a2744; color: #e8f0fa;
                border: 1px solid #2E5280; border-radius: 4px;
                padding: 4px 8px; font-size: 9pt;
            }}
        """)
