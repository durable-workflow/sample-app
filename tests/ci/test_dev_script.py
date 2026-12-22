"""scripts/dev: the app list, and reusing a Server that is already running."""

import http.server
import os
import pathlib
import socket
import subprocess
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEV = ROOT / "scripts/dev"


class Ready(http.server.BaseHTTPRequestHandler):
    paths = ("/api/ready", "/waterline/")

    def do_GET(self):
        self.send_response(200 if self.path in self.paths else 404)
        self.end_headers()

    def log_message(self, *arguments):
        pass


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ReadyWithoutWaterline(Ready):
    paths = ("/api/ready",)


class DevScriptTests(unittest.TestCase):
    def setUp(self):
        # A docker that always fails proves scripts/dev did not reach for Compose.
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        docker = pathlib.Path(directory.name) / "docker"
        docker.write_text("#!/bin/sh\necho 'docker must not run' >&2\nexit 97\n")
        docker.chmod(0o755)
        self.environment = {name: value for name, value in os.environ.items()
                            if not name.startswith("DURABLE_WORKFLOW_")}
        self.environment["PATH"] = directory.name + os.pathsep + os.environ["PATH"]

    def run_dev(self, *arguments, **environment):
        return subprocess.run([str(DEV), *arguments], env={**self.environment, **environment},
                              capture_output=True, text=True, timeout=60)

    def serve(self, handler=Ready):
        server = http.server.HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_list_shows_every_app_language_first(self):
        result = self.run_dev("list")
        self.assertEqual(0, result.returncode, result.stderr)
        apps = [line.split()[0] for line in result.stdout.splitlines()]
        self.assertEqual(["go-laravel", "go-nethttp", "php-laravel", "python-django", "rust-axum", "rust-laravel",
                          "typescript-fastify"], apps)
        self.assertEqual(sorted(apps), apps)
        for app in apps:
            self.assertTrue(os.access(ROOT / "apps" / app / "bin/dev", os.X_OK), app)

    def test_a_ready_local_server_is_reused_without_compose(self):
        port = self.serve()
        result = self.run_dev("up", DURABLE_WORKFLOW_SERVER_PORT=str(port))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(f"Server     http://localhost:{port}", result.stdout)
        self.assertIn(f"Waterline  http://localhost:{port}/waterline/", result.stdout)

    def test_a_given_server_url_is_used_and_never_replaced_with_compose(self):
        port = self.serve(ReadyWithoutWaterline)
        result = self.run_dev("up", DURABLE_WORKFLOW_SERVER_URL=f"http://127.0.0.1:{port}")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(f"Server     http://127.0.0.1:{port}\n", result.stdout)

        absent = self.run_dev("up", DURABLE_WORKFLOW_SERVER_URL=f"http://127.0.0.1:{free_port()}",
                              DURABLE_WORKFLOW_SERVER_WAIT_SECONDS="1")
        self.assertEqual(1, absent.returncode)
        self.assertIn("no ready Server", absent.stderr)
        self.assertNotIn("docker must not run", absent.stderr)

    def test_without_a_server_compose_starts_one(self):
        result = self.run_dev("up", DURABLE_WORKFLOW_SERVER_PORT=str(free_port()))
        self.assertEqual(97, result.returncode)
        self.assertIn("docker must not run", result.stderr)


if __name__ == "__main__":
    unittest.main()
