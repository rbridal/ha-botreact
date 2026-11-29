#!/usr/bin/env python3
"""Append a botreact YAML block to configuration.yaml if missing."""

from __future__ import annotations

import argparse
import os
import stat
import tempfile
from pathlib import Path

BLOCK_MARK = "botreact:"


def render_block(prefix: str) -> str:
    lines = [
        "botreact:",
        "  token: !secret botreact_intake_token",
        "  default_owner_hint: casa-rob",
    ]
    if prefix:
        lines.append(f"  route_key_prefix: {prefix}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--prefix", default="")
    args = parser.parse_args()
    path = Path(args.config)
    text = path.read_text() if path.exists() else ""
    if re_has_block(text):
        print("botreact_yaml unchanged")
        return 0
    if text and not text.endswith("\n"):
        text += "\n"
    if text and not text.endswith("\n\n"):
        text += "\n"
    text += render_block(args.prefix)
    fd, tmp_name = tempfile.mkstemp(prefix="configuration.", suffix=".yaml", dir=str(path.parent))
    try:
        os.write(fd, text.encode("utf-8"))
        os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
        os.close(fd)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    print("botreact_yaml added")
    return 0


def re_has_block(text: str) -> bool:
    for line in text.splitlines():
        if line.strip().startswith("#"):
            continue
        if line.startswith(BLOCK_MARK) or line.startswith("botreact:"):
            return True
    return False


if __name__ == "__main__":
    raise SystemExit(main())
