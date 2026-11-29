#!/usr/bin/env python3
"""Prepare a pinned cross compiler and cold Microsoft SDK outside compile timing."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import urllib.request


def write_sdk_overlay(include, output, overrides=None):
    """Give Clang Windows-style header lookup without changing SDK contents."""
    overrides = overrides or {}
    tree = {'type':'directory','name':str(include),'contents':[]}
    directories = {():tree}
    for path in sorted(include.rglob('*')):
        if not path.is_file():
            continue
        parts = path.relative_to(include).parts
        parent = tree
        for index, part in enumerate(parts[:-1]):
            key = parts[:index+1]
            if key not in directories:
                entry = {'type':'directory','name':part,'contents':[]}
                parent['contents'].append(entry)
                directories[key] = entry
            parent = directories[key]
        parent['contents'].append({'type':'file','name':parts[-1],
                                   'external-contents':str(overrides.get(path.name,path).resolve())})
    output.write_text(json.dumps({'version':0,'case-sensitive':False,
                                  'use-external-names':False,'roots':[tree]}))


selection = os.environ['BENCHMARK_TARGET']
if selection not in {'windows-x64','windows-arm64'}:
    raise SystemExit('Expected a Windows cross-compilation target')
for tool in ['clang-cl','lld-link','llvm-config','ninja']:
    if not shutil.which(tool):
        raise SystemExit('Cross compiler prerequisite missing: '+tool)
temporary = Path(os.environ['RUNNER_TEMP'])
venv = temporary/'cross-tools'
started = time.monotonic()
subprocess.run(['python3','-m','venv',str(venv)],check=True)
# ninja comes from the signed OS package rather than an unpinned pip dependency.
subprocess.run([str(venv/'bin/python'),'-m','pip','install','--disable-pip-version-check',
                '--no-deps','--require-hashes','-r','.github/scripts/cross-requirements.txt'],check=True)
environment = {**os.environ,'XWIN_ARCH':'aarch64' if selection=='windows-arm64' else 'x86_64',
               'XWIN_CACHE_DIR':str(temporary/'xwin')}
backend = 'clang' if selection=='windows-arm64' else 'clang-cl'
sysroot = None
digest = None
overlay = None
if backend == 'clang':
    # ring selects GNU-style Clang on Windows ARM64; its flags must match.
    url = ('https://github.com/trcrsired/windows-msvc-sysroot/releases/download/'
           '2026-11-06/windows-msvc-sysroot.tar.xz')
    digest = '563baf83e7dd48569b83fa104936d9d8819cc8db905e29c541b951e1eeaf2913'
    archive = temporary/'msvc-sysroot.tar.xz'
    checksum = hashlib.sha256()
    with urllib.request.urlopen(url,timeout=60) as response, archive.open('wb') as output:
        while chunk := response.read(1024*1024):
            checksum.update(chunk)
            output.write(chunk)
    if checksum.hexdigest() != digest:
        raise SystemExit('Windows MSVC sysroot checksum mismatch')
    destination = temporary/'msvc-sysroot'
    with tarfile.open(archive) as bundle:
        bundle.extractall(destination,filter='data')
    roots = [path for path in [destination,destination/'windows-msvc-sysroot']
             if (path/'include').is_dir() and (path/'lib').is_dir()]
    if len(roots) != 1:
        raise SystemExit('Unexpected Windows MSVC sysroot layout')
    sysroot = str(roots[0])
    overlay = str(temporary/'msvc-headers.json')
    resource = Path(subprocess.check_output(['clang','-print-resource-dir'],text=True).strip())
    intrinsics = {name:resource/'include'/name
                  for name in ['intrin.h','arm64intr.h','arm_neon.h']}
    if not all(path.is_file() for path in intrinsics.values()):
        raise SystemExit('Clang ARM intrinsic header missing')
    # Keep Windows.h and NEON on Clang's types instead of mixing MSVC unions.
    write_sdk_overlay(roots[0]/'include',Path(overlay),intrinsics)
    probe = temporary/'msvc-header-probe.c'
    probe.write_text('#include <Windows.h>\n#include <Shlwapi.h>\n#include <arm_neon.h>\n'
                     'uint8x16_t probe(uint8x16_t x) { return __builtin_shufflevector('
                     'x,x,1,2,3,0,5,6,7,4,9,10,11,8,13,14,15,12); }\n')
    subprocess.run(['clang','--target=aarch64-pc-windows-msvc','-I',sysroot+'/include',
                    '-I',sysroot+'/include/__msvc_vcruntime_intrinsics',
                    '-ivfsoverlay',overlay,'-c',str(probe),
                    '-o',str(temporary/'msvc-header-probe.obj')],check=True)
    archive.unlink()
else:
    subprocess.run([str(venv/'bin/cargo-xwin'),'cache','xwin'],env=environment,check=True)
version = subprocess.check_output([str(venv/'bin/cargo-xwin'),'--version'],text=True).strip()
record = {'tool':version,'setup_seconds':time.monotonic()-started,'target':selection,
          'backend':backend,'sysroot':sysroot,'sysroot_sha256':digest,
          'header_overlay':overlay,
          'clang':subprocess.check_output(['clang-cl','--version'],text=True).splitlines()[0]}
(temporary/'cross-setup.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record),flush=True)
