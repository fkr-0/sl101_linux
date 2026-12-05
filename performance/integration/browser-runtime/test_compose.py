"""Fail-closed controls for the platform-owned browser runtime composer."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest

import compose as c


def arm_header():
    h = bytearray(52)
    h[:6] = bytes([127, 69, 76, 70, 1, 1])
    struct.pack_into("<H", h, 18, 40)
    struct.pack_into("<I", h, 36, 0x05000400)
    return bytes(h)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ComposeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = "a" * 40
        self.version = "usr/lib/libWPEWebKit-2.0.so.1.11.5"
        self.profile = ("depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                        "runtime_jit_default=OFF",
                        "patch=0001-acceleratedsurface-depth-only-fallback.patch " + "1" * 64,
                        "patch=0004-texturemapper-repaint-discriminator.patch " + "2" * 64)

    def archive(self, *, change=None, profile=None, bad_manifest=False, link=None, extra=None):
        raw = ("\n".join(profile or self.profile) + "\n").encode()
        files = {name: arm_header() if not name.endswith(".gresource") else b"resource"
                 for name in c.WPE_REQUIRED - {"usr/lib/libWPEWebKit-2.0.so.1"}}
        files[self.version] = arm_header()
        files["usr/include/unshipped.h"] = b"header"
        sums = "\n".join(digest(data) + "  ./" + name for name, data in files.items()) + "\n"
        marker = {"source_sha": self.source, "upstream_wpewebkit": "2.54.2",
                  "target": "armv7-unknown-linux-musleabihf",
                  "runtime_qualification": "UNQUALIFIED", "device_deployment": "FORBIDDEN",
                  "source_profile_sha256": digest(raw)}
        if change:
            marker.update(change)
        meta = {"CANDIDATE-ONLY.txt": "\n".join(f"{k}={v}" for k, v in marker.items()).encode(),
                "GSTREAMER-VERSION.txt": b"GStreamer 1.26.3",
                "ALPINE-PACKAGES.txt": "\n".join(
                    name + "-1.26.3-r0 - fixture" for name in
                    ("gstreamer", "gst-plugins-base", "gst-plugins-good", "gst-plugins-bad", "gst-libav")).encode(),
                "STAGED-SHA256SUMS.txt": (sums + ("0" * 64 + "  ./unexpected\n" if bad_manifest else "")).encode(),
                "SOURCE-PROFILE.txt": raw}
        archive = self.root / "wpe.tar"
        with tarfile.open(archive, "w") as tar:
            for name, data in [(("stage/" + p), v) for p, v in files.items()] + list(meta.items()):
                m = tarfile.TarInfo(name)
                m.size = len(data)
                m.mode = 0o755
                tar.addfile(m, io.BytesIO(data))
            for name, target in (("usr/lib/libWPEWebKit-2.0.so.1", link or Path(self.version).name),
                                 ("usr/lib/libWPEWebKit-2.0.so", "libWPEWebKit-2.0.so.1")):
                m = tarfile.TarInfo("stage/" + name)
                m.type, m.linkname = tarfile.SYMTYPE, target
                tar.addfile(m)
            if extra:
                m = tarfile.TarInfo(extra)
                m.size = 0
                tar.addfile(m, io.BytesIO(b""))
        return archive, digest(raw)

    def extract(self, **kw):
        archive, profile = self.archive(**kw)
        out = self.root / "out"
        out.mkdir()
        return c.extract_wpe(archive, c.sha(archive), self.source, profile, False, out)

    def test_exact_stage_and_runtime_only(self):
        receipt = self.extract()
        out = self.root / "out"
        self.assertEqual(receipt["source"], self.source)
        self.assertEqual(c.sha(out / self.version), c.sha(out / "usr/lib/libWPEWebKit-2.0.so.1"))
        self.assertFalse((out / "usr/include/unshipped.h").exists())

    def test_exact_followup_archive_profile(self):
        self.source = c.FOLLOWUP_WPE
        self.profile = ("depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                        "runtime_jit_default=OFF", *c.FOLLOWUP_PATCHES)
        receipt = self.extract()
        self.assertEqual(receipt["source"], c.FOLLOWUP_WPE)
        self.assertEqual(receipt["profile_sha256"], c.FOLLOWUP_PROFILE)

    def test_followup_archive_wrong_source_rejected(self):
        self.profile = ("depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                        "runtime_jit_default=OFF", *c.FOLLOWUP_PATCHES)
        with self.assertRaisesRegex(ValueError, "source profile"):
            self.extract()

    def test_unsafe_paths(self):
        for name in ("", ".", "../x", "/x", "a//b", "a/../b", "a/./b", "a\nb"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                c.safe_path(name)

    def test_duplicate_manifest(self):
        row = "a" * 64 + "  root/bin/sh"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            c.manifest_lines(row + "\n" + row, "root/")

    def test_manifest_extra_rejected(self):
        with self.assertRaisesRegex(ValueError, "coverage"):
            self.extract(bad_manifest=True)

    def test_wrong_profile_rejected(self):
        with self.assertRaisesRegex(ValueError, "source profile"):
            self.extract(profile=(*self.profile, "live=1"))

    def test_wrong_source_rejected(self):
        with self.assertRaisesRegex(ValueError, "identity"):
            self.extract(change={"source_sha": "b" * 40})

    def test_forbidden_promotion_rejected(self):
        with self.assertRaisesRegex(ValueError, "policy"):
            self.extract(change={"device_deployment": "ALLOWED"})

    def test_link_escape_rejected(self):
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.extract(link="../../outside")

    def test_archive_extra_path_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsafe"):
            self.extract(extra="stage/../../outside")

    def test_duplicate_archive_member_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.extract(extra="stage/" + self.version)

    def test_new_archive_cannot_claim_historical(self):
        archive, _ = self.archive()
        with self.assertRaisesRegex(ValueError, "historical"):
            c.extract_wpe(archive, c.sha(archive), self.source, None, True, self.root / "out")

    def test_wrong_archive_pin_rejected_before_extract(self):
        archive, profile = self.archive()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            c.extract_wpe(archive, "0" * 64, self.source, profile, False, self.root / "out")
        self.assertFalse((self.root / "out").exists())

    def test_base_link_escape_and_copy_collision(self):
        base = self.root / "base"
        base.mkdir()
        outside = self.root / "outside"
        outside.write_bytes(b"secret")
        (base / "link").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "escapes"):
            c.base_file(base, "link")
        with self.assertRaisesRegex(ValueError, "collision"):
            c.checked_copy(outside, outside, c.sha(outside))

    def test_seal_negative_controls(self):
        out = self.root / "out"
        root = out / "root"
        root.mkdir(parents=True)
        (root / "file").write_bytes(b"one")
        lock = out / "base-lock.json"
        lock.write_text("{}")
        receipt = {"schema": c.SCHEMA, "qualification": "UNQUALIFIED",
                   "deployment_allowed": False, "hardware_qualified": False,
                   "platform_manifest_sha256": c.PLATFORM_MANIFEST,
                   "base_lock_sha256": c.sha(lock), "files": c.inventory(root)}
        manifest = out / "manifest.json"
        manifest.write_text(json.dumps(receipt))
        args = argparse.Namespace(output=out, manifest_sha=c.sha(manifest))
        c.verify(args)
        (root / "file").write_bytes(b"two")
        with self.assertRaisesRegex(ValueError, "inventory drift"):
            c.verify(args)
        (root / "file").write_bytes(b"one")
        (root / "unexpected").symlink_to("file")
        with self.assertRaisesRegex(ValueError, "symlink"):
            c.verify(args)


if __name__ == "__main__":
    unittest.main()
