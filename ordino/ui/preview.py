"""Videos that play in place, without sound, while the mouse is over them."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPersistentModelIndex, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QAbstractItemView

from ..dates import VIDEO_TYPES
from .common import Thumbnails

REST = 300  # ms the mouse stays on a video before it plays, so that passing over many starts none
BETWEEN = 60  # ms between the frames shown: turning a large one into a picture takes a while


class SilentVideo(QObject):
    """Plays one video again and again, as pictures. The file is in use until close()."""

    shown = Signal()  # there's another picture
    failed = Signal()

    def __init__(self, path: Path, side: int, parent: QObject | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtMultimedia import QMediaPlayer, QVideoSink  # only now, as it takes a while to load

        self.path, self.side = path, side
        self.picture: QPixmap | None = None
        self.progress = 0.0  # from 0 to 1
        self._open = True
        self._since = QElapsedTimer()
        self._sink = QVideoSink(self)
        self._player = QMediaPlayer(self)  # without an audio output, it has no sound
        self._player.setVideoSink(self._sink)
        self._player.setLoops(QMediaPlayer.Loops.Infinite)
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._player.errorOccurred.connect(self._on_error)
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()

    def _on_frame(self, frame) -> None:
        if not self._open or not frame.isValid() or (self._since.isValid() and self._since.elapsed() < BETWEEN):
            return
        self._since.start()
        image = frame.toImage()
        if image.isNull():
            return
        size = QSize(self.side, self.side)
        self.picture = QPixmap.fromImage(image.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.progress = min(1.0, self._player.position() / max(1, self._player.duration()))
        self.shown.emit()

    def _on_error(self, *_) -> None:
        if self._open:
            self.failed.emit()

    def close(self) -> None:
        """Stop, and let go of the file: Windows can't move one that's in use."""
        if self._open:
            self._open = False
            self._player.stop()
            self._player.setSource(QUrl())
            self.deleteLater()


class HoverPreview(QObject):
    """Plays the video under the mouse in a view whose items give their path for path_role. Its delegate draws it."""

    def __init__(self, view: QAbstractItemView, thumbnails: Thumbnails, path_role: int) -> None:
        super().__init__(view)
        self.view, self.thumbnails, self.path_role = view, thumbnails, path_role
        self.video: SilentVideo | None = None
        self._index = QPersistentModelIndex()
        self._cannot: set[Path] = set()  # those that didn't play
        self._rest = QTimer(self, singleShot=True, interval=REST)
        self._rest.timeout.connect(self._play)
        view.viewport().installEventFilter(self)
        view.verticalScrollBar().valueChanged.connect(self.stop)
        view.model().modelAboutToBeReset.connect(self.stop)

    def of(self, path: Path) -> SilentVideo | None:
        """The video that's playing, if it's that one and has something to show."""
        return self.video if self.video and self.video.path == path and self.video.picture else None

    def _path(self, index) -> Path | None:
        path = index.data(self.path_role) if index.isValid() else None
        return path if path and path.suffix.lower() in VIDEO_TYPES and path not in self._cannot else None

    def _over(self, index) -> None:
        if index.isValid() and self._index == index:
            return
        self.stop()
        if self._path(index):
            self._index = QPersistentModelIndex(index)
            self._rest.start()

    def _play(self) -> None:
        path = self._path(self._index)
        if not path:
            return
        try:
            self.video = SilentVideo(path, self.thumbnails.side, self)
        except ImportError:  # a system without what Qt needs for videos
            self._cannot.add(path)
            return
        self.video.shown.connect(self._shown)
        self.video.failed.connect(self._failed)

    def _shown(self) -> None:
        if self._index.isValid():
            self.view.viewport().update(self.view.visualRect(self._index))

    def _failed(self) -> None:
        if self.video:
            self._cannot.add(self.video.path)
            self.stop()

    def stop(self, *_) -> None:
        """Stop playing, and keep the last picture as the video's thumbnail."""
        self._rest.stop()
        self._index = QPersistentModelIndex()
        if video := self.video:
            self.video = None
            video.close()
            if video.picture:
                self.thumbnails.keep(video.path, video.picture)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
            self._over(self.view.indexAt(event.position().toPoint()))
        elif kind in (QEvent.Type.MouseMove, QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonDblClick):
            self.stop()
        return False
