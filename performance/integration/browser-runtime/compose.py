#!/usr/bin/env python3
"""Compose a private WPE + pinned SL101 media runtime; never install or promote it.

The platform runtime is authoritative for Grate, libdrm, GstGL and its
selected GStreamer plugins. Only missing ordinary ELF dependencies are
taken from an explicitly locked dependency root. The historical control
can generate that lock, but cannot masquerade as the new source build.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import tarfile
import tempfile

SCHEMA = "sl101-browser-runtime-composition-v1"
PLATFORM_MANIFEST = "e51d53bbfafd6fbf3d0c56806e18efc1afe20c707bcbb6d34a9126e2cd2a6f2d"
CI_PLATFORM_MANIFEST = "8e7181339cd6a0d24d00603d40903cf881a956531894987ac77fedded26bffff"
PLATFORM_MANIFESTS = {PLATFORM_MANIFEST, CI_PLATFORM_MANIFEST}
HISTORICAL_WPE = "5ea882d4fa5f18a22ee4836782cb9073533b34dc"
HISTORICAL_ARCHIVE = "387668ae3bd247bba6bb152186473d04aed2afa212a320e0ad52d54103614929"
DIAGNOSTIC_WPE = "fc8a5242284fc6b3c571c76af9f4ee1d0a037223"
DIAGNOSTIC_PROFILE = "2e148843366d72590fb085de1aac2f0a9e714ef9cf867c3c5ca69431d8192291"
DIAGNOSTIC_PATCH = "87f6f8d66d538c1aa1963a6655aa3acc047da2bdcbc6a4c8c75970d62c8d6c92"
FOLLOWUP_WPE = "5bc130fae9fc5f5358de225e8d82da368962b045"
FOLLOWUP_PROFILE = "3d41f728f75945a5e147edbc7ca66857c594743309a840a760a61eef1c065081"
FOLLOWUP_PATCHES = (
    "patch=0001-acceleratedsurface-depth-only-fallback.patch d78199b298fc751b5b4085e4ec14a956984ce00b3683ff81b4ed88d9deca089d",
    "patch=0004-texturemapper-repaint-discriminator.patch 5d5d87476da26267f977fd81254349b47eb5ad27eef21df33f940eac0f47693b",
    "patch=0005-presentation-boundary-trace.patch 5657e19a2682c08b8122feaa933b456427aac6d8e28a8cb2ef3d832a00798c90",
    "patch=0006-w7-media-sync-observation.patch c8cafb3efddcc4024e6e01c8d3264c3e9f0fc67169969d4207a3fb0fec96872a",
    "patch=0007-w8-i420-path-observation.patch f5756aa36316d989373bc6aae1cd7cc5edb4e12994d0e2c6cb8161420316cd47",
)

DIGEST = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
SONAME = re.compile(r"[A-Za-z0-9_.+-]+")
MAX_BYTES = 512 * 1024**2
LIB_DIRS = ("opt/grate/lib", "usr/lib", "usr/lib/pulseaudio", "lib")
WPE_DIR = "usr/libexec/nuraloumi/browser/"
WPE_REQUIRED = {
    WPE_DIR + "nurabrowser-core",
    WPE_DIR + "libexec/WPEWebProcess",
    WPE_DIR + "libexec/WPENetworkProcess",
    "usr/lib/wpe-webkit-2.0/injected-bundle/libWPEInjectedBundle.so",
    "usr/share/wpe-webkit-2.0/inspector.gresource",
    "usr/lib/libWPEWebKit-2.0.so.1",
}
META = {"CANDIDATE-ONLY.txt", "STAGED-SHA256SUMS.txt", "SOURCE-PROFILE.txt",
        "GSTREAMER-VERSION.txt", "GSTREAMER-FACTORIES.txt", "ALPINE-PACKAGES.txt"}
FORBIDDEN_LIB = re.compile(r"lib(?:GL(?:\.so|X|dispatch)|OpenGL|gallium-25\.1)")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pin(path, expected):
    require(DIGEST.fullmatch(expected) and path.is_file() and not path.is_symlink(),
            f"invalid pin or nonregular input: {path.name}")
    require(sha(path) == expected, f"digest mismatch: {path.name}")


def safe_path(name):
    p = PurePosixPath(name)
    require(p.parts and not p.is_absolute() and ".." not in p.parts
            and str(p) == name and not any(c in name for c in "\n\r\x00"),
            f"unsafe member: {name!r}")
    return name


def manifest_lines(text, prefix):
    rows = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        require(m is not None, "malformed SHA256 inventory")
        digest, name = m.groups()
        require(name.startswith(prefix), "unexpected inventory prefix")
        name = safe_path(name[len(prefix):])
        require(name not in rows, f"duplicate inventory member: {name}")
        rows[name] = digest
    require(bool(rows), "empty inventory")
    return rows


def regular_tree(root):
    require(root.is_dir() and not root.is_symlink(), "invalid input root")
    result = {}
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), f"unexpected input symlink: {p.relative_to(root)}")
        if p.is_file():
            result[str(p.relative_to(root))] = p
        else:
            require(p.is_dir(), f"special file: {p.relative_to(root)}")
    return result


def arm_elf(path):
    with path.open("rb") as f:
        h = f.read(52)
    require(len(h) == 52 and h[:6] == b"\x7fELF\x01\x01"
            and struct.unpack_from("<H", h, 18)[0] == 40
            and struct.unpack_from("<I", h, 36)[0] == 0x05000400,
            f"not ARM EABI5 hardfloat: {path.name}")


def checked_copy(src, dest, expected):
    require(not dest.exists() and not dest.is_symlink(), f"collision: {dest.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    dest.chmod(src.stat().st_mode & 0o777)
    require(sha(dest) == expected, f"changed input: {src.name}")


def platform_copy(platform, root):
    manifest = platform / "candidate.sha256"
    require(sha(manifest) in PLATFORM_MANIFESTS, "unknown platform manifest")
    pin(manifest, sha(manifest))
    expected = manifest_lines(manifest.read_text(), "root/")
    actual = regular_tree(platform / "root")
    require(set(actual) == set(expected), "platform manifest coverage mismatch")
    require(sum(p.stat().st_size for p in actual.values()) <= 160 * 1024**2,
            "platform byte budget exceeded")
    for name, src in actual.items():
        dest = root / name
        checked_copy(src, dest, expected[name])
        arm_elf(dest)
    require(expected["usr/lib/libgstgl-1.0.so.0"] ==
            expected["usr/lib/libgstgl-1.0.so.0.2603.0"], "GstGL alias mismatch")
    return expected


def runtime_member(name):
    return (name in WPE_REQUIRED or name == "usr/bin/WPEWebDriver"
            or re.fullmatch(r"usr/lib/libWPEWebKit-2\.0\.so(?:\.1(?:\.[0-9]+)+)?", name)
            is not None)


def key_values(text):
    result = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        require(sep and key and key not in result, "malformed/duplicate metadata")
        result[key] = value
    return result


def validate_profile(raw, marker, expected, diagnostic=False, followup=False):
    require(not (diagnostic and followup), "conflicting profile modes")
    require(hashlib.sha256(raw).hexdigest() == expected
            and marker.get("source_profile_sha256") == expected, "source profile mismatch")
    lines = raw.decode("ascii").splitlines()
    if followup:
        require(expected == FOLLOWUP_PROFILE and marker.get("source_sha") == FOLLOWUP_WPE
                and lines == ["depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                              "runtime_jit_default=OFF", *FOLLOWUP_PATCHES],
                "unapproved W7/W8 follow-up profile")
        return
    require(lines[:5] == ["depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                          "runtime_jit_default=OFF"] and len(lines) == (8 if diagnostic else 7),
            "wrong baseline source profile")
    for row, name in zip(lines[5:], (
        "0001-acceleratedsurface-depth-only-fallback.patch",
        "0004-texturemapper-repaint-discriminator.patch",
    )):
        require(re.fullmatch(r"patch=" + re.escape(name) + r" [0-9a-f]{64}", row),
                "unexpected baseline patch selection")
    if diagnostic:
        require(expected == DIAGNOSTIC_PROFILE and marker.get("source_sha") == DIAGNOSTIC_WPE
                and lines[7] == "patch=0005-presentation-boundary-trace.patch " + DIAGNOSTIC_PATCH,
                "unapproved presentation diagnostic profile")


def extract_wpe(archive, archive_sha, source, profile_sha, historical, root):
    pin(archive, archive_sha)
    require(archive.stat().st_size <= 256 * 1024**2, "WPE archive too large")
    require(COMMIT.fullmatch(source), "invalid WPE source revision")
    if historical:
        require(source == HISTORICAL_WPE and archive_sha == HISTORICAL_ARCHIVE
                and profile_sha is None, "historical control must use exact historical bytes")
    else:
        require(source != HISTORICAL_WPE and profile_sha is not None
                and DIGEST.fullmatch(profile_sha), "new source/profile pin required")
    files, meta, links, seen, selected = {}, {}, {}, set(), set()
    total = 0
    with tarfile.open(archive, "r:*") as tar:
        for member in tar:
            name = safe_path(member.name.rstrip("/"))
            require(name not in seen, f"duplicate archive member: {name}")
            seen.add(name)
            if member.isdir():
                require(name == "stage" or name.startswith("stage/"), "unexpected directory")
                continue
            if name in META:
                require(member.isfile() and member.size <= 1024**2, "invalid metadata")
                meta[name] = tar.extractfile(member).read()
                continue
            require(name.startswith("stage/"), f"unexpected member: {name}")
            name = name[6:]
            if member.issym():
                require(name in {"usr/lib/libWPEWebKit-2.0.so", "usr/lib/libWPEWebKit-2.0.so.1"}
                        and SONAME.fullmatch(member.linkname), "unexpected stage symlink")
                links[name] = member.linkname
                continue
            require(member.isfile() and 0 <= member.size <= 192 * 1024**2,
                    "invalid stage file")
            total += member.size
            require(total <= 256 * 1024**2, "stage byte budget exceeded")
            output = root / name if runtime_member(name) else None
            if output:
                require(not output.exists() and not output.is_symlink(), "stage/platform collision")
                output.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as f:
                h = hashlib.sha256()
                if output:
                    with output.open("xb") as out:
                        while block := f.read(1024**2):
                            h.update(block)
                            out.write(block)
                    output.chmod(member.mode & 0o777)
                    if not name.endswith(".gresource"):
                        arm_elf(output)
                    selected.add(name)
                else:
                    while block := f.read(1024**2):
                        h.update(block)
                files[name] = h.hexdigest()
    require(manifest_lines(meta["STAGED-SHA256SUMS.txt"].decode(), "./") == files,
            "WPE staged file coverage/hash mismatch")
    marker = key_values(meta["CANDIDATE-ONLY.txt"].decode())
    require(marker.get("source_sha") == source
            and marker.get("upstream_wpewebkit") == "2.54.2"
            and marker.get("target") == "armv7-unknown-linux-musleabihf"
            and marker.get("runtime_qualification") == "UNQUALIFIED"
            and marker.get("device_deployment") == "FORBIDDEN",
            "WPE candidate identity or policy mismatch")
    require(b"GStreamer 1.26.3" in meta["GSTREAMER-VERSION.txt"], "wrong GStreamer ABI")
    packages = meta["ALPINE-PACKAGES.txt"].decode().splitlines()
    for name in ("gstreamer", "gst-plugins-base", "gst-plugins-good",
                 "gst-plugins-bad", "gst-libav"):
        require(any(row.startswith(name + "-1.26.3-r0 ") for row in packages),
                f"wrong producer package ABI: {name}")
    if not historical:
        validate_profile(meta["SOURCE-PROFILE.txt"], marker, profile_sha,
                         diagnostic=(source == DIAGNOSTIC_WPE and profile_sha == DIAGNOSTIC_PROFILE),
                         followup=(source == FOLLOWUP_WPE and profile_sha == FOLLOWUP_PROFILE))
    # Resolve only the WPE SONAME aliases, inside the new root; do not extract
    # arbitrary symbolic links from either archive.
    versions = [n for n in selected if re.fullmatch(
        r"usr/lib/libWPEWebKit-2\.0\.so\.1(?:\.[0-9]+)+", n)]
    require(len(versions) == 1, "expected exactly one WPE shared object")
    require(links == {"usr/lib/libWPEWebKit-2.0.so": "libWPEWebKit-2.0.so.1",
                      "usr/lib/libWPEWebKit-2.0.so.1": Path(versions[0]).name},
            "unexpected WPE SONAME alias chain")
    # Keep regular files only: a SONAME alias is an identical private copy.
    # Hardlinks avoid allocating another 127 MB and cannot leave the new root.
    for name in links:
        os.link(root / versions[0], root / name)
        selected.add(name)
    require(WPE_REQUIRED <= selected, "missing required WPE runtime component")
    return {"source": source, "archive_sha256": archive_sha, "profile_sha256": profile_sha,
            "marker": marker, "selected": sorted(selected),
            "stage_inventory_sha256": hashlib.sha256(meta["STAGED-SHA256SUMS.txt"]).hexdigest(),
            "producer_packages_sha256": hashlib.sha256(meta["ALPINE-PACKAGES.txt"]).hexdigest()}


def needed(path):
    result = subprocess.run(["readelf", "-d", str(path)], capture_output=True,
                            text=True, timeout=15, check=True)
    names = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", result.stdout)
    for name in names:
        require(SONAME.fullmatch(name) and name not in {".", ".."}
                and not FORBIDDEN_LIB.match(name), f"forbidden dependency: {name}")
    return names


def base_file(base, relative):
    path = (base / relative).resolve(strict=True)
    require(path.is_relative_to(base) and path.is_file(), f"dependency escapes base: {relative}")
    return path


def add_dependencies(root, base, expected):
    observed = {}
    total = 0

    def add(relative, target):
        nonlocal total
        source = base_file(base, relative)
        total += source.stat().st_size
        require(len(observed) < 128 and total <= 192 * 1024**2, "base dependency budget exceeded")
        digest = sha(source)
        row = {"sha256": digest, "source": str(source.relative_to(base)),
               "mode": source.stat().st_mode & 0o777}
        require(expected is None or expected.get(target) == row,
                f"unlocked dependency: {target}")
        checked_copy(source, root / target, digest)
        arm_elf(root / target)
        observed[target] = row

    for binary in ("bwrap", "xdg-dbus-proxy"):
        add("usr/bin/" + binary, "usr/bin/" + binary)
    # ELF dependency names are resolved inside the private root first; the
    # base never overwrites platform or WPE bytes. No stock GL/GLX fallback.
    pending = [p for p in root.rglob("*") if p.is_file() and p.suffix != ".gresource"]
    scanned = set()
    while pending:
        path = pending.pop()
        identity = (path.stat().st_dev, path.stat().st_ino)
        if identity in scanned:
            continue
        scanned.add(identity)
        arm_elf(path)
        for name in needed(path):
            found = [root / d / name for d in LIB_DIRS if (root / d / name).is_file()]
            if found:
                require(len(found) == 1 or len({sha(p) for p in found}) == 1,
                        f"ambiguous dependency: {name}")
                continue
            target = "usr/lib/" + name
            if expected is not None:
                require(target in expected, f"unlocked dependency {name} for {path.name}")
                relative = safe_path(expected[target]["source"])
            else:
                candidates = [d + "/" + name for d in ("usr/lib", "lib", "usr/lib/pulseaudio")
                              if (base / d / name).is_file()]
                require(bool(candidates), f"missing dependency {name} for {path.name}")
                relative = candidates[0]
            add(relative, target)
            pending.append(root / "usr/lib" / name)
    require(expected is None or observed == expected, "base lock coverage mismatch")
    return observed


def inventory(root):
    return {name: {"sha256": sha(p), "mode": stat.S_IMODE(p.stat().st_mode)}
            for name, p in regular_tree(root).items()}


def compose(args):
    out = args.output.resolve()
    require(not out.exists() and out.parent.is_dir(), "output exists or parent absent")
    require(shutil.disk_usage(out.parent).free >= 768 * 1024**2, "insufficient private staging space")
    base = args.base.resolve(strict=True)
    expected = None
    if args.base_lock:
        pin(args.base_lock, args.base_lock_sha)
        expected = json.loads(args.base_lock.read_text())
        require(isinstance(expected, dict), "invalid base lock")
    else:
        require(args.historical_control, "new candidate requires pinned dependency base lock")
    with tempfile.TemporaryDirectory(prefix=".browser-runtime-", dir=out.parent) as temp:
        stage = Path(temp) / "assembled"
        root = stage / "root"
        root.mkdir(parents=True)
        for name in ("tmp", "dev", "proc", "sys", "run", "etc"):
            (root / name).mkdir()
        platform = platform_copy(args.platform, root)
        wpe = extract_wpe(args.wpe, args.wpe_sha, args.wpe_source, args.profile_sha,
                          args.historical_control, root)
        dependencies = add_dependencies(root, base, expected)
        files = inventory(root)
        # Hardlink alias sizes count once; output budget excludes no actual data.
        total = sum(p.stat().st_size for p in {p.stat().st_ino: p for p in root.rglob("*")
                    if p.is_file()}.values())
        require(total <= MAX_BYTES, "joined runtime byte budget exceeded")
        require(all(files[n]["sha256"] == digest for n, digest in platform.items()),
                "platform bytes changed during join")
        lock = stage / "base-lock.json"
        lock.write_text(json.dumps(dependencies, indent=2, sort_keys=True) + "\n")
        receipt = {"schema": SCHEMA, "qualification": "UNQUALIFIED",
                   "deployment_allowed": False, "hardware_qualified": False,
                   "historical_control": args.historical_control,
                   "wpe": wpe, "platform_manifest_sha256": sha(args.platform / "candidate.sha256"),
                   "base_lock_sha256": sha(lock), "files": files, "unique_bytes": total,
                   "missing": ["browser dlopen/resource closure", "sandbox", "physical pixels",
                               "physical A/V performance", "independent release review"]}
        (stage / "manifest.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        require(not out.exists() and not out.is_symlink(), "output appeared during composition")
        stage.rename(out)
    print("COMPOSITION_ONLY", sha(out / "manifest.json"), len(files), total)


def verify(args):
    pin(args.output / "manifest.json", args.manifest_sha)
    receipt = json.loads((args.output / "manifest.json").read_text())
    require(receipt["schema"] == SCHEMA and receipt["deployment_allowed"] is False
            and receipt["hardware_qualified"] is False
            and receipt["qualification"] == "UNQUALIFIED"
            and receipt["platform_manifest_sha256"] in PLATFORM_MANIFESTS, "invalid receipt policy")
    pin(args.output / "base-lock.json", receipt["base_lock_sha256"])
    require(inventory(args.output / "root") == receipt["files"], "runtime inventory drift")
    print("SEALED_BYTES_VERIFIED", len(receipt["files"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    build = subs.add_parser("compose")
    for name in ("platform", "wpe", "base", "output"):
        build.add_argument("--" + name, type=Path, required=True)
    for name in ("wpe-sha", "wpe-source"):
        build.add_argument("--" + name, required=True)
    build.add_argument("--profile-sha")
    build.add_argument("--base-lock", type=Path)
    build.add_argument("--base-lock-sha")
    build.add_argument("--historical-control", action="store_true")
    check = subs.add_parser("verify")
    check.add_argument("--output", type=Path, required=True)
    check.add_argument("--manifest-sha", required=True)
    args = parser.parse_args()
    if args.operation == "compose":
        require(bool(args.base_lock) == bool(args.base_lock_sha), "base lock and SHA required together")
        compose(args)
    else:
        verify(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise SystemExit(f"COMPOSITION_REJECTED: {error}")
