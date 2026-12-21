"""Benchmark Noah's existing fact ranker without a model or external service."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from noah.mind.knowledge import SemanticLayer
from noah.mind.memory import KnowledgeStore
from scripts.benchmark_dialogue_memory import compare_candidate, fixture


def benchmark(root=None):
    data = fixture()
    deletion = data['delete']
    with TemporaryDirectory(dir=root) as scratch:
        db = Path(scratch) / 'knowledge.sqlite'
        profiles = sorted({doc['profile'] for doc in data['documents']})
        ids = {}
        with ExitStack() as stack:
            stores = {p: stack.enter_context(closing(KnowledgeStore(db, p))) for p in profiles}
            layers = {p: SemanticLayer(store) for p, store in stores.items()}
            for doc in data['documents']:
                p = doc['profile']
                nid = stores[p].remember(doc['text'], topic='факт')
                ids[doc['id']] = nid
                layers[p].index_note(nid, doc['text'])
            reverse = {v: k for k, v in ids.items()}

            def recall(layer, text):
                return [reverse[n['id']] for n in layer.retrieve(text, top_k=3)['notes']]

            ranked = {q['id']: recall(layers[q['profile']], q['text']) for q in data['queries']}
            report = compare_candidate({'fixture_version': data['version'], 'ranked_ids': ranked})
            absent = set(deletion['absent_ids'])
            removed = [stores[deletion['profile']].forget(ids[doc]) for doc in absent]

        with ExitStack() as stack:
            layers = {p: SemanticLayer(stack.enter_context(closing(KnowledgeStore(db, p)))) for p in profiles}
            after = {doc for q in data['queries'] for doc in recall(layers[q['profile']], q['text'])}
            still_indexed = set()
            with closing(sqlite3.connect(db)) as conn:
                for table, column in (('notes', 'id'), ('semantic_chunks', 'note_id')):
                    still_indexed.update(row[0] for row in conn.execute(f'SELECT {column} FROM {table}'))
            preserved = set(deletion['preserved_ids'])
            secondary_hits = {doc for p in profiles if p != deletion['profile']
                              for doc in recall(layers[p], data['queries'][0]['text'])}
            profile_by_id = {d['id']: d['profile'] for d in data['documents']}
            report['profile_isolation'] &= all(profile_by_id[d] == deletion['profile'] for d in after)
            report['profile_isolation'] &= all(profile_by_id[d] != deletion['profile'] for d in secondary_hits)
            report.update(backend='noah.mind.knowledge.SemanticLayer (no embeddings)',
                          deletion_verified=all(removed) and absent <= {d for r in ranked.values() for d in r}
                          and not (absent & after) and not ({ids[d] for d in absent} & still_indexed),
                          other_profile_preserved=preserved <= secondary_hits)
            return report


if __name__ == '__main__':
    result = benchmark()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(result[k] for k in ('profile_isolation', 'deletion_verified',
                                                 'other_profile_preserved')) else 1)
