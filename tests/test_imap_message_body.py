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


def test_read_uses_peek_and_logs_out(monkeypatch):
    calls = []

    class Inbox:
        def select(self, folder, *, readonly):
            calls.append((folder, readonly))
            return 'OK', []

        def fetch(self, mid, query):
            calls.append((mid, query))
            return 'OK', [(b'body', b'Subject: Test\r\n\r\nBody')]

        def logout(self):
            calls.append('logout')

    monkeypatch.setattr(email_imap, '_cfg', lambda _: dict(enabled=True, address='fixture', password='fixture'))
    monkeypatch.setattr(email_imap, '_imap_connect', lambda _: Inbox())
    assert 'числовой id' in email_imap.mail_read('١')
    assert not calls
    assert email_imap.mail_read('7').endswith('Body')
    assert calls == [('INBOX', True), (b'7', '(BODY.PEEK[])'), 'logout']
