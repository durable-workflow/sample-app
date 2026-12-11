# Contributing

Thanks for considering a contribution to the Durable Workflow Sample App. It
holds standard apps on popular stacks that run their workflows on a Durable
Workflow Server, one per directory under [`apps/`](apps/).

## Changing an app

Write the change the way the app's framework would, then run the shared
scenario against it:

```bash
scripts/dev test <app>
```

Every app implements the same contract, described in
[`apps/README.md`](apps/README.md) and checked by [`apps/e2e.py`](apps/e2e.py).
A change to the contract updates every app in the same pull request.

## Adding an app

Open an issue first with the stack you want to add and why readers need it,
so nobody builds an app that duplicates another. A new app needs:

- a directory `apps/<language>-<framework>/` with an executable `bin/dev` and
  a README;
- a row in `scripts/dev` with the next free port;
- `.github/workflows/app-<app>.yml`, called from `ci.yml` and required by its
  `Target branch qualification` job;
- a forwarded, labelled port in `.devcontainer/devcontainer.json`, and any
  missing toolchain in the Codespace image;
- a row in the root [README](README.md)'s table.

## Bugs

Bugs in the workflow engine, the Server or an SDK belong in that repository:
[`workflow`](https://github.com/durable-workflow/workflow/issues/new/choose),
[`server`](https://github.com/durable-workflow/server/issues/new/choose), or
the SDK's own. The [issue chooser](.github/ISSUE_TEMPLATE/config.yml) routes
them. A bug in one of these apps belongs here.

## Public-boundary discipline

This is a public repository. Do not add private tracker names,
workspace-only absolute paths, or loop/lane metadata to files or new
commit metadata. `scripts/check-public-boundary.sh` runs before every
push, and the same scan runs in CI on pull requests.
