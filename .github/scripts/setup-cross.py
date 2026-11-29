#!/usr/bin/env python3
"""Prepare a pinned cross compiler and cold Microsoft SDK outside compile timing."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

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
subprocess.run([str(venv/'bin/cargo-xwin'),'cache','xwin'],env=environment,check=True)
version = subprocess.check_output([str(venv/'bin/cargo-xwin'),'--version'],text=True).strip()
record = {'tool':version,'setup_seconds':time.monotonic()-started,'target':selection,
          'clang':subprocess.check_output(['clang-cl','--version'],text=True).splitlines()[0]}
(temporary/'cross-setup.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record),flush=True)
