#!/usr/bin/env python3
"""Cold native Linux or cross-target build of the same pinned Nushell source."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

requested_jobs = os.environ.get('BENCHMARK_JOBS', 'all')
jobs = (os.cpu_count() or 1) if requested_jobs == 'all' else int(requested_jobs)
if jobs < 1:
    raise SystemExit('Expected a positive Cargo job count')
selection = os.environ.get('BENCHMARK_TARGET', 'linux')
triples = {'windows-x64':'x86_64-pc-windows-msvc', 'windows-arm64':'aarch64-pc-windows-msvc',
           'linux-arm64':'aarch64-unknown-linux-gnu'}
if selection not in {'linux', *triples}:
    raise SystemExit('Unsupported output target')
windows = selection.startswith('windows-')
machine = platform.machine().lower()
expected = {'x64': {'x86_64','amd64'}, 'arm64': {'aarch64','arm64'}}[os.environ.get('BENCHMARK_ARCH','x64')]
if machine not in expected:
    raise SystemExit('Build host architecture does not match requested runner')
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


def cpu_description():
    lines = Path('/proc/cpuinfo').read_text().splitlines()
    for line in lines:
        if line.startswith('model name'):
            return line
    return '; '.join(dict.fromkeys(line for line in lines
                                  if line.startswith(('Hardware','CPU implementer','CPU part'))))


def timed(command, name, output=None):
    timing = temporary/f'nushell-{name}-time.txt'
    started = time.monotonic()
    result = subprocess.run(['/usr/bin/time','-v','-o',str(timing), *command],
                            cwd=source, env=environment, stdout=output, check=False)
    return result.returncode, time.monotonic()-started, timing.read_text()


def report(record):
    print(json.dumps(record, indent=2), flush=True)
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as summary:
        summary.write('## Uncached Nushell compilation\n\n```json\n'+json.dumps(record,indent=2)+'\n```\n')


revision = capture('git','rev-parse','HEAD')
if revision != os.environ['SOURCE_REF']:
    raise SystemExit('Unexpected source revision')
host = next(line.split(': ',1)[1] for line in capture('rustc','-vV').splitlines() if line.startswith('host: '))
triple = triples.get(selection,host)
record = {'source':revision, 'rust':capture('rustc','--version'),
          'cargo':capture('cargo','--version'), 'architecture':machine, 'target':triple,
          'cpus':os.cpu_count(), 'cargo_jobs':jobs, 'cache':False,
          'os':Path('/etc/os-release').read_text(),
          'memory':next(line for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemTotal:')),
          'cpu':cpu_description()}
if selection != 'linux':
    record['cross_setup'] = json.loads((temporary/'cross-setup.json').read_text())
if windows:
    environment.update(XWIN_ARCH='aarch64' if selection=='windows-arm64' else 'x86_64',
                       XWIN_CACHE_DIR=str(temporary/'xwin'))
    if selection == 'windows-arm64':
        environment.update(XWIN_CROSS_COMPILER=record['cross_setup']['backend'],
                           XWIN_MSVC_SYSROOT=record['cross_setup']['sysroot'])
        overlay = '-ivfsoverlay '+record['cross_setup']['header_overlay']
        environment.update(CFLAGS=overlay,CXXFLAGS=overlay)
elif selection == 'linux-arm64':
    environment.update(CARGO_ZIGBUILD_PYTHON_PATH=str(temporary/'cross-tools/bin/python'),
                       CARGO_ZIGBUILD_CACHE_DIR=str(temporary/'zig-wrapper'),
                       ZIG_GLOBAL_CACHE_DIR=str(temporary/'zig-global'),
                       ZIG_LOCAL_CACHE_DIR=str(temporary/'zig-local'))
started = time.monotonic()
# Prefetch the full lockfile for cross wrappers' offline resolution.
fetch = ['cargo','fetch','--locked']
if selection == 'linux':
    fetch += ['--target',triple]
subprocess.run(fetch,cwd=source,env=environment,check=True)
record['fetch_seconds'] = time.monotonic()-started
prefix = (['cargo'] if selection=='linux' else
          [str(temporary/'cross-tools/bin'/('cargo-xwin' if windows else 'cargo-zigbuild'))])
build_target = triple+'.2.34' if selection=='linux-arm64' else triple
command = [*prefix,'build','--release','--locked','--offline','-p','nu']
if selection != 'linux':
    command += ['--target',build_target]
code, elapsed, usage = timed(command,'compile')
record.update(compile_seconds=elapsed, exit_code=code, resource_usage=usage)
if code:
    report(record)
    raise SystemExit(code)
if selection=='linux':
    subprocess.run([str(target/'release/nu'),'--no-config-file','-c','version | get version'],check=True)
    report(record)
else:
    messages = temporary/'cross-test-build.jsonl'
    with messages.open('w') as output:
        # nu-utils contains tests whose panic contract uses debug_assert!.
        code, elapsed, usage = timed([*prefix,'test','--no-run','--lib','--release','--locked','--offline',
                                     '--config','profile.release.debug-assertions=true',
                                     '-p','nu-utils','--target',build_target,'--message-format=json-render-diagnostics'],
                                    'test-compile',output)
    record.update(test_compile_seconds=elapsed,test_compile_exit_code=code,test_resource_usage=usage)
    if code:
        report(record)
        raise SystemExit(code)
    executables = []
    for line in messages.read_text().splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if (message.get('reason')=='compiler-artifact' and message.get('profile',{}).get('test')
                and message.get('executable') and message['target']['name']=='nu_utils'):
            executables.append(Path(message['executable']))
    if len(executables)!=1:
        raise SystemExit('Expected exactly one nu-utils library test executable')
    destination = temporary/('windows-artifacts' if windows else 'arm-artifacts')
    destination.mkdir()
    program = 'nu.exe' if windows else 'nu'
    tests = 'nu-utils-tests.exe' if windows else 'nu-utils-tests'
    shutil.copyfile(target/triple/'release'/program,destination/program)
    shutil.copyfile(executables[0],destination/tests)
    manifest = {'source':revision,'target':triple,'version':'0.117.1','rust':record['rust'],
                'test_scope':'nu-utils library unit tests only; no integration tests or doctests',
                'test_profile':'release with debug assertions enabled',
                'sha256':{name:hashlib.sha256((destination/name).read_bytes()).hexdigest()
                          for name in [program,tests]}}
    (destination/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    record['artifact_manifest'] = manifest
    report(record)
