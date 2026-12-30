#!/usr/bin/env python3
"""Read-only acceptance probe for Noah's external OpenAI-compatible API."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check(base_url: str, model: str, key: str, *, timeout: float, allow_loopback=False, expect="success"):
    url = urlsplit(base_url)
    if (url.scheme != 'https' and not (allow_loopback and url.scheme == 'http' and
                                      url.hostname in {'localhost', '127.0.0.1', '::1'})):
        raise ValueError('HTTPS is required outside the loopback test environment.')
    if not url.hostname or url.username is not None or url.query or url.fragment or not url.path.rstrip('/').endswith('/v1'):
        raise ValueError('Expected a Base URL ending in /v1, without credentials, query or fragment.')

    opener = build_opener(NoRedirect())
    base = base_url.rstrip('/')

    def request(path, body=None):
        headers = {'Authorization': f'Bearer {key}'}
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(body).encode()
        return opener.open(Request(base + path, data=data, headers=headers), timeout=timeout)

    body = {'model': model, 'messages': [{'role': 'user', 'content': 'Reply with the single word READY.'}]}
    if expect != 'success':
        path, payload, expected_status = {
            'key-denied': ('/models', None, 401),
            'model-denied': ('/chat/completions', body, 403),
        }[expect]
        try:
            with request(path, payload):
                pass
        except HTTPError as exc:
            with exc:
                if exc.code == expected_status:
                    return expected_status
            raise
        raise ValueError('Request unexpectedly succeeded.')

    with request('/models') as response:
        models = json.load(response)['data']
    if not any(item['id'] == model for item in models):
        raise ValueError('Requested model is not listed for this key.')
    with request('/chat/completions', body) as response:
        content = json.load(response)['choices'][0]['message']['content']
    if not isinstance(content, str) or not content.strip():
        raise ValueError('Non-streaming response has no text.')

    start = time.monotonic()
    first_text_ms = None
    complete = False
    with request('/chat/completions', {**body, 'stream': True}) as response:
        if response.headers.get_content_type() != 'text/event-stream':
            raise ValueError('Streaming response has the wrong content type.')
        for line in response:
            if time.monotonic() - start > timeout:
                raise TimeoutError
            if not line.startswith(b'data:'):
                continue
            payload = line[5:].strip()
            if payload == b'[DONE]':
                complete = True
                break
            event = json.loads(payload)
            choices = event.get('choices') or []
            if 'error' in event:
                raise ValueError('The stream reported an error.')
            if choices and choices[0].get('delta', {}).get('content') and first_text_ms is None:
                first_text_ms = round(1000 * (time.monotonic() - start))
    if not complete or first_text_ms is None:
        raise ValueError('Stream is missing text or the final [DONE] event.')
    return first_text_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base_url')
    parser.add_argument('model')
    parser.add_argument('--timeout', type=float, default=90)
    parser.add_argument('--allow-loopback', action='store_true')
    parser.add_argument('--expect', choices=('success', 'key-denied', 'model-denied'), default='success')
    args = parser.parse_args()
    key = os.environ.get('NOAH_API_KEY') or getpass.getpass('Noah API key: ')
    try:
        elapsed = check(args.base_url, args.model, key, timeout=args.timeout,
                        allow_loopback=args.allow_loopback, expect=args.expect)
    except HTTPError as exc:
        print(f'API check failed: HTTP {exc.code}.', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        print('API check failed: connection or invalid API response.', file=sys.stderr)
        return 1
    if args.expect == 'success':
        print(f'PASS: model catalog, chat completion and SSE. First SSE text: {elapsed} ms.')
    else:
        print(f'PASS: {args.expect} returned HTTP {elapsed}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
