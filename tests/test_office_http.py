"""Exercise the real Office HTTP handler and round-trip files on disk."""
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest


def test_web_office_storage_round_trip_and_structured_preview(tmp_path, monkeypatch):
    from noah import remote

    docx = pytest.importorskip('docx')
    openpyxl = pytest.importorskip('openpyxl')
    monkeypatch.setattr(remote, 'app_data_dir', lambda: tmp_path)
    workspace = tmp_path / 'office'
    workspace.mkdir()
    sheet = workspace / 'Книга.xlsx'
    book = openpyxl.Workbook()
    book.active['A1'] = '=1+2'
    book.create_sheet('Other')['A1'] = 7
    book.save(sheet)
    book.close()
    word = workspace / 'Отчёт.docx'
    document = docx.Document()
    document.add_paragraph('Привет').runs[0].bold = True
    document.add_table(rows=1, cols=1).cell(0, 0).text = 'Table content'
    document.save(word)
    originals = {item: item.read_bytes() for item in (sheet, word)}
    server = remote.RemoteServer(port=0, bus_url='ws://127.0.0.1:65499', token='office-fixture', relay_cfg={})
    server.start()
    try:
        base = f'http://127.0.0.1:{server.port}/api/office'

        def call(route, payload=None, authorized=True):
            headers = {'X-Noah-Token': 'office-fixture'} if authorized else {}
            if payload is not None:
                headers['Content-Type'] = 'application/json'
            data = json.dumps(payload).encode() if payload is not None else None
            request = Request(base + route, data=data, headers=headers)
            try:
                with urlopen(request, timeout=5) as reply:
                    return reply.status, json.load(reply)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)

        def open_file(name):
            return call('/open?' + urlencode({'path': name}))[1]

        assert call('/list', authorized=False)[0] == 401
        assert call('/save', {'path': 'note.md', 'text': 'No'}, authorized=False)[0] == 401
        assert not (workspace / 'note.md').exists()
        assert {item['name'] for item in call('/list')[1]['files']} == {sheet.name, word.name}
        assert open_file(sheet.name)['rows'][0][0] == '=1+2'
        assert open_file(word.name)['text'] == 'Привет'
        for item, payload in ((sheet, {'rows': [['replace']]}), (word, {'text': 'replace'})):
            assert open_file(item.name)['read_only'] is True
            assert call('/save', {'path': item.name, **payload})[0] == 400
            assert item.read_bytes() == originals[item]
        assert call('/save', {'path': 'данные.csv', 'rows': [[0, False, '001', 'a,b']]})[0] == 200
        assert open_file('данные.csv')['rows'] == [['0', 'False', '001', 'a,b']]
        assert call('/save', {'path': 'данные.csv', 'revision': open_file('данные.csv')['revision'], 'rows': ['not a row']})[0] == 400
        assert open_file('данные.csv')['rows'] == [['0', 'False', '001', 'a,b']]
        csv_path = workspace / 'данные.csv'
        csv_original = csv_path.read_bytes()
        assert call('/save', {'path': csv_path.name, 'revision': open_file(csv_path.name)['revision'], 'rows': [['x']] * 1001})[0] == 400
        assert csv_path.read_bytes() == csv_original
        oversized = workspace / 'oversized.csv'
        oversized.write_text('x\n' * 1001, encoding='utf-8')
        oversized_reply = open_file(oversized.name)
        assert not oversized_reply['ok'] and 'rows' not in oversized_reply
        assert call('/save', {'path': 'note.md', 'text': '# Привет'})[0] == 200
        assert open_file('note.md')['text'] == '# Привет'
        a = open_file('note.md')['revision']
        code, result = call('/save', {'path': 'note.md', 'text': 'first editor', 'revision': a})
        assert code == 200 and result['revision'] != a
        assert call('/save', {'path': 'note.md', 'text': 'stale editor', 'revision': a})[0] == 400
        assert call('/save', {'path': 'note.md', 'text': 'accidental create'})[0] == 400
        assert open_file('note.md')['text'] == 'first editor'
        revision = result['revision']
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(call, '/save', {'path': 'note.md', 'text': text, 'revision': revision})
                       for text in ('second editor', 'third editor')]
            assert sorted(future.result()[0] for future in pending) == [200, 400]
        assert open_file('note.md')['text'] in {'second editor', 'third editor'}
        assert call('/save', {'path': 'new.docx', 'text': 'Новый'})[0] == 200
        assert open_file('new.docx')['text'] == 'Новый'
        assert call('/save', {'path': 'new.xlsx', 'rows': [[0, '=1+2']]})[0] == 200
        assert open_file('new.xlsx')['rows'][0][:2] == ['0', '=1+2']
    finally:
        server.stop()
