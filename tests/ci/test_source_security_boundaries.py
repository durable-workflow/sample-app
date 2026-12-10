import pathlib
import re
import shlex
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
DOWNLOADS = {
    "docker/install-phpredis.sh": "$PHPREDIS_SOURCE_URL",
    ".devcontainer/docker/Dockerfile": "https://durable-workflow.com/install.sh",
}


def download_commands(source, url):
    logical = source.replace("\\\n", " ")
    commands = [
        shlex.split(re.split(r"&&|;|\n", logical[match.start():], maxsplit=1)[0])
        for match in re.finditer(r"\bcurl\s+(?=-)", logical)
    ]
    return [arguments for arguments in commands if url in arguments]


def require_https_downloads(source, url):
    commands = download_commands(source, url)
    assert commands, "Expected an actual curl download command"
    for arguments in commands:
        for option in ("--proto", "--proto-redir"):
            assert option in arguments, "Missing HTTPS protocol restriction"
            position = arguments.index(option)
            assert arguments[position + 1] == "=https", "Download permits another protocol"


def require_binary_yaml(source):
    commands = re.findall(r"^\s*- run: (.+PyYAML==[^\n]+)", source, re.MULTILINE)
    assert commands, "Expected the action-policy YAML dependency installation"
    for command in commands:
        if command[0] in ("'", '"') and command[-1] == command[0]:
            command = command[1:-1]
        arguments = shlex.split(command)
        assert "--only-binary" in arguments, "YAML installation allows source builds"
        assert arguments[arguments.index("--only-binary") + 1] == ":all:", "YAML installation allows source builds"


class SourceSecurityBoundaryTests(unittest.TestCase):
    def test_every_reported_installer_restricts_initial_and_redirect_protocols(self):
        for path, url in DOWNLOADS.items():
            with self.subTest(path=path):
                require_https_downloads((ROOT / path).read_text(), url)

    def test_either_download_protocol_restriction_cannot_be_removed(self):
        for path, url in DOWNLOADS.items():
            source = (ROOT / path).read_text()
            for option in ("--proto", "--proto-redir"):
                with self.subTest(path=path, option=option):
                    arguments = download_commands(source, url)[0]
                    changed = list(arguments)
                    position = changed.index(option)
                    del changed[position:position + 2]
                    self.assertNotEqual(arguments, changed)
                    command = shlex.join(changed)
                    with self.assertRaisesRegex(AssertionError, "HTTPS protocol"):
                        require_https_downloads(command, url)

    def test_action_policy_yaml_installation_does_not_execute_source_builds(self):
        require_binary_yaml((ROOT / ".github/workflows/ci.yml").read_text())

    def test_binary_only_yaml_policy_cannot_be_removed(self):
        source = (ROOT / ".github/workflows/ci.yml").read_text()
        changed = source.replace("--only-binary :all:", "", 1)
        self.assertNotEqual(source, changed)
        with self.assertRaisesRegex(AssertionError, "source builds"):
            require_binary_yaml(changed)


if __name__ == "__main__":
    unittest.main()
