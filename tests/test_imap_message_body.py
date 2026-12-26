import re
from email import message_from_bytes
from email.message import EmailMessage

import pytest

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
            return 'OK', [(b'1 (UID 91 BODY[] {21}', b'Subject: Test\r\n\r\nBody')]

        def logout(self):
            calls.append('logout')

    monkeypatch.setattr(email_imap, '_cfg', lambda _, **kwargs: dict(enabled=True, address='fixture', password='fixture'))
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: Inbox())
    assert 'полный id' in email_imap.mail_read('7')
    assert not calls
    listing = email_imap.mail_list(max_results=1, unread_only=True)
    ref = re.search(r'id=([0-9a-f]{24}:42:91) ', listing)[1]
    assert calls == [('INBOX', True), ('SEARCH', None, 'UNSEEN'),
                     ('FETCH', '91', '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])'), 'logout']
    calls.clear()
    assert email_imap.mail_read(ref).endswith('Body')
    assert calls == [('INBOX', True), ('FETCH', '91', '(UID BODY.PEEK[]<0.2097153>)'), 'logout']
    calls.clear()
    assert 'другому ящику или папке' in email_imap.mail_read(ref, folder='Archive')
    with monkeypatch.context() as patch:
        patch.setattr(email_imap, '_cfg', lambda _, **kwargs: dict(enabled=True, address='other', password='fixture'))
        assert 'другому ящику или папке' in email_imap.mail_read(ref)
    assert not calls
    generation = b'43'
    assert 'обновите список' in email_imap.mail_read(ref)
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

        monkeypatch.setattr(email_imap, '_cfg', lambda _, **kwargs: dict(enabled=True, address='fixture', password='fixture'))
        monkeypatch.setattr(email_imap, '_imap_connect', connect)
        try:
            ref = re.search(r'id=([0-9a-f]{24}:808:142) ', email_imap.mail_list(folder='台北 & Archive'))[1]
            assert email_imap.mail_read(ref, folder='台北 & Archive').endswith('Message body')
            generation = b'809'
            assert 'обновите список' in email_imap.mail_read(ref, folder='台北 & Archive')
        finally:
            server.shutdown()
            thread.join(timeout=3)
    assert [arg for verb, arg in wire if verb == b'EXAMINE'] == [b'"&U,BTFw- &- Archive"'] * 3
    assert [arg for verb, arg in wire if verb == b'UID'] == [
        b'SEARCH ALL', b'FETCH 142 (UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])', b'FETCH 142 (UID BODY.PEEK[]<0.2097153>)',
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


@pytest.mark.parametrize("implicit_tls,smtp_mode", [(True, "auto"), (False, "auto"), (True, "implicit"), (False, "starttls")])
def test_imap_and_smtp_over_verified_tls(tmp_path, monkeypatch, implicit_tls, smtp_mode):
    import shutil
    import ssl
    import subprocess
    from socketserver import StreamRequestHandler, ThreadingTCPServer
    from threading import Thread

    openssl = shutil.which('openssl')
    if not openssl:
        pytest.skip('openssl CLI is needed for the ephemeral TLS fixture')
    cert, key = tmp_path / 'server.pem', tmp_path / 'server-key.pem'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True, timeout=15)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    create_context = ssl.create_default_context
    client_context = create_context(cafile=str(cert))
    seen = []

    class Server(ThreadingTCPServer):
        def get_request(self):
            sock, addr = super().get_request()
            try:
                sock.settimeout(3)
                return (tls.wrap_socket(sock, server_side=True) if implicit_tls else sock), addr
            except OSError:
                sock.close()
                raise

    class MailHandler(StreamRequestHandler):
        def setup(self):
            super().setup()
            self.encrypted = implicit_tls

        def upgrade(self):
            self.rfile.close()
            try:
                self.connection = tls.wrap_socket(self.connection, server_side=True)
            except OSError:
                return False
            self.rfile = self.connection.makefile('rb')
            self.wfile = type(self.wfile)(self.connection)
            self.encrypted = True
            return True

        def finish(self):
            try:
                super().finish()
            finally:
                if self.encrypted and not implicit_tls:
                    self.connection.close()

    class Handler(MailHandler):
        def handle(self):
            self.wfile.write(b'* OK fixture\r\n')
            while line := self.rfile.readline():
                tag, verb, *_ = line.split()
                seen.append(verb)
                if verb == b'CAPABILITY':
                    self.wfile.write(b'* CAPABILITY IMAP4rev1' + (b'' if self.encrypted else b' STARTTLS') + b'\r\n')
                elif verb == b'STARTTLS':
                    self.wfile.write(tag + b' OK start TLS\r\n')
                    if not self.upgrade():
                        break
                    continue
                elif verb == b'LOGIN':
                    assert self.encrypted
                elif verb == b'LOGOUT':
                    self.wfile.write(b'* BYE fixture\r\n')
                self.wfile.write(tag + b' OK completed\r\n')
                if verb == b'LOGOUT':
                    break

    with Server(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        monkeypatch.setattr('noah.supervisor.guard_outbound_url', lambda *_a, **_kw: (True, ''))
        monkeypatch.setattr(ssl, 'create_default_context', lambda: client_context)
        cfg = dict(imap_host='localhost', imap_port=server.server_address[1], timeout=3,
                   use_ssl=implicit_tls, address='fixture', password='fixture')
        try:
            with pytest.raises(ssl.SSLCertVerificationError):
                email_imap._imap_connect({**cfg, 'imap_host': '127.0.0.1'})
            assert seen == ([] if implicit_tls else [b'CAPABILITY', b'STARTTLS'])
            seen.clear()
            client = email_imap._imap_connect(cfg)
            client.logout()
            assert seen == ([b'CAPABILITY'] if implicit_tls else [b'CAPABILITY', b'STARTTLS', b'CAPABILITY']) + [b'LOGIN', b'LOGOUT']
        finally:
            server.shutdown()
            worker.join(timeout=3)

    from noah.actions.registry import execute

    submitted = []
    smtp_commands = []
    advertise_starttls = True
    accept_data = True

    class Submission(MailHandler):
        def handle(self):
            self.wfile.write(b'220 localhost fixture\r\n')
            while line := self.rfile.readline():
                verb = line.split()[0].upper()
                smtp_commands.append(verb)
                if verb == b'EHLO':
                    if self.encrypted or not advertise_starttls:
                        self.wfile.write(b'250-localhost\r\n250 AUTH PLAIN\r\n')
                    else:
                        self.wfile.write(b'250-localhost\r\n250 STARTTLS\r\n')
                elif verb == b'STARTTLS':
                    self.wfile.write(b'220 start TLS\r\n')
                    if not self.upgrade():
                        return
                elif verb == b'AUTH':
                    assert self.encrypted
                    self.wfile.write(b'235 authenticated\r\n')
                elif verb in (b'MAIL', b'RCPT'):
                    self.wfile.write(b'250 OK\r\n')
                elif verb == b'DATA':
                    self.wfile.write(b'354 send message\r\n')
                    lines = []
                    while (part := self.rfile.readline()) and part != b'.\r\n':
                        lines.append(part)
                    if accept_data:
                        submitted.append(message_from_bytes(b''.join(lines)))
                        self.wfile.write(b'250 accepted\r\n')
                    else:
                        self.wfile.write(b'554 rejected\r\n')
                elif verb == b'QUIT':
                    self.wfile.write(b'500 quit failed\r\n')
                    return
                else:
                    self.wfile.write(b'502 unsupported\r\n')

    with Server(('127.0.0.1', 0), Submission) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        # Route just this fixture's configured implicit-TLS port to the
        # ephemeral listener, keeping the real smtplib protocol and TLS.
        if implicit_tls and smtp_mode == "auto":
            smtp_ssl = email_imap.smtplib.SMTP_SSL
            monkeypatch.setattr(email_imap.smtplib, 'SMTP_SSL',
                                lambda host, _port, **kw: smtp_ssl(host, server.server_address[1], **kw))
        settings = {'email': {'enabled': True, 'address': 'sender@example.test', 'password': 'fixture',
                              'use_ssl': False, 'smtp_host': 'localhost', 'smtp_tls_mode': smtp_mode,
                              'smtp_port': 465 if implicit_tls and smtp_mode == 'auto' else server.server_address[1]}}
        monkeypatch.setattr('noah.config.load', lambda **_: settings)
        args = dict(action='send', to='recipient@example.test', subject='Проверка', text='Тестовое письмо')
        try:
            execute('mail', args)
            assert not submitted and not smtp_commands
            from time import time
            from noah import supervisor

            # A recent block from a different request must not mask TLS errors.
            monkeypatch.setattr(supervisor, '_RECENT_BLOCKS', [{'ts': time(), 'host': 'unrelated.example.test'}])
            settings['email']['smtp_host'] = '127.0.0.1'
            assert 'SSLCertVerificationError' in execute('mail', args, confirmed=True)
            assert b'AUTH' not in smtp_commands and b'MAIL' not in smtp_commands and not submitted
            settings['email']['smtp_host'] = 'localhost'
            if not implicit_tls:
                advertise_starttls = False
                assert 'SMTPNotSupportedError' in execute('mail', args, confirmed=True)
                assert b'AUTH' not in smtp_commands and b'MAIL' not in smtp_commands and not submitted
                advertise_starttls = True
            accept_data = False
            assert 'SMTPDataError' in execute('mail', args, confirmed=True)
            assert not submitted
            accept_data = True
            result = execute('mail', args, confirmed=True)
            assert 'отправлено' in result and 'доставка не подтверждена' in result
            assert len(submitted) == 1
            assert submitted[0]['To'] == args['to']
            assert email_imap._decode_mime(submitted[0]['Subject']) == args['subject']
        finally:
            server.shutdown()
            worker.join(timeout=3)


def test_mail_list_batches_headers_and_handles_unordered_partial_fetch(monkeypatch):
    fetches = []

    class Inbox:
        def select(self, *_args, **_kwargs):
            return 'OK', []

        def response(self, _key):
            return 'UIDVALIDITY', [b'3']

        def uid(self, command, *args):
            if command == 'SEARCH':
                return 'OK', [b'2 20 11 7 20']
            fetches.append(args)
            return 'OK', [
                (b'3 (UID 11 BODY[] {17}', b'Subject: older\r\n'), b')',
                (b'1 (UID 2 BODY[] {18}', b'Subject: unrelated\r\n'), b')',
                (b'4 (BODY[] {17}', b'Subject: newer\r\n'), b' UID 20)',
            ]

        def logout(self):
            pass

    monkeypatch.setattr(email_imap, '_cfg', lambda _, **kwargs: dict(enabled=True, address='fixture', password='fixture'))
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: Inbox())
    listing = email_imap.mail_list(max_results=3)
    assert listing.index('newer') < listing.index('older')
    assert 'unrelated' not in listing and ':3:7 ' not in listing
    assert fetches == [('20,11,7', '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])')]


def test_mailbox_names_quote_spaces_backslashes_and_quotes():
    assert email_imap._mailbox_arg('inbox') == 'INBOX'
    assert email_imap._mailbox_arg(r'Work & "A"\Reports') == r'"Work &- \"A\"\\Reports"'
    assert email_imap._mailbox_arg('台北') == '"&U,BTFw-"'


def test_invalid_mailbox_name_is_rejected_without_connecting(monkeypatch):
    import pytest

    monkeypatch.setattr(email_imap, '_cfg', lambda _, **kwargs: dict(enabled=True, address='fixture', password='fixture'))
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: pytest.fail('unexpected connection'))
    assert 'недопустимое имя' in email_imap.mail_list(folder='Work\rArchive')


def test_read_requests_bounded_literal_without_parsing_oversize_message(monkeypatch):
    import pytest

    calls = []
    cfg = dict(enabled=True, address='fixture', password='fixture')
    scope = email_imap._mailbox_scope(cfg, 'INBOX')

    class Inbox:
        def select(self, _folder, *, readonly):
            assert readonly
            return 'OK', []

        def response(self, key):
            return key, [b'42']

        def uid(self, *args):
            calls.append(args)
            limit = email_imap._MAX_PREVIEW_MESSAGE_BYTES + 1
            return 'OK', [(b'1 (UID 91 BODY[]<0> {17}', b'x' * limit)]

        def logout(self):
            calls.append('logout')

    monkeypatch.setattr(email_imap, '_cfg', lambda _, **kwargs: cfg)
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: Inbox())
    monkeypatch.setattr(email_imap, '_MAX_PREVIEW_MESSAGE_BYTES', 16)
    monkeypatch.setattr(email_imap.email, 'message_from_bytes', lambda _: pytest.fail('parsed truncated MIME'))
    assert 'почтовом клиенте' in email_imap.mail_read(f'{scope}:42:91')
    assert calls == [('FETCH', '91', '(UID BODY.PEEK[]<0.17>)'), 'logout']


def test_active_account_id_selects_correct_server_when_login_is_shared(monkeypatch):
    settings = {'email': {'active_account': 'mailbox-b', 'accounts': [
        {'id': 'mailbox-a', 'address': 'user@example.test', 'imap_host': 'a.example.test'},
        {'id': 'mailbox-b', 'address': 'user@example.test', 'imap_host': 'b.example.test'},
        {'id': 'mailbox-c', 'address': 'mailbox-b', 'imap_host': 'c.example.test'},
    ]}}
    monkeypatch.setattr('noah.config.load', lambda: settings)
    assert email_imap._cfg()['imap_host'] == 'b.example.test'
    assert email_imap._cfg('mailbox-a')['imap_host'] == 'a.example.test'
    assert 'неоднозначный' in email_imap._cfg('user@example.test')['error']


@pytest.mark.parametrize('bad_port', ['not-a-port', 0, 65536, True, 993.5])
def test_invalid_mail_port_blocks_only_selected_account(monkeypatch, bad_port):
    settings = {'email': {'active_account': 'broken', 'accounts': [
        {'id': 'broken', 'address': 'first@example.test', 'imap_port': bad_port},
        {'id': 'working', 'address': 'second@example.test', 'imap_port': '1143'},
    ]}}
    monkeypatch.setattr('noah.config.load', lambda: settings)
    monkeypatch.setattr(email_imap, '_imap_connect', lambda *_: pytest.fail('invalid settings reached transport'))
    assert 'imap_port' in email_imap.mail_status()
    assert 'error' not in email_imap._cfg(protocol='smtp')
    assert email_imap._cfg('working')['imap_port'] == 1143
    accounts = email_imap.mail_accounts()
    assert 'id: broken' in accounts and 'imap_port' in accounts and 'id: working' in accounts


def test_legacy_mail_fields_do_not_override_selected_account_or_its_enabled_flag(monkeypatch):
    settings = {'email': {'enabled': True, 'address': 'a@example.test', 'password': 'stale',
                          'imap_host': 'stale.example.test', 'smtp_host': 'stale.example.test', 'accounts': [
        {'id': 'first', 'address': 'a@example.test', 'password': 'new', 'enabled': False,
         'imap_host': 'a.example.test', 'smtp_host': 'a.example.test'},
        {'id': 'second', 'address': 'b@example.test', 'password': 'other', 'imap_host': 'b.example.test'},
    ]}}
    monkeypatch.setattr('noah.config.load', lambda: settings)
    monkeypatch.setattr(email_imap, '_imap_connect', lambda *_: pytest.fail('disabled account reached IMAP'))
    assert email_imap._cfg()['imap_host'] == 'a.example.test'
    assert 'выключена' in email_imap.mail_status()
    assert 'выключена' in email_imap.mail_send('recipient@example.test', 'subject', 'body')
    assert email_imap._cfg('second')['imap_host'] == 'b.example.test'
    settings['email']['address'] = 'removed@example.test'
    assert email_imap._cfg()['id'] == 'first'
    settings['email']['accounts'] = []
    assert email_imap._cfg()['imap_host'] == 'stale.example.test'  # legacy single account


@pytest.mark.parametrize('bad_limit', ['invalid', float('inf')])
def test_invalid_mail_list_limit_is_reported_without_connecting(monkeypatch, bad_limit):
    monkeypatch.setattr('noah.config.load', lambda: {'email': {'address': 'a@example.test', 'password': 'fixture'}})
    monkeypatch.setattr(email_imap, '_imap_connect', lambda *_: pytest.fail('invalid limit reached IMAP'))
    assert 'целое число' in email_imap.mail_list(max_results=bad_limit)


def test_invalid_smtp_port_does_not_stop_imap_status(monkeypatch):
    settings = {'email': {'address': 'a@example.test', 'password': 'fixture', 'smtp_port': 0}}
    monkeypatch.setattr('noah.config.load', lambda: settings)

    class Inbox:
        def select(self, folder, *, readonly):
            assert folder == 'INBOX' and readonly
            return 'OK', [b'3']

        def logout(self):
            pass

    monkeypatch.setattr(email_imap, '_imap_connect', lambda cfg: Inbox())
    assert 'писем во Входящих: 3' in email_imap.mail_status()
    assert 'smtp_port' in email_imap.mail_send('recipient@example.test', 'subject', 'body')


@pytest.mark.parametrize('recipient', ['first@example.test, second@example.test', 'Team: a@example.test;',
                                      'broken@', '@example.test', 'a@example.test\r\n', 'a@exa mple.test'])
def test_smtp_rejects_ambiguous_or_malformed_recipient_before_network(monkeypatch, recipient):
    monkeypatch.setattr('noah.config.load', lambda: {'email': {'address': 'a@example.test', 'password': 'fixture'}})
    monkeypatch.setattr('noah.supervisor.guard_outbound_url', lambda *_a, **_kw: pytest.fail('reached network guard'))
    assert 'отправлено' not in email_imap.mail_send(recipient, 'Subject', 'Body')
    assert email_imap._single_mailbox('Имя <a@example.test>') == 'a@example.test'


def test_smtp_rejects_malformed_configured_sender_before_network(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda: {'email': {'address': 'a@example.test\nBcc: b@example.test',
                                                            'password': 'fixture'}})
    monkeypatch.setattr(email_imap, '_dlp_guard_text', lambda *_: None)
    monkeypatch.setattr('noah.supervisor.guard_outbound_url', lambda *_a, **_kw: pytest.fail('reached network guard'))
    assert 'адрес отправителя' in email_imap.mail_send('a@example.test', 'Subject', 'Body')
