
import requests
import json
import time

from rag import retrieve

SCHEMA = {
    "type": "object",
    "properties": {
        "lighting": {"type": "boolean"},
        "ventilation": {"type": "boolean"},
        "reason": {"type": "string"}
    },
    "required": ["lighting", "ventilation", "reason"],
    "additionalProperties": False
}


def analyze(temp, humidity, light, config):

    total_start = time.perf_counter()

    temp_status = (
        "HIGH" if temp > config["temperature_max"]
        else "LOW" if temp < config["temperature_min"]
        else "OK"
    )

    humidity_status = (
        "HIGH" if humidity > config["humidity_max"]
        else "LOW" if humidity < config["humidity_min"]
        else "OK"
    )

    light_status = (
        "LOW" if light < config["light_min"]
        else "OK"
    )

    # Recuperacao de conhecimento por RAG
    question = (
        f"{config['plant']} "
        f"temperature {temp_status} "
        f"humidity {humidity_status} "
        f"light {light_status}"
    )

    documents, retrieval_time = retrieve(
        question,
        plant=config["plant"],
        k=1
    )

    if not documents:
        raise ValueError("No plant knowledge found")

    context = documents[0]["text"]


    # Prompt otimizado
    prompt = (
        f"Plant: {config['plant']}. "
        f"Knowledge: {context}. "
        f"Temperature status: {temp_status}. "
        f"Humidity status: {humidity_status}. "
        f"Light status: {light_status}. "
        "Lighting is true only if light is LOW. "
        "Ventilation is true only if temperature is HIGH. "
        "Explain the conditions briefly using the knowledge. "
        "Return JSON with lighting, ventilation and reason."
    )

    payload = {
        "messages": [
            {
                "role": "system",
                "content": "You control a plant monitoring prototype."
            },
            {
                "role": "user",
                "content": prompt
            }
        ],
        "temperature": 0,
        "max_tokens": 128,
        "response_format": {
            "type": "json_object",
            "schema": SCHEMA
        }
    }

    start = time.perf_counter()

    response = requests.post(
        config["endpoint"],
        json=payload,
        timeout=(5, 90)
    )

    response.raise_for_status()

    data = response.json()

    result = json.loads(
        data["choices"][0]["message"]["content"]
    )

    if (
        not isinstance(result, dict)
        or type(result.get("lighting")) is not bool
        or type(result.get("ventilation")) is not bool
        or not isinstance(result.get("reason"), str)
    ):
        raise ValueError("Invalid AI response")

    result["latency_s"] = round(
        time.perf_counter() - start, 2
    )

    result["timings"] = data.get("timings", {})

    result["retrieval_time_s"] = retrieval_time

    result["sources"] = [
        {
            "id": doc["id"],
            "source": doc["source"],
            "url": doc["url"],
            "score": round(doc["score"], 3)
        }
        for doc in documents
    ]

    result["total_latency_s"] = round(
        time.perf_counter() - total_start, 2
    )

    return result
