"""Say in the chat which packages have just gone live on repository.qtpyvcp.com.

Runs after a refresh of the package site has finished.  The package lists of
this refresh are compared with those of the refresh before it, the new versions
are looked up on the live site, and one message names them.  Nothing new, no
message.
"""
import functools
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = 'kcjengr/apt'
SITE = 'https://repository.qtpyvcp.com/apt'
SUITES = ('trixie', 'trixie-dev', 'bookworm', 'bookworm-dev')
ARCHES = ('amd64', 'arm64')
NAMES = {'python3-qtpyvcp': 'QtPyVCP', 'python3-probe-basic': 'Probe Basic',
         'python3-turbonc': 'TurboNC', 'python3-monokrom': 'Monokrom'}


def fetch(url, headers=None, data=None, method=None):
    request = urllib.request.Request(url, data=data, method=method, headers={
        'User-Agent': 'apt-announce', **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return answer.read().decode()


def github(path):
    headers = {'Accept': 'application/vnd.github+json'}
    if os.environ.get('GITHUB_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']
    return json.loads(fetch('https://api.github.com/' + path, headers))


def packages(base, fresh=''):
    """{(suite, arch, package, version)} of every package list under base."""
    found = set()
    for suite in SUITES:
        for arch in ARCHES:
            url = f'{base}/dists/{suite}/main/binary-{arch}/Packages{fresh}'
            try:
                text = fetch(url, {'Cache-Control': 'no-cache'})
            except urllib.error.HTTPError as error:
                if error.code == 404:       # a suite without packages yet
                    continue
                raise
            for block in text.split('\n\n'):
                fields = dict(re.findall(r'^(Package|Version): (.+)$', block,
                                         re.MULTILINE))
                if fields.get('Package') in NAMES:
                    found.add((suite, arch, fields['Package'],
                               fields['Version']))
    return found


def at_commit(sha):
    return packages(f'https://raw.githubusercontent.com/{REPO}/{sha}/apt')


def newer(a, b):
    if a == b:
        return 0
    return 1 if subprocess.run(
        ['dpkg', '--compare-versions', a, 'gt', b]).returncode == 0 else -1


def message(new):
    """One line: the newest version of each package in each suite."""
    names = []
    for package, name in NAMES.items():
        for suite in SUITES:
            versions = {v for s, _, p, v in new if (s, p) == (suite, package)}
            if versions:
                newest = max(versions, key=functools.cmp_to_key(newer))
                if f'{name} {newest}' not in names:
                    names.append(f'{name} {newest}')
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]} are now live"
    return f'{names[0]} is now live' if names else ''


def refreshes():
    """Finished refreshes of the package site, newest first: (id, commit)."""
    runs = github(f'repos/{REPO}/actions/runs?status=success&per_page=100')
    return [(run['id'], run['head_sha']) for run in runs['workflow_runs']
            if run['path'].endswith('pages/pages-build-deployment')]


def what_is_new(run_id):
    done = refreshes()
    place = [run for run, _ in done].index(run_id)
    return at_commit(done[place][1]) - at_commit(done[place + 1][1])


def wait_until_live(new):
    """The site is cached, so it can lag a few minutes behind the refresh."""
    for attempt in range(40):
        live = {}
        for suite, arch, package, version in packages(
                SITE, f'?{int(time.time())}'):
            live.setdefault((suite, arch, package), []).append(version)
        if all(any(newer(there, version) >= 0
                   for there in live.get((suite, arch, package), []))
               for suite, arch, package, version in new):
            return
        time.sleep(15)
    sys.exit('the new versions did not show up on the live site')


def post(text):
    """A chat server that cannot be reached for a moment gets four tries."""
    for wait in (15, 30, 60, None):
        try:
            fetch(os.environ['WEBHOOK_URL'],
                  {'Content-Type': 'application/json'},
                  json.dumps({'title': text, 'list': []}).encode(), 'POST')
            return
        except urllib.error.HTTPError as error:
            if error.code not in (502, 503, 504) or wait is None:
                raise
        time.sleep(wait)


def main():
    if not os.environ.get('WEBHOOK_URL'):
        print('WEBHOOK_URL is not set, no message sent')
        return
    new = what_is_new(int(os.environ['REFRESH_RUN_ID']))
    text = message(new)
    if not text:
        print('nothing new')
        return
    wait_until_live(new)
    post(text)
    print(text)


if __name__ == '__main__':
    main()
