#!/usr/bin/env python3
"""Build the metadata-only Debian package for a system-managed Codex runtime."""

import argparse
import json
import platform
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
TARGETS = {
    "x86_64-unknown-linux-gnu": "amd64",
    "x86_64-unknown-linux-musl": "amd64",
    "aarch64-unknown-linux-gnu": "arm64",
    "aarch64-unknown-linux-musl": "arm64",
}


def build(args: argparse.Namespace) -> Path:
    if shutil.which("dpkg-deb") is None:
        raise RuntimeError("dpkg-deb is required")
    target = args.target
    if target is None:
        if platform.system() != "Linux":
            raise RuntimeError("pass --target when not building on Linux")
        target = f"{platform.machine()}-unknown-linux-gnu"
    if target not in TARGETS:
        raise RuntimeError(f"unsupported target {target!r}; pass --target")

    with (REPO_ROOT / "codex-rs/Cargo.toml").open("rb") as source:
        version = tomllib.load(source)["workspace"]["package"]["version"]
    # Keep the common package and both cargo-deb packages at the same revision.
    revisions = set()
    for crate in ("cli", "code-mode-host"):
        with (REPO_ROOT / "codex-rs" / crate / "Cargo.toml").open("rb") as source:
            metadata = tomllib.load(source)["package"]["metadata"]["deb"]
        revision = metadata["revision"]
        depends = [item.strip() for item in metadata["depends"].split(",")]
        required = ["codex-common"]
        if crate == "cli":
            required.append("codex-code-mode-host")
        for name in required:
            expected = f"{name} (= {version}-{revision})"
            if expected not in depends:
                raise RuntimeError(f"update {crate}'s {name} dependency to {expected}")
        revisions.add(revision)
    if len(revisions) != 1:
        raise RuntimeError("cli and code-mode-host Debian revisions must match")
    deb_version = f"{version}-{revisions.pop()}"
    subprocess.run(["dpkg", "--validate-version", deb_version], check=True)

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"codex-common_{deb_version}_{TARGETS[target]}.deb"
    if output.exists() or output.is_symlink():
        raise RuntimeError(f"output already exists: {output}")

    with tempfile.TemporaryDirectory(prefix=".codex-common-", dir=output_dir) as work:
        stage = Path(work) / "stage"
        runtime = stage / "usr/lib/codex"
        control_dir = stage / "DEBIAN"
        docs = stage / "usr/share/doc/codex-common"
        for directory in (runtime, control_dir, docs):
            directory.mkdir(parents=True)

        manifest = {
            "layoutVersion": 1,
            "version": version,
            "target": target,
            "variant": "codex",
            "entrypoint": "bin/codex",
            "execServer": "bin/codex-exec-server",
            "helperSource": "system",
        }
        (runtime / "codex-package.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        shutil.copyfile(REPO_ROOT / "LICENSE", docs / "copyright")
        shutil.copyfile(REPO_ROOT / "NOTICE", docs / "NOTICE")
        (control_dir / "control").write_text(
            f"Package: codex-common\n"
            f"Version: {deb_version}\n"
            f"Architecture: {TARGETS[target]}\n"
            "Section: devel\n"
            "Priority: optional\n"
            "Maintainer: Local Builder <builder@localhost>\n"
            "Depends: ripgrep (>= 14), bubblewrap (>= 0.8), ca-certificates\n"
            "Homepage: https://github.com/openai/codex\n"
            "Description: Shared runtime metadata for Codex\n"
            " Declares the system-managed Codex runtime and its Debian helper\n"
            " dependencies. The CLI and code-mode host are separate packages.\n",
            encoding="utf-8",
        )
        # Do not inherit a restrictive builder umask in installed metadata.
        for path in stage.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        stage.chmod(0o755)
        package = Path(work) / "common.deb"
        subprocess.run(
            ["dpkg-deb", "--root-owner-group", "--build", str(stage), str(package)],
            check=True,
        )
        # Atomic publication, also refusing a concurrent builder's output.
        output.hardlink_to(package)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-t", "--target", choices=TARGETS,
        help="target of both Codex binaries (default: native Linux GNU)",
    )
    parser.add_argument(
        "-o", "--output-dir", type=Path, default=REPO_ROOT / "codex-rs/target/debian",
        help="output directory (default: codex-rs/target/debian)",
    )
    args = parser.parse_args()
    try:
        print(f"Built {build(args)}")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
