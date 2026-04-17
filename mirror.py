"""
Mirror Window - утилита для Windows.
Окно поверх всех, показывающее произвольную область экрана, отражённую по горизонтали.
"""

import sys
import os
import traceback
import ctypes
from datetime import datetime

import mss
from PIL import Image, ImageQt
from PyQt6.QtCore import Qt, QTimer, QPoint, QRect, QSize
from PyQt6.QtGui import (
    QPixmap, QPainter, QColor, QPen, QBrush, QKeySequence, QShortcut, QGuiApplication
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QSlider, QPushButton,
    QHBoxLayout, QVBoxLayout, QSizeGrip
)


# ---------- Логирование ошибок в файл ----------
def _log_path() -> str:
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "mirror_error.log")


def log_error(msg: str) -> None:
    try:
        with open(_log_path(), "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.now().isoformat()} =====\n")
            f.write(msg)
            f.write("\n")
    except Exception:
        pass


def _excepthook(exc_type, exc_value, exc_tb):
    log_error("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
    sys.__excepthook__(exc_type, exc_value, exc_tb)


def _set_dpi_awareness():
    """Делаем процесс Per-Monitor-V2 DPI aware. Должно вызываться ДО QApplication."""
    try:
        # Windows 10 1703+: Per-Monitor-V2 (самый точный)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        )
        return
    except Exception:
        pass
    try:
        # Windows 8.1+: Per-Monitor
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        # Старый способ: System aware
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


_set_dpi_awareness()


# ---------- Оверлей для выделения области ----------
class RegionSelector(QWidget):
    """Полупрозрачное окно на весь экран для выделения прямоугольника мышкой."""

    def __init__(self, on_selected, on_cancel):
        super().__init__()
        self._on_selected = on_selected
        self._on_cancel = on_cancel

        # Окно на весь виртуальный рабочий стол (все мониторы)
        screens = QGuiApplication.screens()
        full = QRect()
        for s in screens:
            full = full.united(s.geometry())
        self._full_geom = full

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(full)

        self._start: QPoint | None = None
        self._end: QPoint | None = None

        QShortcut(QKeySequence("Escape"), self, activated=self._cancel)

    def _cancel(self):
        self.close()
        if self._on_cancel:
            self._on_cancel()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.position().toPoint()
            self._end = self._start
            self.update()

    def mouseMoveEvent(self, event):
        if self._start is not None:
            self._end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._start is not None:
            self._end = event.position().toPoint()
            rect = QRect(self._start, self._end).normalized()
            if rect.width() > 5 and rect.height() > 5:
                # Логические координаты оверлея -> глобальные логические
                gx = self._full_geom.x() + rect.x()
                gy = self._full_geom.y() + rect.y()
                gw = rect.width()
                gh = rect.height()

                # Переводим в ФИЗИЧЕСКИЕ пиксели (для mss).
                # Используем devicePixelRatio экрана, на котором лежит точка старта.
                screen = QGuiApplication.screenAt(QPoint(gx + gw // 2, gy + gh // 2))
                if screen is None:
                    screen = QGuiApplication.primaryScreen()
                dpr = screen.devicePixelRatio() if screen else 1.0

                phys_rect = QRect(
                    int(round(gx * dpr)),
                    int(round(gy * dpr)),
                    int(round(gw * dpr)),
                    int(round(gh * dpr)),
                )
                self.close()
                self._on_selected(phys_rect)
            else:
                self._cancel()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        # Затемнение всего экрана
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))

        # "Вырезаем" выбранную область — рисуем её прозрачной
        if self._start is not None and self._end is not None:
            rect = QRect(self._start, self._end).normalized()
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(rect, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

            # Рамка вокруг выбранной области
            pen = QPen(QColor(74, 158, 255), 2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect)

            # Подсказка с размером
            txt = f"{rect.width()} x {rect.height()}"
            p.setPen(QColor(255, 255, 255))
            font = p.font()
            font.setPointSize(10)
            p.setFont(font)
            label_pos = QPoint(rect.x(), max(rect.y() - 6, 12))
            p.drawText(label_pos, txt)


# ---------- Панель управления сверху ----------
class ControlBar(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(36)
        self.setStyleSheet("""
            ControlBar {
                background-color: rgba(28, 28, 30, 230);
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
            }
            QLabel { color: #e0e0e0; font-size: 11px; }
            QPushButton {
                color: #e0e0e0;
                background-color: rgba(255,255,255,20);
                border: none;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255,255,255,40); }
            QSlider::groove:horizontal {
                height: 4px; background: #444; border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff; width: 12px; height: 12px;
                margin: -4px 0; border-radius: 6px;
            }
            QSlider::sub-page:horizontal { background: #4a9eff; border-radius: 2px; }
        """)

        self.region_btn = QPushButton("Область")
        self.region_btn.setFixedWidth(80)
        self.region_btn.setToolTip("Выделить область экрана для отражения")

        self.fps_label = QLabel("FPS: 30")
        self.fps_label.setFixedWidth(55)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(5, 60)
        self.slider.setValue(30)
        self.slider.setFixedWidth(100)

        self.pause_btn = QPushButton("||")
        self.pause_btn.setFixedWidth(32)
        self.pause_btn.setToolTip("Пауза (Space)")

        self.min_btn = QPushButton("_")
        self.min_btn.setFixedWidth(30)
        self.min_btn.setToolTip("Свернуть")

        self.close_btn = QPushButton("X")
        self.close_btn.setFixedWidth(30)
        self.close_btn.setStyleSheet("""
            QPushButton {
                color: #e0e0e0;
                background-color: rgba(255,255,255,20);
                border: none; border-radius: 4px;
                padding: 4px; font-size: 12px; font-weight: bold;
            }
            QPushButton:hover { background-color: #d13438; color: white; }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 6, 4)
        layout.setSpacing(8)
        layout.addWidget(self.region_btn)
        layout.addWidget(self.fps_label)
        layout.addWidget(self.slider)
        layout.addStretch()
        layout.addWidget(self.pause_btn)
        layout.addWidget(self.min_btn)
        layout.addWidget(self.close_btn)


# ---------- Основное окно ----------
class MirrorWindow(QWidget):
    BORDER = 6
    MIN_W, MIN_H = 240, 160

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mirror Window")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(520, 340)
        self.setMinimumSize(self.MIN_W, self.MIN_H)

        # Состояние
        self.paused = False
        self.fps = 30
        self._drag_pos: QPoint | None = None
        self._capture_rect: QRect | None = None
        self._selector: RegionSelector | None = None
        self._busy = False
        # Ресайз за рамку
        self._resize_edge: str | None = None
        self._resize_start_geom: QRect | None = None
        self._resize_start_global: QPoint | None = None

        # Включаем отслеживание мыши без нажатой кнопки — чтобы менять курсор на рамке
        self.setMouseTracking(True)

        # Захват экрана
        self._sct = mss.mss()

        # UI
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setStyleSheet(
            "background-color: #111; color: #888; font-size: 12px;"
        )
        self.view.setText("Нажми «Область» и выдели зону на экране")

        self.bar = ControlBar(self)
        self.bar.region_btn.clicked.connect(self._start_region_selection)
        self.bar.slider.valueChanged.connect(self._on_fps_change)
        self.bar.pause_btn.clicked.connect(self._toggle_pause)
        self.bar.min_btn.clicked.connect(self.showMinimized)
        self.bar.close_btn.clicked.connect(self.close)

        # Чтобы клики по пустым местам панели и по области превью доходили до окна
        self.bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(self.BORDER, self.BORDER, self.BORDER, self.BORDER)
        root.setSpacing(0)
        root.addWidget(self.bar)
        root.addWidget(self.view, 1)

        QShortcut(QKeySequence("Space"), self, activated=self._toggle_pause)

        # Таймер рисует кадры, но пока область не выбрана — ничего не делает
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_frame)
        self.timer.start(int(1000 / self.fps))

    # ----- выбор области -----
    def _start_region_selection(self):
        # На время выбора прячем само окно, чтобы не мешало и не попало в захват
        self.hide()
        QApplication.processEvents()
        QTimer.singleShot(150, self._show_selector)

    def _show_selector(self):
        self._selector = RegionSelector(
            on_selected=self._on_region_selected,
            on_cancel=self._on_region_cancel,
        )
        self._selector.show()
        self._selector.raise_()
        self._selector.activateWindow()

    def _on_region_selected(self, rect: QRect):
        self._capture_rect = rect
        self._selector = None
        self.show()
        self.raise_()

    def _on_region_cancel(self):
        self._selector = None
        self.show()
        self.raise_()

    # ----- окно: рамка, перетаскивание, ресайз -----
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(0, 0, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(28, 28, 30, 230))
        p.drawRoundedRect(rect, 8, 8)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edge = self._edge_at(pos)
            if edge:
                # Начинаем ресайз за рамку
                self._resize_edge = edge
                self._resize_start_geom = self.geometry()
                self._resize_start_global = event.globalPosition().toPoint()
                event.accept()
            else:
                # Иначе — таскаем всё окно
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()

    def mouseMoveEvent(self, event):
        # Обновление курсора при наведении на рамку
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            edge = self._edge_at(event.position().toPoint())
            self._apply_cursor(edge)
            return

        if self._resize_edge:
            self._do_resize(event.globalPosition().toPoint())
            event.accept()
            return

        if self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._resize_edge = None
        self.unsetCursor()

    def _edge_at(self, pos: QPoint):
        """Возвращает строку: 'l','r','t','b','tl','tr','bl','br' — или None."""
        w, h = self.width(), self.height()
        b = self.BORDER
        left = pos.x() < b
        right = pos.x() > w - b
        top = pos.y() < b
        bottom = pos.y() > h - b
        if top and left: return "tl"
        if top and right: return "tr"
        if bottom and left: return "bl"
        if bottom and right: return "br"
        if left: return "l"
        if right: return "r"
        if top: return "t"
        if bottom: return "b"
        return None

    def _apply_cursor(self, edge):
        mapping = {
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
        }
        if edge in mapping:
            self.setCursor(mapping[edge])
        else:
            self.unsetCursor()

    def _do_resize(self, global_pos: QPoint):
        g = self._resize_start_geom
        s = self._resize_start_global
        dx = global_pos.x() - s.x()
        dy = global_pos.y() - s.y()

        x, y, w, h = g.x(), g.y(), g.width(), g.height()
        minw, minh = self.MIN_W, self.MIN_H
        e = self._resize_edge

        if "l" in e:
            new_x = x + dx
            new_w = w - dx
            if new_w < minw:
                new_x = x + w - minw
                new_w = minw
            x, w = new_x, new_w
        if "r" in e:
            w = max(minw, w + dx)
        if "t" in e:
            new_y = y + dy
            new_h = h - dy
            if new_h < minh:
                new_y = y + h - minh
                new_h = minh
            y, h = new_y, new_h
        if "b" in e:
            h = max(minh, h + dy)

        self.setGeometry(x, y, w, h)

    # ----- логика зеркала -----
    def _on_fps_change(self, value: int):
        self.fps = value
        self.bar.fps_label.setText(f"FPS: {value}")
        self.timer.setInterval(int(1000 / value))

    def _toggle_pause(self):
        self.paused = not self.paused
        self.bar.pause_btn.setText(">" if self.paused else "||")

    def _update_frame(self):
        try:
            self._update_frame_impl()
        except Exception:
            log_error(traceback.format_exc())
            self.timer.stop()

    def _update_frame_impl(self):
        if self.paused or self._capture_rect is None:
            return
        if self._busy:
            return
        self._busy = True
        try:
            r = self._capture_rect
            region = {
                "left": r.x(),
                "top": r.y(),
                "width": r.width(),
                "height": r.height(),
            }

            shot = self._sct.grab(region)

            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
            qim = ImageQt.ImageQt(img)
            pm = QPixmap.fromImage(qim)

            # Масштабируем под размер окна с сохранением пропорций
            scaled = pm.scaled(
                self.view.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.view.setPixmap(scaled)
        finally:
            self._busy = False


def main():
    app = QApplication(sys.argv)

    try:
        w = MirrorWindow()
        w.show()
    except Exception:
        log_error(traceback.format_exc())
        raise

    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log_error(traceback.format_exc())
        raise
