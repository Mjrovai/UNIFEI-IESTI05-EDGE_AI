import json
import logging
import math
import os
import random
import re
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union

import requests
from flask import Flask, jsonify, render_template_string, request
from werkzeug.utils import secure_filename

try:
    from arduino.app_utils import App, Bridge
except ModuleNotFoundError as exc:
    if not (exc.name or "").startswith("arduino"):
        raise
    App = None
    Bridge = None


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
LOGGER = logging.getLogger("passa_ou_repassa_rag")
Vector = Union[Sequence[float], Dict[str, float]]

APP_DIR = Path(__file__).resolve().parent
THEMES_DIR = APP_DIR / "temas"
QUESTION_COUNT = max(1, int(os.getenv("QUIZ_ROUNDS", "5")))
FEEDBACK_SECONDS = 2.5
CHUNK_SIZE = 400
CHUNK_OVERLAP = 80
LETTERS = ("A", "B", "C", "D")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.5-0.8b")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://172.17.0.1:8081/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY")
QUESTION_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "pergunta": {"type": "string", "minLength": 1, "maxLength": 120},
        "opcoes": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 60},
            "minItems": 4,
            "maxItems": 4,
        },
        "correta": {"type": "integer", "minimum": 0, "maximum": 3},
        "zoeira": {"type": "string", "minLength": 1, "maxLength": 80},
    },
    "required": ["pergunta", "opcoes", "correta", "zoeira"],
    "additionalProperties": False,
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


class QuestionGenerationError(Exception):
    """A user-displayable error from retrieval or question generation."""


@dataclass
class Chunk:
    chunk_id: str
    text: str
    vector: Optional[Vector] = None


def api_base_url() -> str:
    base = LLM_BASE_URL.rstrip("/")
    if base.endswith("/v1/embeddings"):
        return base[: -len("/embeddings")]
    if base.endswith("/v1/chat/completions"):
        return base[: -len("/chat/completions")]
    if base.endswith("/v1"):
        return base
    return base + "/v1"


def tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-ZÀ-ÖØ-öø-ÿ0-9]{2,}", text.casefold())


def cosine_similarity(left: Vector, right: Vector) -> float:
    if isinstance(left, dict) and isinstance(right, dict):
        common = set(left).intersection(right)
        numerator = sum(left[token] * right[token] for token in common)
        left_norm = math.sqrt(sum(value * value for value in left.values()))
        right_norm = math.sqrt(sum(value * value for value in right.values()))
    else:
        if len(left) != len(right):
            return 0.0
        numerator = sum(a * b for a, b in zip(left, right))
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


class LocalRAG:
    def __init__(self, themes_dir: Path) -> None:
        self.themes_dir = themes_dir
        self._lock = threading.RLock()
        self._themes: Dict[str, List[Chunk]] = {}
        self._retrieval_mode: Dict[str, str] = {}
        self._embedding_offline = False

    @staticmethod
    def _chunk_text(text: str, prefix: str) -> List[Chunk]:
        normalized = re.sub(r"\s+", " ", text).strip()
        chunks: List[Chunk] = []
        start = 0
        while start < len(normalized):
            end = min(start + CHUNK_SIZE, len(normalized))
            if end < len(normalized):
                boundary = normalized.rfind(" ", start + CHUNK_SIZE // 2, end)
                if boundary > start:
                    end = boundary
            content = normalized[start:end].strip()
            if content:
                chunks.append(Chunk("%s:%d" % (prefix, len(chunks)), content))
            if end >= len(normalized):
                break
            start = max(start + 1, end - CHUNK_OVERLAP)
        return chunks

    def _make_tfidf_vectors(self, chunks: List[Chunk]) -> None:
        counters = [Counter(tokenize(chunk.text)) for chunk in chunks]
        document_frequency: Counter = Counter()
        for counter in counters:
            document_frequency.update(counter.keys())
        total = max(len(chunks), 1)
        for chunk, counter in zip(chunks, counters):
            chunk.vector = {
                token: (1.0 + math.log(count))
                * (math.log((1 + total) / (1 + document_frequency[token])) + 1.0)
                for token, count in counter.items()
            }

    def _make_embedding_vectors(self, chunks: List[Chunk]) -> None:
        headers = {"Content-Type": "application/json"}
        if LLM_API_KEY:
            headers["Authorization"] = "Bearer " + LLM_API_KEY
        vectors: List[Sequence[float]] = []
        for offset in range(0, len(chunks), 16):
            batch = chunks[offset : offset + 16]
            response = requests.post(
                api_base_url() + "/embeddings",
                headers=headers,
                json={
                    "model": os.getenv("LLM_EMBEDDING_MODEL", LLM_MODEL),
                    "input": [chunk.text for chunk in batch],
                },
                timeout=5,
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise ValueError("resposta de embeddings com formato inesperado")
            ordered = sorted(data, key=lambda item: item.get("index", 0))
            vectors.extend(item["embedding"] for item in ordered)
        if not vectors or any(not isinstance(vector, list) or not vector for vector in vectors):
            raise ValueError("endpoint não retornou vetores válidos")
        for chunk, vector in zip(chunks, vectors):
            chunk.vector = vector

    def reload(self) -> List[str]:
        self.themes_dir.mkdir(parents=True, exist_ok=True)
        built: Dict[str, List[Chunk]] = {}
        modes: Dict[str, str] = {}
        self._embedding_offline = False

        for path in sorted(self.themes_dir.glob("*.txt")):
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                LOGGER.warning("Tema %s ignorado: %s", path.name, exc)
                continue
            chunks = self._chunk_text(text, path.stem)
            if not chunks:
                LOGGER.warning("Tema %s vazio; ignorado", path.name)
                continue

            mode = "embeddings"
            if not self._embedding_offline:
                try:
                    self._make_embedding_vectors(chunks)
                except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                    LOGGER.warning(
                        "Embeddings indisponíveis (%s); usando TF-IDF/cosseno local",
                        exc,
                    )
                    self._embedding_offline = True
                    mode = "tfidf"
            else:
                mode = "tfidf"
            if mode == "tfidf":
                self._make_tfidf_vectors(chunks)
            built[path.stem] = chunks
            modes[path.stem] = mode

        with self._lock:
            self._themes = built
            self._retrieval_mode = modes
        LOGGER.info("Temas carregados: %s", ", ".join(sorted(built)) or "nenhum")
        return sorted(built)

    def themes(self) -> List[Dict[str, str]]:
        with self._lock:
            return [
                {"name": name, "retrieval": self._retrieval_mode[name]}
                for name in sorted(self._themes)
            ]

    def retrieve(
        self, theme: str, used_chunk_ids: Set[str], count: int = 4
    ) -> Tuple[str, Set[str]]:
        with self._lock:
            chunks = list(self._themes.get(theme, []))
        if not chunks:
            raise QuestionGenerationError(
                "O tema não contém texto. Recarregue os temas ou escolha outro arquivo."
            )

        unused = [chunk for chunk in chunks if chunk.chunk_id not in used_chunk_ids]
        pool = unused or chunks
        weights = [1.0 / (1.0 + (chunk.chunk_id in used_chunk_ids)) for chunk in pool]
        seed = random.choices(pool, weights=weights, k=1)[0]
        neighbors = sorted(
            chunks,
            key=lambda chunk: cosine_similarity(seed.vector or [], chunk.vector or []),
            reverse=True,
        )
        selected: List[Chunk] = [seed]
        for chunk in neighbors:
            if chunk.chunk_id != seed.chunk_id and chunk.chunk_id not in used_chunk_ids:
                selected.append(chunk)
            if len(selected) >= count:
                break
        if len(selected) < count:
            for chunk in neighbors:
                if chunk not in selected:
                    selected.append(chunk)
                if len(selected) >= count:
                    break
        return "\n\n".join(chunk.text for chunk in selected), {
            chunk.chunk_id for chunk in selected
        }

    def retrieval_mode(self, theme: str) -> str:
        with self._lock:
            return self._retrieval_mode.get(theme, "indisponível")


RAG = LocalRAG(THEMES_DIR)

GAME_LOCK = threading.RLock()
GAME = {
    "theme": "exemplo_geral",
    "status": "idle",
    "question": None,
    "jogador_da_vez": None,
    "opcao_atual": 0,
    "placar_j1": 0,
    "placar_j2": 0,
    "round": 0,
    "question_history": set(),
    "used_chunks": set(),
    "result": None,
    "error": None,
    "generation_id": 0,
}


def normalized_question(question: str) -> str:
    decomposed = unicodedata.normalize("NFKD", question.casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()


def _validate_question(payload: object) -> Dict[str, object]:
    required_keys = {"pergunta", "opcoes", "correta", "zoeira"}
    if not isinstance(payload, dict):
        raise QuestionGenerationError(
            "A raiz do JSON deveria ser um objeto, mas veio %s." % type(payload).__name__
        )
    received_keys = set(payload)
    if received_keys != required_keys:
        missing = sorted(required_keys - received_keys)
        extra = sorted(received_keys - required_keys)
        raise QuestionGenerationError(
            "JSON válido, mas com chaves fora do schema. Ausentes: %s; extras: %s."
            % (missing or "nenhuma", extra or "nenhuma")
        )
    question = payload.get("pergunta")
    options = payload.get("opcoes")
    correct = payload.get("correta")
    joke = payload.get("zoeira")
    if (
        not isinstance(question, str)
        or not question.strip()
        or not isinstance(options, list)
        or len(options) != 4
        or any(not isinstance(option, str) or not option.strip() for option in options)
        or type(correct) is not int
        or correct not in range(4)
        or not isinstance(joke, str)
        or not joke.strip()
    ):
        raise QuestionGenerationError(
            "A resposta do modelo não corresponde ao JSON exigido "
            "(pergunta, quatro opções, correta 0–3 e zoeira)."
        )
    return {
        "pergunta": question.strip(),
        "opcoes": [option.strip() for option in options],
        "correta": correct,
        "zoeira": joke.strip(),
    }


def generate_question(theme: str, history: Set[str], used_chunks: Set[str]) -> Tuple[Dict[str, object], Set[str]]:
    headers = {"Content-Type": "application/json"}
    if LLM_API_KEY:
        headers["Authorization"] = "Bearer " + LLM_API_KEY
    recent_questions = [question[:90] for question in list(history)[-2:]]
    last_generation_error: Optional[str] = None

    for attempt in range(4):
        context, source_ids = RAG.retrieve(theme, used_chunks, count=1)
        prompt = (
            "Crie uma pergunta inédita de quiz show, direta e justa, usando "
            "exclusivamente os fatos do CONTEXTO. Entregue exatamente um objeto "
            "JSON com as chaves pergunta (string), opcoes (quatro strings, na "
            "ordem A, B, C, D), correta (inteiro de 0 a 3) e zoeira (string curta, "
            "bem-humorada e baseada no contexto). Mantenha pergunta e opções "
            "curtas. Só uma opção pode estar correta. "
            "Não inclua Markdown nem texto fora do JSON. Evite estas perguntas já "
            "usadas: %s\n\nCONTEXTO:\n%s"
            % (json.dumps(recent_questions, ensure_ascii=False), context)
        )
        if last_generation_error:
            prompt += (
                "\n\nA resposta anterior falhou na validação: %s. Corrija esse "
                "problema e retorne somente um objeto JSON com exatamente as "
                "quatro chaves exigidas."
                % last_generation_error
            )
        try:
            response = requests.post(
                api_base_url() + "/chat/completions",
                headers=headers,
                json={
                    "model": LLM_MODEL,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Gere uma pergunta objetiva. Responda somente JSON conforme o schema, sem raciocínio ou texto adicional.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.3,
                    "max_tokens": 128,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "quiz_question",
                            "strict": True,
                            "schema": QUESTION_RESPONSE_SCHEMA,
                        },
                    },
                },
                timeout=(5, 120),
            )
            response.raise_for_status()
        except requests.HTTPError as exc:
            response_body = (
                exc.response.text.strip()[:500]
                if exc.response is not None
                else str(exc)
            )
            status_code = (
                exc.response.status_code if exc.response is not None else "desconhecido"
            )
            raise QuestionGenerationError(
                "O LLM respondeu HTTP %s em %s: %s. Confira LLM_MODEL e o "
                "suporte do servidor ao formato JSON."
                % (status_code, api_base_url() + "/chat/completions", response_body)
            ) from exc
        except requests.RequestException as exc:
            raise QuestionGenerationError(
                "Falha de conexão com o LLM em %s: %s. Verifique LLM_BASE_URL, "
                "a rede do App Lab e se o servidor está ativo."
                % (api_base_url(), exc)
            ) from exc

        try:
            content = response.json()["choices"][0]["message"]["content"]
            parsed = _validate_question(json.loads(content))
        except QuestionGenerationError as exc:
            last_generation_error = str(exc)
            LOGGER.warning(
                "JSON do LLM recusado (tentativa %d/4): %s",
                attempt + 1,
                last_generation_error,
            )
            continue
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            last_generation_error = "Resposta JSON inválida: %s" % exc
            LOGGER.warning(
                "Resposta do LLM inválida (tentativa %d/4): %s",
                attempt + 1,
                last_generation_error,
            )
            continue

        last_generation_error = None
        question_key = normalized_question(str(parsed["pergunta"]))
        if question_key not in history:
            return parsed, source_ids
        history.add(question_key)

    if last_generation_error:
        raise QuestionGenerationError(
            "Após 4 tentativas, o LLM não gerou uma pergunta no schema exigido. "
            "Último erro: %s" % last_generation_error
        )
    raise QuestionGenerationError(
        "O modelo repetiu perguntas da partida. Inicie uma nova partida ou recarregue o tema."
    )


HARDWARE_MODES = {
    "active": 0,
    "locked": 1,
    "correct": 2,
    "wrong": 3,
    "finished": 4,
    "selection": 5,
    "generating": 6,
    "off": 4,
}


def notify_hardware(mode: str, selection: int = 0, player: int = 0) -> None:
    if Bridge is not None:
        Bridge.notify(
            "set_game_state",
            HARDWARE_MODES[mode],
            player,
            selection % 4,
        )


def public_state() -> Dict[str, object]:
    with GAME_LOCK:
        question = GAME["question"]
        result = GAME["result"]
        return {
            "theme": GAME["theme"],
            "status": GAME["status"],
            "pergunta": question["pergunta"] if question else None,
            "opcoes": list(question["opcoes"]) if question else [],
            "selected": GAME["opcao_atual"],
            "opcao_atual": GAME["opcao_atual"],
            "jogador_da_vez": GAME["jogador_da_vez"],
            "placar_j1": GAME["placar_j1"],
            "placar_j2": GAME["placar_j2"],
            "score": GAME["placar_j1"] + GAME["placar_j2"],
            "round": GAME["round"],
            "round_count": QUESTION_COUNT,
            "result": dict(result) if result else None,
            "error": GAME["error"],
            "retrieval": RAG.retrieval_mode(GAME["theme"]),
        }


def _generation_worker(generation_id: int, theme: str) -> None:
    with GAME_LOCK:
        history = set(GAME["question_history"])
        used_chunks = set(GAME["used_chunks"])
    try:
        question, source_ids = generate_question(theme, history, used_chunks)
    except QuestionGenerationError as exc:
        with GAME_LOCK:
            if GAME["generation_id"] == generation_id:
                GAME["status"] = "error"
                GAME["error"] = str(exc)
        notify_hardware("off")
        LOGGER.error("Não foi possível gerar pergunta: %s", exc)
        return

    question_key = normalized_question(str(question["pergunta"]))
    with GAME_LOCK:
        if GAME["generation_id"] != generation_id:
            return
        GAME["question"] = question
        GAME["question_history"].add(question_key)
        GAME["used_chunks"].update(source_ids)
        GAME["jogador_da_vez"] = None
        GAME["opcao_atual"] = 0
        GAME["status"] = "active"
        GAME["result"] = None
        GAME["error"] = None
    notify_hardware("active", 0)


def _start_new_game() -> None:
    with GAME_LOCK:
        GAME["generation_id"] += 1
        generation_id = GAME["generation_id"]
        theme = GAME["theme"]
        GAME["status"] = "generating"
        GAME["question"] = None
        GAME["jogador_da_vez"] = None
        GAME["opcao_atual"] = 0
        GAME["placar_j1"] = 0
        GAME["placar_j2"] = 0
        GAME["round"] = 1
        GAME["question_history"] = set()
        GAME["used_chunks"] = set()
        GAME["result"] = None
        GAME["error"] = None
    notify_hardware("generating")
    thread = threading.Thread(
        target=_generation_worker,
        args=(generation_id, theme),
        name="quiz-question",
        daemon=True,
    )
    thread.start()


def _advance_after_feedback(generation_id: int) -> None:
    time.sleep(FEEDBACK_SECONDS)
    winner = None
    with GAME_LOCK:
        if GAME["generation_id"] != generation_id or GAME["status"] != "feedback":
            return
        if GAME["round"] >= QUESTION_COUNT:
            GAME["status"] = "finished"
            GAME["question"] = None
            score_j1 = GAME["placar_j1"]
            score_j2 = GAME["placar_j2"]
            winner = 1 if score_j1 > score_j2 else 2 if score_j2 > score_j1 else None
            if winner is None:
                message = "Empate! Jogador 1: %d · Jogador 2: %d." % (
                    score_j1,
                    score_j2,
                )
            else:
                message = "Jogador %d venceu! Placar: %d a %d." % (
                    winner,
                    max(score_j1, score_j2),
                    min(score_j1, score_j2),
                )
            GAME["result"] = {
                "message": message,
                "correct": None,
                "correct_option": None,
                "winner": winner,
            }
            GAME["jogador_da_vez"] = None
            finish = True
        else:
            GAME["round"] += 1
            GAME["status"] = "generating"
            GAME["result"] = None
            GAME["jogador_da_vez"] = None
            GAME["opcao_atual"] = 0
            finish = False
        theme = GAME["theme"]
    if finish:
        notify_hardware("finished", 0, winner or 0)
        return
    notify_hardware("generating")
    _generation_worker(generation_id, str(theme))


def _claim_answerer(player: int, option: int) -> bool:
    if type(player) is not int or player not in (1, 2):
        return False
    if type(option) is not int or option not in range(4):
        return False
    with GAME_LOCK:
        if GAME["status"] != "active" or GAME["jogador_da_vez"] is not None:
            return False
        GAME["jogador_da_vez"] = player
        GAME["opcao_atual"] = option
        GAME["status"] = "locked"
    notify_hardware("locked", option, player)
    return True


def _on_pot_change(option: int) -> bool:
    if type(option) is not int or option not in range(4):
        return False
    with GAME_LOCK:
        GAME["opcao_atual"] = option
    return True


def _read_pot_option() -> Optional[int]:
    if Bridge is None:
        with GAME_LOCK:
            return GAME["opcao_atual"]
    try:
        option = Bridge.call("get_pot_option", timeout=1)
    except (TimeoutError, ConnectionError, ValueError, RuntimeError) as exc:
        LOGGER.error("Não foi possível ler o potenciômetro pela Bridge: %s", exc)
        return None
    if type(option) is not int or option not in range(4):
        LOGGER.error("O firmware retornou uma faixa de potenciômetro inválida: %r", option)
        return None
    return option


def _submit_answer(index: int, player: int) -> bool:
    if type(player) is not int or player not in (1, 2):
        return False
    if type(index) is not int or index not in range(4):
        return False
    with GAME_LOCK:
        if (
            GAME["status"] != "locked"
            or GAME["jogador_da_vez"] != player
            or not GAME["question"]
        ):
            return False
        question = GAME["question"]
        correct = index == question["correta"]
        if correct:
            score_key = "placar_j1" if player == 1 else "placar_j2"
            GAME[score_key] += 10
            message = "Jogador %d acertou! +10 pontos." % player
        else:
            score_key = "placar_j1" if player == 1 else "placar_j2"
            GAME[score_key] = max(0, GAME[score_key] - 5)
            message = "Jogador %d errou: %s (-5 pontos)." % (
                player,
                question["zoeira"],
            )
        GAME["status"] = "feedback"
        GAME["opcao_atual"] = index
        GAME["result"] = {
            "message": message,
            "correct": correct,
            "correct_option": question["opcoes"][question["correta"]],
            "selected_letter": LETTERS[index],
            "player": player,
        }
        generation_id = GAME["generation_id"]
    notify_hardware("correct" if correct else "wrong")
    threading.Thread(
        target=_advance_after_feedback,
        args=(generation_id,),
        name="quiz-feedback",
        daemon=True,
    ).start()
    return True


def _on_button_pressed(player: int, option: int) -> bool:
    return _claim_answerer(player, option)


def _on_confirm_answer(player: int) -> bool:
    if type(player) is not int or player not in (1, 2):
        return False
    with GAME_LOCK:
        status = GAME["status"]
        selected = GAME["opcao_atual"]
        answerer = GAME["jogador_da_vez"]
    if status != "locked" or answerer != player:
        return False
    return _submit_answer(selected, player)


@app.get("/")
def index():
    return render_template_string(INDEX_HTML)


@app.get("/api/state")
def api_state():
    return jsonify(public_state())


@app.get("/api/pot")
def api_pot():
    if Bridge is None:
        return jsonify({"error": "A Bridge do Arduino não está disponível."}), 503
    try:
        reading = Bridge.call("get_pot_reading", timeout=1)
    except (TimeoutError, ConnectionError, ValueError, RuntimeError) as exc:
        LOGGER.error("Não foi possível ler o ADC do potenciômetro pela Bridge: %s", exc)
        return jsonify({"error": "Não foi possível ler o ADC do potenciômetro."}), 503
    if type(reading) is not int or reading not in range(1024):
        LOGGER.error("O firmware retornou uma leitura ADC inválida: %r", reading)
        return jsonify({"error": "O firmware retornou uma leitura ADC inválida."}), 503
    return jsonify({"adc": reading, "faixa_bruta": LETTERS[reading // 256]})


@app.get("/api/themes")
def api_themes():
    return jsonify({"themes": RAG.themes(), "active": public_state()["theme"]})


@app.post("/api/themes/reload")
def api_reload_themes():
    themes = RAG.reload()
    return jsonify({"themes": themes, "details": RAG.themes()})


@app.post("/api/themes/upload")
def api_upload_theme():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "Selecione um arquivo .txt."}), 400
    filename = secure_filename(uploaded.filename)
    if not filename.lower().endswith(".txt"):
        return jsonify({"error": "Somente arquivos .txt são aceitos."}), 400
    content = uploaded.read()
    try:
        text = content.decode("utf-8-sig").strip()
    except UnicodeError:
        return jsonify({"error": "O tema precisa estar codificado em UTF-8."}), 400
    if not text:
        return jsonify({"error": "O arquivo de tema está vazio."}), 400
    THEMES_DIR.mkdir(parents=True, exist_ok=True)
    destination = THEMES_DIR / filename
    destination.write_text(text + "\n", encoding="utf-8")
    themes = RAG.reload()
    return jsonify({"themes": themes, "uploaded": Path(filename).stem}), 201


@app.post("/api/theme")
def api_set_theme():
    payload = request.get_json(silent=True) or {}
    theme = payload.get("theme")
    if not isinstance(theme, str) or theme not in {item["name"] for item in RAG.themes()}:
        return jsonify({"error": "Tema inválido. Recarregue a lista de temas."}), 400
    with GAME_LOCK:
        GAME["theme"] = theme
    _start_new_game()
    return jsonify(public_state()), 202


@app.post("/api/new-game")
def api_new_game():
    if not RAG.themes():
        return jsonify({"error": "Nenhum tema .txt carregado. Adicione ou recarregue um tema."}), 400
    _start_new_game()
    return jsonify(public_state()), 202


@app.post("/api/claim")
def api_claim():
    payload = request.get_json(silent=True) or {}
    player = payload.get("player")
    option = _read_pot_option()
    if option is None:
        return jsonify({"error": "Não foi possível ler o potenciômetro. Tente novamente."}), 503
    if not _claim_answerer(player, option):
        return jsonify({"error": "A rodada já foi travada ou não está aberta."}), 409
    return jsonify(public_state()), 200


@app.post("/api/confirm")
def api_confirm():
    payload = request.get_json(silent=True) or {}
    player = payload.get("player")
    if not _on_confirm_answer(player):
        return jsonify({"error": "Só o jogador que travou a rodada pode confirmar."}), 409
    return jsonify(public_state()), 200


@app.post("/api/answer")
def api_answer():
    payload = request.get_json(silent=True) or {}
    index = payload.get("index")
    player = payload.get("player")
    if type(index) is not int:
        return jsonify({"error": "Informe o índice da alternativa (0 a 3)."}), 400
    if type(player) is not int or player not in (1, 2):
        return jsonify({"error": "Informe o jogador (1 ou 2)."}), 400
    with GAME_LOCK:
        status = GAME["status"]
        answerer = GAME["jogador_da_vez"]
    if status == "active":
        if not _claim_answerer(player, index):
            return jsonify({"error": "Outro jogador já travou a rodada."}), 409
    elif status == "locked" and answerer == player:
        _on_pot_change(index)
        notify_hardware("selection", index, player)
    if not _on_confirm_answer(player):
        return jsonify({"error": "Só o jogador que travou a rodada pode responder."}), 409
    return jsonify(public_state()), 200


@app.post("/api/selection")
def api_selection():
    payload = request.get_json(silent=True) or {}
    option = payload.get("index")
    if type(option) is not int or option not in range(4):
        return jsonify({"error": "Informe a alternativa (índice de 0 a 3)."}), 400
    with GAME_LOCK:
        if GAME["status"] != "locked" or GAME["jogador_da_vez"] is None:
            return jsonify({"error": "Um jogador precisa travar a rodada primeiro."}), 409
        player = GAME["jogador_da_vez"]
        GAME["opcao_atual"] = option
    notify_hardware("selection", option, player)
    return jsonify({"selected": option, "letter": LETTERS[option]})


INDEX_HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#F6F2FF">
  <title>Passa ou Repassa RAG</title>
  <style>
    :root {
      color-scheme: light;
      --base: #F6F2FF;
      --card: #E2D4FF;
      --primary: #8B5CF6;
      --hover: #6D28D9;
      --ink: #2E1065;
      --muted: #705A98;
      --line: #D9C9F5;
      --white: #FFFFFF;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      background: var(--base);
      color: var(--ink);
      font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
    }
    main { width: min(1040px, 100%); margin: auto; padding: 36px 20px 56px; }
    header {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(340px, 440px);
      align-items: center;
      gap: 28px;
      margin-bottom: 26px;
    }
    h1 { margin: 0; font-size: clamp(1.8rem, 5vw, 2.7rem); line-height: 1.08; letter-spacing: -.045em; }
    h1 span { color: var(--primary); }
    .subtitle { margin: 8px 0 0; color: var(--muted); }
    .scoreboard { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; width: 100%; }
    .player-card {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      align-items: center;
      gap: 9px;
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: 16px;
      background: var(--card);
      box-shadow: 0 5px 18px #2E10650A;
      transition: border-color .18s, box-shadow .18s;
    }
    .player-card.turn { border-color: var(--primary); background: #F0E7FF; box-shadow: 0 0 0 3px #8B5CF622, 0 6px 20px #2E106510; }
    .player-card small { color: var(--muted); font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .055em; }
    .player-card strong { color: var(--ink); font-size: 1.75rem; line-height: 1; }
    .player-card button { grid-column: 1 / -1; width: 100%; min-width: 0; padding: 8px 7px; font-size: .76rem; white-space: nowrap; }
    .player-card button:disabled { display: none; }
    .panel {
      padding: clamp(20px, 4vw, 34px);
      border: 1px solid var(--line);
      border-radius: 22px;
      background: var(--white);
      box-shadow: 0 14px 40px #2E10650D;
    }
    .toolbar {
      display: grid;
      grid-template-columns: auto minmax(180px, 1fr) auto auto auto;
      align-items: center;
      gap: 10px;
      padding-bottom: 20px;
      border-bottom: 1px solid #EEE7FA;
    }
    .toolbar label[for="theme"] { font-size: .9rem; font-weight: 700; }
    select, button, .upload-label { font: inherit; }
    select {
      width: 100%;
      min-width: 0;
      padding: 10px 12px;
      border: 1px solid var(--line);
      border-radius: 11px;
      background: var(--base);
      color: var(--ink);
    }
    select:focus-visible, button:focus-visible, .upload-label:focus-within { outline: 3px solid #8B5CF655; outline-offset: 2px; }
    button:not(.choice), .upload-label {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 42px;
      padding: 9px 13px;
      border: 1px solid var(--line);
      border-radius: 11px;
      background: var(--base);
      color: var(--ink);
      cursor: pointer;
      font-weight: 650;
      transition: background .15s, border-color .15s, color .15s, transform .15s;
    }
    button:not(.choice):hover:not(:disabled), .upload-label:hover { border-color: var(--primary); color: var(--hover); transform: translateY(-1px); }
    button:disabled { opacity: .5; cursor: not-allowed; }
    .primary { border-color: var(--primary); background: var(--primary); color: #FFFFFF; }
    .primary:hover:not(:disabled) { border-color: var(--hover); background: var(--hover); color: #FFFFFF; }
    .upload-label { white-space: nowrap; }
    .upload-label input { display: none; }
    .status-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 20px 0 24px; color: var(--muted); font-size: .9rem; }
    .status { display: inline-flex; align-items: center; gap: 8px; padding: 5px 10px; border-radius: 999px; background: var(--base); color: var(--ink); text-transform: uppercase; font-weight: 750; font-size: .7rem; letter-spacing: .075em; }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: #A78BFA; }
    .status.active .dot, .status.locked .dot { background: var(--primary); }
    .status.feedback .dot { background: #36A878; }
    .status.error .dot { background: #D84B68; }
    .status.generating .dot { background: var(--primary); animation: pulse .8s infinite alternate; }
    @keyframes pulse { to { opacity: .35; } }
    .question { min-height: 2.2em; margin: 0 0 22px; font-size: clamp(1.3rem, 3.8vw, 1.85rem); line-height: 1.35; letter-spacing: -.025em; }
    .choices { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
    .choice {
      display: flex;
      align-items: center;
      gap: 13px;
      width: 100%;
      min-height: 72px;
      padding: 14px 16px;
      border: 1px solid var(--line);
      border-radius: 14px;
      background: var(--white);
      color: var(--ink);
      cursor: pointer;
      font-weight: 500;
      text-align: left;
      transition: border-color .15s, background .15s, box-shadow .15s, transform .15s;
    }
    .choice:hover:not(:disabled) { border-color: var(--primary); transform: translateY(-1px); }
    .choice:disabled { cursor: default; }
    .choice .letter { display: grid; place-items: center; flex: 0 0 34px; height: 34px; border-radius: 10px; background: var(--base); color: var(--primary); font-weight: 850; }
    .choice.selected { border-color: var(--primary); background: var(--card); box-shadow: 0 0 0 2px #8B5CF61A inset; }
    .choice.selected .letter { background: var(--primary); color: #FFFFFF; }
    .feedback { margin-top: 18px; padding: 12px 15px; border: 1px solid #EEE7FA; border-radius: 12px; background: var(--base); color: var(--muted); }
    .feedback:empty { display: none; }
    .feedback.good { border-color: #B8E5D2; background: #F1FBF6; color: #236D4E; }
    .feedback.bad, .feedback.error { border-color: #F0C7D0; background: #FFF5F7; color: #9C3049; }
    .feedback strong { color: inherit; }
    .foot { display: flex; flex-wrap: wrap; gap: 8px 20px; margin-top: 14px; color: var(--muted); font-size: .82rem; }
    .hint { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); color: var(--muted); font-size: .88rem; }
    .hint kbd { padding: 2px 6px; border: 1px solid var(--line); border-radius: 5px; background: var(--base); color: var(--ink); }
    .toast { position: fixed; z-index: 2; left: 50%; bottom: 22px; display: none; max-width: calc(100% - 24px); padding: 11px 16px; transform: translateX(-50%); border: 1px solid var(--card); border-radius: 12px; background: var(--ink); color: #FFFFFF; box-shadow: 0 6px 24px #2E106533; }
    @media (max-width: 900px) {
      .toolbar { grid-template-columns: auto minmax(0, 1fr) auto auto; }
      .toolbar #newGame { grid-column: 1 / -1; justify-self: end; }
    }
    @media (max-width: 760px) {
      main { padding: 24px 14px 40px; }
      header { grid-template-columns: 1fr; gap: 18px; }
      .scoreboard { max-width: 520px; }
    }
    @media (max-width: 560px) {
      main { padding: 18px 12px 32px; }
      .scoreboard { gap: 8px; }
      .player-card { gap: 8px; padding: 10px; }
      .player-card small { font-size: .65rem; }
      .player-card strong { font-size: 1.5rem; }
      .player-card button { padding: 8px 5px; font-size: .7rem; }
      .toolbar { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
      .toolbar label[for="theme"], .toolbar select, .toolbar #newGame { grid-column: 1 / -1; }
      .toolbar #newGame { justify-self: stretch; }
      .toolbar button, .toolbar .upload-label { width: 100%; min-width: 0; padding: 9px 7px; font-size: .78rem; }
      .choices { grid-template-columns: 1fr; gap: 9px; }
      .choice { min-height: 62px; }
      .status-row { align-items: flex-start; flex-direction: column; gap: 8px; }
      .panel { padding: 18px 14px; }
    }
  </style>
</head>
<body>
<main>
  <header>
    <div><h1>Passa ou <span>Repassa</span></h1><p class="subtitle">Quiz show com conhecimento local e reflexos de campeão.</p></div>
    <div class="scoreboard" aria-label="Placar individual">
      <div id="player1" class="player-card">
        <small>Jogador 1 · D5</small><strong id="score1">0</strong>
        <button id="claim1" type="button">Travar a rodada</button>
        <button id="confirm1" type="button" class="primary">Confirmar</button>
      </div>
      <div id="player2" class="player-card">
        <small>Jogador 2 · D6</small><strong id="score2">0</strong>
        <button id="claim2" type="button">Travar a rodada</button>
        <button id="confirm2" type="button" class="primary">Confirmar</button>
      </div>
    </div>
  </header>
  <section class="panel">
    <div class="toolbar">
      <label for="theme">Tema</label>
      <select id="theme" aria-label="Tema do quiz"></select>
      <button id="reload" type="button">Recarregar temas</button>
      <label class="upload-label">Adicionar .txt<input id="upload" type="file" accept=".txt,text/plain"></label>
      <button id="newGame" class="primary" type="button">Reiniciar partida</button>
    </div>
    <div class="status-row"><span id="status" class="status"><i class="dot"></i><span>Pronto</span></span><span>Rodada <strong id="round">—</strong> · <span id="retrieval">Busca: —</span></span></div>
    <h2 id="question" class="question">Escolha um tema e inicie uma partida!</h2>
    <div id="choices" class="choices"></div>
    <div id="feedback" class="feedback" role="status" aria-live="polite">Dez rodadas. Cada acerto vale um ponto.</div>
    <div class="foot"><span>Seleção: <strong id="selected">—</strong></span><span>A0: <strong id="potReading">—</strong></span></div>
    <div class="hint">Na placa, aperte D5 ou D6 para travar a rodada. Gire o potenciômetro para escolher A–D e aperte o mesmo botão para confirmar. Na web, trave como um jogador, clique numa alternativa e confirme.</div>
  </section>
</main>
<div id="toast" class="toast" role="status"></div>
<script>
(() => {
  const $ = id => document.getElementById(id);
  const letters = ["A", "B", "C", "D"];
  let themesLoaded = false;
  let toastTimer;
  function toast(message) {
    $("toast").textContent = message;
    $("toast").style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => $("toast").style.display = "none", 3200);
  }
  async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Falha na solicitação.");
    return data;
  }
  let potReadPending = false;
  async function refreshPotReading() {
    if (potReadPending) return;
    potReadPending = true;
    const reading = $("potReading");
    try {
      const data = await api("/api/pot");
      reading.textContent = `${data.adc}/1023 · ${data.faixa_bruta}`;
      reading.title = "";
    } catch (error) {
      reading.textContent = "indisponível";
      reading.title = error.message;
    } finally {
      potReadPending = false;
    }
  }
  async function loadThemes(selectCurrent = false) {
    const data = await api("/api/themes");
    const select = $("theme");
    const previous = select.value;
    select.replaceChildren();
    for (const item of data.themes) {
      const option = document.createElement("option");
      option.value = item.name;
      option.textContent = item.name + " · " + item.retrieval;
      select.append(option);
    }
    if (data.themes.length) {
      select.value = selectCurrent ? data.active : (previous || data.active);
      if (!data.themes.some(item => item.name === select.value)) select.selectedIndex = 0;
    }
    themesLoaded = true;
  }
  function render(state) {
    $("score1").textContent = state.placar_j1;
    $("score2").textContent = state.placar_j2;
    $("round").textContent = state.round ? `${state.round}/${state.round_count}` : "—";
    $("retrieval").textContent = "Busca: " + state.retrieval;
    $("selected").textContent = ["locked", "feedback"].includes(state.status)
      ? `${letters[state.opcao_atual]} · Jogador ${state.jogador_da_vez || (state.result && state.result.player) || ""}`
      : "—";
    $("theme").value = state.theme;
    const labels = {
      idle: "Pronto", generating: "Preparando pergunta", active: "Aguardando resposta",
      locked: `Jogador ${state.jogador_da_vez} está respondendo`,
      feedback: "Resposta registrada", finished: "Partida encerrada", error: "Erro"
    };
    $("status").className = "status " + state.status;
    $("status").lastElementChild.textContent = labels[state.status] || state.status;
    for (const player of [1, 2]) {
      const current = state.status === "locked" && state.jogador_da_vez === player;
      $(`player${player}`).classList.toggle("turn", current);
      $(`claim${player}`).disabled = state.status !== "active";
      $(`confirm${player}`).disabled = !current;
    }
    $("question").textContent = state.pergunta || (
      state.status === "generating" ? "A IA está escolhendo uma pergunta inédita…" :
      state.status === "finished" ? ((state.result && state.result.message) || "Fim de jogo!") :
      state.status === "error" ? "Não foi possível carregar a pergunta." :
      "Escolha um tema e inicie uma partida!"
    );
    const choices = $("choices");
    choices.replaceChildren();
    state.opcoes.forEach((text, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "choice" + (state.opcao_atual === index && state.status === "locked" ? " selected" : "");
      button.disabled = state.status !== "locked";
      button.setAttribute("aria-label", `Alternativa ${letters[index]}: ${text}`);
      const letter = document.createElement("span");
      letter.className = "letter";
      letter.textContent = letters[index];
      const answer = document.createElement("span");
      answer.textContent = text;
      button.append(letter, answer);
      button.addEventListener("click", () => selectOption(index));
      choices.append(button);
    });
    const feedback = $("feedback");
    feedback.className = "feedback";
    if (state.status === "error") {
      feedback.classList.add("error");
      feedback.textContent = state.error || "Erro inesperado.";
    } else if (state.result) {
      if (state.result.correct === true) feedback.classList.add("good");
      if (state.result.correct === false) feedback.classList.add("bad");
      feedback.textContent = state.result.message || "";
      if (state.result.correct_option) {
        feedback.append(document.createTextNode(" Resposta correta: " + state.result.correct_option));
      }
    } else if (state.status === "generating") {
      feedback.textContent = "Consultando os trechos do tema e gerando JSON estruturado…";
    } else if (state.status === "active") {
      feedback.textContent = "Jogador 1 (D5) ou Jogador 2 (D6): aperte primeiro para travar a rodada.";
    } else if (state.status === "locked") {
      feedback.textContent = `Jogador ${state.jogador_da_vez} travou a rodada. Escolha A–D e confirme no botão correspondente.`;
    } else {
      feedback.textContent = `${state.round_count} rodadas · acerto +10 · erro −5 (mínimo 0).`;
    }
  }
  async function refresh() {
    try {
      const state = await api("/api/state");
      render(state);
      if (!themesLoaded) await loadThemes(true);
    } catch (error) {
      $("feedback").className = "feedback error";
      $("feedback").textContent = error.message;
    }
  }
  async function claim(player) {
    try {
      await api("/api/claim", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({player})
      });
      await refresh();
    } catch (error) { toast(error.message); }
  }
  async function selectOption(index) {
    try {
      await api("/api/selection", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({index})
      });
      await refresh();
    } catch (error) { toast(error.message); }
  }
  async function confirm(player) {
    try {
      await api("/api/confirm", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({player})
      });
      await refresh();
    } catch (error) { toast(error.message); }
  }
  $("claim1").addEventListener("click", () => claim(1));
  $("claim2").addEventListener("click", () => claim(2));
  $("confirm1").addEventListener("click", () => confirm(1));
  $("confirm2").addEventListener("click", () => confirm(2));
  $("newGame").addEventListener("click", async () => {
    try { await api("/api/new-game", {method:"POST"}); await refresh(); }
    catch (error) { toast(error.message); }
  });
  $("reload").addEventListener("click", async () => {
    try {
      await api("/api/themes/reload", {method:"POST"});
      themesLoaded = false;
      await loadThemes(true);
      toast("Temas recarregados.");
    } catch (error) { toast(error.message); }
  });
  $("theme").addEventListener("change", async event => {
    try {
      await api("/api/theme", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({theme:event.target.value})
      });
      await refresh();
    } catch (error) { toast(error.message); }
  });
  $("upload").addEventListener("change", async event => {
    const file = event.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      const data = await api("/api/themes/upload", {method:"POST", body:form});
      themesLoaded = false;
      await loadThemes();
      $("theme").value = data.uploaded;
      await api("/api/theme", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({theme:data.uploaded})
      });
      await refresh();
      toast("Tema carregado: " + data.uploaded);
    } catch (error) { toast(error.message); }
    event.target.value = "";
  });
  refresh();
  refreshPotReading();
  setInterval(refresh, 800);
  setInterval(refreshPotReading, 1000);
})();
</script>
</body>
</html>"""


def start_http_server() -> None:
    thread = threading.Thread(
        target=lambda: app.run(
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080")),
            threaded=True,
            use_reloader=False,
        ),
        name="quiz-http",
        daemon=True,
    )
    thread.start()


def heartbeat() -> None:
    time.sleep(0.25)


def main() -> None:
    RAG.reload()
    if App is None or Bridge is None:
        LOGGER.info("Arduino App Utils indisponível; iniciando somente a interface web.")
        app.run(
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080")),
            threaded=True,
            use_reloader=False,
        )
        return

    Bridge.provide("button_pressed", _on_button_pressed)
    Bridge.provide("confirm_answer", _on_confirm_answer)
    Bridge.provide("pot_change", _on_pot_change)
    start_http_server()
    App.run(user_loop=heartbeat)


if __name__ == "__main__":
    main()