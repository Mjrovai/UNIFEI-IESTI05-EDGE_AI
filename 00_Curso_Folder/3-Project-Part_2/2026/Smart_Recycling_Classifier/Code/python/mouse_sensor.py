import glob
import math
import os
import select
import socket
import struct
import threading
import time

from config import (
    MOTION_WINDOW_SEC,
    MOUSE_DEVICE,
    TRIGGER_COOLDOWN_SEC,
)

EVENT_STRUCT = struct.Struct("llHHi")
EVENT_SIZE = EVENT_STRUCT.size

EV_SYN = 0x00
SYN_REPORT = 0x00
EV_REL = 0x02
REL_X = 0x00
REL_Y = 0x01

BRICK_HOST = os.environ.get("MOUSE_BRICK_HOST", "mouse_reader")
BRICK_PORT = int(os.environ.get("MOUSE_BRICK_PORT", "9100"))


class MouseMotionSensor:
    def __init__(self, classifier, state, device_path: str = MOUSE_DEVICE) -> None:
        self._classifier = classifier
        self._state = state
        self._configured_path = device_path.strip()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._accumulated = 0.0
        self._window_start = time.monotonic()
        self._last_trigger = 0.0
        self._ignore_until = 0.0

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _resolve_local_device(self) -> str | None:
        if self._configured_path:
            return self._configured_path if os.path.exists(self._configured_path) else None
        matches = sorted(glob.glob("/dev/input/by-id/*-event-mouse"))
        return matches[0] if matches else None

    def _can_open_local(self) -> str | None:
        candidate = self._resolve_local_device()
        if not candidate:
            return None
        try:
            fd = os.open(candidate, os.O_RDONLY | os.O_NONBLOCK)
            os.close(fd)
            return candidate
        except OSError:
            return None

    def _trigger_after_stabilization(self, delay_sec: float) -> None:
        time.sleep(delay_sec)
        self._accumulated = 0.0
        self._last_trigger = time.monotonic()
        result = self._classifier.classify(
            source="mouse-sensor",
            non_blocking=True,
        )
        print(
            f"[Mouse-Trigger] category={result.get('category')} "
            f"({result.get('code')}) em {result.get('latency_ms')} ms | "
            f"{result.get('reason')}",
            flush=True,
        )
        self._last_trigger = time.monotonic()

    def _handle_motion_step(self, dx: int, dy: int) -> None:
        now = time.monotonic()
        if now < self._ignore_until:
            return

        if now - self._window_start >= MOTION_WINDOW_SEC:
            self._accumulated = 0.0
            self._window_start = now

        self._accumulated += math.hypot(dx, dy)
        self._state.update_motion(self._accumulated)

        threshold = self._state.get_motion_threshold()
        in_cooldown = (now - self._last_trigger) < TRIGGER_COOLDOWN_SEC

        if (
            self._state.is_continuous()
            and not self._state.is_busy()
            and not in_cooldown
            and self._accumulated >= threshold
        ):
            delay_sec = self._state.get_stabilization_delay()
            print(
                f"[Mouse] Movimento detectado ({self._accumulated:.1f} >= {threshold:.1f}). "
                f"Aguardando captura ({delay_sec:.2f}s)...",
                flush=True,
            )
            self._accumulated = 0.0
            self._ignore_until = now + delay_sec + 0.15
            threading.Thread(
                target=self._trigger_after_stabilization,
                args=(delay_sec,),
                daemon=True,
            ).start()

    def _run_brick_tcp(self) -> None:
        logged_wait = False
        while not self._stop_event.is_set():
            sock = None
            try:
                sock = socket.create_connection((BRICK_HOST, BRICK_PORT), timeout=3.0)
                sock.settimeout(1.0)
                logged_wait = False
                print(f"[Mouse] Conectado ao brick {BRICK_HOST}:{BRICK_PORT}", flush=True)
                buf = b""
                while not self._stop_event.is_set():
                    try:
                        chunk = sock.recv(1024)
                    except socket.timeout:
                        if time.monotonic() - self._window_start >= MOTION_WINDOW_SEC:
                            self._accumulated = 0.0
                            self._window_start = time.monotonic()
                        continue
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        parts = line.decode("ascii", errors="ignore").strip().split()
                        if len(parts) == 2 and parts[0] == "STATUS":
                            self._state.set_mouse_connected(parts[1] == "1")
                        elif len(parts) == 3 and parts[0] == "MOVE":
                            self._state.set_mouse_connected(True)
                            self._handle_motion_step(int(parts[1]), int(parts[2]))
            except OSError as exc:
                self._state.set_mouse_connected(False)
                if not logged_wait:
                    print(
                        f"[Mouse] Aguardando brick {BRICK_HOST}:{BRICK_PORT} ({exc})...",
                        flush=True,
                    )
                    logged_wait = True
                time.sleep(2.0)
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def _run_local_evdev(self, dev_path: str) -> None:
        fd = None
        frame_dx = 0
        frame_dy = 0
        try:
            fd = os.open(dev_path, os.O_RDONLY | os.O_NONBLOCK)
            self._state.set_mouse_connected(True)
            print(f"[Mouse] Sensor otico evdev local ativo em {dev_path}", flush=True)
            while not self._stop_event.is_set():
                ready, _, _ = select.select([fd], [], [], 0.2)
                if not ready:
                    if time.monotonic() - self._window_start >= MOTION_WINDOW_SEC:
                        self._accumulated = 0.0
                        self._window_start = time.monotonic()
                    continue
                data = os.read(fd, EVENT_SIZE * 16)
                if not data:
                    continue
                usable_len = len(data) - (len(data) % EVENT_SIZE)
                for offset in range(0, usable_len, EVENT_SIZE):
                    _, _, ev_type, ev_code, ev_value = EVENT_STRUCT.unpack_from(data, offset)
                    if ev_type == EV_REL:
                        if ev_code == REL_X:
                            frame_dx += ev_value
                        elif ev_code == REL_Y:
                            frame_dy += ev_value
                    elif ev_type == EV_SYN and ev_code == SYN_REPORT:
                        if frame_dx != 0 or frame_dy != 0:
                            self._handle_motion_step(frame_dx, frame_dy)
                            frame_dx = 0
                            frame_dy = 0
        except OSError as exc:
            print(f"[Mouse] Leitura local interrompida ({exc}).", flush=True)
        finally:
            self._state.set_mouse_connected(False)
            if fd is not None:
                os.close(fd)

    def _worker(self) -> None:
        local_dev = self._can_open_local()
        if local_dev is not None:
            self._run_local_evdev(local_dev)
        else:
            self._run_brick_tcp()

