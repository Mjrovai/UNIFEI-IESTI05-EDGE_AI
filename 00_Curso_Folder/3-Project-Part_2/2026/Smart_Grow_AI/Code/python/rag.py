
import requests
import json
import math
import sqlite3
import time
import sys

from pathlib import Path

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "plants.db"

EMBED_URL = "http://192.168.0.192:8082/v1/embeddings"


def embed(text):

    response = requests.post(
        EMBED_URL,
        json={"input": text},
        timeout=(5, 30)
    )

    response.raise_for_status()

    vector = response.json()["data"][0]["embedding"]

    if len(vector) != 384:
        raise ValueError("Invalid embedding dimension")

    norm = math.sqrt(sum(x * x for x in vector))

    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Invalid embedding")

    return [x / norm for x in vector]


def build_index():

    with open(BASE / "plants.json") as file:
        documents = json.load(file)

    with sqlite3.connect(DB_PATH) as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                plant TEXT,
                text TEXT,
                source TEXT,
                url TEXT,
                embedding TEXT
            )
        """)

        conn.execute("DELETE FROM chunks")

        for doc in documents:

            vector = embed(
                doc["plant"] + ": " + doc["text"]
            )

            conn.execute(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                (
                    doc["id"],
                    doc["plant"],
                    doc["text"],
                    doc["source"],
                    doc["url"],
                    json.dumps(vector)
                )
            )

            print(
                f"Indexed {doc['id']}: {doc['plant']}",
                flush=True
            )

        conn.commit()

    print("Index created successfully")


def retrieve(question, plant=None, k=2):

    start = time.perf_counter()
    query_vector = embed(question)

    with sqlite3.connect(DB_PATH) as conn:

        rows = conn.execute("""
            SELECT id, plant, text, source, url, embedding
            FROM chunks
        """).fetchall()

    results = []

    for row in rows:

        doc_id, species, text, source, url, vector_json = row

        if plant and species.lower() != plant.lower():
            continue

        vector = json.loads(vector_json)

        score = sum(
            a * b for a, b in zip(query_vector, vector)
        )

        results.append({
            "id": doc_id,
            "plant": species,
            "text": text,
            "source": source,
            "url": url,
            "score": score
        })

    results.sort(
        key=lambda doc: doc["score"],
        reverse=True
    )

    elapsed = time.perf_counter() - start

    return results[:k], round(elapsed, 3)


if __name__ == "__main__":

    if "--build" in sys.argv:
        build_index()

    else:
        question = " ".join(sys.argv[1:])

        results, elapsed = retrieve(question)

        for doc in results:
            print(json.dumps(doc, indent=2))

        print(f"Retrieval time: {elapsed} s")
