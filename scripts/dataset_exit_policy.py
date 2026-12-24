"""Fail-closed exceptions for archived, quarantined source defects.

Only two verified cases may become warnings: a session-cost snapshot change
during pagination, and duplicate apps on a known all-zero source day.
"""
import json
from pathlib import Path
from dataset_versions import batches, inspect_batch, safe_path
from dataset_zero_usage import INDEX, verify_known_gap_duplicate


def verified_warnings(root, report, validate):
    root = Path(root)
    outcomes = report.get('task_outcomes', [])
    failures = [x for x in outcomes if x['status'] in ('invalid_response', 'source_error', 'deferred_error')]
    expected = sum(report['outcomes'].get(s, 0) for s in ('invalid_response', 'source_error', 'deferred_error'))
    if len(failures) != expected:
        raise ValueError('failure_accounting_mismatch')
    state = json.loads((root / 'checkpoint.json').read_bytes())
    warnings = []
    for failure in failures:
        current = state['tasks'][failure['task_id']]
        if current != failure['outcome']:
            raise ValueError('checkpoint_outcome_mismatch')
        # Preserve the existing normal Retry-After stop, but never let it hide
        # an unrelated failure from earlier in this run.
        if current.get('status') == 'deferred_error' and report.get('blocked') == 'http_429':
            attempt = json.loads(safe_path(root, current['last_attempt']).read_bytes())
            if attempt.get('http_status') == 429:
                continue
        if current.get('endpoint') == 'app-rankings':
            verify_known_gap_duplicate(root, current, validate)
            index = json.loads((root / INDEX).read_bytes())
            marked = [s for s in index['slices'] if s['task_id'] == failure['task_id']]
            if (len(marked) != 1 or marked[0]['classification'] != 'known_source_gap'
                    or marked[0]['research_eligible'] is not False
                    or marked[0]['attempt_paths'] != current['pages'] + [current['last_attempt']]):
                raise ValueError('source_gap_not_quarantined')
            warnings.append('app-rankings source gap: every value is zero on ' + current['params']['end_date']
                            + '; archived, marked unusable, not zero usage. Task ' + failure['task_id'])
            continue
        if (current.get('endpoint') != 'session-cost' or current.get('status') != 'invalid_response'
                or current.get('reason') != 'snapshot_changed_during_pagination'):
            raise ValueError('unhandled_failure')
        paths = current['pages'] + [current['last_attempt']]
        matches = [b for b in batches(root) if b['attempt_paths'] == paths]
        if len(matches) != 1:
            raise ValueError('batch_not_identified')
        manifest, rows = inspect_batch(root, matches[0], validate)
        saved = json.loads((root / 'versions/session-cost' / (manifest['batch_id'] + '.json')).read_bytes())
        if saved != manifest:
            raise ValueError('version_manifest_mismatch')
        if (manifest['status'] != 'inconsistent' or manifest['completeness'] != 'unconfirmed'
                or manifest['research_eligible'] is not False or rows
                or manifest['reasons'] != ['snapshot_changed_during_pagination']
                or not all(p['integrity_valid'] for p in manifest['pages'])):
            raise ValueError('unsafe_warning_downgrade')
        warnings.append('session-cost snapshot inconsistent; archived and excluded from complete research data. Batch '
                        + manifest['batch_id'])
    return warnings


def exit_code(root, report, validate):
    if report.get('blocked') == 'authentication_or_access':
        return 1
    try:
        warnings = verified_warnings(root, report, validate)
    except (ValueError, KeyError, TypeError, OSError, EOFError):
        return 1
    return 75 if warnings else 0
