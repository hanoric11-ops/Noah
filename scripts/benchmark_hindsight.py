"""Compare a separately configured loopback Hindsight server on synthetic data only."""
from __future__ import annotations

import argparse
import http.client
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.benchmark_dialogue_memory import compare_candidate, fixture


class LocalHindsight:
    def __init__(self, url: str):
        parsed = urlsplit(url)
        if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', '::1')
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ('', '/') or parsed.query or parsed.fragment or not parsed.port):
            raise ValueError('Use an explicit loopback HTTP origin with port, e.g. http://127.0.0.1:8888')
        self.host, self.port = parsed.hostname, parsed.port

    def request(self, method: str, path: str, data: dict | None = None) -> dict:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        try:
            body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
            conn.request(method, '/v1/default/banks/' + path, body=body,
                         headers={'Accept': 'application/json', 'Content-Type': 'application/json'})
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                raise RuntimeError(f'Hindsight returned HTTP {response.status} for {method} {path}')
            raw = response.read((1 << 20) + 1)
            if len(raw) > 1 << 20:
                raise RuntimeError('Hindsight response exceeded the benchmark limit')
            output = json.loads(raw)
            if not isinstance(output, dict):
                raise RuntimeError('Expected a JSON object from Hindsight')
            return output
        finally:
            conn.close()


def _recall(client: LocalHindsight, bank: str, query: str) -> list[str]:
    response = client.request('POST', f'{bank}/memories/recall',
                              {'query': query, 'budget': 'low', 'max_tokens': 512, 'prefer_observations': False})
    rows = response.get('results')
    if not isinstance(rows, list):
        raise RuntimeError('Hindsight recall did not return results')
    ids = []
    for row in rows:
        doc_id = row.get('document_id') if isinstance(row, dict) else None
        if not isinstance(doc_id, str):
            raise RuntimeError('Recall result has no document provenance; refusing to score')
        ids.append(doc_id)
    return ids


def run(client: LocalHindsight) -> dict:
    corpus = fixture()
    token = uuid4().hex
    banks = {profile: f'noah-synthetic-{token}-{i}' for i, profile in enumerate(
        sorted({doc['profile'] for doc in corpus['documents']}))}
    created = []
    try:
        for profile, bank in banks.items():
            created.append(bank)  # a response can be lost after the bank was created
            client.request('PUT', bank, {'name': bank, 'enable_observations': False})
            items = [{'content': d['text'], 'document_id': d['id']}
                     for d in corpus['documents'] if d['profile'] == profile]
            retained = client.request('POST', f'{bank}/memories', {'items': items, 'async': False})
            if (retained.get('success') is not True or retained.get('async') is not False
                    or retained.get('bank_id') != bank or retained.get('items_count') != len(items)):
                raise RuntimeError('Synchronous retention was not confirmed')
        ranked = {q['id']: _recall(client, banks[q['profile']], q['text']) for q in corpus['queries']}
        report = compare_candidate({'fixture_version': corpus['version'], 'ranked_ids': ranked})
        report['backend'] = 'hindsight-loopback'
        deletion = corpus['delete']
        primary = banks[deletion['profile']]
        absent = set(deletion['absent_ids'])
        # A negative recall after deletion cannot prove anything if recall never found the document.
        before = all(any(doc in hits for hits in ranked.values()) for doc in absent)
        acknowledgements = []
        for doc in sorted(absent):
            ack = client.request('DELETE', f'{primary}/documents/{doc}')
            count = ack.get('memory_units_deleted')
            acknowledgements.append(ack.get('success') is True and ack.get('document_id') == doc
                                    and type(count) is int and count > 0)
        after = [_recall(client, primary, q['text']) for q in corpus['queries']]
        unknown = {doc for hits in after for doc in hits} - {
            d['id'] for d in corpus['documents'] if d['profile'] == deletion['profile']}
        report['profile_isolation'] &= not unknown
        report['post_delete_unexpected_ids'] = sorted(unknown)
        report['deletion_verified'] = bool(before and all(acknowledgements)
                                           and not absent.intersection(doc for hits in after for doc in hits))
        preserved = set(deletion['preserved_ids'])
        other = next(d['profile'] for d in corpus['documents'] if d['id'] in preserved)
        exact = next(q['text'] for q in corpus['queries'] if q['id'] == 'exact')
        other_hits = set(_recall(client, banks[other], exact))
        other_allowed = {d['id'] for d in corpus['documents'] if d['profile'] == other}
        report['profile_isolation'] &= other_hits <= other_allowed
        report['other_profile_preserved'] = preserved <= other_hits
        return report
    finally:
        failed = []
        for bank in reversed(created):
            try:
                reply = client.request('DELETE', bank)
                if reply.get('success') is not True:
                    failed.append(bank)
            except (RuntimeError, OSError, ValueError, http.client.HTTPException):
                failed.append(bank)
        if failed:
            print('Cleanup not confirmed for synthetic banks: ' + ', '.join(failed), file=sys.stderr)
            raise RuntimeError('Cannot confirm cleanup of synthetic Hindsight banks')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--allow-synthetic-writes', action='store_true',
                        help='Create and delete temporary banks with synthetic data on the selected local server')
    args = parser.parse_args()
    if not args.allow_synthetic_writes:
        parser.error('--allow-synthetic-writes is required; use a dedicated test server')
    try:
        report = run(LocalHindsight(args.url))
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(report[k] for k in ('profile_isolation', 'deletion_verified', 'other_profile_preserved')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
