# Polyglot

The cross-SDK conformance experiments that lived here moved to
[`durable-workflow/.github` `conformance/polyglot`](https://github.com/durable-workflow/.github/tree/main/conformance/polyglot).
That includes the featured `PolyglotWorkflow` run (`scripts/polyglot.sh`), the
`scripts/sdk-*.sh` experiments, their workers, Compose files and workflows.

This directory keeps two files the Sample App still uses:

| Path | Purpose |
| --- | --- |
| `qualified-artifact-tuple.json` | Published artifact versions for `scripts/dev`, `apps/`, the playground and the development image |
| `service_mode/python_worker.py` | Python activity worker for the embedded app's `php artisan app:service-mode` quickstart |

The conformance experiments keep their own copy of the tuple. Update both after
a release.
