#!/usr/bin/env python3
"""Create a device profile and add its unique secret to a private relay registry."""
import argparse
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit


def write_private(path, data, replace=False):
    target = path.with_name(path.name + '.new') if replace else path
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(data, handle)
        handle.write('\n')
    if replace:
        target.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('registry', type=Path)
    parser.add_argument('profile', type=Path)
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.path not in ('', '/') or url.query or url.fragment):
        parser.error('Specify a public HTTPS origin without a path')
    if args.profile.resolve() == args.registry.resolve() or args.profile.exists():
        parser.error('Use a new path for the device profile')
    existing = args.registry.exists()
    nodes = json.loads(args.registry.read_text(encoding='utf-8')) if existing else {}
    node, secret = secrets.token_hex(16), secrets.token_urlsafe(32)
    nodes[node] = secret
    write_private(args.registry, nodes, replace=existing)
    write_private(args.profile, {'url': args.url, 'node': node, 'secret': secret})


if __name__ == '__main__':
    main()
