"""End-to-end CLI integration tests and static float-free AST guard."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bond_engine.server import dispatch_http_request

ROOT = Path(__file__).resolve().parent.parent


class TestCLIIntegration(unittest.TestCase):
    def _run_cli(self, args: list[str], stdin_data: str | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        return subprocess.run(
            [sys.executable, "-m", "bond_engine.cli", *args],
            input=stdin_data,
            text=True,
            capture_output=True,
            env=env,
            cwd=str(ROOT),
            check=False,
        )

    def test_sample_single_and_batches(self) -> None:
        r1 = self._run_cli(["--input", "src/bond_engine/samples/single_us_treasury.json", "--summary"])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        p1 = json.loads(r1.stdout)
        self.assertEqual(p1["status"], "OK")
        self.assertIn("Request UST-5Y-2026", r1.stderr)

        r2 = self._run_cli(["--input", "src/bond_engine/samples/batch_mixed_conventions.json", "--workers", "2", "--summary"])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        p2 = json.loads(r2.stdout)
        self.assertEqual(p2["total"], 5)
        self.assertEqual(p2["succeeded"], 5)
        self.assertEqual(p2["failed"], 0)

        r3 = self._run_cli(["--input", "src/bond_engine/samples/batch_with_malformed.json", "--workers", "2"])
        self.assertEqual(r3.returncode, 0, r3.stderr)
        p3 = json.loads(r3.stdout)
        self.assertEqual(p3["total"], 5)
        self.assertEqual(p3["succeeded"], 2)
        self.assertEqual(p3["failed"], 3)

        r3_strict = self._run_cli(["--input", "src/bond_engine/samples/batch_with_malformed.json", "--strict"])
        self.assertEqual(r3_strict.returncode, 1)

    def test_stdin_and_file_output(self) -> None:
        sample_text = (ROOT / "src/bond_engine/samples/single_us_treasury.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "out.json"
            proc = self._run_cli(["--input", "-", "--output", str(out_file), "--summary"], stdin_data=sample_text)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out_file.is_file())
            parsed = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(parsed["request_id"], "UST-5Y-2026")
            self.assertIn("Request UST-5Y-2026", proc.stdout)

    def test_no_binary_float_or_math_import_in_engine(self) -> None:
        engine_dir = ROOT / "src" / "bond_engine"
        for py_file in sorted(engine_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotEqual(alias.name, "math", f"Disallowed import math in {py_file}")
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotEqual(node.module, "math", f"Disallowed from math import in {py_file}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotEqual(node.func.id, "float", f"Disallowed float() call in {py_file}")

    def test_optional_http_ui_endpoints(self) -> None:
        status, _, body = dispatch_http_request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"status": "ok"})

        status, ctype, body = dispatch_http_request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("High-Precision Bond Pricing Engine", body.decode("utf-8"))

        status, ctype, body = dispatch_http_request("GET", "/assets/styles.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", ctype)
        self.assertIn("--bg-canvas", body.decode("utf-8"))

        status, ctype, body = dispatch_http_request("GET", "/assets/app.js")
        self.assertEqual(status, 200)
        self.assertIn("application/javascript", ctype)

        status, _, _ = dispatch_http_request("GET", "/assets/../errors.py")
        self.assertEqual(status, 404)

        status, _, body = dispatch_http_request("GET", "/api/samples")
        self.assertEqual(status, 200)
        samples = json.loads(body.decode("utf-8"))
        self.assertIn("single_us_treasury.json", samples)

        payload = (ROOT / "src/bond_engine/samples/single_us_treasury.json").read_bytes()
        status, _, body = dispatch_http_request("POST", "/api/evaluate", payload)
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["status"], "OK")
        self.assertEqual(data["request_id"], "UST-5Y-2026")

        status, _, body = dispatch_http_request("POST", "/api/sweep", payload)
        self.assertEqual(status, 200)
        sweep = json.loads(body.decode("utf-8"))
        self.assertGreater(len(sweep["points"]), 10)


if __name__ == "__main__":
    unittest.main()
