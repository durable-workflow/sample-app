"""The Codespace runs the qualified Server with its Waterline UI and forwards every app's port."""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def service_images(source):
    images, service, in_services = {}, None, False
    for line in source.splitlines():
        if re.match(r"^\S", line):
            in_services = line.startswith("services:")
            continue
        if not in_services:
            continue
        name = re.match(r"^  ([a-z][a-z0-9-]*):\s*$", line)
        if name:
            service = name.group(1)
            continue
        image = re.match(r"^    image:\s*(\S+)\s*$", line)
        if image and service:
            images[service] = image.group(1)
    return images


def app_ports():
    source = (ROOT / "scripts/dev").read_text()
    return {app: int(port) for app, port in re.findall(r'^  "([a-z0-9-]+)\|(\d+)\|', source, re.MULTILINE)}


class DevcontainerComposeTests(unittest.TestCase):
    def setUp(self):
        self.tuple = json.loads((ROOT / "polyglot/qualified-artifact-tuple.json").read_text())
        self.images = service_images((ROOT / ".devcontainer/compose.yaml").read_text())
        self.devcontainer = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())

    def test_the_server_image_matches_the_qualified_tuple(self):
        image = self.tuple["serverImage"]
        self.assertEqual(image, self.images.get("server"),
                         f"Set the server image in .devcontainer/compose.yaml to {image}, "
                         "from polyglot/qualified-artifact-tuple.json")
        self.assertEqual(["server", "workspace"], sorted(self.images))

    def test_both_compose_files_turn_on_the_built_in_waterline(self):
        for path in (".devcontainer/compose.yaml", "apps/compose.yaml"):
            with self.subTest(path=path):
                source = (ROOT / path).read_text()
                self.assertIn('DW_WATERLINE_ENABLED: "true"', source)
                self.assertIn('DW_WATERLINE_COOKIE_SECURE: "false"', source)

    def test_both_compose_files_configure_the_server_alike(self):
        settings = [sorted(re.findall(r"^      (DW_(?!AUTH_TOKEN)\w+: .*)$", (ROOT / path).read_text(), re.MULTILINE))
                    for path in (".devcontainer/compose.yaml", "apps/compose.yaml")]
        self.assertEqual(*settings)
        self.assertIn('DW_AVRO_JSON_STRICT_WORKFLOW_WORKERS_ENABLED: "true"', settings[0])
        self.assertIn('DW_AVRO_JSON_SIGNAL_INPUT_ENABLED: "true"', settings[0])

    def test_the_parser_sees_a_stale_pin(self):
        source = (ROOT / ".devcontainer/compose.yaml").read_text()
        stale = source.replace(self.tuple["serverImage"], "durableworkflow/server:3.0.0@sha256:" + "0" * 64)
        self.assertNotEqual(source, stale)
        self.assertNotEqual(self.tuple["serverImage"], service_images(stale)["server"])

    def test_the_server_shares_the_workspace_network(self):
        source = (ROOT / ".devcontainer/compose.yaml").read_text()
        self.assertEqual(self.devcontainer["service"], "workspace")
        self.assertEqual(source.count("network_mode: service:workspace"), 1)
        self.assertEqual(sorted(self.devcontainer["runServices"]), ["server", "workspace"])

    def test_every_app_and_server_port_is_forwarded_with_a_label(self):
        ports = app_ports()
        self.assertEqual(len(ports), 7)
        labels = {**{port: app for app, port in ports.items()}, 8080: "Server and Waterline"}
        self.assertEqual(sorted(labels), sorted(self.devcontainer["forwardPorts"]))
        for port, label in labels.items():
            with self.subTest(port=port):
                self.assertEqual(label, self.devcontainer["portsAttributes"][str(port)]["label"])


if __name__ == "__main__":
    unittest.main()
