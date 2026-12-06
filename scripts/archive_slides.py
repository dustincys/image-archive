#!/usr/bin/env python3
"""Verify and archive the explicit image manifest into an existing monthly release.

Default is read-only. --publish adds missing assets; it never deletes or overwrites.
Source downloads never receive the GitHub token. Requires only Python's stdlib.
"""
import argparse
import base64
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY = 'dustincys/image-archive'


def read_url(url, *, token=None, data=None, content_type=None):
    host = urllib.parse.urlsplit(url).hostname
    if token and host not in {'api.github.com', 'uploads.github.com'}:
        raise ValueError('Refusing to send the GitHub token to a source host')
    headers = {'User-Agent': 'slide-image-archive/1.0'}
    if token:
        headers.update({'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json'})
    if content_type:
        headers['Content-Type'] = content_type
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read(25_000_001)
        if len(body) > 25_000_000:
            raise ValueError('Source exceeds the image size limit')
        return body


def prepare(asset, directory):
    if not re.fullmatch(r'img-[a-f0-9]{64}\.(png|jpg|gif|svg|webp)', asset['name']):
        raise ValueError('Invalid image asset name')
    destination = directory / asset['name']
    if destination.exists():
        data = destination.read_bytes()
    else:
        source = asset['source']
        if 'inline_base64' in source:
            data = base64.b64decode(source['inline_base64'], validate=True)
        else:
            url = source['url']
            if urllib.parse.urlsplit(url).hostname not in {'raw.githubusercontent.com', 'cdn.jsdelivr.net'}:
                raise ValueError('Source host is outside the explicit archive allowlist')
            data = read_url(url)
            if source.get('extract') == 'inline-image':
                matches = re.findall(rb'data:image/[^;,]+;base64,([A-Za-z0-9+/=]+)', data)
                candidates = [base64.b64decode(value, validate=True) for value in matches]
                data = next((value for value in candidates if hashlib.sha256(value).hexdigest() == asset['sha256']), None)
                if data is None:
                    raise ValueError('The pinned page no longer contains the expected inline image')
    if len(data) != asset['bytes'] or hashlib.sha256(data).hexdigest() != asset['sha256']:
        raise ValueError('Image size or SHA256 mismatch: ' + asset['name'])
    destination.write_bytes(data)
    return asset, destination


def run(manifest, directory, publish=False):
    if manifest['repository'] != REPOSITORY:
        raise ValueError('Unexpected archive repository')
    assets = [asset for asset in manifest['assets'] if not asset['existing']]
    if len({a['name'] for a in assets}) != len(assets):
        raise ValueError('Duplicate upload names')
    if any(a['tag'] != manifest['release_tag'] for a in assets):
        raise ValueError('An upload targets another release')
    directory.mkdir(parents=True, exist_ok=True)
    # Resolve and verify every source before making the first release change.
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        prepared = list(pool.map(lambda a: prepare(a, directory), assets))
    print(f'Verified {len(prepared)} new images, {sum(a["bytes"] for a in assets)} bytes')
    if not publish:
        print('Dry run: no release changes')
        return
    token = os.environ.get('GH_TOKEN')
    if not token:
        raise ValueError('GH_TOKEN is required for --publish')
    if os.environ.get('GITHUB_REPOSITORY', REPOSITORY) != REPOSITORY:
        raise ValueError('Publishing is restricted to the image archive repository')
    api = 'https://api.github.com/repos/' + REPOSITORY
    release = json.loads(read_url(api + '/releases/tags/' + urllib.parse.quote(manifest['release_tag']), token=token))
    if release['id'] != manifest['release_id'] or release['draft']:
        raise ValueError('The existing release does not match the reviewed manifest')
    existing = {a['name']: a for a in release['assets']}
    for asset, filename in prepared:
        if asset['name'] in existing:
            known = existing[asset['name']]
            if known['size'] != asset['bytes'] or known.get('digest') != 'sha256:' + asset['sha256']:
                raise ValueError('Existing release asset differs; refusing to overwrite: ' + asset['name'])
            print('Already archived:', asset['name'])
            continue
        upload = f'https://uploads.github.com/repos/{REPOSITORY}/releases/{release["id"]}/assets?name=' + urllib.parse.quote(asset['name'])
        receipt = json.loads(read_url(upload, token=token, data=filename.read_bytes(), content_type=asset['content_type']))
        if receipt['name'] != asset['name'] or receipt['size'] != asset['bytes'] or receipt.get('digest') != 'sha256:' + asset['sha256']:
            raise ValueError('Release upload verification failed: ' + asset['name'])
        print('Archived:', asset['name'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    with tempfile.TemporaryDirectory(prefix='slide-archive-') as temporary:
        run(manifest, args.cache_dir or Path(temporary), publish=args.publish)
