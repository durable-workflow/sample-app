#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tuple_file="${DURABLE_WORKFLOW_ARTIFACT_TUPLE_FILE:-${repo_root}/polyglot/qualified-artifact-tuple.json}"

if [[ $# -ne 0 ]]; then
  printf 'resolve-current-artifacts: this command does not accept arguments\n' >&2
  exit 1
fi

if [[ ! -f "$tuple_file" ]]; then
  printf 'resolve-current-artifacts: artifact tuple not found: %s\n' "$tuple_file" >&2
  exit 1
fi

if ! command -v node >/dev/null 2>&1; then
  printf 'resolve-current-artifacts: node is required to read %s\n' "$tuple_file" >&2
  exit 1
fi

parse_tuple() {
  node - "$tuple_file" <<'NODE'
const fs = require('node:fs');
const path = process.argv[2];
const expectedSchema = 'durable-workflow.sample-app.polyglot-qualified-artifact-tuple';
const stableV2 = ['2', '2.x'];
const versionPolicy = {
  server: ['3', 'native 3.x'],
  cli: stableV2,
  'sdk-go': ['1', '1.x'],
  'sdk-php': ['[23]', '2.x or 3.x'],
  'sdk-python': stableV2,
  'sdk-rust': ['[23456]', '2.x, 3.x, 4.x, 5.x or 6.x'],
  workflow: stableV2,
  waterline: stableV2,
};
const stableSuffix = String.raw`\.[0-9]+\.[0-9]+(\+[0-9A-Za-z.-]+)?$`;

let tuple;
try {
  tuple = JSON.parse(fs.readFileSync(path, 'utf8'));
} catch (error) {
  throw new Error(`${path} is not valid JSON: ${error.message}`);
}

if (tuple?.schema !== expectedSchema || tuple?.schemaVersion !== 1) {
  throw new Error(`${path} is not a supported Sample App artifact tuple`);
}

const artifacts = tuple.artifacts;
if (!artifacts || typeof artifacts !== 'object' || Array.isArray(artifacts)) {
  throw new Error(`${path} does not contain an artifacts object`);
}

const unknown = Object.keys(artifacts).filter(key => !Object.hasOwn(versionPolicy, key));
if (unknown.length > 0) {
  throw new Error(`${path} contains unknown artifacts: ${unknown.sort().join(', ')}`);
}

for (const [key, [major, label]] of Object.entries(versionPolicy)) {
  const version = artifacts[key];
  const pattern = `^${major}${stableSuffix}`;
  if (typeof version !== 'string' || new RegExp(pattern).exec(version)?.[0] !== version) {
    throw new Error(`${path} artifact ${key} must be a stable ${label} version`);
  }
  process.stdout.write(`${key}=${version}=${pattern}=${label}\n`);
}

// Native Server 3.x is one Rust process with no embedded Workflow package, so
// the PHP-era serverComponents declaration no longer describes the image.
if (tuple.serverComponents !== undefined) {
  throw new Error(`${path} serverComponents describes the PHP Server image; native 3.x has none`);
}
const image = tuple.serverImage;
if (image !== undefined) {
  const escaped = artifacts.server.replace(/[.+]/g, '\\$&');
  const pinned = new RegExp(`^[a-z0-9][a-z0-9./-]*/server:${escaped}@sha256:[0-9a-f]{64}$`);
  if (typeof image !== 'string' || pinned.exec(image)?.[0] !== image) {
    throw new Error(`${path} serverImage must pin the ${artifacts.server} Server tag by digest`);
  }
}
process.stdout.write(`server-image=${image ?? `durableworkflow/server:${artifacts.server}`}\n`);
NODE
}

# Reuse the tuple parser's version policies for shell overrides.
declare -A tuple=() version_patterns=() version_labels=()
tuple_entries="$(parse_tuple)"
while IFS='=' read -r artifact version pattern label; do
  tuple["$artifact"]="$version"
  version_patterns["$artifact"]="$pattern"
  version_labels["$artifact"]="$label"
done <<< "$tuple_entries"

stable_version() {
  local artifact="$1"
  local name="$2"
  local value="$3"

  if [[ ! "$value" =~ ${version_patterns[$artifact]} ]]; then
    printf 'resolve-current-artifacts: %s must be a stable %s version; received %s\n' \
      "$name" "${version_labels[$artifact]}" "$value" >&2
    exit 1
  fi

  printf '%s\n' "$value"
}

version_from_pin() {
  local pin="$1"
  if [[ "$pin" =~ ([0-9]+\.[0-9]+\.[0-9]+(\+[0-9A-Za-z.-]+)?) ]]; then
    printf '%s\n' "${BASH_REMATCH[1]}"
  fi
}

emit() {
  local name="$1"
  local value="$2"

  if [[ -z "$value" || "$value" == *$'\n'* || "$value" == *$'\r'* ]]; then
    printf 'resolve-current-artifacts: invalid value for %s\n' "$name" >&2
    exit 1
  fi

  printf '%s=%s\n' "$name" "$value"
}

server_version="${SAMPLE_APP_SERVER_VERSION:-${tuple[server]}}"
if [[ -n "${SAMPLE_APP_SERVER_VERSION:-}" ]]; then
  default_server_image="durableworkflow/server:${server_version}"
else
  # The tuple pins the qualified multi-architecture image index by digest.
  default_server_image="${tuple[server-image]}"
fi
# CI sets SAMPLE_APP_SERVER_REPOSITORY=ghcr.io/durable-workflow/server so it
# pulls the same tag and digest from GHCR; readers keep the Docker Hub default.
if [[ -n "${SAMPLE_APP_SERVER_REPOSITORY:-}" ]]; then
  if [[ ! "$SAMPLE_APP_SERVER_REPOSITORY" =~ ^[a-z0-9][a-z0-9./-]*/server$ ]]; then
    printf 'resolve-current-artifacts: SAMPLE_APP_SERVER_REPOSITORY must name a server image repository; received %s\n' \
      "$SAMPLE_APP_SERVER_REPOSITORY" >&2
    exit 1
  fi
  default_server_image="${SAMPLE_APP_SERVER_REPOSITORY}${default_server_image#"${default_server_image%%:*}"}"
fi
server_image="${SAMPLE_APP_SERVER_IMAGE:-$default_server_image}"
if [[ -z "${SAMPLE_APP_SERVER_VERSION:-}" ]]; then
  detected_server_version="$(version_from_pin "$server_image")"
  server_version="${detected_server_version:-$server_version}"
fi
server_version="$(stable_version server DURABLE_SERVER_VERSION "$server_version")"

cli_pin="${SAMPLE_APP_CLI_PIN:-}"
cli_version="${SAMPLE_APP_CLI_VERSION:-}"
if [[ -z "$cli_version" && -n "$cli_pin" ]]; then
  cli_version="$(version_from_pin "$cli_pin")"
fi
cli_version="$(stable_version cli DURABLE_WORKFLOW_CLI_VERSION "${cli_version:-${tuple[cli]}}")"
cli_pin="${cli_pin:-dw==${cli_version}}"

php_pin="${SAMPLE_APP_PHP_SDK_PIN:-}"
php_version="${SAMPLE_APP_PHP_SDK_VERSION:-}"
if [[ -z "$php_version" && -n "$php_pin" ]]; then
  php_version="$(version_from_pin "$php_pin")"
fi
php_version="$(stable_version sdk-php DURABLE_WORKFLOW_PHP_SDK_VERSION "${php_version:-${tuple[sdk-php]}}")"
php_pin="${php_pin:-durable-workflow/sdk:${php_version}}"

go_version="$(stable_version sdk-go SAMPLE_APP_GO_SDK_VERSION \
  "${SAMPLE_APP_GO_SDK_VERSION:-${tuple[sdk-go]}}")"
python_version="$(stable_version sdk-python SAMPLE_APP_PYTHON_SDK_VERSION \
  "${SAMPLE_APP_PYTHON_SDK_VERSION:-${tuple[sdk-python]}}")"
rust_version="$(stable_version sdk-rust SAMPLE_APP_RUST_SDK_VERSION \
  "${SAMPLE_APP_RUST_SDK_VERSION:-${tuple[sdk-rust]}}")"

workflow_pin="${SAMPLE_APP_WORKFLOW_PIN:-}"
workflow_version="${SAMPLE_APP_WORKFLOW_VERSION:-}"
if [[ -z "$workflow_version" && -n "$workflow_pin" ]]; then
  workflow_version="$(version_from_pin "$workflow_pin")"
fi
workflow_version="$(stable_version workflow DURABLE_WORKFLOW_WORKFLOW_VERSION \
  "${workflow_version:-${tuple[workflow]}}")"
workflow_pin="${workflow_pin:-durable-workflow/workflow:${workflow_version}}"

waterline_pin="${SAMPLE_APP_WATERLINE_PIN:-}"
waterline_version="${SAMPLE_APP_WATERLINE_VERSION:-}"
if [[ -z "$waterline_version" && -n "$waterline_pin" ]]; then
  waterline_version="$(version_from_pin "$waterline_pin")"
fi
waterline_version="$(stable_version waterline DURABLE_WORKFLOW_WATERLINE_VERSION \
  "${waterline_version:-${tuple[waterline]}}")"
waterline_pin="${waterline_pin:-durable-workflow/waterline:${waterline_version}}"

emit DURABLE_SERVER_IMAGE "$server_image"
emit DURABLE_SERVER_VERSION "$server_version"
emit DURABLE_WORKFLOW_CLI_VERSION "$cli_version"
emit DURABLE_WORKFLOW_CLI_PIN "$cli_pin"
emit DURABLE_WORKFLOW_GO_SDK_VERSION "$go_version"
emit DURABLE_WORKFLOW_PHP_SDK_VERSION "$php_version"
emit DURABLE_WORKFLOW_PHP_SDK_PIN "$php_pin"
emit DURABLE_WORKFLOW_PYTHON_SDK_VERSION "$python_version"
emit DURABLE_WORKFLOW_RUST_SDK_VERSION "$rust_version"
emit DURABLE_WORKFLOW_WORKFLOW_VERSION "$workflow_version"
emit DURABLE_WORKFLOW_WORKFLOW_PIN "$workflow_pin"
emit DURABLE_WORKFLOW_WATERLINE_VERSION "$waterline_version"
emit DURABLE_WORKFLOW_WATERLINE_PIN "$waterline_pin"
