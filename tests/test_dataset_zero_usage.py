import datetime as dt
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import dataset_exit_policy as policy
import dataset_zero_usage as zero
import test_collect_datasets as fixtures

m, ok, NOW = fixtures.m, fixtures.ok, fixtures.NOW
GAP = '2025-07-15'
ZERO = {'total_tokens': '0', 'total_requests': 0}


class ZeroUsageTests(unittest.TestCase):
    setUp = fixtures.Tests.setUp
    tearDown = fixtures.Tests.tearDown
    collector = fixtures.Tests.collector

    def task(self, day=GAP, **extra):
        return m.task('app-rankings', dict(start_date=day, end_date=day, sort='popular', **extra), 'app-rankings')

    def page(self, first, count, day=GAP, **values):
        return ok([dict(ZERO, app_id=first + i, **values) for i in range(count)], {'start_date': day, 'end_date': day})

    def duplicate(self, day=GAP, second=None):
        """Page two starts at app 90, so ten apps repeat from page one."""
        c = self.collector([self.page(0, 100, day), second or self.page(90, 100, day)])
        t = self.task(day)
        c.collect(t)
        zero.write_index(self.root, c.state['tasks'], m.validate)
        return c, c.state['tasks'][t['id']]

    def code(self, c):
        return policy.exit_code(self.root, c.run, m.validate)

    def edit_index(self, change):
        path = self.root / zero.INDEX
        index = json.loads(path.read_bytes())
        change(index)
        m.write_json(path, index)

    def test_known_gap_is_warning_but_stays_invalid(self):
        c, state = self.duplicate()
        self.assertEqual(self.code(c), 75)
        self.assertEqual(state['status'], 'invalid_response')
        self.assertIn(GAP, policy.verified_warnings(self.root, c.run, m.validate)[0])

    def test_known_gap_retried_after_ninety_days(self):
        _, state = self.duplicate()
        self.assertEqual(state['retry_on'], str(NOW.date() + dt.timedelta(days=90)))

    def test_same_error_on_another_day_still_fails_and_retries_daily(self):
        c, state = self.duplicate('2025-07-16')
        self.assertEqual(self.code(c), 1)
        self.assertEqual(state['retry_on'], str(NOW.date() + dt.timedelta(days=1)))

    def test_one_non_zero_value_still_fails(self):
        for values in ({'total_tokens': '1'}, {'total_requests': 1}):
            rows = [dict(ZERO, app_id=90 + i) for i in range(100)]
            rows[50].update(values)
            c, state = self.duplicate(second=ok(rows, {'start_date': GAP, 'end_date': GAP}))
            self.assertEqual(self.code(c), 1)
            self.assertEqual(state['retry_on'], str(NOW.date() + dt.timedelta(days=1)))

    def test_other_errors_on_known_day_still_fail(self):
        for response in ((500, {}, b'error'), (404, {}, b'error'), (200, {}, b'{}')):
            c = self.collector([response])
            c.collect(self.task())
            zero.write_index(self.root, c.state['tasks'], m.validate)
            self.assertEqual(self.code(c), 1)

    def test_known_gap_does_not_hide_another_failure(self):
        c, _ = self.duplicate()
        c.transport = lambda url: (500, {}, b'error')
        c.collect(self.task('2025-07-16'))
        self.assertEqual(self.code(c), 1)

    def test_tampered_raw_fails(self):
        c, _ = self.duplicate()
        path = next((self.root / 'raw').rglob('*.gz'))
        path.write_bytes(path.read_bytes() + b'bad')
        self.assertEqual(self.code(c), 1)

    def test_missing_or_changed_quarantine_fails(self):
        c, _ = self.duplicate()
        self.edit_index(lambda i: i['slices'][0].update(research_eligible=True))
        self.assertEqual(self.code(c), 1)
        self.edit_index(lambda i: i['slices'].clear())
        self.assertEqual(self.code(c), 1)
        (self.root / zero.INDEX).unlink()
        self.assertEqual(self.code(c), 1)

    def test_complete_all_zero_slice_is_marked_without_changing_state(self):
        c = self.collector([self.page(0, 7)])
        t = self.task(category='coding')
        c.collect(t)
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        index = zero.write_index(self.root, c.state['tasks'], m.validate)
        self.assertEqual(c.state['tasks'][t['id']]['status'], 'complete')
        self.assertEqual([(s['task_id'], s['classification'], s['research_eligible']) for s in index['slices']],
                         [(t['id'], 'known_source_gap', False)])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(self.code(c), 0)

    def test_new_zero_day_is_suspected_and_normal_or_empty_is_not_listed(self):
        c = self.collector([self.page(0, 3, '2025-08-01'), ok([], {'start_date': '2025-08-02', 'end_date': '2025-08-02'}),
                            ok([{}, ZERO], {'start_date': '2025-08-03', 'end_date': '2025-08-03'})])
        for day in ('2025-08-01', '2025-08-02', '2025-08-03'):
            c.collect(self.task(day))
        index = zero.write_index(self.root, c.state['tasks'], m.validate)
        self.assertEqual(index['days'], {'2025-08-01': {'slices': 1, 'classification': 'suspected_source_gap'}})
        self.assertEqual(index['checked_slices'], 3)

    def test_corrupt_archive_is_reported_not_trusted(self):
        c = self.collector([self.page(0, 3)])
        c.collect(self.task())
        path = next((self.root / 'raw').rglob('*.gz'))
        path.write_bytes(b'bad')
        index = zero.write_index(self.root, c.state['tasks'], m.validate)
        self.assertFalse(index['slices'])
        self.assertEqual(len(index['unverified']), 1)

    def test_verify_command_prints_warnings(self):
        c, _ = self.duplicate()
        c.transport = lambda url: self.page(0, 3, '2025-08-01')
        c.collect(self.task('2025-08-01'))
        zero.write_index(self.root, c.state['tasks'], m.validate)
        m.write_json(self.root / 'latest-report.json', dict(c.run, lease='now'))
        script = Path(__file__).parents[1] / 'scripts/collect-datasets.py'
        result = subprocess.run([sys.executable, str(script), '--root', str(self.root), '--verify-exit-policy',
                                 '--lease', 'now'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('every value is zero on ' + GAP, result.stdout)
        self.assertIn('unreviewed source days; treat as missing: 2025-08-01 (1 days)', result.stdout)

    def test_execute_writes_index_without_extra_requests(self):
        c = self.collector([ok([{}])], limit=1)
        c.execute()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue((self.root / zero.INDEX).exists())


if __name__ == '__main__':
    unittest.main()
