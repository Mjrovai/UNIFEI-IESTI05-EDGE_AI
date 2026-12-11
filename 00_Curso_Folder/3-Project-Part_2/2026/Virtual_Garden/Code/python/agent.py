"""Chat agent: function-calling loop against llama-server (--jinja).

Based on call_llm() from the lab. The loop:
  1. send the conversation + tool schemas to the model;
  2. if the model asks for tools, run them (tools.py) and send the results back;
  3. repeat until the model answers in plain text, or max_steps is reached.

Everything it needs is passed in, so it can be tested without the board.
"""
import json
import re
import time
from pathlib import Path

import requests

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(name):
    return (PROMPTS_DIR / name).read_text(encoding="utf-8").strip()


def strip_think_blocks(text):
    """Remove residual <think>...</think> tags (see main.py)."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def warm_up(*, url, schemas, system_prompt, model="qwen3.5-0.8b", timeout=300):
    """Make llama-server read the fixed part of the prompt (tool schemas + system prompt)
    once, so the first real question finds it in the prompt cache.

    On the UNO Q the prompt is read at ~10 tokens/s, so ~1200 fixed tokens cost ~2 min when
    the cache is cold. This sends the same conversation start as ask() but asks for a single
    output token and runs no tools. Returns the seconds it took. Raises on failure.
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "<question>How is my plant?</question>"},
    ]
    body = {"model": model, "messages": messages, "tools": schemas,
            "max_tokens": 1, "cache_prompt": True}
    t0 = time.perf_counter()
    requests.post(url, json=body, timeout=timeout).raise_for_status()
    return round(time.perf_counter() - t0, 1)


def ask(question, *, url, call_tool, schemas, system_prompt, params=None,
        model="qwen3.5-0.8b", max_tokens=300, max_steps=6, timeout=120):
    """Answer a user question, calling tools as needed.

    Returns {"answer": str, "tools": [{"name", "args", "result"}],
             "steps": int, "latency_ms": float}. Never raises: failures come back
    in "error" with a plain "answer" the dashboard can show.
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"<question>{question}</question>"},
    ]
    used = []
    t = {"prompt_n": 0, "prompt_ms": 0.0, "cached_n": 0, "gen_n": 0, "gen_ms": 0.0}
    seen = set()          # (name, args) already called: the 0.8B model repeats itself
    t0 = time.perf_counter()

    def done(answer, steps, error=None):
        out = {"answer": answer, "tools": used, "steps": steps,
               "latency_ms": round((time.perf_counter() - t0) * 1000),
               "timings": {
                   "prompt_tokens": t["prompt_n"], "cached_tokens": t["cached_n"],
                   "prompt_tok_s": round(t["prompt_n"] / (t["prompt_ms"] / 1000), 1) if t["prompt_ms"] else None,
                   "gen_tokens": t["gen_n"],
                   "gen_tok_s": round(t["gen_n"] / (t["gen_ms"] / 1000), 1) if t["gen_ms"] else None}}
        if error:
            out["error"] = error
        return out

    no_more_tools = False   # set after a repeated call: the next turn must be the answer
    for step in range(1, max_steps + 1):
        body = {"model": model, "messages": messages,
                "max_tokens": max_tokens, "cache_prompt": True, **(params or {})}
        if not (no_more_tools or step == max_steps):   # the last step is always an answer
            body["tools"] = schemas
        try:
            r = requests.post(url, json=body, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            msg = data["choices"][0]["message"]
            tm = data.get("timings") or {}            # llama-server timings of this call
            t["prompt_n"] += tm.get("prompt_n", 0)
            t["prompt_ms"] += tm.get("prompt_ms", 0.0)
            t["cached_n"] += tm.get("cache_n", 0)
            t["gen_n"] += tm.get("predicted_n", 0)
            t["gen_ms"] += tm.get("predicted_ms", 0.0)
        except Exception as e:
            return done("I could not reach the model right now.", step,
                        f"{type(e).__name__}: {e}")

        calls = msg.get("tool_calls") or []
        if not calls:
            return done(strip_think_blocks(msg.get("content")), step)

        # Keep the assistant turn that asked for the tools, then answer each call.
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         "tool_calls": calls})
        for call in calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            key = (name, json.dumps(args, sort_keys=True))
            if key in seen:
                result = {"error": "already called with these arguments; use the result you have"}
                no_more_tools = True
            else:
                seen.add(key)
                result = call_tool(name, args)
            used.append({"name": name, "args": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": json.dumps(result, ensure_ascii=False)})

    return done("I could not finish the answer.", max_steps, "max_steps reached")
