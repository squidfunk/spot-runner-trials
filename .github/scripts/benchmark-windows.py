#!/usr/bin/env python3
"""Cold native Windows baseline matching the cross-build program/test scope."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

if os.name != 'nt':
    raise SystemExit('The native Windows baseline requires Windows')
selection = os.environ['BENCHMARK_TARGET']
triples = {'windows-x64':'x86_64-pc-windows-msvc',
           'windows-arm64':'aarch64-pc-windows-msvc'}
if selection not in triples:
    raise SystemExit('Expected a Windows output target')
triple = triples[selection]
expected_arch = 'arm64' if selection=='windows-arm64' else 'x64'
if os.environ['BENCHMARK_ARCH'] != expected_arch:
    raise SystemExit('Requested native host and output architecture mismatch')
source = Path('source').resolve()
temporary = Path(os.environ['RUNNER_TEMP'])
home = Path(tempfile.mkdtemp(prefix='nushell-cargo-',dir=temporary))
target = Path(tempfile.mkdtemp(prefix='nushell-target-',dir=temporary))
requested = os.environ.get('BENCHMARK_JOBS','all')
jobs = (os.cpu_count() or 1) if requested=='all' else int(requested)
if jobs < 1:
    raise SystemExit('Expected a positive Cargo job count')
environment = {**os.environ,'CARGO_HOME':str(home),'CARGO_TARGET_DIR':str(target),
               'CARGO_INCREMENTAL':'0','CARGO_BUILD_JOBS':str(jobs),'SCCACHE_DISABLE':'1'}
for name in ['RUSTC_WRAPPER','RUSTC_WORKSPACE_WRAPPER']:
    environment.pop(name,None)


def capture(*args):
    return subprocess.check_output(args,cwd=source,env=environment,text=True,
                                   encoding='utf-8',errors='replace').strip()


def report(record):
    print(json.dumps(record,indent=2),flush=True)
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a',encoding='utf-8') as output:
        output.write('## Uncached native Windows compilation\n\n```json\n'
                     +json.dumps(record,indent=2)+'\n```\n')


revision = capture('git','rev-parse','HEAD')
if revision != os.environ['SOURCE_REF']:
    raise SystemExit('Unexpected source revision')
host = next(line.split(': ',1)[1] for line in capture('rustc','-vV').splitlines()
            if line.startswith('host: '))
if host != triple:
    raise SystemExit('Rust compiler host does not match the native target')
cpu = subprocess.check_output(['powershell','-NoProfile','-Command',
    'Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress'],
    text=True,encoding='utf-8',errors='replace').strip()
record = {'source':revision,'rust':capture('rustc','--version'),'cargo':capture('cargo','--version'),
          'architecture':platform.machine(),'target':triple,'cpus':os.cpu_count(),
          'cargo_jobs':jobs,'cache':False,'os':platform.platform(),'cpu':json.loads(cpu),
          'msvc':{key:os.environ.get(key) for key in ['VCToolsVersion','WindowsSDKVersion',
                    'VSCMD_ARG_HOST_ARCH','VSCMD_ARG_TGT_ARCH']}}
started = time.monotonic()
subprocess.run(['cargo','fetch','--locked','--target',triple],cwd=source,env=environment,check=True)
record['fetch_seconds'] = time.monotonic()-started
started = time.monotonic()
result = subprocess.run(['cargo','build','--release','--locked','--offline','-p','nu'],
                        cwd=source,env=environment)
record.update(compile_seconds=time.monotonic()-started,exit_code=result.returncode)
if result.returncode:
    report(record)
    raise SystemExit(result.returncode)
messages = temporary/'native-test-build.jsonl'
started = time.monotonic()
with messages.open('w',encoding='utf-8') as output:
    result = subprocess.run(['cargo','test','--no-run','--lib','--release','--locked','--offline',
                             '--config','profile.release.debug-assertions=true',
                             '-p','nu-utils','--message-format=json-render-diagnostics'],
                            cwd=source,env=environment,stdout=output)
record.update(test_compile_seconds=time.monotonic()-started,
              test_compile_exit_code=result.returncode)
if result.returncode:
    report(record)
    raise SystemExit(result.returncode)
executables = []
for line in messages.read_text(encoding='utf-8').splitlines():
    try:
        message = json.loads(line)
    except ValueError:
        continue
    if (message.get('reason')=='compiler-artifact' and message.get('profile',{}).get('test')
            and message.get('executable') and message['target']['name']=='nu_utils'):
        executables.append(Path(message['executable']))
if len(executables)!=1:
    raise SystemExit('Expected exactly one nu-utils test executable')
destination = temporary/'windows-artifacts'
destination.mkdir()
shutil.copyfile(target/'release/nu.exe',destination/'nu.exe')
shutil.copyfile(executables[0],destination/'nu-utils-tests.exe')
record['program_version'] = json.loads(capture(str(destination/'nu.exe'),'--no-config-file',
                                               '-c','version | to json'))
manifest = {'source':revision,'target':triple,'version':'0.117.1','rust':record['rust'],
            'test_scope':'nu-utils library unit tests only; no integration tests or doctests',
            'test_profile':'release with debug assertions enabled',
            'sha256':{name:hashlib.sha256((destination/name).read_bytes()).hexdigest()
                      for name in ['nu.exe','nu-utils-tests.exe']}}
(destination/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
record['artifact_manifest'] = manifest
report(record)
