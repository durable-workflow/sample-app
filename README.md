# Durable Workflow Sample App

[![Quality Gate](https://sonarcloud.io/api/project_badges/measure?project=durable-workflow_sample-app&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=durable-workflow_sample-app)
[![Application tests](https://github.com/durable-workflow/sample-app/actions/workflows/ci.yml/badge.svg)](https://github.com/durable-workflow/sample-app/actions/workflows/ci.yml)
[![Embedded smoke](https://github.com/durable-workflow/sample-app/actions/workflows/smoke.yml/badge.svg)](https://github.com/durable-workflow/sample-app/actions/workflows/smoke.yml)
[![Polyglot smoke](https://github.com/durable-workflow/sample-app/actions/workflows/polyglot-validation.yml/badge.svg)](https://github.com/durable-workflow/sample-app/actions/workflows/polyglot-validation.yml)
[![Development image](https://github.com/durable-workflow/sample-app/actions/workflows/devcontainer-image.yml/badge.svg)](https://github.com/durable-workflow/sample-app/actions/workflows/devcontainer-image.yml)

Runnable examples for Durable Workflow 2.0. Start a PHP-authored workflow
that calls Python and Rust activities through a standalone Server, build a
workflow with any first-party SDK, or run the workflow engine inside Laravel.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/durable-workflow/sample-app?quickstart=1)

## Choose a path

| Path | Use it when | Command |
| --- | --- | --- |
| [Service mode](#service-mode) | PHP, Python, and Rust workers share a standalone Server | `scripts/polyglot.sh` |
| [SDK playground](#sdk-playground) | You want to author a small workflow and activity in one SDK | `scripts/playground go` (preview), `php`, `python`, or `rust` |
| [Existing Server](#php-against-an-existing-server) | You want to run a playground worker against your self-hosted Server | `scripts/playground php --runtime managed` |
| [Embedded Laravel](#embedded-laravel) | Laravel owns workflow execution and storage | `composer run dev` |

The Codespaces image already contains PHP, Composer, Python, Rust, Cargo,
Docker Compose, Node, Chromium, `dw`, and `rg`. Setup installs only this
repository's Composer and npm dependencies.

## Service mode

Run the featured `PolyglotWorkflow`:

```bash
scripts/polyglot.sh
```

The command starts a published Durable Workflow Server and three workers. A
PHP workflow sends an order calculation to a Python activity, then sends that
result to a Rust activity that produces a receipt. The final result identifies
all three runtimes and the artifact versions used for the run.

The PHP workflow is `polyglot.PolyglotWorkflow` in
[`polyglot/php_worker/worker.php`](polyglot/php_worker/worker.php), which also
registers the other PHP-authored polyglot workflow types. The Rust activities
and workflows live in [`polyglot/rust_worker`](polyglot/rust_worker).

The build scripts prepare the pinned public central source and verify it before
building. They use no credentials. For a manual Compose build, prepare it first:

```bash
scripts/prepare-apt-build-source.sh
```

The qualified tuple in
[`polyglot/qualified-artifact-tuple.json`](polyglot/qualified-artifact-tuple.json)
pins every published artifact the journeys use: the native Server image by
digest, Workflow, Waterline, the PHP/Python/Rust SDKs and the CLI.
`artifacts.workflow` selects
the embedded application's Composer package; the Composer lock must match it.
Native Server is one process that creates its schema and `default` namespace
and runs timers, schedules and activity timeouts itself, so the stacks start no
bootstrap job, queue worker, scheduler or Server Redis. Override the Server with
`SAMPLE_APP_SERVER_VERSION` or `SAMPLE_APP_SERVER_IMAGE`; only native 3.x images
are accepted.

Before reusing a database from an older Server, stop every Server process and
back up the database and external payload storage. Follow the selected release's
[3.51.0 release notes](https://github.com/durable-workflow/server/blob/3.51.0/docs/releases/3.51.0.md)
and the [native schema-upgrade procedure](https://github.com/durable-workflow/server/blob/3.51.0/docs/native-crate.md#native-schema-upgrades).
Run `schema-upgrade` before starting the new image when the schema changes.
Rolling back across a schema upgrade requires restoring the backup. For a clean
example install alongside the existing data, use a separate Compose project.

After updating an existing checkout, run `composer install` and then
`php artisan migrate` in the root app and in `microservice/` before starting
workers.

Native 3.50 requires every worker to prove its leases with the registration
token its registration returned. The tuple's SDKs send it, so restart workers on
those SDKs before the Server moves to 3.50. The sample apps' webhook routes
set `WORKFLOW_WEBHOOKS_AUTH_METHOD` to `none` for local use. Workflow 2.51.0 no
longer defaults to that, so choose `token` or `signature` anywhere the routes
are reachable by others.

When upgrading an existing task queue, stop its older workers and restart with
the tuple's SDKs. The selected Server settles open activities and timers when
a run closes; replay requires the matching SDK support. See the
[run-close behavior notes](https://github.com/durable-workflow/server/blob/3.9.1/docs/releases/3.9.1.md#a-runs-own-close-settles-its-open-activities-and-timers).

On Native 3.3, stop every older PHP worker that can consume a task queue, including standby and autoscaling workers, before starting any SDK 3.11 worker on it. Once an anchored condition wait exists, keep that queue on SDK 3.11 or newer. See the [PHP SDK upgrade guide](https://github.com/durable-workflow/sdk-php/blob/3.11.0/docs/portal/operate/upgrading.md).

Upgrade Python workers sharing a task queue together. Once v2 condition waits
are recorded, keep every worker on SDK 2.14.1 or newer. Older versions cannot
replay those waits. See the [Python SDK compatibility notes](https://github.com/durable-workflow/sdk-python/blob/2.14.1/CHANGELOG.md)
for the remaining limits on legacy histories and predicate identity.

Rust SDK 5.11.0 preserves the original deadline of standalone condition waits
after signals that leave the predicate false. Once a history records a reopened
wait with a shorter timeout, keep that run on fixed workers. SDK 4.11.1 and
earlier refuse that history. See the [Rust SDK compatibility notes](https://github.com/durable-workflow/sdk-rust/blob/4.11.2/CHANGELOG.md).

Workflow 2.20.3 can expose older pending stream messages that earlier workers
left hidden. Receives on a stream kept in a workflow property now record at the
current step. Earlier versions can replay these new histories differently after
a rollback. See the [Workflow compatibility notes](https://github.com/durable-workflow/workflow/blob/2.20.3/CHANGELOG.md),
including the remaining query-handler limitation [#1024](https://github.com/durable-workflow/workflow/issues/1024).

### Conversation on a PHP service-mode worker

`App\Workflows\ServiceMode\Conversation\ConversationWorkflow` is the
[embedded conversation](#example-index) written for the PHP SDK's Laravel
bridge. It has the same turns, approval rule and continue-as-new, and the same
durations, written as strings:

- the conversation ends after `'1 hour'` without a message;
- a proposal nobody decides within `'5 minutes'` changes nothing;
- each activity has a `'30 seconds'` start-to-close timeout.

The SDK records each string as whole seconds, so `'5 minutes'` and `300`
produce the same history. Point the application at a Server, then run a worker
and the scripted conversation in two terminals:

```bash
export DURABLE_WORKFLOW_RUNTIME_URL=http://localhost:8080

DURABLE_WORKFLOW_PROCESS_ROLE=worker DURABLE_WORKFLOW_PROCESS_TOKEN='<worker credential>' \
  php artisan durable-workflow:worker

DURABLE_WORKFLOW_PROCESS_ROLE=client DURABLE_WORKFLOW_PROCESS_TOKEN='<client credential>' \
  php artisan app:service-mode-conversation --turns-per-run=2 \
    --message='Hello there' --message='Please refund my order' --message='Thanks'
```

Both processes use the application database for reply records, so run
`php artisan migrate` first. Without `--message` the command is interactive.

### Published child cancellation experiment

The full child experiment runs PHP, Python and Rust workers and cancellation
clients against the published tuple. It covers all nine parent/child directions for
completion, failure, cold recovery and cooperative cancellation through legacy
and operator access. (Native Server 3.x refuses the
auth-disabled driver in release images, so the PHP-era anonymous batch is not
run.) Waterline connects
to that real Server and renders each original parent/child cancellation cascade.
Browser checks compare the actual API response with the recorded identities,
requester, deadline, delivery and cleanup outcomes on desktop and mobile.

With Docker Compose and Node 24 available:

```bash
npm ci
npx playwright install --with-deps chromium
while IFS='=' read -r name value; do export "$name=$value"; done < <(scripts/resolve-current-artifacts.sh)
SDK_CHILDREN_RESULT_DIR=./child-results scripts/sdk-children.sh
```

The command uses an isolated Compose project and removes its containers, data
and task-built images on exit. The result directory retains original histories,
request receipts, browser HTTP responses, DOM text and screenshots. Waterline
binds an ephemeral loopback port and has its own disposable database.

The isolated `sample-app-polyglot-demo` Compose project remains available for
inspection. Stop it with:

```bash
scripts/polyglot.sh down
```

See [polyglot/README.md](polyglot/README.md) for the worker layout and the
larger directional runtime matrix.

## SDK playground

Use the same interface for each first-party SDK:

```bash
scripts/playground go
scripts/playground php
scripts/playground python
scripts/playground rust
```

Each command creates editable source under `.playground/<language>`, starts an
isolated local Server and Waterline, waits for the worker registration, starts
the workflow, verifies its result and history, and prints the matching
Waterline run URL. Existing authored files are preserved.

The Rust command first builds your worker and client with the committed lock
and at most two Cargo jobs. Preparation has a five-minute limit and reports
build errors separately; the worker then has its own 60-second registration
window. This also applies when you connect to an existing Server.

The Go preview uses `go.durable-workflow.com/sdk@v0.32.0` and requires Go 1.26
or newer. The runner builds the caller-owned worker and client from their
checked-in module checksums, uses the same isolated Server and Waterline
as the other SDKs, and records the Go module version in the run evidence.

The generated workflow and activity are yours to edit. `.playground/` and the
default evidence files are ignored by Git; the evidence is a run report, not
application source. To keep authored code in your project, choose a directory
with `--source`, review the generated files, and commit only your source, not
credentials or run reports. Existing files are preserved on subsequent runs.

Create a caller-owned project elsewhere with `--source`:

```bash
scripts/playground rust --source "$HOME/my-durable-rust-worker"
```

Inspect the effective contract without starting anything:

```bash
scripts/playground doctor
scripts/playground rust --print-contract
```

`doctor` checks the toolchains and Docker access. `--print-contract` prints
the JSON contract that the same journey would use and exits. It shows the
workflow type, activity type, task queue, input, expected result, worker
command, and start command. It probes no tools, reads no credentials, starts
no services, and writes no files. It accepts the same `--source`, `--runtime`,
`--runtime-url`, `--namespace`, and `--task-queue` selections as a run, and it
rejects `--evidence` because inspection writes no run report. A local run
replaces `{run_suffix}` in the printed task queue with a fresh value.

Remove one playground's containers and state with:

```bash
scripts/playground down rust
```

### Existing Server

#### PHP against an existing Server

Run the same project against an existing Server. Pass its base URL and namespace, with separate worker and client credentials as needed.

```bash
export DURABLE_WORKFLOW_WORKER_TOKEN='<worker credential>'
export DURABLE_WORKFLOW_CLIENT_TOKEN='<client credential>'

scripts/playground php \
  --runtime managed \
  --runtime-url 'https://runtime.example/namespaces/example' \
  --namespace 'example' \
  --task-queue 'my-php-worker'
```

The worker receives only the worker credential, and the client receives only
the client credential. The runner prints the workflow type, activity type,
task queue, worker command, start command, and expected result before it runs.
Expect `Worker ready: target=managed`, followed by `Completed php workflow`
and the result containing `workflow_runtime: php` and `activity_runtime: php`.
Use `python` or `rust` in place of `php` for the other SDKs.

This PHP path uses the Laravel bridge in service mode. Laravel provides
configuration, dependency injection, PSR logging, and the SDK test fake. The
SDK worker polls the configured Server. The generated `bootstrap.php` and
activity use Laravel. The core PHP SDK also supports framework-free processes.
For those, use `scripts/playground scaffold php --standalone --source <dir>`
to inspect the installed SDK's own worker/client examples.

## Embedded Laravel

Start Laravel's web server, queue worker, logs, and Vite process:

```bash
composer run dev
```

In a second terminal, start the example workflow:

```bash
php artisan app:workflow
```

Open `/waterline` on the forwarded application URL to inspect the run. Run the
Laravel workflow and activity tests with:

```bash
php artisan test
```

The embedded examples live under [app/Workflows](app/Workflows), with focused
tests under [tests/Feature/Workflows](tests/Feature/Workflows).

## Example index

| Example | What it demonstrates |
| --- | --- |
| `SimpleWorkflow` | Minimal embedded workflow and activity |
| `AccountOnboardingWorkflow` | Signals, timers, and external interaction |
| `BatchProcessingWorkflow` | Bounded concurrency and fan-out |
| `DataPipelineWorkflow` | Multi-step activity orchestration |
| `DeployWorkflow` | Child workflows and deployment stages |
| `SagaWorkflow` | Compensation after a failed step |
| `SubscriptionWorkflow` | Long-running lifecycle and cancellation |
| `SandboxAgentWorkflow` | Durable sandbox provisioning, snapshots, recovery, and cleanup |
| `polyglot.PolyglotWorkflow` ([`polyglot/php_worker/worker.php`](polyglot/php_worker/worker.php)) | Service-mode PHP workflow with Python and Rust activities |
| `ConversationWorkflow` (`php artisan app:conversation`) | Long-lived conversation: ordered signal input, fake model activity, human approval, status query, continue-as-new, and recovery after a lost worker |
| Service-mode `ConversationWorkflow` (`php artisan app:service-mode-conversation`) | The same conversation on a PHP SDK worker, with `'1 hour'` and `'5 minutes'` written as friendly durations |

## Repository map

| Path | Purpose |
| --- | --- |
| `app/Workflows/` | Embedded Laravel examples |
| `polyglot/` | Service-mode workers and Compose topology |
| `playground/` | Go, PHP, Python, and Rust authoring templates |
| `scripts/polyglot.sh` | Featured PHP to Python to Rust run |
| `scripts/playground` | Symmetric SDK authoring runner |
| `.devcontainer/` | Prepared Codespaces development image |

## Local development

Codespaces is the shortest path. For an existing PHP 8.4, Node, Docker, and
Docker Compose environment:

```bash
cp .env.example .env
composer install
npm install
php artisan key:generate
scripts/prepare-apt-build-source.sh
docker compose up -d
php artisan migrate
composer run dev
```

Run the focused checks with:

```bash
php artisan test
npm test
npm run build
```

## Documentation

- [Durable Workflow documentation](https://durable-workflow.com/docs/2.0/)
- [PHP SDK](https://php.durable-workflow.com/)
- [Python SDK](https://python.durable-workflow.com/)
- [Rust SDK](https://rust.durable-workflow.com/)

The Laravel 12 / Durable Workflow 1.x sample remains available on the
[`Laravel-12` branch](https://github.com/durable-workflow/sample-app/tree/Laravel-12).

## License

Durable Workflow Sample App is open source software licensed under the
[MIT license](LICENSE).
