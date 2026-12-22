"""scripts/scaffold.py: what --check accepts and refuses in scaffold/."""

import contextlib
import importlib.util
import io
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("scaffold", ROOT / "scripts/scaffold.py")
scaffold = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scaffold)

GENERATED = "#!/usr/bin/env bash\nTYPE='a'\nhandle() {\n  echo generated\n}\n\nwork a\n"
SHARED = "log() { :; }\n"


class ScaffoldCheckTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.target = pathlib.Path(directory.name)
        self.files = {"worker.sh": (GENERATED, True), "shared.sh": (SHARED, False)}
        self.write("worker.sh", GENERATED.replace("echo generated", "echo '\\1 ours'"), 0o755)
        self.write("shared.sh", SHARED, 0o644)

    def write(self, name, text, mode):
        (self.target / name).write_text(text)
        (self.target / name).chmod(mode)

    def stale(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return scaffold.differences(self.files, self.target)

    def test_an_edited_handle_is_accepted(self):
        self.assertEqual([], self.stale())

    def test_a_change_outside_handle_is_refused(self):
        self.write("worker.sh", GENERATED.replace("work a", "work b"), 0o755)
        self.assertEqual(["worker.sh"], self.stale())

    def test_a_changed_shared_file_a_lost_mode_and_extra_or_missing_scripts_are_refused(self):
        self.write("shared.sh", SHARED + "# edited\n", 0o644)
        self.write("extra.sh", "", 0o644)
        self.assertEqual(["shared.sh", "extra.sh"], self.stale())
        (self.target / "shared.sh").unlink()
        (self.target / "extra.sh").unlink()
        (self.target / "worker.sh").chmod(0o644)
        self.assertEqual(["worker.sh", "shared.sh"], self.stale())


if __name__ == "__main__":
    unittest.main()
