#!/usr/bin/env bash
# Throwaway: run an app with the Server and the SDKs before their release.
#   unreleased.sh image            load the Server image of a CI run
#   unreleased.sh sdk <app>        point the app at its SDK's release branch
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
image_run=51770099030
go=fc810f5dff5eae0f0a9371fd066ef71c5e59509c
python=38a6d15b081f8b80310c136f7e9b9dcc2cc0a546
rust=2bed7631cd80fd9cfad828297d54f758be1b42dc
typescript=3dab56b60d72dd153e5916ef02809da43de22ea4
sdks="$RUNNER_TEMP/sdks"; mkdir -p "$sdks"

checkout() { # repository commit
  git init -q "$sdks/$1"
  git -C "$sdks/$1" fetch -q --depth 1 "https://github.com/durable-workflow/$1" "$2"
  git -C "$sdks/$1" checkout -q FETCH_HEAD
}

case "$1" in
  image)
    gh run download "$image_run" -R durable-workflow/server -n image -D "$RUNNER_TEMP/image"
    docker load -i "$RUNNER_TEMP/image/image.tar.gz" | sed -n 's/^Loaded image: //p' | head -1 | xargs -I{} docker tag {} server:ci
    echo SAMPLE_APP_SERVER_IMAGE=server:ci >> "$GITHUB_ENV" ;;
  sdk)
    cd -P "$root/apps/$2"
    case "$2" in
      go-nethttp|go-laravel)
        # From a checkout: a pseudo-version reads as 1.26.2, which the Server refuses.
        checkout sdk-go "$go"
        go mod edit -replace "go.durable-workflow.com/sdk=$sdks/sdk-go"
        [[ "$2" == go-nethttp ]] || go mod edit -replace "go.durable-workflow.com/sdk/integrations/laravel=$sdks/sdk-go/integrations/laravel"
        go mod tidy ;;
      php-laravel)
        composer require --no-interaction --no-progress -W \
          'durable-workflow/sdk:dev-main as 3.71.0' ;;
      python-django)
        checkout sdk-python "$python"
        python3 -m pip wheel --quiet --no-deps -w "$sdks/wheel" "$sdks/sdk-python"
        python3 -I - "$sdks"/wheel/*.whl <<'PY'
import hashlib, pathlib, re, sys
wheel = pathlib.Path(sys.argv[1])
file = pathlib.Path("requirements.txt")
text, count = re.subn(r"^durable-workflow==.*(?:\n    --hash=.*)+",
    f"durable-workflow @ file://{wheel} \\\n    --hash=sha256:{hashlib.sha256(wheel.read_bytes()).hexdigest()}",
    file.read_text(), flags=re.M)
assert count == 1
file.write_text(text)
PY
        ;;
      rust-axum|rust-laravel)
        checkout sdk-rust "$rust"
        printf '\n[patch.crates-io]\ndurable-workflow = { path = "%s" }\n' "$sdks/sdk-rust" >> Cargo.toml
        packages=(-p durable-workflow)
        if [[ "$2" == rust-laravel ]]; then
          printf 'durable-workflow-laravel = { path = "%s" }\n' "$sdks/sdk-rust/integrations/laravel" >> Cargo.toml
          packages+=(-p durable-workflow-laravel)
        fi
        cargo update "${packages[@]}" ;;
      typescript-fastify)
        checkout sdk-typescript "$typescript"
        (cd "$sdks/sdk-typescript" && npm ci --ignore-scripts --no-audit --no-fund && npm run build && npm pack --ignore-scripts --pack-destination "$sdks")
        npm install --ignore-scripts --no-audit --no-fund "$sdks"/durable-workflow-sdk-*.tgz ;;
    esac
    [[ "$2" == php-laravel ]] || git -C "$root" --no-pager diff -- "apps/$2" ":!*.lock" ":!*lock.json" ":!*.sum" ;;
esac
