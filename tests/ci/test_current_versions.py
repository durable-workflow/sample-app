"""scripts/check-current-versions.py, and the tuple's agreement with the apps' lock files."""

import contextlib
import importlib.util
import io
import os
import pathlib
import tempfile
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check-current-versions.py"
spec = importlib.util.spec_from_file_location("current_versions", SCRIPT)
versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(versions)


class CurrentVersionTests(unittest.TestCase):
    def setUp(self):
        self.tuple = {artifact: version for _, artifact, version in versions.tuple_versions()}

    def test_every_app_is_read(self):
        apps = {path.name for path in (ROOT / "apps").iterdir() if path.is_dir()}
        self.assertEqual(apps, {path.split("/")[1] for path, _, _ in versions.locked_versions()})

    def test_every_lock_file_installs_the_sdk_the_tuple_names(self):
        for path, artifact, version in versions.locked_versions():
            with self.subTest(path=path):
                self.assertEqual(self.tuple[artifact], version)

    def report(self, changes):
        with tempfile.TemporaryDirectory() as directory:
            summary = pathlib.Path(directory) / "summary.md"
            output = io.StringIO()
            with (unittest.mock.patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_STEP_SUMMARY=str(summary)),
                  contextlib.redirect_stdout(output)):
                versions.report({"artifacts": {**self.tuple, **changes}})
            return output.getvalue(), summary.read_text()

    def test_current_and_newer_versions_give_no_warning(self):
        output, summary = self.report({"sdk-go": "0.9.9"})
        self.assertNotIn("::warning", output)
        self.assertIn("0 of ", summary)

    def test_an_outdated_version_is_a_warning_and_not_a_failure(self):
        # 9.10.0 is newer than 9.9.0, although it sorts first as text.
        output, summary = self.report({"sdk-go": "9.10.0"})
        warnings = [line for line in output.splitlines() if line.startswith("::warning")]
        self.assertEqual(3, len(warnings))
        self.assertIn("::warning file=apps/go-nethttp/go.mod,title=sdk-go is behind::", "\n".join(warnings))
        self.assertIn("3 of ", summary)
        self.assertLess(versions.number("9.9.0"), versions.number("9.10.0"))


if __name__ == "__main__":
    unittest.main()
