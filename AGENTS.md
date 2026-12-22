# Repository agent guidance

Follow the [Durable Workflow organization-wide agent guide](https://github.com/durable-workflow/.github/blob/main/AGENTS.md).
The instructions below are repository-specific additions.

This repository holds standard apps on popular stacks, one directory per app
under [`apps/`](apps/), named language first (`go-nethttp`, `rust-laravel`).
Each uses its language's Durable Workflow SDK against a Server and implements
the shared scenario in [`apps/README.md`](apps/README.md).

- `scripts/dev list` shows the apps. `scripts/dev <app>` starts the Server (or
  reuses one already answering at `DURABLE_WORKFLOW_SERVER_URL`) and runs the
  app. `scripts/dev test <app>` runs [`apps/e2e.py`](apps/e2e.py), the
  contract check, against it. Run it for every app you change.
- Write each app the way its framework's own documentation does. Keep the
  contract identical across apps; a contract change updates every app,
  `apps/README.md` and `apps/e2e.py` together.
- A new app gets an executable `bin/dev`, a row in `scripts/dev`, a README,
  `.github/workflows/app-<app>.yml` called from `ci.yml`, a gate entry in
  `ci.yml`, a forwarded port in `.devcontainer/devcontainer.json`, and a row in
  the root README's table.
- [`polyglot/qualified-artifact-tuple.json`](polyglot/qualified-artifact-tuple.json)
  pins the Server and CLI. When the Server changes, update its image in
  `.devcontainer/compose.yaml` too; `ci.yml` checks they match.
- [`scaffold/`](scaffold) holds what `dw scaffold` writes. Edit only the
  `handle()` functions there, and run `scripts/scaffold.py` after the tuple's
  CLI moves. CI generates the scripts again and compares them.
- In reader-facing text, list languages as Go, PHP, Python, Rust, TypeScript.
- The Codespace image (`.devcontainer/docker/Dockerfile`) already has every
  toolchain. Do not install operating-system packages, run `rustup` or rebuild
  toolchains during Codespace setup or recovery.
- The cross-SDK conformance experiments live in durable-workflow/.github
  `conformance/polyglot`, not here.
