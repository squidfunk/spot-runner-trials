#!/usr/bin/env python3
"""Measure a pinned Nushell release build with empty Cargo homes and targets."""
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import time

requested_jobs = os.environ.get('BENCHMARK_JOBS', 'all')
jobs = (os.cpu_count() or 1) if requested_jobs == 'all' else int(requested_jobs)
if jobs < 1:
    raise SystemExit('Expected a positive Cargo job count')
source = Path('source').resolve()
temporary = Path(os.environ['RUNNER_TEMP'])
home = Path(tempfile.mkdtemp(prefix='nushell-cargo-', dir=temporary))
target = Path(tempfile.mkdtemp(prefix='nushell-target-', dir=temporary))
environment = {**os.environ, 'CARGO_HOME':str(home), 'CARGO_TARGET_DIR':str(target),
               'CARGO_INCREMENTAL':'0', 'CARGO_BUILD_JOBS':str(jobs), 'SCCACHE_DISABLE':'1'}
for name in ['RUSTC_WRAPPER', 'RUSTC_WORKSPACE_WRAPPER']:
    environment.pop(name, None)


def capture(*args):
    return subprocess.check_output(args, cwd=source, env=environment, text=True).strip()


revision = capture('git', 'rev-parse', 'HEAD')
if revision != os.environ['SOURCE_REF']:
    raise SystemExit('Unexpected source revision')
record = {'source':revision, 'rust':capture('rustc','--version'),
          'cargo':capture('cargo','--version'), 'architecture':platform.machine(),
          'cpus':os.cpu_count(), 'cargo_jobs':jobs, 'cache':False,
          'os':Path('/etc/os-release').read_text(),
          'memory':next(line for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemTotal:')),
          'cpu':next(line for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name'))}
started = time.monotonic()
subprocess.run(['cargo','fetch','--locked','--target','x86_64-unknown-linux-gnu'],
               cwd=source, env=environment, check=True)
record['fetch_seconds'] = time.monotonic()-started
started = time.monotonic()
timing = temporary/'nushell-gnu-time.txt'
result = subprocess.run(['/usr/bin/time','-v','-o',str(timing),
                         'cargo','build','--release','--locked','--offline','-p','nu'],
                        cwd=source, env=environment, check=False)
record.update(compile_seconds=time.monotonic()-started, exit_code=result.returncode,
              resource_usage=timing.read_text())
print(json.dumps(record, indent=2), flush=True)
with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as summary:
    summary.write('## Uncached Nushell compilation\n\n```json\n'+json.dumps(record,indent=2)+'\n```\n')
if result.returncode:
    raise SystemExit(result.returncode)
subprocess.run([str(target/'release/nu'),'--no-config-file','-c','version | get version'],check=True)
