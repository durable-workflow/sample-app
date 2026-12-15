"""The qualified tuple and its resolver, which scripts/dev reads for the Server and Waterline images."""

import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TUPLE = ROOT / "polyglot/qualified-artifact-tuple.json"
RESOLVER = ROOT / "scripts/resolve-current-artifacts.sh"


def resolve(environment=None, check=True):
    clean = {name: value for name, value in os.environ.items()
             if not name.startswith(("SAMPLE_APP_", "DURABLE_WORKFLOW_"))}
    result = subprocess.run([str(RESOLVER)], env={**clean, **(environment or {})},
                            capture_output=True, text=True)
    if check:
        if result.returncode:
            raise AssertionError(result.stderr)
        return dict(line.split("=", 1) for line in result.stdout.strip().splitlines())
    return result


class ArtifactTupleTests(unittest.TestCase):
    def setUp(self):
        self.tuple = json.loads(TUPLE.read_text())

    def with_tuple(self, document):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.addCleanup(os.unlink, handle.name)
        with handle:
            json.dump(document, handle)
        return {"DURABLE_WORKFLOW_ARTIFACT_TUPLE_FILE": handle.name}

    def test_the_stable_tuple_drives_every_resolved_artifact(self):
        self.assertEqual("durable-workflow.sample-app.polyglot-qualified-artifact-tuple", self.tuple["schema"])
        self.assertEqual(1, self.tuple["schemaVersion"])
        self.assertEqual(["cli", "sdk-go", "sdk-php", "sdk-python", "sdk-rust", "server", "waterline", "workflow"],
                         list(self.tuple["artifacts"]))
        for version in self.tuple["artifacts"].values():
            self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertNotIn("serverComponents", self.tuple)
        self.assertRegex(self.tuple["serverImage"],
                         r"^durableworkflow/server:" + re.escape(self.tuple["artifacts"]["server"]) + r"@sha256:[0-9a-f]{64}$")

        resolved = resolve()
        artifacts = self.tuple["artifacts"]
        self.assertEqual(self.tuple["serverImage"], resolved["DURABLE_SERVER_IMAGE"])
        self.assertEqual(artifacts["server"], resolved["DURABLE_SERVER_VERSION"])
        self.assertEqual(artifacts["waterline"], resolved["DURABLE_WORKFLOW_WATERLINE_VERSION"])
        self.assertEqual(artifacts["cli"], resolved["DURABLE_WORKFLOW_CLI_VERSION"])
        self.assertEqual(artifacts["sdk-go"], resolved["DURABLE_WORKFLOW_GO_SDK_VERSION"])
        self.assertEqual(artifacts["sdk-php"], resolved["DURABLE_WORKFLOW_PHP_SDK_VERSION"])
        self.assertEqual(artifacts["sdk-python"], resolved["DURABLE_WORKFLOW_PYTHON_SDK_VERSION"])
        self.assertEqual(artifacts["sdk-rust"], resolved["DURABLE_WORKFLOW_RUST_SDK_VERSION"])
        self.assertEqual(artifacts["workflow"], resolved["DURABLE_WORKFLOW_WORKFLOW_VERSION"])
        self.assertEqual("durable-workflow/sdk:" + artifacts["sdk-php"], resolved["DURABLE_WORKFLOW_PHP_SDK_PIN"])

    def test_stable_overrides_resolve_and_prereleases_refuse(self):
        resolved = resolve({"SAMPLE_APP_GO_SDK_VERSION": "1.2.3",
                            "SAMPLE_APP_RUST_SDK_VERSION": "5.5.1",
                            "SAMPLE_APP_PHP_SDK_PIN": "durable-workflow/sdk:3.45.1",
                            "SAMPLE_APP_PYTHON_SDK_VERSION": "2.39.0",
                            "SAMPLE_APP_SERVER_VERSION": "3.35.1"})
        self.assertEqual("1.2.3", resolved["DURABLE_WORKFLOW_GO_SDK_VERSION"])
        self.assertEqual("5.5.1", resolved["DURABLE_WORKFLOW_RUST_SDK_VERSION"])
        self.assertEqual("3.45.1", resolved["DURABLE_WORKFLOW_PHP_SDK_VERSION"])
        self.assertEqual("2.39.0", resolved["DURABLE_WORKFLOW_PYTHON_SDK_VERSION"])
        self.assertEqual("3.35.1", resolved["DURABLE_SERVER_VERSION"])
        refused = resolve({"SAMPLE_APP_RUST_SDK_VERSION": "5.5.1-rc.1"}, check=False)
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("must be a stable 2.x, 3.x, 4.x, 5.x or 6.x version", refused.stderr)
        for environment in ({"SAMPLE_APP_GO_SDK_VERSION": "0.35.0"}, {"SAMPLE_APP_GO_SDK_VERSION": "1.0.0-rc.2"},
                            {"SAMPLE_APP_GO_SDK_VERSION": "2.0.0"}, {"SAMPLE_APP_RUST_SDK_VERSION": "7.0.0"}, {"SAMPLE_APP_PHP_SDK_VERSION": "4.0.0"},
                            {"SAMPLE_APP_PHP_SDK_VERSION": "3.0.0-rc.1"}, {"SAMPLE_APP_PYTHON_SDK_VERSION": "3.0.0"}):
            with self.subTest(environment=environment):
                self.assertNotEqual(0, resolve(environment, check=False).returncode)

    def test_the_server_must_be_native(self):
        self.assertEqual("durableworkflow/server:3.0.9",
                         resolve({"SAMPLE_APP_SERVER_VERSION": "3.0.9"})["DURABLE_SERVER_IMAGE"])
        image = resolve({"SAMPLE_APP_SERVER_IMAGE": "ghcr.io/durable-workflow/server:3.1.0"})
        self.assertEqual("ghcr.io/durable-workflow/server:3.1.0", image["DURABLE_SERVER_IMAGE"])
        self.assertEqual("3.1.0", image["DURABLE_SERVER_VERSION"])
        for environment in ({"SAMPLE_APP_SERVER_VERSION": "2.11.8"},
                            {"SAMPLE_APP_SERVER_IMAGE": "durableworkflow/server:2.11.8"}):
            with self.subTest(environment=environment):
                refused = resolve(environment, check=False)
                self.assertNotEqual(0, refused.returncode)
                self.assertIn("must be a stable native 3.x version", refused.stderr)
        for mutated in ({**self.tuple, "serverComponents": {"workflow": "2.17.1"}},
                        {**self.tuple, "serverImage": "durableworkflow/server:3.0.2"},
                        {**self.tuple, "serverImage": "durableworkflow/server:3.0.1@sha256:" + "a" * 64}):
            with self.subTest(tuple=mutated):
                self.assertNotEqual(0, resolve(self.with_tuple(mutated), check=False).returncode)

    def test_ci_pulls_the_same_server_tag_and_digest_from_ghcr(self):
        resolved = resolve({"SAMPLE_APP_SERVER_REPOSITORY": "ghcr.io/durable-workflow/server"})
        self.assertEqual("ghcr.io/durable-workflow/server" + self.tuple["serverImage"][len("durableworkflow/server"):],
                         resolved["DURABLE_SERVER_IMAGE"])
        self.assertEqual(self.tuple["artifacts"]["server"], resolved["DURABLE_SERVER_VERSION"])
        versioned = resolve({"SAMPLE_APP_SERVER_REPOSITORY": "ghcr.io/durable-workflow/server",
                             "SAMPLE_APP_SERVER_VERSION": "3.0.9"})
        self.assertEqual("ghcr.io/durable-workflow/server:3.0.9", versioned["DURABLE_SERVER_IMAGE"])
        for repository in ("ghcr.io/durable-workflow/waterline", "ghcr.io/durable-workflow/server:3.0.9", "server"):
            with self.subTest(repository=repository):
                refused = resolve({"SAMPLE_APP_SERVER_REPOSITORY": repository}, check=False)
                self.assertNotEqual(0, refused.returncode)
                self.assertIn("SAMPLE_APP_SERVER_REPOSITORY must name a server image repository", refused.stderr)

    def test_a_changed_tuple_file_is_what_resolves(self):
        changed = json.loads(json.dumps(self.tuple))
        changed["artifacts"]["sdk-rust"] = "5.5.1"
        changed["artifacts"]["server"] = "3.35.1"
        changed["serverImage"] = "durableworkflow/server:3.35.1@sha256:" + "a" * 64
        resolved = resolve(self.with_tuple(changed))
        self.assertEqual("5.5.1", resolved["DURABLE_WORKFLOW_RUST_SDK_VERSION"])
        self.assertEqual(changed["serverImage"], resolved["DURABLE_SERVER_IMAGE"])
        for invalid in ("7.0.0", "5.5.1\n"):
            changed["artifacts"]["sdk-rust"] = invalid
            refused = resolve(self.with_tuple(changed), check=False)
            self.assertNotEqual(0, refused.returncode)
            self.assertIn("artifact sdk-rust must be a stable", refused.stderr)

    def test_the_tuple_must_name_the_go_sdk(self):
        withheld = json.loads(json.dumps(self.tuple))
        del withheld["artifacts"]["sdk-go"]
        refused = resolve(self.with_tuple(withheld), check=False)
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("artifact sdk-go must be a stable 1.x version", refused.stderr)


if __name__ == "__main__":
    unittest.main()
