"""Offline detection of app-rankings slices whose every usage value is zero.

A non-empty ranking in which every app has zero tokens and zero requests is a
source gap, not an observation of zero usage. Nothing here sends requests or
rewrites raw responses, attempts or checkpoint states: the only output is a
derived index that research code must use to exclude these slices.
"""
import gzip
import json
from pathlib import Path

from dataset_versions import assert_public, encoded, safe_path, sha256

# Verified against archived responses from 2026-12-17 to 2026-12-23. The source
# also returns no rankings-daily rows for these exact days, and adjacent days
# are normal. Exact dates, not a pattern: a new date must be reviewed first.
KNOWN_SOURCE_GAPS = frozenset(('2025-06-15', '2025-07-15'))
DUPLICATE = 'duplicate_identity_across_pages'
INDEX = Path('quality') / 'app-rankings-zero-usage.json'
PAGE_SIZE = 100


def read_page(root, relative, validate):
    """Return (attempt, rows, identities) only after full integrity checks."""
    record = json.loads(safe_path(root, relative).read_bytes())
    if record.get('endpoint') != 'app-rankings' or record.get('http_status') != 200:
        raise ValueError('not_a_successful_app_rankings_attempt')
    archive = safe_path(root, record['raw_path']).read_bytes()
    if sha256(archive) != record['gzip_sha256']:
        raise ValueError('gzip_sha256_mismatch')
    raw = gzip.decompress(archive)
    if sha256(raw) != record['response_sha256'] or len(raw) != record['bytes']:
        raise ValueError('body_integrity_mismatch')
    body = json.loads(raw)
    assert_public(body)
    identities = validate(body, 'app-rankings', record['params'])
    if body['meta'] != record['meta'] or len(body['data']) != record['rows']:
        raise ValueError('attempt_body_mismatch')
    return record, body['data'], identities


def all_zero(rows):
    return bool(rows) and all(float(r['total_tokens']) == 0 and r['total_requests'] == 0 for r in rows)


def source_day(params):
    """The single UTC source day of a slice, or None for any other window."""
    day = params.get('end_date')
    return day if day and params.get('start_date') == day else None


def verify_known_gap_duplicate(root, outcome, validate):
    """Prove a duplicate-identity failure is only a verified zero-usage day.

    With every value tied at zero the source has no stable order, so apps move
    between two page requests. Raises ValueError for anything else, including
    the same error on another date or with any non-zero value.
    """
    root = Path(root)
    if (outcome.get('endpoint') != 'app-rankings' or outcome.get('status') != 'invalid_response'
            or outcome.get('reason') != DUPLICATE
            or source_day(outcome['params']) not in KNOWN_SOURCE_GAPS):
        raise ValueError('not_a_known_source_gap')
    paths = outcome['pages'] + [outcome['last_attempt']]
    if len(paths) != 2 or len({Path(p).parent for p in paths}) != 1:
        raise ValueError('unexpected_page_sequence')
    seen = []
    for number, relative in enumerate(paths):
        record, rows, identities = read_page(root, relative, validate)
        if record['params'] != dict(outcome['params'], limit=PAGE_SIZE, offset=number * PAGE_SIZE):
            raise ValueError('page_does_not_match_query')
        if not all_zero(rows):
            raise ValueError('non_zero_usage')
        seen.append(identities)
    if not seen[0] & seen[1]:
        raise ValueError('no_duplicate_identity')


def build_index(root, tasks, validate):
    """Recompute every zero-usage slice from archived bytes."""
    root = Path(root)
    slices, unverified, checked = [], [], 0
    for task_id, state in sorted(tasks.items()):
        if state.get('endpoint') != 'app-rankings' or not state.get('pages'):
            continue
        paths = list(state['pages'])
        if state.get('reason') == DUPLICATE and state.get('last_attempt'):
            paths.append(state['last_attempt'])
        checked += 1
        try:
            rows = []
            for relative in paths:
                rows.extend(read_page(root, relative, validate)[1])
        except (ValueError, KeyError, TypeError, OSError, EOFError) as exc:
            unverified.append({'task_id': task_id, 'params': state['params'], 'error': str(exc)})
            continue
        if not all_zero(rows):
            continue
        known = source_day(state['params']) in KNOWN_SOURCE_GAPS
        slices.append({'task_id': task_id, 'params': state['params'], 'collection_status': state['status'],
                       'attempt_paths': paths, 'returned_rows': len(rows),
                       'classification': 'known_source_gap' if known else 'suspected_source_gap',
                       'research_eligible': False})
    days = {}
    for item in slices:
        day = source_day(item['params']) or 'other'
        entry = days.setdefault(day, {'slices': 0, 'classification': item['classification']})
        entry['slices'] += 1
    return {'schema_version': 1, 'endpoint': 'app-rankings',
            'rule': 'Non-empty slice where every row has total_tokens = 0 and total_requests = 0. '
                    'Treat as missing source data, never as zero usage. Raw responses are unchanged.',
            'checked_slices': checked, 'days': days, 'slices': slices, 'unverified': unverified}


def write_index(root, tasks, validate):
    index = build_index(root, tasks, validate)
    destination = Path(root) / INDEX
    payload = encoded(index) + b'\n'
    if not destination.exists() or destination.read_bytes() != payload:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix('.json.tmp')
        temporary.write_bytes(payload)
        temporary.replace(destination)
    return index
