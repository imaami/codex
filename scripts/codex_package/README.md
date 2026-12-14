# Codex package builder

This package contains the implementation behind `scripts/build_codex_package.py`.
The top-level script is the stable executable entry point; these modules keep the
package-building logic split by responsibility.

Run the builder through `just`:

```bash
just assemble-codex-package --help
just assemble-codex-package --variant codex-app-server
just assemble-codex-package --target x86_64-unknown-linux-gnu
```

The builder creates a canonical Codex package directory:

```text
.
├── codex-package.json
├── bin
│   ├── <entrypoint>[.exe]
│   ├── codex-code-mode-host[.exe]
│   └── codex-exec-server[.exe]
├── codex-resources
│   ├── bwrap                             # Linux only
│   ├── codex-command-runner.exe          # Windows only
│   └── codex-windows-sandbox-setup.exe   # Windows only
└── codex-path
    └── rg[.exe]
```

The package directory is the primary artifact. Archive formats such as
`.tar.gz`, `.tar.zst`, and `.zip` are serializations of that directory.
The `execServer` field in `codex-package.json` advertises the packaged executor.
Installers use its presence to repair a missing executor while accepting older
packages that predate the standalone binary.

If `--target` is omitted, the builder uses the release target for the current
host platform. On Linux, that default is a musl target to match Codex release
artifacts; pass a GNU Linux target explicitly for native glibc local builds. If
`--package-dir` is omitted, the builder creates a new temporary directory and
prints its path after the package is built.

The `--variant` flag selects the package entrypoint. Supported variants are
`codex` and `codex-app-server`. The `--package-version` flag sets the version in
`codex-package.json`; it defaults to `[workspace.package].version` in
`codex-rs/Cargo.toml`.

## Source-built artifacts

Artifacts built from this repository are built by the package builder in one
grouped `cargo build` command per package when they are needed and no prebuilt
override was provided:

- all targets: the selected entrypoint, unless `--entrypoint-bin` is provided
- all targets: `codex-code-mode-host`, unless `--code-mode-host-bin` is provided
- all targets: `codex-exec-server`, unless `--exec-server-bin` is provided
- Linux targets: `bwrap`, unless `--bwrap-bin` is provided
- Windows targets: `codex-command-runner` and `codex-windows-sandbox-setup`,
  unless the corresponding prebuilt helper flags are provided

The default cargo profile is `dev-small` because local iteration should favor
fast, small builds. Release jobs should pass `--cargo-profile release` and an
explicit target. Release jobs that already built and signed/notarized the
entrypoint should pass `--entrypoint-bin` so the package contains that exact
binary instead of rebuilding it.

Release jobs should likewise pass `--code-mode-host-bin` and `--exec-server-bin`
so the package preserves the signed host and executor beside the entrypoint.

On Linux and macOS, the builder strips symbols from the **package copies** of
source-built release-profile entrypoint, code-mode host, and executor binaries. Cargo outputs
retain their symbols for debugging. The default `--strip auto` also preserves
development/profiling builds and prebuilt inputs
byte-for-byte, including signatures. Use `--strip all` to also strip prebuilt
first-party executable copies, or `--strip none` to keep symbols in every package copy.
Strip before production signing; `--strip all` is not appropriate for inputs
whose release signatures must be preserved. Windows MSVC symbols are separate
PDB files and are not included in the package.

macOS uses `xcrun strip -S -x`, matching the release pipeline and preserving
executable ad-hoc signatures. Linux uses `llvm-strip`, a target-prefixed GNU
strip, or native GNU strip when the host architecture matches. For cross builds,
install `llvm-strip` or pass `--strip-tool /path/to/target-strip`. Missing tools
or strip failures fail the build; use `--strip none` to deliberately opt out.
Third-party resources are copied unchanged. In particular, never strip `bwrap`
after its integrity digest has been embedded in Codex.

Release jobs that already built package resource binaries should also pass the
corresponding resource flags: `--bwrap-bin` for Linux packages, and
`--codex-command-runner-bin` plus `--codex-windows-sandbox-setup-bin` for
Windows packages. This keeps package archive creation as a pure staging step
after signing instead of rebuilding resources.

When the builder source-builds an entrypoint for a Darwin or Linux target, it
downloads and verifies the matching Codex-built V8 release pair before invoking
Cargo and sets `RUSTY_V8_ARCHIVE` plus `RUSTY_V8_SRC_BINDING_PATH` for that
build. Windows targets keep Cargo's release-build MSVC artifact path. Explicit
overrides remain authoritative when both variables are already set. Set
`V8_FROM_SOURCE=1` to leave the build with the `v8` crate source-build path.

`rg` is not built from this repository, so the builder fetches it from the
DotSlash manifest at `scripts/codex_package/rg`. Downloaded archives are cached
under `$TMPDIR/codex-package/<target>-rg` and are reused only after the recorded
size and SHA-256 digest have been verified. Pass `--rg-bin` to use a local
ripgrep executable instead.

## Debian packages with system helpers

The Debian packaging keeps `codex-cli`, `codex-code-mode-host`, and
`codex-common` separate. Each binary package installs its executable under
`/usr/lib/codex/bin` and a relative symlink under `/usr/bin`. The CLI package
also ships `bin/codex-exec-server` beside the CLI and `logs_client` under
`/usr/bin`.

`codex-common` contains `/usr/lib/codex/codex-package.json` and depends on
Debian's `ripgrep`, `bubblewrap`, and `ca-certificates` packages. It contains no
helper executables, copies, or helper symlinks. Its manifest declares
`"helperSource": "system"`: the CLI and its daemon snapshot use `rg` and a
compatible `bwrap` from `PATH`, using the existing system-helper lookup and
bubblewrap capability checks. Keep `/usr/bin` on the CLI and daemon's `PATH`.
There is no need to build `codex-bwrap` for these Debian packages.

The daemon accepts this manifest option only on Linux. It still requires the
CLI and code-mode host and retains all package-tree symlink confinement checks.
Packages without this option continue to require their bundled helpers. A
daemon seeded from a system-helper package is pinned to that local build, so
the upstream updater does not replace it with a separately bundled release.

Build from the repository root on Debian Sid (amd64 or arm64), using the Rust
toolchain in `codex-rs/rust-toolchain.toml` or matching Debian packages:

```bash
sudo apt install build-essential dpkg-dev binutils pkg-config cmake libcap-dev \
  libasound2-dev libssl-dev liblzma-dev ca-certificates curl git python3 cargo rustc
cargo install cargo-deb --version 3.8.0 --locked
export PATH="$HOME/.cargo/bin:$PATH"
./build.sh
```

`build.sh` uses the locked V8 version, verifies the sandboxed archive and
bindings against `third_party/v8`, and caches them under
`$XDG_CACHE_HOME/codex-v8` (default `~/.cache/codex-v8`). A temporary Cargo
configuration uses the verified Rust crate source without fetching Chromium
submodules. The script runs `cargo deb --locked` for each binary package.

Install all three files from the same build together. For example, on amd64:

```bash
cd codex-rs/target/debian
sudo apt install ./codex-{common,code-mode-host,cli}_0.177.4-1_amd64.deb
```

To package existing release binaries instead, run the following from the
repository root. The CLI package needs `codex`, `logs_client`, and
`codex-exec-server`; the host package needs `codex-code-mode-host`.

```bash
python3 scripts/build_codex_common_deb.py
cd codex-rs
cargo deb --locked --no-build --strip -p codex-code-mode-host
cargo deb --locked --no-build --strip -p codex-cli
```

The standalone common-package builder requires Python 3.11 or newer and
defaults to native GNU Linux. For a musl or cross build, pass the same
`--target` to the common-package builder and both `cargo deb` commands.
Supported targets are x86-64 and AArch64, GNU or musl. Cargo may use a
target-specific output directory. The common package is architecture-specific
because its manifest records the target, even though it contains no binaries.

Start each new upstream version at Debian revision `1`. Increment the revision
only for packaging changes to that same upstream version. Update both Cargo
manifests' Debian revisions and exact dependency pins together: the CLI depends
on the matching host and common packages, and the host depends on the matching
common package. The common builder derives its version from the workspace and
verifies those dependencies.
When run on its own, it refuses to overwrite an existing output; remove that
file or choose another `--output-dir` to rebuild.

After installation, run `codex remote-control start` and
`codex remote-control pair`. The daemon owns a snapshot of the CLI and host;
upgrading their Debian packages does not replace that snapshot automatically.
Use `codex app-server daemon update --from-cli` to select an upgraded local
build. System helper updates take effect through Debian's regular packages.

### GitHub Releases for Debian Sid

Enable GitHub Actions on the fork before pushing. The `Debian Sid packages`
workflow builds and installs the three packages on native amd64 and arm64
runners in fresh `debian:sid` containers upgraded from the current Sid archive.
To limit peak memory and disk use on hosted runners, the workflow uses one
Cargo job, 16 codegen units, and no debug info or link-time optimization.
Local `./build.sh` builds still use the workspace release profile by default.
Pushes to `debian-split-runtime-rust-v*` branches produce Actions artifacts only.

To publish a release, tag the desired commit on the packaging branch with
`debian-v<upstream-version>-<revision>` and push that tag. For example:

```bash
git tag debian-v0.177.4-1
git push origin refs/tags/debian-v0.177.4-1
```

The tag build must match the Debian package version. Once both architectures
pass, the workflow publishes all six `.deb` files and `SHA256SUMS` together.
The upstream `rust-v*` tag is not changed.
