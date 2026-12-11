import base64
import glob
import re
import threading
import time
import cv2
import numpy as np
from config import (
    CAM_HEIGHT,
    CAM_WIDTH,
    ENV_CAMERA_INDEX,
    STREAM_JPEG_QUALITY,
    VLM_IMG_SIZE,
    VLM_JPEG_QUALITY,
)


class CameraService:
    def __init__(self, state) -> None:
        self._state = state
        self._lock = threading.Lock()
        self._latest_frame = None
        self._latest_jpeg = None
        self.active_index = None
        self._thread = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()

    @staticmethod
    def _candidate_indices() -> list[int]:
        if ENV_CAMERA_INDEX is not None:
            return [int(ENV_CAMERA_INDEX)]
        preferred, fallback = [], []
        for path in sorted(glob.glob("/sys/class/video4linux/video*/name")):
            match = re.search(r"video(\d+)/name$", path)
            if not match:
                continue
            idx = int(match.group(1))
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    name = f.read().strip().lower()
            except OSError:
                name = ""
            if any(k in name for k in ("venus", "qcom", "decoder", "encoder", "codec")):
                fallback.append(idx)
            else:
                preferred.append(idx)
        return (preferred + fallback) or [0, 1, 2, 3]

    def _open_device(self):
        candidates = (
            [self.active_index]
            + [i for i in self._candidate_indices() if i != self.active_index]
            if self.active_index is not None
            else self._candidate_indices()
        )
        for idx in candidates:
            cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
            if not cap.isOpened():
                continue
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_HEIGHT)
            cap.set(cv2.CAP_PROP_FPS, 15)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            ok, img = cap.read()
            if ok and img is not None and img.size > 0:
                self.active_index = idx
                print(
                    f"[Camera] Dispositivo /dev/video{idx} ativo em "
                    f"{img.shape[1]}x{img.shape[0]}",
                    flush=True,
                )
                return cap
            cap.release()
        return None

    def _worker(self) -> None:
        cap = None
        failures = 0

        while True:
            # Encerra totalmente a captura USB enquanto o modelo esta inferindo
            if self._state.is_busy():
                if cap is not None:
                    cap.release()
                    cap = None
                    print("[Camera] Captura pausada durante inferencia.", flush=True)
                time.sleep(0.25)
                continue

            if cap is None or not cap.isOpened():
                cap = self._open_device()
                if cap is None:
                    time.sleep(1.5)
                    continue

            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                failures += 1
                if failures >= 10:
                    cap.release()
                    cap = None
                    failures = 0
                    time.sleep(0.5)
                else:
                    time.sleep(0.05)
                continue

            failures = 0
            if frame.shape[1] != CAM_WIDTH or frame.shape[0] != CAM_HEIGHT:
                frame = cv2.resize(
                    frame, (CAM_WIDTH, CAM_HEIGHT), interpolation=cv2.INTER_AREA
                )

            ok_jpg, buf = cv2.imencode(
                ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), STREAM_JPEG_QUALITY]
            )
            if ok_jpg:
                with self._lock:
                    self._latest_frame = frame
                    self._latest_jpeg = buf.tobytes()

            time.sleep(0.10)

    def get_latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._latest_jpeg

    @staticmethod
    def _encode_vlm(img_bgr) -> str | None:
        target_w, target_h = VLM_IMG_SIZE
        if img_bgr.shape[1] != target_w or img_bgr.shape[0] != target_h:
            img_bgr = cv2.resize(
                img_bgr, (target_w, target_h), interpolation=cv2.INTER_AREA
            )
        ok, buf = cv2.imencode(
            ".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), VLM_JPEG_QUALITY]
        )
        if not ok:
            return None
        return base64.b64encode(buf.tobytes()).decode("ascii")

    def get_vlm_frame_base64(self) -> str | None:
        with self._lock:
            frame_copy = None if self._latest_frame is None else self._latest_frame.copy()
        if frame_copy is None:
            return None
        return self._encode_vlm(frame_copy)

    def encode_uploaded_base64(self, raw_b64: str) -> str | None:
        try:
            raw_bytes = base64.b64decode(raw_b64)
            arr = np.frombuffer(raw_bytes, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None:
                return self._encode_vlm(img)
            return raw_b64
        except Exception:
            return raw_b64
