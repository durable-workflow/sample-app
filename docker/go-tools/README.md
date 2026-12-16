# Development image Go tools

Docker CLI 29.9.3, Compose 5.8.1 and gosu 1.20 are rebuilt from exact upstream
source commits with the pinned official Go 1.27.5 image on each native
image-builder architecture. Source archives are SHA-256 checked before
extraction; module downloads retain Go checksum checks, and compilation uses
`-mod=readonly`, `CGO_ENABLED=0` and `GOTOOLCHAIN=local`.

Upstream Compose 5.8.1 embeds the fixed `containerd/v2` 2.4.2 for
CVE-2026-95839 but still embeds `golang.org/x/net` 0.60.0. The zero-context
patch selects 0.64.0, fixing CVE-2026-78669, the HTML-parser CVE-2026-78661,
CVE-2026-97044 and CVE-2026-97047. Its dependency closure selects `x/crypto`
0.60.0 and `x/text` 0.44.0, with recorded `go.sum` checksums from the public Go
checksum database. The exact upstream archive hash protects the patch base. The
resulting Compose version is explicitly `5.8.1+sample.1`.

The official `docker:29.9.3-cli` binary is still built with Go 1.26.10 and
vendors `golang.org/x/net` 0.60.0, so it carries the Go 1.26.12 standard-library
fixes neither. The CLI is built from the v29.9.3 tag commit in module mode: its
`vendor.mod` and `vendor.sum` become `go.mod` and `go.sum`, the vendor tree is
dropped, and a zero-context patch selects `x/net` 0.64.0 with the `x/sync`,
`x/sys`, `x/term`, `x/text` and `x/mod` versions that requires. Its version
reports 29.9.3 and the upstream commit.

Upstream gosu 1.20 fixes its user parser through `moby/sys/user` 0.4.1, but its
prebuilt assets still use Go 1.24.6. Building the unchanged source with the current
compiler removes the old embedded toolchain inventory while retaining upstream
module versions and the normal privilege-drop behavior. Its own version reports
1.20 and the actual compiler; build metadata identifies the source-built main
module as `(devel)`, rather than claiming an upstream release binary.

Both final platform inventories must pass the development-image security gate.
Native startup, user switching, Docker socket/Compose configuration and complete
image qualification remain required; a compiler upgrade alone is not acceptance.
