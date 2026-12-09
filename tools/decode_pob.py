#!/usr/bin/env python3
"""Decode a Path of Building 2 export code: URL-safe base64 -> zlib -> XML."""
import base64
import sys
import zlib


def decode(code: str) -> bytes:
    code = "".join(code.split())
    pad = "=" * (-len(code) % 4)
    return zlib.decompress(base64.urlsafe_b64decode(code + pad))


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    with open(src, "r", encoding="utf-8") as f:
        code = f.read()
    xml = decode(code)
    with open(dst, "wb") as f:
        f.write(xml)
    print(f"decoded {len(code)} chars -> {len(xml)} bytes of XML -> {dst}")
