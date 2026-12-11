import json
import re
import threading
import time
import requests

from config import (
    CATEGORY_DESCRIPTIONS,
    CATEGORY_LABELS_PT,
    CATEGORY_TO_CODE,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    LLM_TIMEOUT_SEC,
    LLM_URL,
    SYSTEM_PROMPT,
)
from metrics import extract_llama_timings, read_cpu_temp_c, read_ram_usage

CONTAMINATION_TERMS = (
    "greasy",
    "oily",
    "dirty",
    "food stain",
    "soiled",
    "contaminated",
    "tissue",
    "napkin",
    "diaper",
    "gordura",
    "engordurado",
    "sujo",
    "guardanapo",
    "fralda",
)

HUMAN_ONLY_TERMS = (
    "hand",
    "hands",
    "finger",
    "fingers",
    "thumb",
    "arm",
    "wrist",
    "person",
    "human",
    "skin",
    "palm",
    "face",
    "mao",
    "mão",
    "maos",
    "mãos",
    "dedo",
    "dedos",
    "braco",
    "braço",
    "pessoa",
    "pele",
)

IDLE_BACKGROUND_TERMS = (
    "none",
    "nothing",
    "no waste",
    "no object",
    "no item",
    "empty",
    "background",
    "table",
    "desk",
    "wall",
    "floor",
    "surface",
    "nenhum",
    "vazio",
    "mesa",
    "parede",
    "chao",
    "chão",
    "fundo",
)

# Ordem prioriza materiais mais especificos antes de termos genericos
CATEGORY_KEYWORDS = {
    "glass": ("glass", "jar", "wine bottle", "glass bottle", "vidro", "frasco", "pote de vidro"),
    "metal": ("metal", "aluminum", "aluminium", "soda can", "tin can", "can", "tin", "foil", "steel", "lata", "aluminio", "alumínio", "ferro"),
    "paper": ("paper", "cardboard", "box", "newspaper", "carton", "papel", "papelao", "papelão", "cartao", "cartão", "caixa"),
    "organic": ("organic", "fruit", "peel", "food", "banana", "apple", "vegetable", "leaf", "organico", "orgânico", "casca", "comida"),
    "plastic": ("plastic", "pet", "plastic bottle", "cup", "bag", "wrapper", "plastico", "plástico", "garrafa pet", "copo"),
    "reject": ("reject", "trash", "landfill", "non-recyclable", "styrofoam", "rejeito", "lixo comum", "isopor"),
}


class VisionClassifier:
    def __init__(self, camera, state) -> None:
        self._camera = camera
        self._state = state
        self._session = requests.Session()
        self._inference_lock = threading.Lock()

    @staticmethod
    def _parse_bool(value) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes", "sim")
        return False

    @staticmethod
    def _has_word_or_phrase(text_lower: str, terms: tuple[str, ...]) -> bool:
        for term in terms:
            if " " in term:
                if term in text_lower:
                    return True
            elif re.search(rf"\b{re.escape(term)}\b", text_lower):
                return True
        return False

    @classmethod
    def _infer_category_from_text(cls, text_lower: str) -> str:
        if not text_lower:
            return ""
        if cls._has_word_or_phrase(text_lower, CONTAMINATION_TERMS):
            return "reject"
        for category, terms in CATEGORY_KEYWORDS.items():
            if cls._has_word_or_phrase(text_lower, terms):
                return category
        return ""

    @classmethod
    def parse_verdict(cls, raw_text: str) -> tuple[float, str, bool, str, str]:
        cleaned = raw_text.strip()
        data = None

        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            match = re.search(r"\{.*?\}", cleaned, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    if isinstance(parsed, dict):
                        data = parsed
                except json.JSONDecodeError:
                    data = None

        item = ""
        reason = ""
        category = ""
        recyclable = None

        if data is not None:
            item = str(data.get("item") or data.get("object") or "").strip()[:60]
            reason = str(data.get("reason") or data.get("scene") or "").strip()[:120]
            raw_cat = str(data.get("category") or "").strip().lower()
            m_cat = re.search(r"\b(plastic|paper|glass|metal|organic|reject|none|idle)\b", raw_cat)
            category = m_cat.group(1) if m_cat else ""
            if "recyclable" in data:
                recyclable = cls._parse_bool(data.get("recyclable"))
        else:
            reason = cleaned[:120]
            m_cat = re.search(r"\b(plastic|paper|glass|metal|organic|reject|none|idle)\b", cleaned.lower())
            category = m_cat.group(1) if m_cat else ""

        item_lower = item.lower()
        inferred_from_item = cls._infer_category_from_text(item_lower)
        has_waste_keyword = bool(inferred_from_item)

        is_human_only = (
            cls._has_word_or_phrase(item_lower, HUMAN_ONLY_TERMS) and not has_waste_keyword
        )
        is_background_only = (
            cls._has_word_or_phrase(item_lower, IDLE_BACKGROUND_TERMS) and not has_waste_keyword
        )

        if category in ("none", "idle") or is_human_only or is_background_only:
            return (
                CATEGORY_TO_CODE["idle"],
                "idle",
                False,
                "Nenhum resíduo",
                "Parte humana ou fundo vazio ignorado pelo classificador.",
            )

        combined_lower = f"{item} {reason}".lower()
        if cls._has_word_or_phrase(combined_lower, CONTAMINATION_TERMS):
            category = "reject"
        elif inferred_from_item and inferred_from_item != category and category != "reject":
            category = inferred_from_item
        elif not category:
            category = cls._infer_category_from_text(combined_lower)

        if category not in CATEGORY_TO_CODE:
            return -1.0, "invalid", False, item or "Desconhecido", f"Saída inesperada: {cleaned[:60]}"

        if recyclable is None:
            recyclable = category in ("plastic", "paper", "glass", "metal")
        elif category in ("organic", "reject"):
            recyclable = False

        final_item = item if item else CATEGORY_LABELS_PT[category]
        final_reason = reason if reason else CATEGORY_DESCRIPTIONS[category]
        return CATEGORY_TO_CODE[category], category, recyclable, final_item, final_reason

    def classify(
        self,
        image_b64: str | None = None,
        source: str = "web",
        non_blocking: bool = False,
        **_ignored,
    ) -> dict:
        acquired = self._inference_lock.acquire(blocking=not non_blocking)
        if not acquired:
            return self._state.get_status()

        try:
            vlm_b64 = (
                self._camera.get_vlm_frame_base64()
                if image_b64 is None
                else self._camera.encode_uploaded_base64(image_b64)
            )

            if not vlm_b64:
                return self._state.update_result(
                    {
                        "code": -1.0,
                        "category": "camera_error",
                        "category_label": CATEGORY_LABELS_PT["camera_error"],
                        "recyclable": False,
                        "item": "--",
                        "reason": "Câmera ainda não forneceu quadro válido.",
                        "latency_ms": 0.0,
                        "prompt_tps": 0.0,
                        "gen_tps": 0.0,
                        "cpu_temp_c": read_cpu_temp_c(),
                        "ram_used_mb": read_ram_usage()[0],
                        "ram_used_pct": read_ram_usage()[1],
                        "source": source,
                    }
                )

            self._state.set_busy(True)

            user_text = (
                "Ignore any human hand or body part. Identify only the waste item shown "
                "and classify it (plastic, paper, glass, metal, organic, reject, or none). "
                "Return JSON only."
            )

            req_body = {
                "model": LLM_MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{vlm_b64}"},
                            },
                        ],
                    },
                ],
                "max_tokens": LLM_MAX_TOKENS,
                "temperature": 0.0,
                "cache_prompt": True,
                "response_format": {"type": "json_object"},
            }

            t0 = time.perf_counter()
            try:
                response = self._session.post(
                    LLM_URL, json=req_body, timeout=LLM_TIMEOUT_SEC
                )
                response.raise_for_status()
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

                resp_json = response.json()
                raw_content = resp_json["choices"][0]["message"]["content"]
                prompt_tps, gen_tps = extract_llama_timings(resp_json)
                cpu_temp_c = read_cpu_temp_c()
                ram_used_mb, ram_used_pct = read_ram_usage()

                print(
                    f"[VLM-RAW] {raw_content} | prefill={prompt_tps} tok/s "
                    f"gen={gen_tps} tok/s temp={cpu_temp_c}C ram={ram_used_pct}%",
                    flush=True,
                )
                code, category, recyclable, item, reason = self.parse_verdict(raw_content)
                result = {
                    "code": code,
                    "category": category,
                    "category_label": CATEGORY_LABELS_PT.get(category, category),
                    "recyclable": recyclable,
                    "item": item,
                    "reason": reason,
                    "latency_ms": latency_ms,
                    "prompt_tps": prompt_tps,
                    "gen_tps": gen_tps,
                    "cpu_temp_c": cpu_temp_c,
                    "ram_used_mb": ram_used_mb,
                    "ram_used_pct": ram_used_pct,
                    "source": source,
                }
            except Exception as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                cpu_temp_c = read_cpu_temp_c()
                ram_used_mb, ram_used_pct = read_ram_usage()
                print(f"[VLM-ERR] {exc}", flush=True)
                result = {
                    "code": -1.0,
                    "category": "error",
                    "category_label": CATEGORY_LABELS_PT["error"],
                    "recyclable": False,
                    "item": "--",
                    "reason": str(exc),
                    "latency_ms": latency_ms,
                    "prompt_tps": 0.0,
                    "gen_tps": 0.0,
                    "cpu_temp_c": cpu_temp_c,
                    "ram_used_mb": ram_used_mb,
                    "ram_used_pct": ram_used_pct,
                    "source": source,
                }

            return self._state.update_result(result)
        finally:
            self._state.set_busy(False)
            self._inference_lock.release()

