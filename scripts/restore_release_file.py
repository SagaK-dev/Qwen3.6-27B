#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path, PureWindowsPath


BUFFER_SIZE = 8 * 1024 * 1024


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--file", required=True)
    parser.add_argument("--asset-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def inside(root: Path, relative: str) -> Path:
    # Manifest paths are relative POSIX names; Windows drives and traversal
    # must not redirect either input or output outside its requested root.
    path = Path(relative)
    if not relative or path.is_absolute() or PureWindowsPath(relative).drive or "\\" in relative or ".." in path.parts:
        raise SystemExit(f"Unsafe manifest path: {relative!r}")
    candidate = root / path
    if not candidate.resolve().is_relative_to(root.resolve()) or candidate.resolve() == root.resolve():
        raise SystemExit(f"Unsafe manifest path: {relative!r}")
    return candidate


def main() -> None:
    args = parse_args()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))

    entry = next(
        (item for item in manifest["files"] if item["path"] == args.file),
        None,
    )
    if entry is None:
        raise SystemExit(f"File not found in manifest: {args.file}")

    asset_dir = Path(args.asset_dir)
    output_path = inside(Path(args.output_dir), entry["path"])
    sources = [(inside(asset_dir, part["name"]), part.get("size")) for part in entry["parts"]]
    # The destination must not replace the manifest or any release asset.
    # Check the entire manifest so restoring one entry cannot destroy another.
    destination = output_path.resolve()
    manifest_inputs = [Path(args.manifest).resolve()]
    manifest_inputs.extend(
        inside(asset_dir, part["name"]).resolve()
        for item in manifest["files"] for part in item["parts"]
    )
    if output_path.is_symlink() or destination in manifest_inputs:
        raise SystemExit(f"Output aliases an input or symbolic link: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256()
    total = 0
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=output_path.parent, prefix=".restore-", delete=False
        ) as out:
            temporary = Path(out.name)
            for source, expected_part_size in sources:
                if not source.is_file():
                    raise SystemExit(f"Missing release asset: {source}")
                part_size = 0
                with source.open("rb") as src:
                    while True:
                        block = src.read(BUFFER_SIZE)
                        if not block:
                            break
                        out.write(block)
                        digest.update(block)
                        part_size += len(block)
                if expected_part_size is not None and part_size != expected_part_size:
                    raise SystemExit(f"Release asset size mismatch: {source}")
                total += part_size

        actual = digest.hexdigest()
        if total != entry["size"]:
            raise SystemExit(f"Size mismatch: expected {entry['size']}, reconstructed {total}")
        expected = entry.get("sha256")
        if expected and actual != expected:
            raise SystemExit(f"SHA-256 mismatch: expected {expected}, reconstructed {actual}")
        os.replace(temporary, output_path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    print(f"Restored: {output_path}")
    print(f"Size: {total}")
    print(f"SHA-256: {actual}")


if __name__ == "__main__":
    main()
