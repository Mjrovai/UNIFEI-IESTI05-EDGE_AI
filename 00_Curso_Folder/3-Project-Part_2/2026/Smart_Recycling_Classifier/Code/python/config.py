import os
import socket
import struct


def resolve_host_gateway() -> str:
    env_host = os.environ.get("LLM_HOST")
    if env_host:
        return env_host.strip()
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as route_file:
            for line in route_file.readlines()[1:]:
                fields = line.strip().split()
                if len(fields) >= 3 and fields[1] == "00000000":
                    gateway_int = int(fields[2], 16)
                    return socket.inet_ntoa(struct.pack("<L", gateway_int))
    except OSError:
        pass
    return "172.20.0.1"


LLM_HOST = resolve_host_gateway()
LLM_URL = f"http://{LLM_HOST}:8081/v1/chat/completions"
LLM_MODEL = "qwen3.5-0.8b"
LLM_TIMEOUT_SEC = 180
LLM_MAX_TOKENS = 64

ENV_CAMERA_INDEX = os.environ.get("CAMERA_INDEX")

# Resolucao mantida em 480p (640x480) para captura e exibicao web
CAM_WIDTH = 640
CAM_HEIGHT = 480
STREAM_JPEG_QUALITY = 65

# Proporcao 4:3 em multiplos exatos de 28 (48 tokens visuais)
VLM_IMG_SIZE = (224, 168)
VLM_JPEG_QUALITY = 70

FLASK_HOST = "0.0.0.0"
FLASK_PORT = 7000

# Controla se o disparo automatico pelo sensor do mouse esta ativo ao iniciar
DEFAULT_CONTINUOUS = True

# Dispositivo evdev do mouse USB (vazio = deteccao automatica em /dev/input/by-id/*-event-mouse)
MOUSE_DEVICE = os.environ.get("MOUSE_DEVICE", "")
DEFAULT_SENSITIVITY_PCT = 50

# Limiar de movimento fixo na sensibilidade maxima; potenciometro controla o tempo de captura
FIXED_MOTION_THRESHOLD = 1.0
MIN_STABILIZATION_DELAY_SEC = 0.10  # 100% no potenciometro (captura mais rapida)
MAX_STABILIZATION_DELAY_SEC = 1.00  # 1% no potenciometro (captura mais lenta)
MOTION_WINDOW_SEC = 0.30            # Janela de acumulacao de deslocamento
TRIGGER_COOLDOWN_SEC = 1.50         # Intervalo minimo apos o fim da inferencia

LOG_CSV_PATH = os.environ.get("LOG_CSV_PATH", "data/recycling_log.csv")

SYSTEM_PROMPT = (
    "You are a recycling inspector. Ignore human hands, fingers, or background. "
    "Identify only the main waste object and classify it into one category: "
    "plastic, paper, glass, metal, organic, reject, or none (if no waste is visible). "
    "Dirty or greasy paper/packaging is always reject. "
    "Reply ONLY with valid JSON. Example: "
    '{"item":"soda can","category":"metal","recyclable":true,"reason":"clean aluminum can"}.'
)

CATEGORY_TO_CODE = {
    "idle": 0.0,
    "plastic": 1.0,
    "paper": 2.0,
    "glass": 3.0,
    "metal": 4.0,
    "organic": 5.0,
    "reject": 6.0,
}

CATEGORY_LABELS_PT = {
    "idle": "Aguardando",
    "plastic": "Plástico",
    "paper": "Papel",
    "glass": "Vidro",
    "metal": "Metal",
    "organic": "Orgânico",
    "reject": "Rejeito",
    "error": "Erro",
    "camera_error": "Erro de Câmera",
    "invalid": "Inválido",
}

CATEGORY_DESCRIPTIONS = {
    "plastic": "Material plástico encaminhado para reciclagem.",
    "paper": "Papel ou papelão limpo encaminhado para reciclagem.",
    "glass": "Recipiente ou objeto de vidro reciclável.",
    "metal": "Lata ou componente metálico reciclável.",
    "organic": "Resíduo orgânico destinado a compostagem ou coleta orgânica.",
    "reject": "Material contaminado ou não reciclável (rejeito).",
}

