"""The agent loop (agent.py) against a scripted fake llama-server, failure cases included."""
import unittest

import _helpers as h
from _helpers import FakeLLM, text_reply, tool_reply
import agent

SYSTEM = "You are a test assistant."
SCHEMAS = [{"type": "function", "function": {"name": "get_plant_status", "description": "d",
                                              "parameters": {"type": "object", "properties": {}}}}]


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, name, args):
        self.calls.append((name, args))
        return {"ok": True}


def ask(url, **kw):
    tools = Recorder()
    kw.setdefault("timeout", 5)
    r = agent.ask("How is my plant?", url=url, call_tool=tools, schemas=SCHEMAS,
                  system_prompt=SYSTEM, **kw)
    return r, tools


class AgentLoop(unittest.TestCase):
    def test_tool_call_then_answer(self):
        with FakeLLM([tool_reply("get_plant_status"), text_reply("The plant is fine.")]) as llm:
            r, tools = ask(llm.url)
            second = llm.requests[1]["messages"]
        self.assertEqual((r["answer"], r["steps"]), ("The plant is fine.", 2))
        self.assertEqual(tools.calls, [("get_plant_status", {})])
        self.assertEqual([m["role"] for m in second], ["system", "user", "assistant", "tool"])

    def test_request_shape_and_timings(self):
        with FakeLLM([tool_reply("get_plant_status"), text_reply("done")]) as llm:
            r, _ = ask(llm.url, model="m1", max_tokens=77)
            body = llm.requests[0]
        self.assertEqual((body["model"], body["max_tokens"], body["cache_prompt"]), ("m1", 77, True))
        self.assertEqual(body["messages"][1]["content"], "<question>How is my plant?</question>")
        t = r["timings"]
        self.assertEqual((t["prompt_tokens"], t["cached_tokens"], t["gen_tokens"]), (30, 100, 15))
        self.assertEqual((t["prompt_tok_s"], t["gen_tok_s"]), (10.0, 5.0))

    def test_invalid_json_arguments_become_empty(self):
        with FakeLLM([tool_reply("get_plant_status", "{not json"), text_reply("ok")]) as llm:
            _, tools = ask(llm.url)
        self.assertEqual(tools.calls, [("get_plant_status", {})])

    def test_a_repeated_call_does_not_run_the_tool_twice(self):
        script = [tool_reply("get_plant_status", "{}", "a"), tool_reply("get_plant_status", "{}", "b"),
                  text_reply("done")]
        with FakeLLM(script) as llm:
            r, tools = ask(llm.url)
        self.assertEqual(len(tools.calls), 1)
        self.assertIn("already called", r["tools"][1]["result"]["error"])
        # after the repeat the model is no longer offered tools: its next turn must be the answer
        self.assertIn("tools", llm.requests[1])
        self.assertNotIn("tools", llm.requests[2])

    def test_a_loop_of_different_calls_stops_at_max_steps(self):
        script = [tool_reply("get_plant_status", '{"plant": "p%d"}' % i) for i in range(10)]
        with FakeLLM(script) as llm:
            r, tools = ask(llm.url, max_steps=3)
        self.assertEqual((r["steps"], len(tools.calls), r["error"]), (3, 3, "max_steps reached"))


class ServerFailures(unittest.TestCase):
    """agent.ask never raises: a failure comes back as an answer plus an "error"."""

    def test_server_down(self):
        r, _ = ask(h.free_port_url())
        self.assertEqual(r["answer"], "I could not reach the model right now.")
        self.assertTrue(r["error"].startswith("ConnectionError"))

    def test_timeout(self):
        with FakeLLM([text_reply("too late")], delay=2.0) as llm:
            r, _ = ask(llm.url, timeout=0.5)
        self.assertTrue(r["error"].startswith("ReadTimeout"))

    def test_http_error_and_malformed_reply(self):
        with FakeLLM([(500, {}), {"unexpected": True}]) as llm:
            self.assertTrue(ask(llm.url)[0]["error"].startswith("HTTPError"))
            self.assertIn("error", ask(llm.url)[0])


class WarmUp(unittest.TestCase):
    def test_shares_its_prefix_with_a_real_question_and_asks_for_one_token(self):
        with FakeLLM([text_reply("x"), text_reply("y")]) as llm:
            agent.warm_up(url=llm.url, schemas=SCHEMAS, system_prompt=SYSTEM)
            ask(llm.url)
            warm, real = llm.requests
        self.assertEqual(warm["max_tokens"], 1)
        self.assertEqual(warm["messages"][:2], real["messages"][:2])   # same prefix: the cache helps
        self.assertEqual(warm["tools"], real["tools"])


class PromptFile(unittest.TestCase):
    def test_system_prompt_names_every_tool_and_the_water_rule(self):
        text = agent.load_prompt("system.md")
        for name in ("get_plant_status", "list_plants", "search_care_guide", "activate_watering"):
            self.assertIn(name, text)
        self.assertIn("ONLY when the user orders", text)
        self.assertIn("ALWAYS call `search_care_guide`", text)   # care advice must come from the base
        self.assertIn("returns an error or no results", text)   # do not answer "off-topic" on a tool error
        self.assertIn("takes no arguments", text)            # the model must not guess the plant
        self.assertIn("`unknown` means you cannot say", text)


if __name__ == "__main__":
    unittest.main()
