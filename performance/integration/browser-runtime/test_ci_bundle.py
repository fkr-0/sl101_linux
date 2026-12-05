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
