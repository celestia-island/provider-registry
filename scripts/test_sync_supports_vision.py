#!/usr/bin/env python3
"""Behavioral pins for scripts/sync_supports_vision.py.

Run: python3 scripts/test_sync_supports_vision.py  (exit 0 = all green)
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

import tomllib

sys.path.insert(0, str(Path(__file__).parent))

import sync_supports_vision as ssv


def _write(root: Path, rel: str, content: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content.encode("utf-8"))
    return p


def _run_main(argv: list[str], repo_root: Path) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ssv.main(argv, repo_root=repo_root)
    return rc, buf.getvalue()


class SyncSupportsVisionTest(unittest.TestCase):
    def test_scoped_card_beats_global_and_preamble_anchor_preserved(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/m1.toml",
                '[model]\nid = "m1"\nsupports_vision = true\n',
            )
            _write(
                root,
                "models/beta/m1.toml",
                '[model]\nid = "m1"\nsupports_vision = false\n',
            )
            _write(
                root,
                "models/gamma/only-global.toml",
                '[model]\nid = "shared"\nsupports_vision = true\n',
            )
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[entrypoint]\nid = "alpha"\nprovider_id = "alpha"\n\n'
                '[entrypoint.api]\nprotocol = "openai"\nbase_url = "https://example.invalid"\n\n'
                '[entrypoint.name]\nen = "Alpha"\n\n'
                '[[entrypoint.models]]\nid = "m1"\nname = "M1"\n'
                'context_window = 128000\nmax_output_tokens = 4096\n\n'
                '[entrypoint.models.pricing]\ninput_per_million = 1.0\noutput_per_million = 2.0\n\n'
                '[[entrypoint.models]]\nid = "shared"\n\n'
                '[entrypoint.models.pricing]\ninput_per_million = 1.0\noutput_per_million = 2.0\n',
            )

            rc_check, out_check = _run_main(["--check"], root)
            self.assertEqual(rc_check, 1)
            self.assertIn("DRIFT", out_check)

            rc_apply, out_apply = _run_main([], root)
            self.assertEqual(rc_apply, 0)
            self.assertIn("entries updated: 2", out_apply)

            parsed = tomllib.loads(ep.read_text(encoding="utf-8"))
            models = parsed["entrypoint"]["models"]
            self.assertIs(models[0]["supports_vision"], True)
            self.assertIs(models[1]["supports_vision"], True)
            # Verify field order: supports_vision sits right after max_output_tokens
            text = ep.read_text(encoding="utf-8")
            self.assertLess(
                text.index("max_output_tokens = 4096"),
                text.index("supports_vision = true"),
            )
            self.assertLess(
                text.index("supports_vision = true"),
                text.index("[entrypoint.models.pricing]"),
            )

            # Second run must be a clean idempotent no-op
            rc_again, out_again = _run_main([], root)
            self.assertEqual(rc_again, 0)
            self.assertIn("Nothing to do.", out_again)
            rc_check2, out_check2 = _run_main(["--check"], root)
            self.assertEqual(rc_check2, 0)
            self.assertIn("clean", out_check2)

    def test_string_false_is_not_coerced_to_true(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/str-flag.toml",
                '[model]\nid = "m-str"\nsupports_vision = "false"\n',
            )
            _write(
                root,
                "models/alpha/missing-flag.toml",
                '[model]\nid = "m-none"\nname = "Missing"\n',
            )
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[[entrypoint.models]]\nid = "m-str"\n\n'
                '[[entrypoint.models]]\nid = "m-none"\n',
            )
            before = ep.read_text(encoding="utf-8")
            rc, out = _run_main([], root)
            self.assertEqual(rc, 0)
            self.assertIn("Nothing to do.", out)
            self.assertIn("model cards lack supports_vision", out)
            self.assertEqual(ep.read_text(encoding="utf-8"), before)

    def test_crlf_line_endings_preserved(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/v.toml",
                '[model]\nid = "m-crlf"\nsupports_vision = true\n',
            )
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[[entrypoint.models]]\r\nid = "m-crlf"\r\n\r\n'
                '[entrypoint.models.pricing]\r\ninput_per_million = 1.0\r\n',
            )
            rc, _ = _run_main([], root)
            self.assertEqual(rc, 0)
            raw = ep.read_bytes()
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
            self.assertIn(b"supports_vision = true\r\n", raw)

    def test_eof_without_trailing_newline_does_not_corrupt_toml(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/eof.toml",
                '[model]\nid = "m-eof"\nsupports_vision = false\n',
            )
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[[entrypoint.models]]\nid = "m-eof"',
            )
            rc, _ = _run_main([], root)
            self.assertEqual(rc, 0)
            parsed = tomllib.loads(ep.read_text(encoding="utf-8"))
            self.assertEqual(parsed["entrypoint"]["models"][0]["id"], "m-eof")
            self.assertIs(parsed["entrypoint"]["models"][0]["supports_vision"], False)

    def test_indented_or_spaced_supports_vision_is_not_duplicated(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/dup.toml",
                '[model]\nid = "m-dup"\nsupports_vision = true\n',
            )
            original = '[[entrypoint.models]]\nid = "m-dup"\n  supports_vision = false\n'
            ep = _write(root, "entrypoint/alpha/default.toml", original)
            rc, out = _run_main([], root)
            self.assertEqual(rc, 0)
            self.assertIn("entries already having supports_vision: 1", out)
            self.assertEqual(ep.read_text(encoding="utf-8"), original)

    def test_inline_table_entry_does_not_hijack_following_block(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            _write(
                root,
                "models/alpha/real.toml",
                '[model]\nid = "real"\nsupports_vision = true\n',
            )
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[[entrypoint.models]]\nid = "inline"\ninline_meta = { a = 1 }\n\n'
                '[[entrypoint.models]]\nid = "real"\n',
            )
            rc, out = _run_main([], root)
            self.assertEqual(rc, 0)
            self.assertIn("entries updated: 1", out)
            text = ep.read_text(encoding="utf-8")
            self.assertIn('id = "inline"\ninline_meta = { a = 1 }\n', text)
            self.assertIn('id = "real"\nsupports_vision = true\n', text)

    def test_apply_rejects_corrupt_candidate_without_writing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sync-vision-") as td:
            root = Path(td)
            ep = _write(
                root,
                "entrypoint/alpha/default.toml",
                '[[entrypoint.models]]\nid = "m"\n',
            )
            with self.assertRaises(tomllib.TOMLDecodeError):
                ssv.apply([(ep, 2, "supports_vision = [broken\n")])
            self.assertEqual(
                ep.read_text(encoding="utf-8"),
                '[[entrypoint.models]]\nid = "m"\n',
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)