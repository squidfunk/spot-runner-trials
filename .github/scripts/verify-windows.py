#!/usr/bin/env python3
"""Run the transferred release program and scoped precompiled tests on Windows."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess

if os.name != 'nt':
    raise SystemExit('This validation must execute on Windows')
selection = os.environ['BENCHMARK_TARGET']
expected = {'windows-x64':('x86_64-pc-windows-msvc',0x8664),
            'windows-arm64':('aarch64-pc-windows-msvc',0xaa64)}[selection]
directory = Path(os.environ['RUNNER_TEMP'])/'windows-artifacts'
manifest = json.loads((directory/'manifest.json').read_text())
if manifest['source'] != os.environ['SOURCE_REF'] or manifest['target'] != expected[0]:
    raise SystemExit('Artifact source/target mismatch')
names = {'nu.exe','nu-utils-tests.exe'}
if set(manifest['sha256'])!=names:
    raise SystemExit('Unexpected executable manifest')
for name in names:
    data = (directory/name).read_bytes()
    if hashlib.sha256(data).hexdigest()!=manifest['sha256'][name] or data[:2]!=b'MZ':
        raise SystemExit('Executable checksum/format mismatch: '+name)
    offset = struct.unpack_from('<I',data,0x3c)[0]
    if data[offset:offset+4]!=b'PE\0\0' or struct.unpack_from('<H',data,offset+4)[0]!=expected[1]:
        raise SystemExit('PE machine type mismatch: '+name)
program = subprocess.run([str(directory/'nu.exe'),'--no-config-file','-c','version | get version'],
                         capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30,check=True)
if program.stdout.strip()!=manifest['version']:
    raise SystemExit('Unexpected cross-compiled program version')
tests = directory/'nu-utils-tests.exe'
listing = subprocess.run([str(tests),'--list'],capture_output=True,text=True,
                         encoding='utf-8',errors='replace',timeout=30,check=True)
count = len(re.findall(r'^.+: test$',listing.stdout,re.MULTILINE))
if count < 1:
    raise SystemExit('No precompiled unit tests discovered')
result = subprocess.run([str(tests)],capture_output=True,text=True,
                        encoding='utf-8',errors='replace',timeout=180)
print(result.stdout,flush=True)
print(result.stderr,flush=True)
summary = re.search(r'test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;',result.stdout)
if result.returncode or not summary or int(summary[1])<1 or int(summary[2]):
    raise SystemExit('Cross-compiled unit tests failed')
record = {'source':manifest['source'],'target':manifest['target'],'windows_host':platform.machine(),
          'program_version':program.stdout.strip(),'tests_listed':count,
          'tests_passed':int(summary[1]),'tests_ignored':int(summary[3]),'scope':manifest['test_scope'],
          'test_profile':manifest['test_profile'],
          'compiler_invoked':False,'signed':False}
print(json.dumps(record,indent=2),flush=True)
with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as output:
    output.write('## Native Windows artifact validation\n\n```json\n'+json.dumps(record,indent=2)+'\n```\n')
