from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
import yaml


@dataclass
class Detection:
    label: str
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2.0

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def area(self) -> float:
        return self.width * self.height


def get_config_path(filename: str = "config.yaml") -> Path:
    """Retorna o caminho real do config.yaml no diretório atual ou na raiz do app."""
    candidates = [
        Path(filename),
        Path(__file__).resolve().parent.parent / filename,
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(f"Arquivo de configuração não encontrado: {filename}")


def load_config(filename: str = "config.yaml") -> dict[str, Any]:
    path = get_config_path(filename)
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_config(cfg: dict[str, Any], filename: str = "config.yaml") -> Path:
    path = get_config_path(filename)
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)
    return path


def resolve_llm_base_url(base_url: str = "auto", port: int = 8081) -> str:
    """Resolve automaticamente o endereço do llama-server (host Docker ou localhost)."""
    cleaned = str(base_url or "auto").strip()
    if cleaned and cleaned.lower() != "auto":
        return cleaned.rstrip("/")

    candidates = [
        f"http://172.17.0.1:{port}",
        f"http://127.0.0.1:{port}",
        f"http://host.docker.internal:{port}",
    ]
    for url in candidates:
        try:
            resp = requests.get(f"{url}/health", timeout=1.5)
            if resp.status_code < 500:
                return url
        except requests.RequestException:
            continue

    return candidates[0]


def parse_dht22(raw_value: Any) -> tuple[float | None, float | None]:
    """Converte a string 'temp,umidade' retornada pelo rpc_read_dht22 do MCU."""
    if not raw_value:
        return None, None
    text = str(raw_value).strip()
    if text.upper() == "ERR" or "," not in text:
        return None, None
    try:
        temp_s, hum_s = text.split(",", 1)
        return float(temp_s), float(hum_s)
    except ValueError:
        return None, None


def _extract_bbox(item: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Aceita bounding_box_xyxy, bbox [x1,y1,x2,y2] ou x/y/width/height."""
    coords: tuple[float, float, float, float] | None = None

    if "bounding_box_xyxy" in item and len(item["bounding_box_xyxy"]) == 4:
        x1, y1, x2, y2 = item["bounding_box_xyxy"]
        coords = (float(x1), float(y1), float(x2), float(y2))
    elif "bbox" in item and len(item["bbox"]) == 4:
        x1, y1, x2, y2 = item["bbox"]
        coords = (float(x1), float(y1), float(x2), float(y2))
    elif all(k in item for k in ("x", "y", "width", "height")):
        x = float(item["x"])
        y = float(item["y"])
        w = float(item["width"])
        h = float(item["height"])
        coords = (x, y, x + w, y + h)

    if coords is None:
        return None

    x1, y1, x2, y2 = coords
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def _normalize_conf(raw_conf: Any) -> float:
    conf = float(raw_conf or 0.0)
    if conf > 1.0:
        conf /= 100.0
    return max(0.0, min(1.0, conf))


def normalize_detections(raw_detections: Any) -> list[Detection]:
    """Normaliza a saída do Brick VideoObjectDetection (dict por classe ou lista)."""
    results: list[Detection] = []
    if not raw_detections:
        return results

    if isinstance(raw_detections, dict):
        if "detections" in raw_detections and isinstance(raw_detections["detections"], list):
            return normalize_detections(raw_detections["detections"])

        for label, payload in raw_detections.items():
            entries = payload if isinstance(payload, list) else [payload]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                bbox = _extract_bbox(entry)
                if bbox is None:
                    continue
                conf = _normalize_conf(entry.get("confidence", entry.get("score", 0.0)))
                results.append(Detection(str(label), conf, *bbox))
        return results

    if isinstance(raw_detections, list):
        for entry in raw_detections:
            if not isinstance(entry, dict):
                continue
            label = entry.get("label", entry.get("class", entry.get("name", "")))
            bbox = _extract_bbox(entry)
            if not label or bbox is None:
                continue
            conf = _normalize_conf(entry.get("confidence", entry.get("score", 0.0)))
            results.append(Detection(str(label), conf, *bbox))

    return results


def _iou(a: Detection, b: Detection) -> float:
    ix1 = max(a.x1, b.x1)
    iy1 = max(a.y1, b.y1)
    ix2 = min(a.x2, b.x2)
    iy2 = min(a.y2, b.y2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    union = a.area + b.area - inter
    return inter / union if union > 0.0 else 0.0


def nms_detections(detections: list[Detection], iou_threshold: float = 0.45) -> list[Detection]:
    """Remove detecções duplicadas altamente sobrepostas mantendo a de maior confiança."""
    if len(detections) <= 1 or iou_threshold <= 0.0:
        return detections
    ordered = sorted(detections, key=lambda d: d.confidence, reverse=True)
    kept: list[Detection] = []
    for candidate in ordered:
        if all(_iou(candidate, prev) < iou_threshold for prev in kept):
            kept.append(candidate)
    return kept


def grid_to_mask(grid: list[list[int]]) -> int:
    """Converte a matriz 3x4 na máscara de 12 bits (bit r*4 + c) usada no sketch.ino."""
    mask = 0
    for r in range(min(len(grid), 3)):
        row = grid[r]
        for c in range(min(len(row), 4)):
            if row[c]:
                mask |= 1 << (r * 4 + c)
    return mask


def empty_crate_state(cfg: dict[str, Any]) -> dict[str, Any]:
    """Estado padrão quando nenhuma caixa válida é detectada (LED vermelho no MCU)."""
    vision_cfg = cfg.get("vision", {})
    grid_cols = int(vision_cfg.get("grid_cols", 4))
    grid_rows = int(vision_cfg.get("grid_rows", 3))
    return {
        "crate_detected": False,
        "bottle_count": 0,
        "status": "no_crate",
        "led_mode": 2,
        "led_color": "red",
        "crate_mask": 0,
        "grid": [[0 for _ in range(grid_cols)] for _ in range(grid_rows)],
        "debug": {
            "raw_crates": 0,
            "raw_bottles": 0,
            "valid_bottles": 0,
            "collisions": 0,
            "crate_box": None,
            "inner_box": None,
            "bottles": [],
        },
    }


def analyze_crate(raw_detections: Any, cfg: dict[str, Any]) -> dict[str, Any]:
    """
    Filtra Crate e Beer, aplica NMS, desconta as margens internas (insets) e
    orientação (flip_x, flip_y, swap_axes) para mapear as 12 posições 4x3.
    """
    vision_cfg = cfg.get("vision", {})
    rules_cfg = cfg.get("status_rules", {})

    crate_target = str(vision_cfg.get("crate_label", "Crate")).strip().lower()
    bottle_target = str(vision_cfg.get("bottle_label", "Beer")).strip().lower()
    crate_conf_min = float(vision_cfg.get("crate_confidence", 0.45))
    bottle_conf_min = float(vision_cfg.get("bottle_confidence", 0.35))
    nms_iou = float(vision_cfg.get("nms_iou", 0.45))

    grid_cols = int(vision_cfg.get("grid_cols", 4))
    grid_rows = int(vision_cfg.get("grid_rows", 3))
    flip_x = bool(vision_cfg.get("flip_x", False))
    flip_y = bool(vision_cfg.get("flip_y", False))
    swap_axes = bool(vision_cfg.get("swap_axes", False))

    inset_left = max(0.0, min(0.40, float(vision_cfg.get("inset_left", 0.06))))
    inset_right = max(0.0, min(0.40, float(vision_cfg.get("inset_right", 0.06))))
    inset_top = max(0.0, min(0.40, float(vision_cfg.get("inset_top", 0.06))))
    inset_bottom = max(0.0, min(0.40, float(vision_cfg.get("inset_bottom", 0.06))))

    half_count = int(rules_cfg.get("half_count", 6))
    full_count = int(rules_cfg.get("full_count", 12))

    detections = normalize_detections(raw_detections)

    all_crates = [d for d in detections if d.label.strip().lower() == crate_target]
    all_bottles = nms_detections(
        [d for d in detections if d.label.strip().lower() == bottle_target],
        iou_threshold=nms_iou,
    )

    valid_crates = [d for d in all_crates if d.confidence >= crate_conf_min]
    if not valid_crates:
        state = empty_crate_state(cfg)
        state["debug"]["raw_crates"] = len(all_crates)
        state["debug"]["raw_bottles"] = len(all_bottles)
        state["debug"]["bottles"] = [
            {
                "x1": round(b.x1, 1),
                "y1": round(b.y1, 1),
                "x2": round(b.x2, 1),
                "y2": round(b.y2, 1),
                "cx": round(b.cx, 1),
                "cy": round(b.cy, 1),
                "conf": round(b.confidence, 3),
                "cell": None,
                "status": "low_conf" if b.confidence < bottle_conf_min else "no_crate",
            }
            for b in all_bottles
        ]
        return state

    crate = max(valid_crates, key=lambda d: (d.confidence, d.area))

    # Caixa externa com 5% de folga para não perder garrafas inclinadas na quina
    pad_x = crate.width * 0.05
    pad_y = crate.height * 0.05
    outer_x1, outer_x2 = crate.x1 - pad_x, crate.x2 + pad_x
    outer_y1, outer_y2 = crate.y1 - pad_y, crate.y2 + pad_y

    # Área interna efetiva onde ficam os centros dos 12 compartimentos
    inner_x1 = crate.x1 + crate.width * inset_left
    inner_x2 = crate.x2 - crate.width * inset_right
    inner_y1 = crate.y1 + crate.height * inset_top
    inner_y2 = crate.y2 - crate.height * inset_bottom
    inner_w = max(1e-6, inner_x2 - inner_x1)
    inner_h = max(1e-6, inner_y2 - inner_y1)

    cell_best: dict[tuple[int, int], float] = {}
    debug_bottles: list[dict[str, Any]] = []
    valid_bottles_in_crate = 0
    collisions = 0

    for bottle in sorted(all_bottles, key=lambda b: b.confidence, reverse=True):
        entry: dict[str, Any] = {
            "x1": round(bottle.x1, 1),
            "y1": round(bottle.y1, 1),
            "x2": round(bottle.x2, 1),
            "y2": round(bottle.y2, 1),
            "cx": round(bottle.cx, 1),
            "cy": round(bottle.cy, 1),
            "conf": round(bottle.confidence, 3),
            "cell": None,
            "status": "ok",
        }

        if bottle.confidence < bottle_conf_min:
            entry["status"] = "low_conf"
            debug_bottles.append(entry)
            continue

        if not (outer_x1 <= bottle.cx <= outer_x2 and outer_y1 <= bottle.cy <= outer_y2):
            entry["status"] = "outside"
            debug_bottles.append(entry)
            continue

        valid_bottles_in_crate += 1

        rel_x = min(0.9999, max(0.0, (bottle.cx - inner_x1) / inner_w))
        rel_y = min(0.9999, max(0.0, (bottle.cy - inner_y1) / inner_h))

        if swap_axes:
            rel_x, rel_y = rel_y, rel_x
        if flip_x:
            rel_x = 1.0 - rel_x
        if flip_y:
            rel_y = 1.0 - rel_y

        col = min(grid_cols - 1, max(0, int(rel_x * grid_cols)))
        row = min(grid_rows - 1, max(0, int(rel_y * grid_rows)))
        key = (row, col)
        entry["cell"] = [row, col]

        if key in cell_best:
            collisions += 1
            entry["status"] = "collision"
        else:
            cell_best[key] = bottle.confidence
            entry["status"] = "mapped"

        debug_bottles.append(entry)

    grid = [[1 if (r, c) in cell_best else 0 for c in range(grid_cols)] for r in range(grid_rows)]
    bottle_count = len(cell_best)
    crate_mask = grid_to_mask(grid)

    if bottle_count >= full_count:
        status = "full"
        led_mode = 2
        led_color = "red"
    elif bottle_count == half_count:
        status = "half"
        led_mode = 1
        led_color = "yellow"
    else:
        status = "empty" if bottle_count == 0 else "available"
        led_mode = 0
        led_color = "green"

    return {
        "crate_detected": True,
        "bottle_count": bottle_count,
        "status": status,
        "led_mode": led_mode,
        "led_color": led_color,
        "crate_mask": crate_mask,
        "grid": grid,
        "debug": {
            "raw_crates": len(all_crates),
            "raw_bottles": len(all_bottles),
            "valid_bottles": valid_bottles_in_crate,
            "collisions": collisions,
            "crate_box": [
                round(crate.x1, 1),
                round(crate.y1, 1),
                round(crate.x2, 1),
                round(crate.y2, 1),
                round(crate.confidence, 3),
            ],
            "inner_box": [
                round(inner_x1, 1),
                round(inner_y1, 1),
                round(inner_x2, 1),
                round(inner_y2, 1),
            ],
            "bottles": debug_bottles,
        },
    }


class FrameStabilizer:
    """Exige N frames consecutivos com a mesma máscara e LED antes de atualizar o MCU."""

    def __init__(self, min_stable_frames: int = 3) -> None:
        self.min_stable_frames = max(1, int(min_stable_frames))
        self._window: deque[tuple[bool, int, int]] = deque(maxlen=self.min_stable_frames)
        self._last_committed: tuple[bool, int, int] | None = None

    def update(self, state: dict[str, Any]) -> bool:
        signature = (
            bool(state["crate_detected"]),
            int(state["crate_mask"]),
            int(state["led_mode"]),
        )
        self._window.append(signature)

        if len(self._window) < self.min_stable_frames:
            return False

        if all(item == signature for item in self._window) and signature != self._last_committed:
            self._last_committed = signature
            return True

        return False

    def reset_to(self, state: dict[str, Any]) -> None:
        signature = (
            bool(state["crate_detected"]),
            int(state["crate_mask"]),
            int(state["led_mode"]),
        )
        self._window.clear()
        for _ in range(self.min_stable_frames):
            self._window.append(signature)
        self._last_committed = signature
