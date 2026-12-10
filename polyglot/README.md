# Qualified artifact tuple

[`qualified-artifact-tuple.json`](qualified-artifact-tuple.json) pins the
published Durable Workflow artifacts this repository runs: the Server image by
digest, Waterline and the `dw` CLI, with the SDK and Workflow versions qualified
alongside them. `scripts/dev` and the Codespace read it; the apps pin their own
SDKs in their lock files.

The cross-SDK conformance experiments that used to live in this directory are
in [`durable-workflow/.github` `conformance/polyglot`](https://github.com/durable-workflow/.github/tree/main/conformance/polyglot).
