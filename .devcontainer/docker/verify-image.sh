#!/usr/bin/env bash
# Checks that the development image has every toolchain the apps in apps/ need.

set -euo pipefail

[[ "$(php -r 'echo PHP_MAJOR_VERSION.".".PHP_MINOR_VERSION;')" == "8.4" ]]
php /usr/local/share/sample-app/verify-php-trust.php "$(command -v composer)"
node /usr/local/share/sample-app/verify-node-trust.mjs
python -c 'import sys; assert sys.version_info >= (3, 10)'
# Apps create their own virtual environments, which must start from patched pip.
python_probe_dir="$(mktemp -d)"
if ! python -m venv "$python_probe_dir" \
    || ! "$python_probe_dir/bin/python" /usr/local/share/sample-app/verify-python-trust.py --pip-only; then
    rm -rf "$python_probe_dir"
    echo 'Fresh Python virtual environment failed qualification.' >&2
    exit 1
fi
rm -rf "$python_probe_dir"
[[ "$(rustc --version | awk '{print $2}')" == "1.99.1" ]]
[[ "$(cargo --version | awk '{print $2}')" == "1.99.1" ]]
[[ "$(go env GOVERSION)" == "go1.27.5" ]]
[[ "$(docker --version | sed -E 's/^Docker version ([^,]+),.*/\1/')" == "29.9.3" ]]
compose_version="$(docker compose version --short)"
[[ "${compose_version#v}" == "5.8.1+sample.1" ]]
[[ "$(npm --version)" == "12.2.1+sample.1" ]]
[[ "$(gosu --version)" == '1.20 (go1.27.5 on linux/'* ]]
[[ "$(laravel --version)" == *0.5.2* ]]
[[ "$(jq --version)" == "jq-1.8.2" ]]
cli_version="${DURABLE_WORKFLOW_CLI_VERSION:-$(php -r '$tuple = json_decode(file_get_contents("/usr/local/share/sample-app/qualified-artifact-tuple.json"), true, flags: JSON_THROW_ON_ERROR); echo $tuple["artifacts"]["cli"];')}"
[[ -n "$cli_version" ]]
[[ "$(dw --version | awk '$1 == "dw" { print $2 }')" == "$cli_version" ]]

for extension in bcmath curl intl mbstring pcntl pdo_sqlite zip; do
    php --ri "$extension" >/dev/null
done

for executable in cargo cc composer curl docker dw git go jq laravel make node npm npx pkg-config python python3 rg rustc sg sqlite3 ssh sshd wait-for-devcontainer-identity; do
    command -v "$executable" >/dev/null
done

rust_probe_dir="$(mktemp -d)"
printf 'fn main() { println!("rust-ok"); }\n' > "${rust_probe_dir}/main.rs"
rustc "${rust_probe_dir}/main.rs" -o "${rust_probe_dir}/rust-probe"
[[ "$("${rust_probe_dir}/rust-probe")" == "rust-ok" ]]
rm -rf "$rust_probe_dir"

verify-prepared-permissions \
    /home/dev/.cargo \
    /home/dev/.composer \
    /home/dev/go

case "${DEVCONTAINER_SSH_HOST_KEY_STATE:-present}" in
    absent)
        if compgen -G '/etc/ssh/ssh_host_*_key' >/dev/null; then
            echo 'The published image must not contain shared SSH host private keys.' >&2
            exit 1
        fi
        ;;
    present)
        compgen -G '/etc/ssh/ssh_host_*_key' >/dev/null
        ;;
    *)
        echo "Unknown SSH host key verification state: ${DEVCONTAINER_SSH_HOST_KEY_STATE}" >&2
        exit 2
        ;;
esac
