"""Admit only an owner-dispatched fork Spot build before executing its artifact."""
import json
import os
import re
import urllib.request

run_id = os.environ['ARTIFACT_RUN']
if not re.fullmatch(r'[1-9][0-9]{0,19}', run_id):
    raise SystemExit('Expected a positive numeric source run ID')
base = 'https://api.github.com/repos/squidfunk/spot-runner-trials/'


def get(path):
    request = urllib.request.Request(base+path, headers={
        'Authorization': 'Bearer '+os.environ['GH_TOKEN'],
        'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


run = get('actions/runs/'+run_id)
if (run['repository']['id'] != 1476090552
        or run['head_branch'] != 'feature/spot-runner-trials'
        or run['event'] != 'workflow_dispatch' or run['actor']['login'] != 'squidfunk'
        or run['path'] != '.github/workflows/spot-trials.yml' or run['run_attempt'] != 1):
    raise SystemExit('Source run is outside the isolated trial boundary')
builds = [j for j in get('actions/runs/'+run_id+'/attempts/1/jobs')['jobs']
          if j['name'] == 'Rust compilation trial']
if (len(builds) != 1 or builds[0]['conclusion'] != 'success'
        or set(builds[0]['labels']) != {'zd-trial', f'zd-trial-{run_id}-1',
                                       'zd-trial-x64', 'zd-trial-'+os.environ['BENCHMARK_TARGET']}):
    raise SystemExit('Expected the successful Spot build for this exact output target')
print(json.dumps({'admitted_artifact_run': int(run_id), 'source_helper_commit': run['head_sha']}))
