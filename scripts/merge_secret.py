#!/usr/bin/env python3
"""Merge one secrets.yaml key from an RSA-OAEP wrapped token.

The ciphertext is base64-encoded and was encrypted to a temporary public
key generated on the HA host. This script never prints the token.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

SAFE_PLAIN = re.compile(r"^[A-Za-z0-9._-]+$")


def log(message: str) -> None:
    print(message, file=sys.stderr)


def yaml_quote(value: str) -> str:
    if SAFE_PLAIN.fullmatch(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def decrypt(priv_path: Path, b64_text: str) -> str:
    raw = base64.b64decode(b64_text.strip(), validate=True)
    enc_file = priv_path.with_suffix(".bin")
    enc_file.write_bytes(raw)
    os.chmod(enc_file, stat.S_IRUSR | stat.S_IWUSR)
    try:
        result = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-decrypt",
                "-inkey",
                str(priv_path),
                "-in",
                str(enc_file),
                "-pkeyopt",
                "rsa_padding_mode:oaep",
            ],
            check=False,
            capture_output=True,
        )
    finally:
        try:
            enc_file.unlink()
        except OSError:
            pass
    if result.returncode != 0:
        err = (result.stderr or b"").decode("utf-8", "replace").strip() or "decrypt failed"
        raise SystemExit(f"error: {err}")
    token = result.stdout.decode("utf-8").strip()
    if not token:
        raise SystemExit("error: decrypted token was empty")
    if any(char in token for char in "\r\n\x00"):
        raise SystemExit("error: decrypted token contained newlines")
    return token


def merge_secret(path: Path, name: str, token: str) -> str:
    text = path.read_text() if path.exists() else ""
    pattern = re.compile(rf"^({re.escape(name)}\s*:)(.*)$", re.MULTILINE)
    match = pattern.search(text)
    line = f"{name}: {yaml_quote(token)}"
    if match:
        current = match.group(2).strip().strip("'").strip('"')
        if current == token:
            return "unchanged"
        text = pattern.sub(line, text, count=1)
        action = "updated"
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        if text and not text.endswith("\n\n"):
            text += "\n"
        text += line + "\n"
        action = "added"
    fd, tmp_name = tempfile.mkstemp(prefix="secrets.", suffix=".yaml", dir=str(path.parent))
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
    return action


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--secrets", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--b64", required=True)
    args = parser.parse_args()
    try:
        token = decrypt(Path(args.key), args.b64)
        action = merge_secret(Path(args.secrets), args.name, token)
    finally:
        # Do not return or log the token.
        token = ""  # noqa: F841
    log(f"{args.name} {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
