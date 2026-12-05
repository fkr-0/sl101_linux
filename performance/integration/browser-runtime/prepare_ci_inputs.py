#!/usr/bin/env python3
"""Stage a minimal, publication-safe CI input tree from the sealed candidate.

No device data, private clips, historical rootfs, or build logs are exported.
One known non-loadable debug-path string in libdrm is redacted in-place
without altering any program header or PT_LOAD byte. Never overwrite inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

import compose as c

OLD_MANIFEST = "e51d53bbfafd6fbf3d0c56806e18efc1afe20c707bcbb6d34a9126e2cd2a6f2d"
BASE_LOCK = "966d8c7a4cae6e54e3e2e7c05a74422d98d522ef99f9a373b70db91198cdae1d"
REDACT_FILE = "opt/grate/lib/libdrm_tegra.so.0"
REDACT_SHA = "5b06215a2876fec693d738ff5675658f6f40cb291c6179215ea806da486dd11c"
# This is a conservative publication scan, not proof of absence of secrets.
LOCAL_PATH = re.compile(rb"/home/[^/\x00\s]+/(?:code/|\.ws-bridge/|\.ssh/|\.config/)[^\x00\r\n]*")
PRIVATE_IP = re.compile(rb"(?<![0-9.])(?:192\.168|10\.[0-9]{1,3}|172\.(?:1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}(?![0-9.])")
KEY = re.compile(rb"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/=]{32,}")


def load_ranges(data):
    c.require(data[:6] == b"\x7fELF\x01\x01" and len(data) >= 52, "invalid ELF")
    off = struct.unpack_from("<I", data, 28)[0]
    size, count = struct.unpack_from("<HH", data, 42)
    c.require(size == 32 and 0 < count <= 128 and off + size * count <= len(data),
              "invalid ELF program headers")
    ranges = [(0, 52), (off, off + size * count)]
    for i in range(count):
        kind, start, _, _, length, _, _, _ = struct.unpack_from("<8I", data, off + size * i)
        if kind != 0 and length:
            c.require(start + length <= len(data), "ELF segment escapes file")
            ranges.append((start, start + length))
    return ranges


def redact_debug(data):
    matches = list(LOCAL_PATH.finditer(data))
    c.require(len(matches) == 1, "expected exactly one private debug path")
    start, end = matches[0].span()
    protected = load_ranges(data)
    c.require(all(end <= a or start >= b for a, b in protected), "path in loadable ELF data")
    # Verify the path lies wholly inside a non-allocated debug string section.
    shoff = struct.unpack_from("<I", data, 32)[0]
    shsize, shnum, names_index = struct.unpack_from("<HHH", data, 46)
    c.require(shsize == 40 and 0 < shnum <= 256 and names_index < shnum
              and shoff + shsize * shnum <= len(data), "invalid ELF sections")
    sections = [struct.unpack_from("<10I", data, shoff + shsize * i) for i in range(shnum)]
    names = sections[names_index]
    string_table = data[names[4]:names[4] + names[5]]
    containing = [s for s in sections if s[4] <= start and end <= s[4] + s[5] and s[1] == 1]
    c.require(len(containing) == 1, "debug string section not unique")
    section = containing[0]
    name = string_table[section[0]:].split(b"\0", 1)[0]
    c.require(name in {b".debug_str", b".debug_line_str"} and not section[2] & 2,
              "not a nonallocated debug string")
    replacement = b"[redacted-build-directory]"
    c.require(end - start >= len(replacement), "short debug string")
    result = data[:start] + replacement.ljust(end - start, b"_") + data[end:]
    c.require(len(result) == len(data) and all(data[a:b] == result[a:b] for a, b in protected),
              "ELF loadable-byte drift")
    return result, {"section": name.decode(), "offset": start, "length": end - start,
                    "program_segments_byte_identical": True,
                    "before": hashlib.sha256(data).hexdigest(),
                    "after": hashlib.sha256(result).hexdigest()}


def scan(path):
    data = path.read_bytes()
    c.require(not LOCAL_PATH.search(data) and not KEY.search(data) and not PRIVATE_IP.search(data),
              f"publication scan rejected {path.name}")


def prepare(platform, base, lock, out):
    c.pin(platform / "candidate.sha256", OLD_MANIFEST)
    c.pin(lock, BASE_LOCK)
    c.require(not out.exists() and out.parent.is_dir(), "output exists or parent absent")
    inventory = c.manifest_lines((platform / "candidate.sha256").read_text(), "root/")
    actual = c.regular_tree(platform / "root")
    c.require(set(actual) == set(inventory), "platform coverage mismatch")
    with tempfile.TemporaryDirectory(prefix=".public-ci-", dir=out.parent) as tmp:
        stage = Path(tmp) / "inputs"
        root = stage / "platform/root"
        root.mkdir(parents=True)
        for directory in ("tmp", "dev", "proc", "sys", "run"):
            (root / directory).mkdir()
        modified = None
        for name, src in actual.items():
            dest = root / name
            c.checked_copy(src, dest, inventory[name])
            c.arm_elf(dest)
            if name == REDACT_FILE:
                c.require(inventory[name] == REDACT_SHA, "unexpected libdrm binary")
                data, modified = redact_debug(dest.read_bytes())
                dest.write_bytes(data)
            scan(dest)
        c.require(modified is not None, "missing expected debug metadata")
        rows = [f"{c.sha(p)}  root/{name}" for name, p in c.regular_tree(root).items()]
        manifest = stage / "platform/candidate.sha256"
        manifest.write_text("\n".join(sorted(rows, key=lambda x: x.split("  ", 1)[1])) + "\n")
        derivative = c.manifest_lines(manifest.read_text(), "root/")
        c.require({name for name in inventory if inventory[name] != derivative[name]} == {REDACT_FILE},
                  "unexpected platform byte changes")
        base = base.resolve(strict=True)
        base_rows = json.loads(lock.read_text())
        for row in base_rows.values():
            name = c.safe_path(row["source"])
            src = c.base_file(base, name)
            dest = stage / "base" / name
            c.require(src.stat().st_mode & 0o777 == row["mode"], "dependency mode drift")
            c.checked_copy(src, dest, row["sha256"])
            c.arm_elf(dest)
            scan(dest)
        # Generate original, deterministic-in-content test media, not a local
        # user's clip. Record the exact encoded byte identity, not an assumption
        # that different FFmpeg versions produce identical archives.
        fixture = stage / "fixture.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=160x96:rate=24", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=48000", "-t", "2",
                        "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                        "-g", "24", "-bf", "2", "-c:a", "aac", "-b:a", "64k",
                        "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
                        "-flags:a", "+bitexact", str(fixture)], check=True, timeout=30)
        scan(fixture)
        receipt = {"schema": "sl101-ci-public-inputs-v1", "deployment_allowed": False,
                   "original_platform_manifest": OLD_MANIFEST,
                   "platform_manifest": c.sha(manifest), "redacted_file": REDACT_FILE,
                   "redaction": modified, "dependency_lock": BASE_LOCK,
                   "platform_files": len(inventory), "dependency_files": len(base_rows),
                   "fixture_sha256": c.sha(fixture),
                   "fixture": "2s generated test pattern + sine; 160x96, 24fps, H264/AAC"}
        (stage / "publication.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
        stage.rename(out)
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for n in ("platform", "base", "lock", "out"):
        p.add_argument("--" + n, type=Path, required=True)
    a = p.parse_args()
    prepare(a.platform, a.base, a.lock, a.out)
