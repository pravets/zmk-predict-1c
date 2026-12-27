"""Unpack a 1C .hbk help file into its HTML/ST tree.

The FileStorage entity is stored as a linked list of container blocks:
  "\\r\\n%08x %08x %08x \\r\\n"  (31 bytes: unused/total?, payload length, next block offset)
followed by payload bytes; the payloads concatenated form a ZIP archive.  The
next pointer is 0x7fffffff for the last block.  We locate the root block by
finding a block header whose payload starts with PK\\x03\\x04 and whose chain
yields a valid ZIP.

Usage: unpack_hbk.py <file.hbk> <out_dir>
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

HDR = re.compile(rb"\r\n([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) \r\n")


def chain_blob(data: bytes, starts: list[int]) -> bytes | None:
    headers = {m.start(): tuple(int(x, 16) for x in m.groups()) for m in HDR.finditer(data)}
    for pos in starts:
        seen = set()
        chunks = []
        p = pos
        while p != 0x7FFFFFFF:
            if p in seen or p not in headers or len(chunks) > 20000:
                chunks = None
                break
            seen.add(p)
            _f1, size, nxt = headers[p]
            chunks.append(data[p + 31:p + 31 + size])
            p = nxt
        if chunks is None:
            continue
        blob = b"".join(chunks)
        if not blob.startswith(b"PK\x03\x04"):
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                if zf.testzip() is None:
                    return blob
        except zipfile.BadZipFile:
            continue
    return None


def unpack(path: Path, out: Path) -> None:
    data = path.read_bytes()
    starts = [m.start() for m in HDR.finditer(data)
              if data[m.end():m.end() + 4] == b"PK\x03\x04"]
    blob = chain_blob(data, starts)
    if blob is None:
        raise SystemExit(f"{path.name}: no FileStorage ZIP chain found")
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for info in zf.infolist():
            target = out / info.filename
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))
        print(f"{path.name}: zip={len(blob)}B files={len(zf.namelist())} out={out}")


if __name__ == "__main__":
    unpack(Path(sys.argv[1]), Path(sys.argv[2]))
