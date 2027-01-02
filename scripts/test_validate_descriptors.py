#!/usr/bin/env python3
"""Behavioral pins for the MDD structural validator in scripts/validate_descriptors.py.

Run: python3 scripts/test_validate_descriptors.py  (exit 0 = all green)

Every schema guard gets a positive pin (valid fixture or real descriptors/ tree
passes) and a negative pin (malformed TOML, wrong types, boolean-as-integer,
unhashable enum values, self-dependencies, duplicate IDs, or invalid param dtypes
fail cleanly with a violation message instead of crashing with TypeError/AttributeError).
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import validate_descriptors as vd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _minimal_valid_toml() -> str:
    return """
schema_version = 1

[model]
id = "test-model"
name = "Test Model"
architecture = "dit"

[[components]]
id = "encoder"
kind = "encoder"
dependencies = []
inputs = [{ name = "text", dtype = "text" }]
outputs = [{ name = "hidden", dtype = "bf16" }]

[[components.runtimes]]
engine = "llama_cpp"
status = "ready"
quantizations = [{ id = "q4_k_m", bits = 4 }]

[components.runtimes.entry]
kind = "gguf"
path = "encoder.gguf"

[[deploy.pipeline]]
id = "encode"
phase = "pre"

[deploy.api]
task = "video_generation"

[deploy.api.submit]
name = "SubmitRequest"

[[deploy.api.submit.params]]
name = "prompt"
dtype = "text"

[deploy.api.result]
name = "SubmitResult"

[[scale.tiers]]
id = "cloud"
engines = ["cloud"]
placement = "cloud"
""".strip()


class ValidateDescriptorsTest(unittest.TestCase):
    def _validate_source(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="mdd-test-") as td:
            p = Path(td) / "sample.toml"
            p.write_text(text, encoding="utf-8")
            return vd.validate(p)

    def test_minimal_valid_descriptor_has_no_violations(self) -> None:
        self.assertEqual(self._validate_source(_minimal_valid_toml()), [])

    def test_shipped_descriptors_tree_passes(self) -> None:
        rc = vd.main([str(ROOT / "descriptors")])
        self.assertEqual(rc, 0)

    def test_missing_file_returns_nonzero(self) -> None:
        rc = vd.main([str(ROOT / "descriptors" / "does-not-exist.toml")])
        self.assertEqual(rc, 1)

    def test_invalid_toml_syntax_reported_cleanly(self) -> None:
        errs = self._validate_source("schema_version = [unclosed")
        self.assertEqual(len(errs), 1)
        self.assertIn("TOML parse error", errs[0])

    def test_bool_schema_version_is_rejected(self) -> None:
        src = _minimal_valid_toml().replace("schema_version = 1", "schema_version = true")
        errs = self._validate_source(src)
        self.assertTrue(any("unsupported schema_version" in e for e in errs), errs)

    def test_non_table_model_deploy_scale_report_errors_without_crashing(self) -> None:
        src = """
schema_version = 1
model = "not-a-table"
components = [{ id = "c" }]
deploy = 123
scale = ["bad"]
"""
        errs = self._validate_source(src)
        self.assertTrue(any("'model' in top-level must be a table" in e for e in errs), errs)
        self.assertTrue(any("'deploy' in top-level must be a table" in e for e in errs), errs)
        self.assertTrue(any("'scale' in top-level must be a table" in e for e in errs), errs)

    def test_non_table_items_in_arrays_report_errors_without_crashing(self) -> None:
        src = """
schema_version = 1
model = "bad"
components = [123]
deploy = { pipeline = ["bad"], api = "bad" }
scale = { tiers = ["bad"] }
"""
        errs = self._validate_source(src)
        self.assertTrue(any("components[0] must be a table" in e for e in errs), errs)
        self.assertTrue(any("deploy.pipeline[0] must be a table" in e for e in errs), errs)
        self.assertTrue(any("scale.tiers[0] must be a table" in e for e in errs), errs)

    def test_non_table_runtime_does_not_crash(self) -> None:
        src = _minimal_valid_toml().replace(
            '[[components.runtimes]]\n'
            'engine = "llama_cpp"\n'
            'status = "ready"\n'
            'quantizations = [{ id = "q4_k_m", bits = 4 }]\n\n'
            '[components.runtimes.entry]\n'
            'kind = "gguf"\n'
            'path = "encoder.gguf"',
            "runtimes = [42]",
        )
        errs = self._validate_source(src)
        self.assertTrue(any("components[0].runtimes[0] must be a table" in e for e in errs), errs)

    def test_non_table_entry_reports_both_kind_and_path_errors(self) -> None:
        src = _minimal_valid_toml().replace(
            '[components.runtimes.entry]\n'
            'kind = "gguf"\n'
            'path = "encoder.gguf"',
            "entry = { kind = 123 }",
        )
        errs = self._validate_source(src)
        self.assertTrue(any("entry.kind required" in e for e in errs), errs)
        self.assertTrue(any("missing required key 'path'" in e for e in errs), errs)

    def test_unhashable_enum_values_do_not_crash(self) -> None:
        src = """
schema_version = 1
model = { id = "m", name = "n", architecture = "a" }
[[components]]
id = "c"
kind = ["bad"]
dependencies = ["c"]
inputs = [{ name = "x", dtype = ["bad"] }]

[[components.runtimes]]
engine = ["bad"]
status = ["bad"]
entry = { kind = ["bad"], path = "p" }

[[deploy.pipeline]]
id = "s"
phase = ["bad"]

[deploy.api]
task = ["bad"]

[[scale.tiers]]
id = "t"
engines = [["bad"]]
placement = ["bad"]
"""
        errs = self._validate_source(src)
        self.assertTrue(any("components[0].kind" in e for e in errs), errs)
        self.assertTrue(any("components[0].runtimes[0].engine" in e for e in errs), errs)
        self.assertTrue(any("deploy.api.task" in e for e in errs), errs)
        self.assertTrue(any("scale.tiers[0].placement" in e for e in errs), errs)

    def test_self_dependency_is_rejected(self) -> None:
        src = _minimal_valid_toml().replace(
            'id = "encoder"\nkind = "encoder"\ndependencies = []',
            'id = "encoder"\nkind = "encoder"\ndependencies = ["encoder"]',
        )
        errs = self._validate_source(src)
        self.assertTrue(any("dependency 'encoder' is not a known component id" in e for e in errs), errs)

    def test_duplicate_scale_tier_id_is_rejected(self) -> None:
        src = _minimal_valid_toml() + """
[[scale.tiers]]
id = "cloud"
engines = ["cloud"]
placement = "cloud"
"""
        errs = self._validate_source(src)
        self.assertTrue(any("duplicate tier id 'cloud'" in e for e in errs), errs)

    def test_quantization_bool_and_out_of_range_bits_are_rejected(self) -> None:
        for bad_bits in ("true", "0", "65", '"4"'):
            src = _minimal_valid_toml().replace("bits = 4", f"bits = {bad_bits}")
            errs = self._validate_source(src)
            self.assertTrue(
                any("quantization bits must be an integer in 1..64" in e for e in errs),
                (bad_bits, errs),
            )

    def test_deploy_api_param_empty_or_non_string_dtype_and_non_list_params_rejected(self) -> None:
        src = _minimal_valid_toml().replace(
            '[[deploy.api.submit.params]]\nname = "prompt"\ndtype = "text"',
            '[[deploy.api.submit.params]]\nname = "prompt"\ndtype = "   "',
        )
        errs = self._validate_source(src)
        self.assertTrue(
            any("deploy.api.submit.params" in e and "non-empty string" in e for e in errs),
            errs,
        )

        bad_type = _minimal_valid_toml().replace(
            '[[deploy.api.submit.params]]\nname = "prompt"\ndtype = "text"',
            '[[deploy.api.submit.params]]\nname = "prompt"\ndtype = 123',
        )
        errs_type = self._validate_source(bad_type)
        self.assertTrue(
            any("deploy.api.submit.params" in e and "must be a string" in e for e in errs_type),
            errs_type,
        )

        non_list_params = _minimal_valid_toml().replace(
            '[[deploy.api.submit.params]]\nname = "prompt"\ndtype = "text"',
            'params = "not-an-array"',
        )
        errs2 = self._validate_source(non_list_params)
        self.assertTrue(any("deploy.api.submit.params must be an array" in e for e in errs2), errs2)

    def test_empty_string_ids_and_paths_are_rejected(self) -> None:
        src = _minimal_valid_toml().replace('path = "encoder.gguf"', 'path = "   "')
        errs = self._validate_source(src)
        self.assertTrue(any("must be a non-empty string" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
