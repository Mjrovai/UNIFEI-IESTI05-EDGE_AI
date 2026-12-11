"""Tests for config loading and the small helpers everything else relies on."""

from __future__ import annotations

import json
import unittest

import support  # noqa: F401 - inserts python/ into sys.path

from utils import (
    clamp,
    config_get,
    from_json,
    is_finite,
    iso_now,
    load_config,
    mean,
    parse_yaml_subset,
    round_or_none,
    to_json,
)


class ConfigLoaderTests(unittest.TestCase):
    def test_parses_the_project_config(self) -> None:
        config = load_config(str(support.CONFIG_PATH))
        self.assertEqual(config["app"]["name"], "Verdant")
        self.assertEqual(config["llm"]["model"], "Qwen3.5-0.8B-Q8_0.gguf")
        self.assertAlmostEqual(config["plants"]["tomato"]["vpd_max"], 1.2)

    def test_nested_indentation(self) -> None:
        config = load_config(str(support.CONFIG_PATH))
        self.assertEqual(config["llm"]["circuit_breaker"]["cooldown_s"], 60)
        self.assertEqual(config["control"]["guard"]["stale_sensor_s"], 15)

    def test_types_are_inferred(self) -> None:
        config = load_config(str(support.CONFIG_PATH))
        self.assertIsInstance(config["control"]["sample_period_s"], int)
        self.assertIsInstance(config["llm"]["temperature"], float)
        self.assertIsInstance(config["llm"]["reasoning"], bool)
        self.assertFalse(config["llm"]["reasoning"])
        self.assertIsInstance(config["actuators"]["pump"]["pin"], str)

    def test_scalar_lists(self) -> None:
        parsed = parse_yaml_subset(
            "profiles:\n  default:\n    libraries:\n      - Arduino_RouterBridge (0.2.2)\n"
            "      - dependency: ArxContainer (0.7.0)\n"
        )
        self.assertEqual(
            parsed["profiles"]["default"]["libraries"],
            ["Arduino_RouterBridge (0.2.2)", "dependency: ArxContainer (0.7.0)"],
        )

    def test_comments_and_blank_lines_ignored(self) -> None:
        parsed = parse_yaml_subset("# top\na: 1  # trailing\n\n  # indented comment\nb: two\n")
        self.assertEqual(parsed, {"a": 1, "b": "two"})

    def test_quoted_values_keep_hash(self) -> None:
        parsed = parse_yaml_subset('note: "value # not a comment"\n')
        self.assertEqual(parsed["note"], "value # not a comment")

    def test_json_config_also_loads(self) -> None:
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            json.dump({"a": {"b": 3}}, handle)
            path = handle.name
        self.assertEqual(load_config(path)["a"]["b"], 3)

    def test_config_get_dotted(self) -> None:
        config = load_config(str(support.CONFIG_PATH))
        self.assertEqual(config_get(config, "plants.basil.label"), "Manjericao")
        self.assertEqual(config_get(config, "nope.nothing", "fallback"), "fallback")


class HelperTests(unittest.TestCase):
    def test_clamp(self) -> None:
        self.assertEqual(clamp(5, 0, 3), 3)
        self.assertEqual(clamp(-1, 0, 3), 0)
        self.assertEqual(clamp(float("nan"), 2, 9), 2)

    def test_is_finite(self) -> None:
        self.assertTrue(is_finite(1.5))
        self.assertTrue(is_finite("2.5"))
        self.assertFalse(is_finite(None))
        self.assertFalse(is_finite(float("nan")))
        self.assertFalse(is_finite(float("inf")))
        self.assertFalse(is_finite("abc"))

    def test_round_or_none(self) -> None:
        self.assertEqual(round_or_none(1.23456, 2), 1.23)
        self.assertIsNone(round_or_none(None))
        self.assertIsNone(round_or_none("x"))

    def test_json_round_trip(self) -> None:
        payload = {"a": 1, "b": [1, 2], "c": "texto"}
        self.assertEqual(from_json(to_json(payload)), payload)
        self.assertIsNone(from_json("not json"))
        self.assertIsNone(from_json(""))

    def test_mean_ignores_non_finite(self) -> None:
        self.assertEqual(mean([1, 2, 3]), 2)
        self.assertEqual(mean([1, None, 3]), 2)
        self.assertIsNone(mean([]))

    def test_iso_now_shape(self) -> None:
        stamp = iso_now()
        self.assertRegex(stamp, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


if __name__ == "__main__":
    unittest.main()
