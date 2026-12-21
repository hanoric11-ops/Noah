"""Measure a separately running local embedding model on Noah's synthetic fixture."""
from __future__ import annotations

import argparse
import http.client
import json
import math
from pathlib import Path
import sys
from urllib.parse import urlsplit

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.benchmark_dialogue_memory import compare_candidate, fixture


class LocalEmbeddings:
    def __init__(self, origin: str, model: str):
        p = urlsplit(origin)
        if (p.scheme != 'http' or p.hostname not in ('127.0.0.1', '::1') or not p.port
                or p.username is not None or p.password is not None or p.query or p.fragment
                or p.path.rstrip('/') not in ('', '/v1')):
            raise ValueError('Use an explicit loopback HTTP origin and port, optionally ending in /v1')
        if (not model or model != model.strip() or not model.isprintable() or len(model) > 250
                or model.casefold() in ('auto', 'noah-local') or model.casefold().endswith(('-cloud', ':cloud'))):
            raise ValueError('Select an exact installed local embedding model ID')
        self.host, self.port, self.model = p.hostname, p.port, model

    def embed(self, inputs: list[str]) -> list[list[float]]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        try:
            conn.request('POST', '/v1/embeddings', json.dumps({'model': self.model, 'input': inputs},
                         ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f'Embedding endpoint returned HTTP {response.status}')
            max_bytes = 4 * (1 << 20)
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError('Embedding response too large')
            payload = json.loads(raw)
        finally:
            conn.close()
        if not isinstance(payload, dict) or payload.get('model') != self.model:
            raise ValueError('Embedding endpoint did not confirm the exact model ID')
        rows = payload.get('data')
        if not isinstance(rows, list) or len(rows) != len(inputs):
            raise ValueError('Incomplete embedding batch')
        by_index = {}
        for row in rows:
            i = row.get('index') if isinstance(row, dict) else None
            if type(i) is not int or not 0 <= i < len(inputs) or i in by_index:
                raise ValueError('Invalid or duplicate embedding index')
            by_index[i] = _unit(row.get('embedding'))
        if len({len(v) for v in by_index.values()}) != 1:
            raise ValueError('Inconsistent embedding dimensions')
        return [by_index[i] for i in range(len(inputs))]


def _unit(value) -> list[float]:
    if not isinstance(value, list) or not 1 <= len(value) <= 4096 or any(
            type(x) not in (int, float) or not math.isfinite(x) for x in value):
        raise ValueError('Expected a bounded finite numeric embedding')
    length = math.hypot(*value)
    if not length or not math.isfinite(length):
        raise ValueError('Degenerate embedding')
    return [x / length for x in value]


def benchmark(client: LocalEmbeddings, threshold: float, *, query_prefix: str = '', document_prefix: str = '') -> dict:
    if not math.isfinite(threshold) or not -1 <= threshold <= 1:
        raise ValueError('Threshold must be between -1 and 1')
    if len(query_prefix) > 120 or len(document_prefix) > 120:
        raise ValueError('Prefix exceeds 120 characters')
    data = fixture()
    docs, queries = data['documents'], data['queries']
    vectors = client.embed([document_prefix + d['text'] for d in docs]
                           + [query_prefix + q['text'] for q in queries])
    documents = list(zip(docs, vectors[:len(docs)]))

    def retrieve(query, vector, candidates):
        # Scope before ranking, not after top-k. No vector database or persistence.
        hits = []
        for doc, dvec in candidates:
            if doc['profile'] != query['profile']:
                continue
            score = math.fsum(x * y for x, y in zip(vector, dvec))
            if score >= threshold:
                hits.append((score, doc['id']))
        hits.sort(key=lambda hit: (-hit[0], hit[1]))
        return [doc_id for _, doc_id in hits[:3]]

    query_vectors = list(zip(queries, vectors[len(docs):]))
    ranked = {q['id']: retrieve(q, vec, documents) for q, vec in query_vectors}
    report = compare_candidate({'fixture_version': data['version'], 'ranked_ids': ranked})
    deletion = data['delete']
    removed = set(deletion['absent_ids'])
    surviving = [(doc, vec) for doc, vec in documents if not (
        doc['profile'] == deletion['profile'] and doc['session'] == deletion['session'])]
    observed = {doc for hits in ranked.values() for doc in hits}
    after = {doc for q, vec in query_vectors for doc in retrieve(q, vec, surviving)}
    preserved = {d['id'] for d, _ in surviving}
    report.update(backend='loopback-openai-embeddings', model=client.model,
                  dimension=len(vectors[0]), threshold=threshold,
                  ephemeral_removal_verified=removed <= observed and not removed & after,
                  other_profile_preserved=set(deletion['preserved_ids']) <= preserved)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--threshold', type=float, required=True,
                        help='Preselected cosine threshold; do not tune on the evaluation fixture')
    parser.add_argument('--query-prefix', default='')
    parser.add_argument('--document-prefix', default='')
    args = parser.parse_args()
    try:
        report = benchmark(LocalEmbeddings(args.url, args.model), args.threshold,
                           query_prefix=args.query_prefix, document_prefix=args.document_prefix)
    except (OSError, ValueError, RuntimeError, OverflowError, http.client.HTTPException) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['profile_isolation'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
