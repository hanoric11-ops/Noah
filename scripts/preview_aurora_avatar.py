#!/usr/bin/env python3
"""Serve the Aurora model and its visual review page without caching assets."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / 'noah/ui/web3d'


def asset_path(url):
    path = unquote(urlsplit(url).path)
    if path == '/':
        return ROOT / 'scripts/aurora_review.html'
    if path == '/reference.png':
        return ROOT / 'assets/aurora/companion.png'
    for prefix, directory in (('/viewer/', VIEWER), ('/builtin-models/', VIEWER / 'models')):
        if path.startswith(prefix):
            candidate = (directory / path[len(prefix):]).resolve()
            if candidate.is_relative_to(directory) and candidate.is_file():
                return candidate
    return None


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        return str(asset_path(path) or ROOT / 'scripts/aurora_review_missing')

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=4183)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f'Aurora review listening on {args.host}:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
