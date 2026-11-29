"""Prepare a locked Microsoft SDK through the pinned cargo-xwin downloader."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import urllib.parse
import urllib.request


def microsoft_url(url):
    parsed = urllib.parse.urlparse(url)
    if (parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.hostname not in {'download.visualstudio.microsoft.com',
                                       'download.microsoft.com'}):
        raise RuntimeError('Expected an HTTPS Microsoft download URL')


def fetch_manifest(lock):
    payload = lock['package_manifest']
    microsoft_url(payload['url'])
    with urllib.request.urlopen(payload['url'], timeout=60) as response:
        microsoft_url(response.geturl())
        data = response.read()
    if (len(data) != payload['bytes']
            or hashlib.sha256(data).hexdigest() != payload['sha256']):
        raise RuntimeError('Pinned Microsoft package manifest checksum mismatch')
    manifest = json.loads(data)
    packages = {package['id']: package for package in manifest['packages']}
    crt = packages['Microsoft.VC.'+lock['crt']+'.CRT.Headers.base']
    if crt['version'] != lock['crt_package_version']:
        raise RuntimeError('Unexpected CRT package version')
    sdk = packages['Win11SDK_'+lock['sdk']]
    if sdk['version'] != lock['sdk_package_version']:
        raise RuntimeError('Unexpected SDK package version')
    selected = [p for p in manifest['packages']
                if p['id'].startswith('Microsoft.VC.'+lock['crt']+'.CRT.')]
    for package in [sdk, *selected]:
        for item in package.get('payloads', []):
            microsoft_url(item['url'])
    return data


def merge_tree(source, destination, shadowed=None):
    """Link original files; record ordered header lookup, reject library conflicts."""
    if not source.is_dir():
        raise RuntimeError('Missing SDK input directory: '+str(source))
    for path in sorted(source.rglob('*')):
        if not path.is_file():
            continue
        output = destination/path.relative_to(source)
        if output.exists():
            if output.read_bytes() != path.read_bytes():
                if shadowed is None:
                    raise RuntimeError('Conflicting SDK file: '+str(output.relative_to(destination)))
                shadowed.append({'name': str(output.relative_to(destination)),
                                 'selected': str(output.resolve()),
                                 'selected_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                                 'shadowed': str(path.resolve()),
                                 'shadowed_sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
            continue
        output.parent.mkdir(parents=True, exist_ok=True)
        output.symlink_to(path.resolve())


def inventory(root):
    digest = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob('*')):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode()+b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
            count += 1
    return {'sha256': digest.hexdigest(), 'files': count}


def prepare(temporary, cargo_xwin, architecture):
    if architecture not in {'x86_64', 'aarch64'}:
        raise RuntimeError('Unsupported Microsoft SDK architecture')
    lock_path = Path(__file__).with_name('windows-sdk.json')
    lock_bytes = lock_path.read_bytes()
    lock = json.loads(lock_bytes)
    payloads = lock['channel_item']['payloads']
    if (len(payloads) != 1
            or payloads[0]['url'] != lock['package_manifest']['url']
            or payloads[0]['sha256'] != lock['package_manifest']['channel_reported_sha256']):
        raise RuntimeError('Inconsistent Microsoft manifest lock')
    cache = temporary/'xwin'
    sdk = cache/'xwin'
    if (sdk/'DONE').exists():
        raise RuntimeError('Expected a cold SDK cache for this trial')
    data = fetch_manifest(lock)
    download = sdk/'dl'
    download.mkdir(parents=True, exist_ok=True)
    # xwin 0.10.0 does not validate the vendor's known-incorrect channel hash.
    # Seed its exact pinned cache layout only after our own content validation.
    channel = {'channelItems': [lock['channel_item']]}
    (download/f'manifest_{lock["visual_studio"]}.json').write_text(json.dumps(channel))
    key = lock['package_manifest']['channel_reported_sha256']
    (download/f'pkg_manifest_{key}.vsman').write_bytes(data)
    environment = {**os.environ, 'XWIN_CACHE_DIR': str(cache), 'XWIN_ARCH': architecture,
                   'XWIN_VERSION': str(lock['visual_studio']),
                   'XWIN_SDK_VERSION': lock['sdk'], 'XWIN_CRT_VERSION': lock['crt']}
    # This cache command calls setup directly. It cannot retry by deleting our
    # locked metadata and fetching a newer mutable channel after a failure.
    subprocess.run([str(cargo_xwin), 'cache', 'xwin'], env=environment, check=True)
    done = (sdk/'DONE').read_text().splitlines()
    if done[0].split() != [architecture]:
        raise RuntimeError('SDK downloader prepared an unexpected architecture')
    record = {'publisher': 'Microsoft', 'manifest_url': lock['package_manifest']['url'],
              'manifest_sha256': lock['package_manifest']['sha256'],
              'lock_sha256': hashlib.sha256(lock_bytes).hexdigest(),
              'crt': lock['crt'], 'crt_package_version': lock['crt_package_version'],
              'sdk': lock['sdk'], 'payload_names': sorted(done[1:])}
    record['sdk_package_version'] = lock['sdk_package_version']
    if architecture == 'aarch64':
        root = temporary/'msvc-sysroot'
        include = root/'include'
        # Match pinned cargo-xwin's clang-cl include search order. Its GNU-Clang
        # backend needs one facade; originals remain in separate SDK directories.
        # CRT/SDK both ship sal.h: preserve first-match semantics with evidence,
        # rather than rejecting a valid SDK or overwriting a vendor file.
        order = ['crt/include', 'sdk/include/ucrt', 'sdk/include/um',
                 'sdk/include/shared', 'sdk/include/winrt']
        shadowed = []
        for folder in order:
            merge_tree(sdk/folder, include, shadowed)
        record.update(include_order=order, shadowed_headers=shadowed)
        libraries = root/'lib/aarch64-unknown-windows-msvc'
        for folder in [sdk/'crt/lib/aarch64', sdk/'sdk/lib/um/aarch64',
                       sdk/'sdk/lib/ucrt/aarch64']:
            merge_tree(folder, libraries)
        record['sysroot_inventory'] = inventory(root)
        record['sysroot'] = str(root)
    return record
