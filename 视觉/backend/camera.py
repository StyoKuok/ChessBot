from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


@dataclass
class CameraSnapshot:
    frame: Optional[np.ndarray]
    online: bool
    timestamp: float | None
    camera_index: int


class CameraService:
    def __init__(self, camera_index: int = 0):
        self._camera_index = camera_index
        self._capture: cv2.VideoCapture | None = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._timestamp: float | None = None
        self._online = False
        self._needs_reopen = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._release()

    def set_camera_index(self, camera_index: int) -> None:
        with self._lock:
            if camera_index != self._camera_index:
                self._camera_index = camera_index
                self._needs_reopen = True

    def get_snapshot(self) -> CameraSnapshot:
        with self._lock:
            frame = None if self._frame is None else self._frame.copy()
            return CameraSnapshot(
                frame=frame,
                online=self._online,
                timestamp=self._timestamp,
                camera_index=self._camera_index,
            )

    def _loop(self) -> None:
        while self._running:
            if self._capture is None or self._needs_reopen:
                self._reopen_capture()
            if self._capture is None or not self._capture.isOpened():
                with self._lock:
                    self._online = False
                time.sleep(1.0)
                continue
            ok, frame = self._capture.read()
            if not ok or frame is None:
                with self._lock:
                    self._online = False
                self._release()
                time.sleep(0.5)
                continue
            with self._lock:
                self._frame = frame
                self._timestamp = time.time()
                self._online = True
            time.sleep(0.03)

    def _reopen_capture(self) -> None:
        self._release()
        with self._lock:
            index = self._camera_index
            self._needs_reopen = False
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(index)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            cap.set(cv2.CAP_PROP_FPS, 30)
            self._capture = cap
        else:
            self._capture = None

    def _release(self) -> None:
        if self._capture is not None:
            self._capture.release()
            self._capture = None

