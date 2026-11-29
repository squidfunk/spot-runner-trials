#!/usr/bin/env python3
"""Install pinned Linux ARM64 cross tools outside compilation timing."""
import json
import os
from pathlib import Path
import platform
import subprocess
import time

if os.environ['BENCHMARK_TARGET'] != 'linux-arm64' or platform.machine() != 'x86_64':
    raise SystemExit('Expected an x64 host cross-compiling Linux ARM64')
temporary = Path(os.environ['RUNNER_TEMP'])
venv = temporary/'cross-tools'
started = time.monotonic()
subprocess.run(['python3','-m','venv',str(venv)],check=True)
subprocess.run([str(venv/'bin/python'),'-m','pip','install','--disable-pip-version-check',
                '--no-deps','--require-hashes','-r','.github/scripts/arm-requirements.txt'],check=True)
tool = subprocess.check_output([str(venv/'bin/cargo-zigbuild'),'--version'],text=True).strip()
zig = subprocess.check_output([str(venv/'bin/python'),'-m','ziglang','version'],text=True).strip()
if zig != '0.14.1':
    raise SystemExit('Unexpected Zig version')
record = {'tool':tool,'zig':zig,'setup_seconds':time.monotonic()-started,
          'target':'linux-arm64','glibc_baseline':'2.34'}
(temporary/'cross-setup.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record),flush=True)
