#!/usr/bin/bash
set -euo pipefail

cd -- "$(dirname -- "$0")/codex-rs"
root=$(dirname -- "$PWD")
target=$(rustc -vV | sed -n 's/^host: //p')
output="${CARGO_TARGET_DIR:-target}/debian"
mkdir -p "$output"
stage=$(mktemp -d "$(realpath "$output")/.codex-deb.XXXXXXXX")
trap 'rm -r -- "$stage"' EXIT

python3 ../scripts/build_codex_common_deb.py --target "$target" --output-dir "$stage"

v8_ver=$(PYTHONPATH="$root/.github/scripts" python3 -B -c \
	'from rusty_v8_bazel import resolved_v8_crate_version; print(resolved_v8_crate_version())')
v8_dir="${XDG_CACHE_HOME:-$HOME/.cache}/codex-v8/$v8_ver"
checksums="$root/third_party/v8/rusty_v8_${v8_ver//./_}.sha256"
profile="ptrcomp_sandbox_release_$target"
export RUSTY_V8_ARCHIVE="$v8_dir/librusty_v8_$profile.a.gz"
export RUSTY_V8_SRC_BINDING_PATH="$v8_dir/src_binding_$profile.rs"

mkdir -p "$v8_dir"
for asset in "$RUSTY_V8_ARCHIVE" "$RUSTY_V8_SRC_BINDING_PATH"; do
	name=${asset##*/}
	checksum=$(grep -F "  $name" "$checksums")
	if [[ ! -f $asset ]] || ! (cd "$v8_dir" && sha256sum --check --status <<<"$checksum"); then
		curl -fsSL --retry 3 -o "$stage/$name" \
			"https://github.com/openai/codex/releases/download/rusty-v8-v$v8_ver/$name"
		(cd "$stage" && sha256sum --check <<<"$checksum")
		mv -- "$stage/$name" "$asset"
	fi
done

# Use the pinned crate without its Chromium submodules or editing .cargo/config.toml.
GITHUB_WORKSPACE="$root" RUNNER_TEMP="$stage" \
	python3 -B ../.github/scripts/prebuilt_v8_source.py --metadata-only

for package in codex-cli codex-code-mode-host; do
	cargo deb --locked --strip -p "$package" --output "$output/" -- \
		--config "$stage/v8-metadata.toml"
done
mv -v -- "$stage"/codex-common_*.deb "$output/"
