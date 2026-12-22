#!/usr/bin/env python3
"""Report which SDKs, CLI and Server here are behind the current stable releases.

It compares them with https://durable-workflow.com/stable-releases.json. It reads
the version each app's lock file installs and the versions in
polyglot/qualified-artifact-tuple.json. Being behind is a report, not a failure:
the script fails only when it can't read a version. On GitHub Actions it also
writes a job summary and one warning for each outdated file.
"""

import json
import os
import pathlib
import re
import tomllib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASES = "https://durable-workflow.com/stable-releases.json"
TUPLE = "polyglot/qualified-artifact-tuple.json"


def pattern(expression):
    return lambda text: re.search(expression, text, re.MULTILINE).group(1)


def composer(text):
    return next(p["version"].removeprefix("v") for p in json.loads(text)["packages"] if p["name"] == "durable-workflow/sdk")


def cargo(text):
    return next(p["version"] for p in tomllib.loads(text)["package"] if p["name"] == "durable-workflow")


def npm(text):
    return json.loads(text)["packages"]["node_modules/@durable-workflow/sdk"]["version"]


GO = pattern(r"^(?:require)?\s*go\.durable-workflow\.com/sdk v(\S+)")
# lock file | the release it follows | how to read it
LOCKS = (
    ("apps/go-laravel/go.mod", "sdk-go", GO),
    ("apps/go-nethttp/go.mod", "sdk-go", GO),
    ("apps/php-laravel/composer.lock", "sdk-php", composer),
    ("apps/python-django/requirements.txt", "sdk-python", pattern(r"^durable-workflow==(\S+)")),
    ("apps/rust-axum/Cargo.lock", "sdk-rust", cargo),
    ("apps/rust-laravel/Cargo.lock", "sdk-rust", cargo),
    ("apps/typescript-fastify/package-lock.json", "sdk-typescript", npm),
)


def locked_versions(root=ROOT):
    """[(file, artifact, version)] for every app."""
    return [(path, artifact, read((root / path).read_text())) for path, artifact, read in LOCKS]


def tuple_versions(root=ROOT):
    """[(file, artifact, version)] for everything the tuple names."""
    return [(TUPLE, artifact, version)
            for artifact, version in json.loads((root / TUPLE).read_text())["artifacts"].items()]


def number(version):
    return tuple(int(part) for part in version.split("+")[0].split("."))


def compare(used, current):
    """[(file, artifact, version, current version, is behind)]"""
    return [(path, artifact, version, current[artifact], number(version) < number(current[artifact]))
            for path, artifact, version in used]


def table(rows):
    lines = ["| File | Artifact | Here | Current | |", "| --- | --- | --- | --- | --- |"]
    return "\n".join(lines + [f"| `{path}` | {artifact} | {version} | {latest} | {'behind' if behind else ''} |"
                              for path, artifact, version, latest, behind in rows])


def fetch_releases():
    # The site refuses urllib's default user agent.
    request = urllib.request.Request(RELEASES, headers={"User-Agent": "sample-app-current-versions"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def report(releases):
    rows = compare(tuple_versions() + locked_versions(), releases["artifacts"])
    behind = [row for row in rows if row[4]]
    text = f"{len(behind)} of {len(rows)} versions are behind the current release.\n\n{table(rows)}\n"
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(text)
    if os.environ.get("GITHUB_ACTIONS"):
        for path, artifact, version, latest, _ in behind:
            print(f"::warning file={path},title={artifact} is behind::{artifact} {version} is used here; {latest} is current.")


if __name__ == "__main__":
    report(fetch_releases())
