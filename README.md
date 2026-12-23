# Durable Workflow Sample App

[![Quality Gate](https://sonarcloud.io/api/project_badges/measure?project=durable-workflow_sample-app&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=durable-workflow_sample-app)
[![ci](https://github.com/durable-workflow/sample-app/actions/workflows/ci.yml/badge.svg)](https://github.com/durable-workflow/sample-app/actions/workflows/ci.yml)

The same small order app in Go, PHP, Python, Rust and TypeScript. An order reserves inventory, waits for
an approval, and charges a payment. The steps run as a workflow on a Durable Workflow Server, so an order
goes on after a crash.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/durable-workflow/sample-app?quickstart=1)

## The apps

Take the one in your language:

| Language | App | Framework | Port |
| --- | --- | --- | --- |
| Go | [`go-nethttp`](apps/go-nethttp) | none, only `net/http` | 8002 |
| PHP | [`php-laravel`](apps/php-laravel) | [Laravel](https://laravel.com) | 8003 |
| Python | [`python-django`](apps/python-django) | [Django](https://www.djangoproject.com) | 8004 |
| Rust | [`rust-axum`](apps/rust-axum) | [axum](https://github.com/tokio-rs/axum) | 8005 |
| TypeScript | [`typescript-fastify`](apps/typescript-fastify) | [Fastify](https://fastify.dev) | 8007 |

Do you use Laravel with Go or Rust? These two show the SDK's Laravel integration:

| Language | App | Framework | Port |
| --- | --- | --- | --- |
| Go | [`go-laravel`](apps/go-laravel) | [Laravel for Go](https://laravel.com/go) | 8001 |
| Rust | [`rust-laravel`](apps/rust-laravel) | [Laravel for Rust](https://laravel.com/rust) | 8006 |

[What all apps do](apps/README.md) describes the workflow and the HTTP endpoints.

## Run an app

A Codespace opens with every toolchain installed and the Server already
running. Elsewhere you need Docker and the app's toolchain; each app's
README lists it.

```bash
scripts/dev list              # the apps and their ports
scripts/dev python-django     # the Server, then the app and its worker
scripts/dev test rust-axum    # run the shared scenario against an app
scripts/dev down              # stop the Server (reset also deletes its data)
```

Open the app's port to place an order. The Server listens on
<http://localhost:8080>. The Codespace forwards all of these ports.

### Watch the workflows in Waterline

The Server also serves Waterline, the workflow UI, on
<http://localhost:8080/waterline/>. In a Codespace, open the forwarded port 8080
and add `/waterline/` to its address. Sign in with the Server token, which is
`dev-token` here. Choose "Read only for this session" to look around without
being able to change anything.

## A worker without an SDK

A worker can be written in any language that can speak HTTP.
[`scaffold/`](scaffold) runs the same order with bash, curl and jq, made with `dw scaffold`.

```bash
scripts/dev scaffold          # the Server, then the bash workers
scripts/dev test scaffold     # place four orders and check how they end
```

## Use your own Server

`scripts/dev` starts a Server with Docker Compose only when none answers at
`DURABLE_WORKFLOW_SERVER_URL`. Point the apps at yours:

```bash
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=...
export DURABLE_WORKFLOW_NAMESPACE=default
scripts/dev go-nethttp
```

## Versions

[`polyglot/qualified-artifact-tuple.json`](polyglot/qualified-artifact-tuple.json)
pins the Server image by digest and the `dw` CLI that `scripts/dev` and the
Codespace run. Each app's package file and lock file pin its SDK.

The Server keeps its data in a Docker volume. When the tuple moves to a Server
release with a schema change, run `scripts/dev reset` to start empty, or follow
that release's [schema-upgrade procedure](https://github.com/durable-workflow/server/blob/main/docs/native-crate.md#native-schema-upgrades).

## More

- [Durable Workflow documentation](https://durable-workflow.com/docs/introduction/)
- The Laravel 12 / Durable Workflow 1.x sample remains on the
  [`Laravel-12` branch](https://github.com/durable-workflow/sample-app/tree/Laravel-12).

## License

Durable Workflow Sample App is open source software licensed under the
[MIT license](LICENSE).
