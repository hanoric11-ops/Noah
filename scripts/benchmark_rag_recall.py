"""Offline control: score Noah's current document ranker on the memory fixture."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from noah.folder_rag import FolderRAGStore
from scripts.benchmark_dialogue_memory import compare_candidate, fixture


def benchmark(root: Path) -> dict:
    data = fixture()
    with TemporaryDirectory(dir=root) as scratch:
        workspace = Path(scratch)
        folders = {}
        for doc in data['documents']:
            home = folders.setdefault(doc['profile'], workspace / doc['profile'])
            home.mkdir(exist_ok=True)
            (home / f"{doc['id']}.txt").write_text(doc['text'], encoding='utf-8')
        store = FolderRAGStore(workspace / 'fixture.sqlite')
        try:
            for folder in folders.values():
                store.index_folder(folder)

            def recall(query):
                result = store.query(query['text'], top_k=3, folder_filter=str(folders[query['profile']]))
                return [Path(hit['file_name']).stem for hit in result['hits']]

            ranked = {q['id']: recall(q) for q in data['queries']}
            report = compare_candidate({'fixture_version': data['version'], 'ranked_ids': ranked})
            absent = set(data['delete']['absent_ids'])
            folder = folders[data['delete']['profile']]
            for doc_id in absent:
                (folder / f'{doc_id}.txt').unlink()
            sync = store.index_folder(folder)
            after = {doc for q in data['queries'] for doc in recall(q)}
            other = recall({'profile': 'synthetic-secondary', 'text': data['queries'][0]['text']})
            report.update(backend='noah.folder_rag.FolderRAGStore',
                          deletion_verified=(sync['removed_files'] == len(absent)
                                             and absent <= {doc for hits in ranked.values() for doc in hits}
                                             and not absent & after),
                          other_profile_preserved=set(data['delete']['preserved_ids']) <= set(other))
            return report
        finally:
            store.close()


if __name__ == '__main__':
    from tempfile import gettempdir
    result = benchmark(Path(gettempdir()))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(result[k] for k in ('profile_isolation', 'deletion_verified',
                                                 'other_profile_preserved')) else 1)
