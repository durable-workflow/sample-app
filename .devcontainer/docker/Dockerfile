FROM node:22.23.4-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da AS node

FROM composer:2.11.0@sha256:278dfc7bd35169965d03f87194816f43bf4e6b6ea61707c2114e52ad12fe24ce AS composer

FROM php:8.4.28-cli-bookworm@sha256:85da896b3eeb8bcd83fe612e51a529b7d5983a1fab92ef5f63c7ac6e2842fc46 AS brotli-build

COPY .central-apt-source/docker/apt/require-fixed-bookworm-apt.sh /usr/local/share/sample-app/require-fixed-bookworm-apt.sh
COPY --from=composer /usr/bin/composer /usr/local/bin/composer
COPY .devcontainer/docker/verify-php-trust.php /usr/local/share/sample-app/verify-php-trust.php
COPY docker/brotli/version docker/brotli/install-vendor.sh docker/brotli/verify-runtime.php docker/brotli/verify-system-brotli.c /usr/src/brotli-inputs/
RUN /bin/sh /usr/local/share/sample-app/require-fixed-bookworm-apt.sh \
    && php /usr/local/share/sample-app/verify-php-trust.php /usr/local/bin/composer \
    && sh /usr/src/brotli-inputs/install-vendor.sh /usr/src/brotli-inputs gcc libc6-dev \
    && mkdir -p /out \
    && cc -O2 /usr/src/brotli-inputs/verify-system-brotli.c -lbrotlidec -lbrotlienc -ldl -o /out/verify-system-brotli \
    && /out/verify-system-brotli \
    && cp /usr/src/brotli-inputs/version /usr/src/brotli-inputs/install-vendor.sh /usr/src/brotli-inputs/verify-runtime.php /out/

FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS go-tools

ENV CGO_ENABLED=0 GOTOOLCHAIN=local
COPY docker/go-tools/compose-go-net.patch /tmp/compose-go-net.patch
COPY docker/go-tools/docker-cli-go-net.patch /tmp/docker-cli-go-net.patch
RUN set -eux; \
    curl --fail --location --proto '=https' \
        https://codeload.github.com/tianon/gosu/tar.gz/29b939aa5bd4dc588af765b8248f6e39150d2565 -o /tmp/gosu.tar.gz; \
    echo '2b70da8a5480fafedc16bb1fc91b572f064d03df736cbd91a616af2f1b66ab51  /tmp/gosu.tar.gz' | sha256sum --check -; \
    mkdir -p /usr/src/gosu /out; \
    tar --extract --gzip --file=/tmp/gosu.tar.gz --strip-components=1 --directory=/usr/src/gosu; \
    cd /usr/src/gosu; \
    go build -mod=readonly -trimpath -ldflags='-d -w' -buildvcs=false -o /out/gosu .; \
    go mod verify; \
    go version -m /out/gosu; \
    /out/gosu --version; \
    /out/gosu nobody id; \
    curl --fail --location --proto '=https' \
        https://codeload.github.com/docker/compose/tar.gz/60046ef6022f64924562cb01806aaee0353ea5a1 -o /tmp/compose.tar.gz; \
    echo '186a0cd4ba95a5a9b98f4768d86d3ea29b9e8d96ec09df0eec50f4bf6be8deaf  /tmp/compose.tar.gz' | sha256sum --check -; \
    mkdir -p /usr/src/compose; \
    tar --extract --gzip --file=/tmp/compose.tar.gz --strip-components=1 --directory=/usr/src/compose; \
    cd /usr/src/compose; \
    git apply --unidiff-zero --check /tmp/compose-go-net.patch; \
    git apply --unidiff-zero /tmp/compose-go-net.patch; \
    go build -mod=readonly -trimpath \
        -ldflags='-s -w -X github.com/docker/compose/v5/internal.Version=5.8.1+sample.1' \
        -buildvcs=false -o /out/docker-compose ./cmd; \
    go mod verify; \
    go version -m /out/docker-compose; \
    /out/docker-compose version; \
    curl --fail --location --proto '=https' \
        https://codeload.github.com/docker/cli/tar.gz/5457199aa57c45e990c59c89cab5f02b817238d7 -o /tmp/docker-cli.tar.gz; \
    echo '36d502ba53623c50c51fe44f916aeff4c4051b1132aabde2e8982895d0361651  /tmp/docker-cli.tar.gz' | sha256sum --check -; \
    mkdir -p /usr/src/docker-cli; \
    tar --extract --gzip --file=/tmp/docker-cli.tar.gz --strip-components=1 --directory=/usr/src/docker-cli; \
    cd /usr/src/docker-cli; \
    cp vendor.mod go.mod; \
    cp vendor.sum go.sum; \
    rm -rf vendor; \
    git apply --unidiff-zero --check /tmp/docker-cli-go-net.patch; \
    git apply --unidiff-zero /tmp/docker-cli-go-net.patch; \
    go build -mod=readonly -trimpath \
        -ldflags='-s -w -X github.com/docker/cli/cli/version.Version=29.9.3 -X github.com/docker/cli/cli/version.GitCommit=5457199' \
        -buildvcs=false -o /out/docker ./cmd/docker; \
    go mod verify; \
    go version -m /out/docker; \
    /out/docker --version

FROM rust:1.99.1-slim-bookworm@sha256:24707e70a4f1e23d9a7b25202ec43126d28a52294b96aad5c670df1fd1f1d400 AS rust

RUN set -eux; \
    rm -rf /usr/local/rustup/downloads /usr/local/rustup/tmp; \
    find /usr/local/rustup/toolchains -type d \
        \( -path '*/share/doc' -o -path '*/share/man' \) \
        -prune -exec rm -rf '{}' +; \
    rustc --version; \
    cargo --version

FROM php:8.4.28-cli-bookworm@sha256:85da896b3eeb8bcd83fe612e51a529b7d5983a1fab92ef5f63c7ac6e2842fc46

COPY .central-apt-source/docker/apt/require-fixed-bookworm-apt.sh /usr/local/share/sample-app/require-fixed-bookworm-apt.sh
COPY --from=brotli-build /out /usr/local/share/sample-app/brotli
RUN /bin/sh /usr/local/share/sample-app/require-fixed-bookworm-apt.sh \
    && sh /usr/local/share/sample-app/brotli/install-vendor.sh /usr/local/share/sample-app/brotli \
    && php /usr/local/share/sample-app/brotli/verify-runtime.php \
    && rm -rf /var/lib/apt/lists/*


ARG VCS_REF=unknown
ARG DURABLE_WORKFLOW_CLI_VERSION

LABEL org.opencontainers.image.title="Durable Workflow Sample App development container" \
    org.opencontainers.image.description="Go, PHP, Python, Rust, Node, Docker and dw environment for the Durable Workflow Sample App's apps" \
    org.opencontainers.image.source="https://github.com/durable-workflow/sample-app" \
    org.opencontainers.image.revision="${VCS_REF}" \
    org.opencontainers.image.licenses="MIT"

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC \
    RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/home/dev/.cargo \
    CARGO_INCREMENTAL=0 \
    CARGO_PROFILE_DEV_DEBUG=0 \
    GOTOOLCHAIN=local \
    COMPOSER_HOME=/home/dev/.composer \
    DURABLE_WORKFLOW_CLI_VERSION=${DURABLE_WORKFLOW_CLI_VERSION} \
    PATH=/home/dev/.cargo/bin:/usr/local/cargo/bin:/usr/local/go/bin:/home/dev/go/bin:${PATH}

WORKDIR /workspaces

COPY --from=node /usr/local/ /usr/local/
COPY --from=composer /usr/bin/composer /usr/local/bin/composer
COPY --from=go-tools /out/docker /usr/local/bin/docker
COPY --from=go-tools /out/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY --from=go-tools /out/gosu /usr/local/bin/gosu
COPY --from=go-tools /usr/local/go /usr/local/go
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY docker/install-npm.sh /usr/local/bin/install-npm
COPY .devcontainer/docker/verify-php-trust.php .devcontainer/docker/verify-node-trust.mjs /usr/local/share/sample-app/

# PHP extensions the apps need beyond the official image's defaults; Go and
# Rust builds use the compiler toolchain kept at the end.
RUN set -eux; \
    php -r 'exit(PHP_MAJOR_VERSION === 8 && PHP_MINOR_VERSION === 4 && PHP_VERSION_ID >= 80428 ? 0 : 1);'; \
    php /usr/local/share/sample-app/verify-php-trust.php "$(command -v composer)"; \
    ln -snf "/usr/share/zoneinfo/${TZ}" /etc/localtime; \
    echo "${TZ}" > /etc/timezone; \
    /bin/sh /usr/local/share/sample-app/require-fixed-bookworm-apt.sh; \
    apt-get update; \
    apt-get upgrade -y --no-install-recommends; \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        libicu-dev \
        libzip-dev \
        openssh-server \
        python3 \
        python3-venv \
        ripgrep \
        sqlite3 \
        unzip \
        xz-utils \
        zip; \
    docker-php-ext-install -j"$(nproc)" \
        bcmath \
        intl \
        pcntl \
        zip; \
    extension_libraries=/tmp/php-extension-libraries; \
    runtime_packages=/tmp/php-runtime-packages; \
    find /usr/local/lib/php/extensions -type f -name '*.so' -exec ldd '{}' ';' \
        | awk '/=>/ { print $(NF - 1) }' \
        | sort -u > "$extension_libraries"; \
    : > "$runtime_packages"; \
    while IFS= read -r library; do \
        canonical_library="$(readlink -f "$library")"; \
        if [ -z "$canonical_library" ] || [ ! -e "$canonical_library" ]; then \
            echo "Unable to resolve PHP extension dependency: ${library}" >&2; \
            exit 1; \
        fi; \
        if package_matches="$(dpkg-query --search "$canonical_library" 2>/dev/null)"; then \
            :; \
        elif package_matches="$(dpkg-query --search "$library" 2>/dev/null)"; then \
            :; \
        else \
            echo "No Debian runtime package owns PHP extension dependency: ${library} (canonical: ${canonical_library})" >&2; \
            exit 1; \
        fi; \
        printf '%s\n' "$package_matches" | cut -d: -f1 >> "$runtime_packages"; \
    done < "$extension_libraries"; \
    sort -u "$runtime_packages" -o "$runtime_packages"; \
    test -s "$runtime_packages"; \
    xargs -r apt-mark manual < "$runtime_packages"; \
    apt-get purge -y --auto-remove \
        ${PHPIZE_DEPS} \
        libicu-dev \
        libzip-dev; \
    for extension in bcmath curl intl mbstring pcntl pdo_sqlite zip; do \
        if ! php --ri "$extension" >/dev/null; then \
            echo "Required PHP extension is unavailable after build dependency cleanup: ${extension}" >&2; \
            exit 1; \
        fi; \
    done; \
    apt-get install -y --no-install-recommends build-essential pkg-config; \
    php /usr/local/share/sample-app/brotli/verify-runtime.php; \
    groupadd --gid 1000 dev; \
    useradd --create-home --gid dev --shell /bin/bash --uid 1000 dev; \
    passwd --delete dev; \
    install -d -m 0775 -o dev -g dev /home/dev/.cargo /home/dev/.composer /home/dev/go /workspaces; \
    ln -s /usr/bin/python3 /usr/local/bin/python; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/* /var/tmp/*; \
    install -d -m 0700 -o dev -g dev /home/dev/.ssh; \
    install -d -m 0755 /run/sshd; \
    printf '%s\n' \
        'KbdInteractiveAuthentication no' \
        'PasswordAuthentication no' \
        'PermitEmptyPasswords no' \
        'PermitRootLogin no' \
        'PubkeyAuthentication yes' \
        > /etc/ssh/sshd_config.d/99-sample-app.conf; \
    ssh-keygen -A; \
    sshd -t; \
    rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub

COPY polyglot/qualified-artifact-tuple.json /usr/local/share/sample-app/qualified-artifact-tuple.json

# npm with its patched bundled undici, the dw CLI from the qualified tuple, the
# Laravel CLI that go-laravel's bin/dev runs, and jq for scaffold/, which needs
# 1.7 or later; bookworm has 1.6.
RUN set -eux; \
    php /usr/local/share/sample-app/verify-php-trust.php "$(command -v composer)"; \
    node /usr/local/share/sample-app/verify-node-trust.mjs; \
    sh /usr/local/bin/install-npm; \
    cli_version="${DURABLE_WORKFLOW_CLI_VERSION:-$(php -r '$tuple = json_decode(file_get_contents("/usr/local/share/sample-app/qualified-artifact-tuple.json"), true, flags: JSON_THROW_ON_ERROR); echo $tuple["artifacts"]["cli"];')}"; \
    test -n "$cli_version"; \
    curl --proto '=https' --proto-redir '=https' -fsSL https://durable-workflow.com/install.sh -o /tmp/dw-install.sh; \
    VERSION="$cli_version" \
        DURABLE_WORKFLOW_INSTALL_DIR=/usr/local/bin \
        sh /tmp/dw-install.sh; \
    rm /tmp/dw-install.sh; \
    dw --version; \
    laravel_cli_version=0.5.2; \
    jq_version=1.8.2; \
    case "$(dpkg --print-architecture)" in \
        amd64) laravel_cli_target=x86_64-unknown-linux-gnu; laravel_cli_sha256=837225f490ed5ae5e698a753eaa761b29e500c4e718c97bfab1ba0fda6dd281e; \
            jq_target=linux-amd64; jq_sha256=b1c22172dd303f3be49e935aa56aa48a8b7a46e0bc838b4997d3bb451495870f ;; \
        arm64) laravel_cli_target=aarch64-unknown-linux-gnu; laravel_cli_sha256=94e863999443460668774ad24303520bab859eb87a9f3d14a5e433cbc171e8f1; \
            jq_target=linux-arm64; jq_sha256=8b85c817833814ddca00a144c33705546355afccf0cf39b188f3cdb48b852309 ;; \
        *) echo 'Unsupported Laravel CLI or jq architecture' >&2; exit 1 ;; \
    esac; \
    curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSL \
        "https://github.com/laravel/cli-releases/releases/download/v${laravel_cli_version}/laravel-cli-${laravel_cli_target}.tar.xz" \
        -o /tmp/laravel-cli.tar.xz; \
    echo "${laravel_cli_sha256}  /tmp/laravel-cli.tar.xz" | sha256sum --check --strict -; \
    install -d /usr/local/lib/laravel-cli; \
    tar --extract --xz --file=/tmp/laravel-cli.tar.xz --strip-components=1 --directory=/usr/local/lib/laravel-cli; \
    ln -s /usr/local/lib/laravel-cli/laravel /usr/local/bin/laravel; \
    rm /tmp/laravel-cli.tar.xz; \
    laravel --version; \
    curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSL \
        "https://github.com/jqlang/jq/releases/download/jq-${jq_version}/jq-${jq_target}" -o /usr/local/bin/jq; \
    echo "${jq_sha256}  /usr/local/bin/jq" | sha256sum --check --strict -; \
    chmod 0755 /usr/local/bin/jq; \
    jq --version

COPY .devcontainer/docker/verify-python-trust.py /usr/local/share/sample-app/verify-python-trust.py
COPY docker/python /usr/local/share/sample-app/python

# Every virtual environment, such as python-django's .venv, starts from the
# patched pip and setuptools seeds instead of Debian's.
RUN set -eux; \
    python3 /usr/local/share/sample-app/python/build-pip.py /tmp/sample-app-python-wheels --seed; \
    rm -rf /tmp/sample-app-python-wheels; \
    python3 /usr/local/share/sample-app/python/build-pip.py --clean-seeds; \
    rm /usr/local/share/sample-app/python/build-pip.py /usr/local/share/sample-app/python/pip-urllib3.patch; \
    chmod -R g=u /home/dev/.cargo /home/dev/.composer /home/dev/go; \
    rm -rf /tmp/* /var/tmp/*

COPY .devcontainer/docker/start-container /usr/local/bin/start-container
COPY .devcontainer/docker/wait-for-identity-ready /usr/local/bin/wait-for-devcontainer-identity
COPY .devcontainer/docker/verify-prepared-permissions /usr/local/bin/verify-prepared-permissions
COPY .devcontainer/docker/verify-image.sh /usr/local/bin/verify-devcontainer-image

RUN chmod +x /usr/local/bin/start-container \
        /usr/local/bin/verify-devcontainer-image /usr/local/bin/verify-prepared-permissions \
        /usr/local/bin/wait-for-devcontainer-identity \
    && DEVCONTAINER_SSH_HOST_KEY_STATE=absent \
        gosu dev verify-devcontainer-image \
    && php /usr/local/share/sample-app/brotli/verify-runtime.php


ENTRYPOINT ["start-container"]
CMD ["sleep", "infinity"]
