#!/usr/bin/env python3
"""Run x64-cross-compiled release artifacts on native Linux ARM64."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess

if platform.system() != 'Linux' or platform.machine() not in {'aarch64','arm64'}:
    raise SystemExit('Validation must execute on native Linux ARM64')
directory = Path(os.environ['RUNNER_TEMP'])/'arm-artifacts'
manifest = json.loads((directory/'manifest.json').read_text())
if (manifest['source'] != os.environ['SOURCE_REF']
        or manifest['target'] != 'aarch64-unknown-linux-gnu'):
    raise SystemExit('Artifact source/target mismatch')
names = {'nu','nu-utils-tests'}
if set(manifest['sha256']) != names:
    raise SystemExit('Unexpected executable manifest')
for name in names:
    executable = directory/name
    data = executable.read_bytes()
    if (hashlib.sha256(data).hexdigest() != manifest['sha256'][name]
            or data[:6] != b'\x7fELF\x02\x01'
            or struct.unpack_from('<H',data,18)[0] != 183):
        raise SystemExit('Executable checksum or ARM64 ELF mismatch: '+name)
    executable.chmod(0o700)
program = subprocess.run([str(directory/'nu'),'--no-config-file','-c','version | get version'],
                         capture_output=True,text=True,timeout=30,check=True)
if program.stdout.strip() != manifest['version']:
    raise SystemExit('Unexpected cross-compiled program version')
tests = directory/'nu-utils-tests'
listing = subprocess.run([str(tests),'--list'],capture_output=True,text=True,timeout=30,check=True)
count = len(re.findall(r'^.+: test$',listing.stdout,re.MULTILINE))
if count < 1:
    raise SystemExit('No precompiled unit tests discovered')
result = subprocess.run([str(tests)],capture_output=True,text=True,timeout=180)
print(result.stdout,flush=True)
print(result.stderr,flush=True)
summary = re.search(r'test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;',result.stdout)
if result.returncode or not summary or int(summary[1]) < 1 or int(summary[2]):
    raise SystemExit('Cross-compiled unit tests failed')
record = {'source':manifest['source'],'target':manifest['target'],'linux_host':platform.machine(),
          'program_version':program.stdout.strip(),'tests_listed':count,
          'tests_passed':int(summary[1]),'tests_ignored':int(summary[3]),
          'scope':manifest['test_scope'],'test_profile':manifest['test_profile'],
          'compiler_invoked':False}
print(json.dumps(record,indent=2),flush=True)
with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as output:
    output.write('## Native Linux ARM64 artifact validation\n\n```json\n'+json.dumps(record,indent=2)+'\n```\n')
