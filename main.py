import sys
import os
import ctypes
import ctypes.wintypes
import threading
import time
import win32gui
import win32con
from PIL import Image
from PyQt5.QtWidgets import QApplication, QLabel, QWidget, QSystemTrayIcon, QMenu, QAction
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt5.QtGui import QPixmap, QImage, QIcon, QPainter, QColor

# DPI 感知
ctypes.windll.shcore.SetProcessDpiAwareness(2)

# 打包后资源路径兼容
def resource_path(filename):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, filename)

GIF_PATH = resource_path("三蛋.gif")
SCALE = 1 / 4

# Windows HWND_TOPMOST 强制置顶
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010


class Signals(QObject):
    move_to = pyqtSignal(int, int)


class WindowCat(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self.label = QLabel(self)
        self.label.setStyleSheet("background: transparent;")

        self.frames = []
        self.frame_durations = []
        self.current_frame = 0
        self.load_gif(GIF_PATH)

        if self.frames:
            self.label.setPixmap(self.frames[0])
            self.label.resize(self.frames[0].size())
            self.resize(self.frames[0].size())

        self.signals = Signals()
        self.signals.move_to.connect(self.move_to_pos)

        self.anim_timer = QTimer()
        self.anim_timer.timeout.connect(self.next_frame)

        # 定时强制置顶（每500ms确保一次）
        self.topmost_timer = QTimer()
        self.topmost_timer.timeout.connect(self.force_topmost)
        self.topmost_timer.start(500)

        self.last_hwnd = None
        self.running = True
        self.monitor_thread = threading.Thread(target=self.monitor_foreground, daemon=True)
        self.monitor_thread.start()

        # 系统托盘图标 — 用纯色小图标
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(self.make_tray_icon())
        self.tray.setToolTip("窗口小猫 — 右键退出")
        tray_menu = QMenu()
        quit_action = QAction("退出窗口小猫", self)
        quit_action.triggered.connect(self.quit_app)
        tray_menu.addAction(quit_action)
        self.tray.setContextMenu(tray_menu)
        self.tray.show()

    def make_tray_icon(self):
        """生成一个简单的橙色圆形托盘图标"""
        size = 32
        img = QPixmap(size, size)
        img.fill(Qt.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(255, 140, 0))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(2, 2, size - 4, size - 4)
        painter.end()
        return QIcon(img)

    def load_gif(self, path):
        src = Image.open(path)
        orig_w, orig_h = src.size
        new_w = int(orig_w * SCALE)
        new_h = int(orig_h * SCALE)

        try:
            while True:
                frame = src.convert("RGBA")
                resized = frame.resize((new_w, new_h), Image.LANCZOS)
                data = resized.tobytes("raw", "RGBA")
                qimg = QImage(data, resized.width, resized.height, QImage.Format_RGBA8888)
                pixmap = QPixmap.fromImage(qimg)
                self.frames.append(pixmap)
                duration = src.info.get("duration", 100)
                self.frame_durations.append(duration if duration > 0 else 100)
                src.seek(src.tell() + 1)
        except EOFError:
            pass

    def force_topmost(self):
        """用 Win32 API 强制保持最顶层"""
        if self.isVisible():
            hwnd = int(self.winId())
            ctypes.windll.user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            )

    def next_frame(self):
        if not self.frames:
            return
        self.label.setPixmap(self.frames[self.current_frame])
        next_duration = self.frame_durations[self.current_frame]
        self.current_frame = (self.current_frame + 1) % len(self.frames)
        self.anim_timer.start(next_duration)

    def move_to_pos(self, x, y):
        self.move(x, y)
        if not self.isVisible():
            self.show()
            self.anim_timer.start(self.frame_durations[0])
        self.force_topmost()

    def get_real_window_rect(self, hwnd):
        rect = ctypes.wintypes.RECT()
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        if result == 0:
            return (rect.left, rect.top, rect.right, rect.bottom)
        return win32gui.GetWindowRect(hwnd)

    def calc_pos(self, hwnd):
        rect = self.get_real_window_rect(hwnd)
        x = rect[0]
        y = rect[1]
        cat_h = self.height()
        # 猫的一半在窗口里面
        cat_y = y - cat_h // 2
        if cat_y < 0:
            cat_y = 0
        return x, cat_y

    def monitor_foreground(self):
        skip_classes = {"Progman", "WorkerW", "Shell_TrayWnd",
                        "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}
        while self.running:
            try:
                hwnd = win32gui.GetForegroundWindow()
                if hwnd:
                    class_name = win32gui.GetClassName(hwnd)
                    title = win32gui.GetWindowText(hwnd)
                    if class_name not in skip_classes and title != "窗口小猫":
                        x, y = self.calc_pos(hwnd)
                        self.signals.move_to.emit(x, y)
                        self.last_hwnd = hwnd
            except Exception:
                pass
            time.sleep(0.05)

    def quit_app(self):
        self.running = False
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        self.running = False
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # 关闭窗口不退出，只能托盘退出
    cat = WindowCat()
    sys.exit(app.exec_())
