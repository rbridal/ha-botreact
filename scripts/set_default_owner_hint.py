#!/usr/bin/env python3
"""Set default_owner_hint to casa-rob and do a lightweight YAML syntax check."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

OLD = "  default_owner_hint: casa\n"
NEW = "  default_owner_hint: casa-rob\n"


def sanitize(text: str) -> str:
    """Replace Home Assistant YAML tags so a standard parser can load the file."""
    text = re.sub(r"!secret\s+\S+", "DUMMY", text)
    text = re.sub(r"!include\S*\s+\S+", "DUMMY", text)
    return text


def validate(text: str) -> None:
    sanitized = sanitize(text)
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is not None:
        yaml.safe_load(sanitized)
        return
    if "\t" in text:
        raise ValueError("YAML contains tabs")
    for i, line in enumerate(sanitized.splitlines(), 1):
        stripped = line.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
        if indent % 2:
            raise ValueError(f"odd indent on line {i}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = Path(args.config)
    text = path.read_text()
    if args.apply:
        if NEW in text and OLD not in text:
            print("default_owner_hint already casa-rob")
        elif OLD not in text:
            raise SystemExit("error: default_owner_hint: casa not found")
        else:
            path.write_text(text.replace(OLD, NEW, 1))
            text = path.read_text()
            print("default_owner_hint updated to casa-rob")
    validate(text)
    if "default_owner_hint: casa-rob" not in text:
        raise SystemExit("error: expected default_owner_hint: casa-rob")
    if re.search(r"(?m)^  default_owner_hint: casa$", text):
        raise SystemExit("error: old default_owner_hint: casa still present")
    print("yaml_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
