import json
from pathlib import Path
import tempfile
import unittest
import ci_bundle as ci


class AdmissionTests(unittest.TestCase):
    def run_data(self):
        return {'id': 42, 'path': ci.WORKFLOW, 'status': 'completed', 'conclusion': 'success',
                'event': 'workflow_dispatch', 'head_repository': {'full_name': ci.REPO},
                'head_branch': 'main', 'head_sha': 'a' * 40}

    def test_exact_main(self):
        self.assertEqual(ci.admit(self.run_data(), 42), 'a' * 40)

    def test_reject_foreign_failed_or_untrusted(self):
        for field, value in [('id', 43), ('conclusion', 'failure'), ('status', 'in_progress'),
                             ('event', 'pull_request'), ('head_branch', 'test'), ('path', 'other'),
                             ('head_sha', 'bad'), ('head_repository', {'full_name': 'foreign/repo'})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ci.admit({**self.run_data(), field: value}, 42)

    def test_historical_only_exact_run(self):
        from compose import HISTORICAL_WPE
        run = {**self.run_data(), 'head_sha': HISTORICAL_WPE, 'head_branch': '32bit-jit', 'id': ci.HISTORICAL_RUN}
        self.assertEqual(ci.admit(run, ci.HISTORICAL_RUN, True), HISTORICAL_WPE)
        with self.assertRaises(ValueError):
            ci.admit(run, ci.HISTORICAL_RUN)
        with self.assertRaises(ValueError):
            ci.admit(self.run_data(), 42, True)

    def test_diagnostic_requires_exact_run_and_explicit_mode(self):
        import compose as c
        run = {**self.run_data(), 'head_sha': c.DIAGNOSTIC_WPE,
               'head_branch': ci.DIAGNOSTIC_BRANCH, 'id': ci.DIAGNOSTIC_RUN}
        self.assertEqual(ci.admit(run, ci.DIAGNOSTIC_RUN, diagnostic=True), c.DIAGNOSTIC_WPE)
        with self.assertRaises(ValueError):
            ci.admit(run, ci.DIAGNOSTIC_RUN)
        with self.assertRaises(ValueError):
            ci.admit(run, ci.DIAGNOSTIC_RUN, historical=True, diagnostic=True)
        for field, value in [('head_sha', 'a' * 40), ('head_branch', 'main'), ('status', 'in_progress'), ('conclusion', 'failure')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ci.admit({**run, field: value}, ci.DIAGNOSTIC_RUN, diagnostic=True)

    def test_diagnostic_profile_not_admitted_as_baseline(self):
        import compose as c
        raw = ("depth=1\nlive=0\njit=0\ncmake_jit=OFF\nruntime_jit_default=OFF\n"
               "patch=0001-acceleratedsurface-depth-only-fallback.patch d78199b298fc751b5b4085e4ec14a956984ce00b3683ff81b4ed88d9deca089d\n"
               "patch=0004-texturemapper-repaint-discriminator.patch 5d5d87476da26267f977fd81254349b47eb5ad27eef21df33f940eac0f47693b\n"
               "patch=0005-presentation-boundary-trace.patch " + c.DIAGNOSTIC_PATCH + "\n").encode()
        marker = {'source_sha': c.DIAGNOSTIC_WPE, 'source_profile_sha256': c.DIAGNOSTIC_PROFILE}
        c.validate_profile(raw, marker, c.DIAGNOSTIC_PROFILE, diagnostic=True)
        with self.assertRaises(ValueError):
            c.validate_profile(raw, marker, c.DIAGNOSTIC_PROFILE)
        with self.assertRaises(ValueError):
            c.validate_profile(raw, {**marker, 'source_sha': 'a' * 40}, c.DIAGNOSTIC_PROFILE, diagnostic=True)
        with self.assertRaises(ValueError):
            c.validate_profile(raw.replace(b'live=0', b'live=1'), marker, c.DIAGNOSTIC_PROFILE, diagnostic=True)

    def test_followup_requires_explicit_mode_and_exact_run_branch_source(self):
        import compose as c
        run = {**self.run_data(), 'head_sha': c.FOLLOWUP_WPE,
               'head_branch': ci.FOLLOWUP_BRANCH}
        self.assertEqual(ci.admit(run, 42, followup=True), c.FOLLOWUP_WPE)
        for kwargs in ({}, {'diagnostic': True}, {'historical': True},
                       {'followup': True, 'diagnostic': True},
                       {'followup': True, 'historical': True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ci.admit(run, 42, **kwargs)
        for field, value in [('id', 43), ('head_sha', c.DIAGNOSTIC_WPE),
                             ('head_branch', 'main'), ('status', 'in_progress'),
                             ('conclusion', 'failure'), ('event', 'pull_request'),
                             ('head_repository', {'full_name': 'foreign/repo'})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ci.admit({**run, field: value}, 42, followup=True)

    def test_followup_profile_strict_content_and_mode_separation(self):
        import compose as c
        lines = ["depth=1", "live=0", "jit=0", "cmake_jit=OFF",
                 "runtime_jit_default=OFF", *c.FOLLOWUP_PATCHES]
        raw = ("\n".join(lines) + "\n").encode()
        marker = {'source_sha': c.FOLLOWUP_WPE, 'source_profile_sha256': c.FOLLOWUP_PROFILE}
        c.validate_profile(raw, marker, c.FOLLOWUP_PROFILE, followup=True)
        for kwargs in ({}, {'diagnostic': True}, {'diagnostic': True, 'followup': True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                c.validate_profile(raw, marker, c.FOLLOWUP_PROFILE, **kwargs)
        for bad in (raw.replace(b'live=0', b'live=1'),
                    raw.replace(b'jit=0', b'jit=1'),
                    raw.replace(b'5657e19a2682c08b8122feaa933b456427aac6d8e28a8cb2ef3d832a00798c90',
                                c.DIAGNOSTIC_PATCH.encode()),
                    ("\n".join(lines[:-2] + lines[-2:][::-1]) + "\n").encode(),
                    ("\n".join(lines[:-1]) + "\n").encode()):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                c.validate_profile(bad, marker, c.FOLLOWUP_PROFILE, followup=True)
        for bad_marker in ({**marker, 'source_sha': c.DIAGNOSTIC_WPE},
                           {**marker, 'source_profile_sha256': c.DIAGNOSTIC_PROFILE}):
            with self.assertRaises(ValueError):
                c.validate_profile(raw, bad_marker, c.FOLLOWUP_PROFILE, followup=True)

    def test_wrong_seed_never_extracts(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); archive = p / 'bad'; archive.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                ci.extract_seed(archive, p / 'out')
            self.assertFalse((p / 'out').exists())

    def test_producer_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); (p / 'nurabrowser-wpe-musl-candidate.tar').write_bytes(b'wrong')
            (p / 'SHA256SUMS.txt').write_text('0' * 64 + '  /out/nurabrowser-wpe-musl-candidate.tar\n')
            with self.assertRaises(ValueError):
                ci.producer_archive(p)


if __name__ == '__main__':
    unittest.main()
