#!/usr/bin/env python3
"""Compare native and cross-built Nu programs on one disposable Windows host.

Only the Python standard library and the built executables run here. The TLS
fixture temporarily trusts its public test CA in this runner's LocalMachine store.
"""
import hashlib
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import sqlite3
import ssl
import struct
import subprocess
import sys
import tempfile
import threading


def imports(path):
    """Read direct and delay-load DLL names from a PE32+ executable."""
    data = path.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    optional = pe + 24
    if data[:2] != b'MZ' or data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H', data, optional)[0] != 0x20b:
        raise RuntimeError('Expected a PE32+ executable')
    sections = pe + 24 + struct.unpack_from('<H', data, pe+20)[0]

    def offset(rva):
        if rva < struct.unpack_from('<I', data, optional+60)[0]:
            return rva
        for i in range(struct.unpack_from('<H', data, pe+6)[0]):
            size, address, raw_size, raw = struct.unpack_from('<IIII', data, sections+i*40+8)
            if address <= rva < address+max(size, raw_size):
                return raw+rva-address
        raise RuntimeError('Unmapped PE data address')

    def name(rva):
        start = offset(rva)
        return data[start:data.index(b'\0', start)].decode('ascii').lower()

    result = {'direct': [], 'delay': []}
    for index, kind, width in [(1, 'direct', 20), (13, 'delay', 32)]:
        rva, size = struct.unpack_from('<II', data, optional+112+index*8)
        if not rva:
            continue
        start = offset(rva)
        for position in range(start, start+size, width):
            descriptor = struct.unpack_from('<'+'I'*(width//4), data, position)
            if not any(descriptor):
                break
            address = descriptor[3] if kind == 'direct' else descriptor[1]
            if kind == 'delay' and not descriptor[0] & 1:
                address -= struct.unpack_from('<Q', data, optional+24)[0]
            result[kind].append(name(address))
        else:
            raise RuntimeError('Unterminated PE import table')
        result[kind] = sorted(set(result[kind]))
    return result


def powershell(code, environment):
    return subprocess.check_output(['pwsh', '-NoProfile', '-NonInteractive',
                                    '-Command', "$ErrorActionPreference='Stop'; Import-Module Microsoft.PowerShell.Security; "+code],
                                   env=environment, text=True, encoding='utf-8', timeout=30).strip()


def qualify(preflight=False):
    if os.name != 'nt':
        raise RuntimeError('This paired proof requires native Windows')
    temporary = Path(os.environ['RUNNER_TEMP'])
    directories = {'native': temporary/'windows-artifacts',
                   'cross': temporary/'windows-cross-artifacts'}
    if preflight:
        directories.pop('native')
    manifests = {route: json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
                 for route, directory in directories.items()}
    if not preflight:
        for field in ['source', 'target', 'version', 'rust', 'test_scope', 'test_profile']:
            if manifests['native'][field] != manifests['cross'][field]:
                raise RuntimeError('Native/cross manifest mismatch: '+field)
    identity = manifests['cross']
    if identity['source'] != os.environ['SOURCE_REF']:
        raise RuntimeError('Unexpected program source')
    programs = {route: directory/'nu.exe' for route, directory in directories.items()}
    for route, program in programs.items():
        if hashlib.sha256(program.read_bytes()).hexdigest() != manifests[route]['sha256']['nu.exe']:
            raise RuntimeError('Program checksum mismatch: '+route)
    record = {'source': identity['source'], 'target': identity['target'],
              'kind': 'cross fixture preflight' if preflight else 'native/cross paired proof',
              'windows_host': platform.machine(), 'windows_version': platform.platform(),
              'status': 'running', 'programs': {}, 'fixtures': [], 'compiler_invoked': False,
              'scope': 'Nine program fixtures plus feature/DLL review; not full integration or oldest-OS qualification'}
    with tempfile.TemporaryDirectory(prefix='nu-paired-') as work:
        roots = {route: Path(work)/route for route in programs}
        for root in roots.values():
            root.mkdir()
        helper = Path(work)/'process helper.py'
        helper.write_text('import json,sys\nsys.stdout.write(json.dumps(sys.argv[1:],ensure_ascii=False))\nsys.stderr.write("stderr fixture")\nsys.exit(7)\n', encoding='utf-8')
        environment = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'NO_COLOR': '1',
                       'FIXTURE_PYTHON': sys.executable, 'FIXTURE_HELPER': str(helper)}
        for key in list(environment):
            if key.lower() in {'http_proxy', 'https_proxy', 'all_proxy'}:
                del environment[key]

        def run(route, script):
            return subprocess.run([str(programs[route]), '--no-config-file', '-c', script],
                                  cwd=roots[route], env=environment, capture_output=True,
                                  text=True, encoding='utf-8', errors='strict', timeout=20)

        for route in programs:
            result = run(route, 'version | to json --raw')
            if result.returncode or result.stderr:
                raise RuntimeError('Program version failed: '+route)
            version = json.loads(result.stdout)
            if (version['version'] != manifests[route]['version']
                    or version['commit_hash'] != manifests[route]['source']
                    or version['build_target'] != manifests[route]['target']):
                raise RuntimeError('Program runtime identity mismatch: '+route)
            record['programs'][route] = {'sha256': manifests[route]['sha256']['nu.exe'],
                                         'version': version, 'imports': imports(programs[route])}
        expected_features = {'default', 'dap', 'lsp', 'mcp', 'network', 'plugin',
                             'rustls-tls', 'sqlite', 'trash-support'}
        for route in programs:
            if set(record['programs'][route]['version']['features'].split(', ')) != expected_features:
                raise RuntimeError('Unexpected program features: '+route)
        if preflight:
            reference = json.loads((Path(__file__).resolve().parents[1]/'spot-trials-results.json').read_text())
            baseline = reference['paired_proofs'][os.environ['BENCHMARK_TARGET']]
            if reference['source'] != identity['source']:
                raise RuntimeError('Native reference source does not match')
            if record['programs']['cross']['imports'] != baseline['dll_imports']:
                raise RuntimeError('DLL imports differ from the proven native reference')
            record['native_reference_run'] = baseline['run']
            record['native_reference_imports_match'] = True

        def check(name, script, expected=None, failure=False):
            outputs = {}
            for route in programs:
                result = run(route, script)
                if failure:
                    # Nu exposes Windows TLS rejection as an I/O InvalidData
                    # diagnostic. Trust/hostname controls below establish cause.
                    if result.returncode != 1 or 'nu::shell::io::invalid_data' not in result.stderr or result.stdout.strip():
                        raise RuntimeError(f'{name} {route}: code={result.returncode}, stdout={result.stdout!r}, stderr={result.stderr!r}')
                    outputs[route] = {'exit_code': result.returncode,
                                      'stderr': result.stderr.replace(str(roots[route]), '<fixture>')}
                else:
                    value = json.loads(result.stdout) if result.returncode == 0 else None
                    if result.returncode or result.stderr or value != expected:
                        raise RuntimeError(f'{name} {route}: code={result.returncode}, stdout={result.stdout!r}, stderr={result.stderr!r}')
                    outputs[route] = value
            if not preflight and outputs['native'] != outputs['cross']:
                raise RuntimeError('Native/cross behavior mismatch: '+name)
            record['fixtures'].append({'name': name, 'passed': True, 'outputs': outputs})

        check('pipeline', '[{n: 1} {n: 2} {n: 3}] | where n > 1 | get n | math sum | to json --raw', 5)
        check('json', '{name: "Grüße 世界", data: [1 null true]} | to json --raw | from json | to json --raw',
              {'name': 'Grüße 世界', 'data': [1, None, True]})
        check('csv', '"name,n\nalpha,2\nbeta,1" | from csv | update n { into int } | sort-by n | to json --raw',
              [{'name': 'beta', 'n': 1}, {'name': 'alpha', 'n': 2}])
        check('unicode file', 'mkdir "dir ü"; "Grüße 世界" | save --raw "dir ü/file 世界.txt"; open --raw "dir ü/file 世界.txt" | to json --raw', 'Grüße 世界')
        for root in roots.values():
            if (root/'dir ü/file 世界.txt').read_text(encoding='utf-8') != 'Grüße 世界':
                raise RuntimeError('Unicode file side effect mismatch')
        args = ['space value', 'Grüße 世界', 'quote"arg', 'amp&pipe|']
        check('process arguments and failure', '^$env.FIXTURE_PYTHON $env.FIXTURE_HELPER "space value" "Grüße 世界" \'quote"arg\' "amp&pipe|" | complete | to json --raw',
              {'stdout': json.dumps(args, ensure_ascii=False), 'stderr': 'stderr fixture', 'exit_code': 7})
        check('sqlite', '[{name: "beta", n: 2} {name: "Grüße 世界", n: 1}] | into sqlite trial.db -t demo; open trial.db | query db "SELECT name, n FROM demo ORDER BY n" | to json --raw',
              [{'name': 'Grüße 世界', 'n': 1}, {'name': 'beta', 'n': 2}])
        for root in roots.values():
            with closing(sqlite3.connect(root/'trial.db')) as database:
                if database.execute('SELECT name, n FROM demo ORDER BY n').fetchall() != [('Grüße 世界', 1), ('beta', 2)]:
                    raise RuntimeError('SQLite side effect mismatch')

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"fixture":"tls","ok":true}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        certs = Path(__file__).resolve().parent/'tls-fixture'
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certs/'server.pem', certs/'server-key.pem')
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        thumbprint = hashlib.sha1(ssl.PEM_cert_to_DER_cert((certs/'ca.pem').read_text())).hexdigest().upper()
        environment.update(FIXTURE_CA=str(certs/'ca.pem'), FIXTURE_THUMBPRINT=thumbprint)
        installed = False
        try:
            if powershell('Test-Path ("Cert:\\LocalMachine\\Root\\"+$env:FIXTURE_THUMBPRINT)', environment) != 'False':
                raise RuntimeError('Test CA already exists; refusing to change prior trust')
            url = f'https://localhost:{server.server_port}/'
            check('tls untrusted rejection', f'http get --max-time 5sec {url} | to json --raw', failure=True)
            # Set before import so cleanup also runs after a partial PowerShell failure.
            installed = True
            if powershell('(Import-Certificate -FilePath $env:FIXTURE_CA -CertStoreLocation Cert:\\LocalMachine\\Root).Thumbprint', environment) != thumbprint:
                raise RuntimeError('Unexpected test CA import')
            check('tls trusted request', f'http get --max-time 5sec {url} | to json --raw', {'fixture': 'tls', 'ok': True})
            check('tls hostname rejection', f'http get --max-time 5sec https://127.0.0.1:{server.server_port}/ | to json --raw', failure=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)
            if installed:
                powershell('if (Test-Path ("Cert:\\LocalMachine\\Root\\"+$env:FIXTURE_THUMBPRINT)) { Remove-Item ("Cert:\\LocalMachine\\Root\\"+$env:FIXTURE_THUMBPRINT) }; if (Test-Path ("Cert:\\LocalMachine\\Root\\"+$env:FIXTURE_THUMBPRINT)) { throw "CA cleanup failed" }', environment)
        record.update(status='passed', fixtures_expected=9, fixtures_passed=len(record['fixtures']),
                      test_ca_removed=True, test_ca_store='LocalMachine/Root on disposable hosted VM')
        if record['fixtures_passed'] != record['fixtures_expected']:
            raise RuntimeError('Unexpected fixture count')
    return record


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['--preflight']):
        raise SystemExit('Usage: qualify-windows.py [--preflight]')
    record = qualify(preflight=sys.argv[1:] == ['--preflight'])
    # JSON escapes preserve Unicode data on legacy Windows console encodings.
    print(json.dumps(record, indent=2), flush=True)
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as summary:
        summary.write('## Paired Windows program qualification\n\n```json\n'
                      +json.dumps(record, indent=2, ensure_ascii=False)+'\n```\n')
