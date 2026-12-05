"""Mouse-wheel zoom on the preview canvas; scrollbars remain available for navigation."""
from PyQt6.QtCore import QEvent, pyqtSignal
from PyQt6.QtPrintSupport import QPrintPreviewWidget
from PyQt6.QtWidgets import QGraphicsView


class ZoomablePrintPreview(QPrintPreviewWidget):
    zoomChanged = pyqtSignal(float)
    MIN_ZOOM = 0.10
    MAX_ZOOM = 4.0

    def __init__(self, printer, parent=None):
        super().__init__(printer, parent)
        self.setToolTip("چرخ ماوس: بزرگ‌نمایی و کوچک‌نمایی؛ نوارهای پیمایش: جابه‌جایی در صفحه")
        for view in self.findChildren(QGraphicsView):
            view.viewport().installEventFilter(self)

    def setZoomFactor(self, factor):
        super().setZoomFactor(factor)
        self.zoomChanged.emit(self.zoomFactor())

    def fitInView(self):
        super().fitInView()
        self.zoomChanged.emit(self.zoomFactor())

    def zoom_by(self, multiplier):
        factor = min(self.MAX_ZOOM, max(self.MIN_ZOOM, self.zoomFactor() * multiplier))
        self.setZoomMode(QPrintPreviewWidget.ZoomMode.CustomZoom)
        self.setZoomFactor(factor)

    def zoomIn(self, factor=1.15):
        self.zoom_by(factor)

    def zoomOut(self, factor=1.15):
        self.zoom_by(1 / factor)

    def _zoom_wheel(self, event):
        angle = event.angleDelta().y()
        pixels = event.pixelDelta().y()
        if not angle and not pixels:
            return False
        steps = angle / 120 if angle else pixels / 60
        self.zoom_by(1.15 ** min(4, max(-4, steps)))
        event.accept()
        return True

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and self._zoom_wheel(event):
            return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event):
        if not self._zoom_wheel(event):
            super().wheelEvent(event)
