#!/usr/bin/env python3
"""Generate the scripts in scaffold/ again with `dw scaffold`, and keep each handle().

    scripts/scaffold.py          write what the installed dw generates
    scripts/scaffold.py --check  change nothing; fail if a file differs

The scripts in scaffold/ are what `dw scaffold` writes, with only handle()
edited, so everything else in them must match the generated text exactly. CI
runs --check with the dw version in polyglot/qualified-artifact-tuple.json.
Set DW to use a dw that is not on PATH.
"""

import argparse
import difflib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TARGET = ROOT / "scaffold"
QUEUE = "orders-scaffold"
COMMANDS = (
    ("worker", "--kind=workflow", "--type=orders.approval"),
    ("worker", "--kind=activity", "--type=orders.reserve_inventory"),
    ("worker", "--kind=activity", "--type=orders.charge_payment"),
    ("worker", "--kind=activity", "--type=orders.release_inventory"),
    ("client", "--type=orders.approval"),
)
HANDLE = re.compile(r"^handle\(\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL)


def generate(dw, directory):
    """Run every command into directory and return {file name: (text, executable)}."""
    for command in COMMANDS:
        subprocess.run([dw, "scaffold", *command, "--lang=bash", f"--queue={QUEUE}", f"--out={directory}"],
                       check=True, stdout=subprocess.DEVNULL)
    return {path.name: (path.read_text(), os.access(path, os.X_OK))
            for path in sorted(pathlib.Path(directory).iterdir())}


def keep_handle(generated, committed):
    """The generated text with the committed handle(), where the file has one."""
    ours = HANDLE.findall(committed)
    if not HANDLE.search(generated):
        return generated
    if len(ours) != 1:
        raise SystemExit("scaffold: expected exactly one handle() in the committed script")
    return HANDLE.sub(lambda _: ours[0], generated, count=1)


def differences(files, target):
    """Print a diff for every committed file that isn't the generated one."""
    stale = []
    for name, (text, executable) in files.items():
        path = target / name
        committed = path.read_text() if path.exists() else ""
        expected = keep_handle(text, committed) if committed else text
        if committed != expected:
            stale.append(name)
            sys.stdout.writelines(difflib.unified_diff(
                committed.splitlines(keepends=True), expected.splitlines(keepends=True),
                f"scaffold/{name}", f"dw scaffold: {name}"))
        elif os.access(path, os.X_OK) != executable:
            stale.append(name)
            print(f"scaffold/{name}: the executable bit differs")
    stale += [path.name for path in sorted(target.glob("*.sh")) if path.name not in files]
    return stale


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check

    dw = os.environ.get("DW", "dw")
    pinned = json.loads((ROOT / "polyglot/qualified-artifact-tuple.json").read_text())["artifacts"]["cli"]
    version = subprocess.run([dw, "--version"], check=True, capture_output=True, text=True).stdout.split()[1]
    if version != pinned:
        raise SystemExit(f"scaffold: dw is {version}, but the tuple pins {pinned}")

    with tempfile.TemporaryDirectory() as directory:
        files = generate(dw, directory)
    if check:
        stale = differences(files, TARGET)
        if stale:
            raise SystemExit(f"scaffold: not what dw {version} generates: {', '.join(stale)}. Run scripts/scaffold.py.")
        print(f"scaffold/ is what dw {version} generates, apart from each handle().")
        return
    for name, (text, executable) in files.items():
        path = TARGET / name
        path.write_text(keep_handle(text, path.read_text()) if path.exists() else text)
        path.chmod(0o755 if executable else 0o644)
        print(f"Wrote scaffold/{name}")


if __name__ == "__main__":
    main()
