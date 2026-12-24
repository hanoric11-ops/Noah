from email import message_from_bytes
from email.message import EmailMessage

from noah.actions import email_imap


def test_body_ignores_attached_message_and_unknown_charset():
    msg = EmailMessage()
    msg.set_content('Привет')
    msg.add_alternative('<b>HTML</b>', subtype='html')
    attachment = EmailMessage()
    attachment.set_content('not the body')
    msg.add_attachment(attachment)
    raw = msg.as_bytes().replace(b'charset="utf-8"', b'charset="unknown-charset"')
    assert email_imap._extract_body(message_from_bytes(raw)) == 'Привет'


def test_list_and_read_use_stable_uid_and_reject_old_generation(monkeypatch):
    calls = []
    generation = b'42'

    class Inbox:
        def select(self, folder, *, readonly):
            calls.append((folder, readonly))
            return 'OK', []

        def response(self, key):
            assert key == 'UIDVALIDITY'
            return key, [generation]

        def uid(self, *args):
            calls.append(args)
            if args[0] == 'SEARCH':
                return 'OK', [b'7 91']
            return 'OK', [(b'body', b'Subject: Test\r\n\r\nBody')]

        def logout(self):
            calls.append('logout')

    monkeypatch.setattr(email_imap, '_cfg', lambda _: dict(enabled=True, address='fixture', password='fixture'))
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: Inbox())
    assert 'полный id' in email_imap.mail_read('7')
    assert not calls
    assert 'id=42:91' in email_imap.mail_list(max_results=1, unread_only=True)
    assert calls == [('INBOX', True), ('SEARCH', None, 'UNSEEN'),
                     ('FETCH', '91', '(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])'), 'logout']
    calls.clear()
    assert email_imap.mail_read('42:91').endswith('Body')
    assert calls == [('INBOX', True), ('FETCH', '91', '(BODY.PEEK[])'), 'logout']
    calls.clear()
    generation = b'43'
    assert 'обновите список' in email_imap.mail_read('42:91')
    assert calls == [('INBOX', True), 'logout']


def test_imap_uid_roundtrip_over_loopback(monkeypatch):
    import imaplib
    from socketserver import StreamRequestHandler, ThreadingTCPServer
    from threading import Thread

    wire = []
    generation = b'808'

    class Handler(StreamRequestHandler):
        def handle(self):
            self.wfile.write(b'* OK IMAP fixture\r\n')
            while line := self.rfile.readline():
                tag, verb, *args = line.strip().split(b' ', 2)
                arg = args[0] if args else b''
                wire.append((verb, arg))
                if verb == b'CAPABILITY':
                    self.wfile.write(b'* CAPABILITY IMAP4rev1\r\n')
                elif verb == b'EXAMINE':
                    self.wfile.write(b'* 1 EXISTS\r\n* OK [UIDVALIDITY ' + generation + b'] mailbox\r\n')
                elif verb == b'UID' and arg.startswith(b'SEARCH'):
                    self.wfile.write(b'* SEARCH 142\r\n')
                elif verb == b'UID' and arg.startswith(b'FETCH 142 '):
                    # The sequence number can change between connections; the UID cannot.
                    sequence = b'2' if b'HEADER.FIELDS' in arg else b'1'
                    payload = b'Subject: Real wire\r\n\r\nMessage body'
                    self.wfile.write(b'* ' + sequence + b' FETCH (UID 142 BODY[] {' +
                                     str(len(payload)).encode() + b'}\r\n' + payload + b')\r\n')
                elif verb == b'LOGOUT':
                    self.wfile.write(b'* BYE good bye\r\n')
                self.wfile.write(tag + b' OK completed\r\n')
                if verb == b'LOGOUT':
                    return

    with ThreadingTCPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def connect(_):
            client = imaplib.IMAP4('127.0.0.1', server.server_address[1], timeout=3)
            client.login('test', 'fixture')
            return client

        monkeypatch.setattr(email_imap, '_cfg', lambda _: dict(enabled=True, address='fixture', password='fixture'))
        monkeypatch.setattr(email_imap, '_imap_connect', connect)
        try:
            assert 'id=808:142' in email_imap.mail_list()
            assert email_imap.mail_read('808:142').endswith('Message body')
            generation = b'809'
            assert 'обновите список' in email_imap.mail_read('808:142')
        finally:
            server.shutdown()
            thread.join(timeout=3)
    assert [arg for verb, arg in wire if verb == b'UID'] == [
        b'SEARCH ALL', b'FETCH 142 (BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])', b'FETCH 142 (BODY.PEEK[])',
    ]


def test_unknown_or_ambiguous_account_never_connects_or_sends(monkeypatch):
    import pytest

    monkeypatch.setattr('noah.config.load', lambda: {'email': {'accounts': [
        {'address': 'alpha@example.test', 'label': 'work', 'password': 'fixture'},
        {'address': 'beta@example.test', 'label': 'work', 'password': 'fixture'},
    ]}})
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: pytest.fail('unexpected IMAP connection'))
    monkeypatch.setattr(email_imap.smtplib, 'SMTP_SSL', lambda *_a, **_k: pytest.fail('unexpected SMTP connection'))
    assert 'не найден' in email_imap.mail_list(account='typo')
    assert 'неоднозначный' in email_imap.mail_status(account='work')
    assert 'неоднозначный' in email_imap.mail_send('recipient@example.test', 'test', 'test', account='work')
    assert email_imap._cfg('beta@example.test')['address'] == 'beta@example.test'


def test_imap_starttls_must_succeed_before_credentials_are_sent(monkeypatch):
    import imaplib
    import ssl

    import pytest

    calls = []

    imap_error = imaplib.IMAP4.error

    class Connection:
        def starttls(self, *, ssl_context):
            assert ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED
            calls.append('starttls')
            raise imap_error('fixture server does not offer TLS')

        def login(self, *_):
            pytest.fail('credentials must not be sent without TLS')

        def shutdown(self):
            calls.append('shutdown')

    monkeypatch.setattr('noah.supervisor.guard_outbound_url', lambda *_a, **_kw: (True, ''))
    monkeypatch.setattr(imaplib, 'IMAP4', lambda *_a, **_kw: Connection())
    cfg = dict(imap_host='fixture.example.test', imap_port=143, timeout=5,
               use_ssl=False, address='fixture', password='fixture')
    with pytest.raises(imap_error):
        email_imap._imap_connect(cfg)
    assert calls == ['starttls', 'shutdown']
