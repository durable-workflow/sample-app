FROM rust:1.86-bookworm AS build

ARG DURABLE_WORKFLOW_RUST_SDK_VERSION
ARG APACHE_AVRO_RUST_VERSION=0.21.0
ARG CARGO_BUILD_JOBS
ARG POLYGLOT_UPDATE_VALIDATORS=0

WORKDIR /build

COPY Cargo.toml Cargo.lock ./
COPY src ./src
COPY replay_fixtures ./replay_fixtures

RUN set -eux; \
    test -n "$DURABLE_WORKFLOW_RUST_SDK_VERSION"; \
    cargo add "durable-workflow@=${DURABLE_WORKFLOW_RUST_SDK_VERSION}"; \
    set --; \
    if [ "$POLYGLOT_UPDATE_VALIDATORS" = 1 ]; then set -- --features update-validators; fi; \
    cargo test --release --locked "$@"; \
    cargo build --release --locked "$@"; \
    cargo tree --locked -i "durable-workflow@${DURABLE_WORKFLOW_RUST_SDK_VERSION}"; \
    cargo tree --locked -i "apache-avro@${APACHE_AVRO_RUST_VERSION}"

FROM debian:bookworm-slim

ARG DURABLE_WORKFLOW_RUST_SDK_VERSION
ARG APACHE_AVRO_RUST_VERSION=0.21.0

ENV DURABLE_WORKFLOW_RUST_SDK_VERSION=${DURABLE_WORKFLOW_RUST_SDK_VERSION} \
    APACHE_AVRO_RUST_VERSION=${APACHE_AVRO_RUST_VERSION}

# No APT download retries before the first networked apt-get: CVE-2026-109518
# (durable-workflow/.github#295).
RUN echo 'Acquire::Retries "0";' > /etc/apt/apt.conf.d/99-no-retries
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /build/target/release/durable-workflow-polyglot-rust-worker /usr/local/bin/polyglot-rust-worker
COPY --from=build /build/target/release/task_codec_rejection_probe /usr/local/bin/task-codec-rejection-probe
COPY --from=build /build/target/release/activity_recovery_worker /usr/local/bin/activity-recovery-worker
COPY --from=build /build/target/release/activity_upgrade_worker /usr/local/bin/activity-upgrade-worker
COPY --from=build /build/target/release/saga_compensation_worker /usr/local/bin/saga-compensation-worker

USER 65532:65532

ENTRYPOINT ["polyglot-rust-worker"]
