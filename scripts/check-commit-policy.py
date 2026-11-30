"""Enforce exact public commit identities and Conventional Commits."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import json
import tempfile

NAME = 'easemyhosting-com'
EMAIL = '347839428+easemyhosting-com@users.noreply.github.com'
GITHUB = ('GitHub', 'noreply@github.com')
# Exact (name, email) pairs. Dependabot commits are created and signed by GitHub with this bot identity.
AUTHORS = {(NAME, EMAIL), ('dependabot[bot]', '49699333+dependabot[bot]@users.noreply.github.com')}
COMMITTERS = {(NAME, EMAIL), GITHUB}
DEPENDABOT = '49699333+dependabot[bot]@users.noreply.github.com'
# Dependabot signs off its own commits with this exact trailer; it is accepted only on Dependabot-authored commits.
DEPENDABOT_TRAILER = 'support@github.com'


def identity(author, committer, author_name=NAME, committer_name=None):
    if committer_name is None:
        committer_name = GITHUB[0] if committer == GITHUB[1] else NAME
    return (author_name, author) in AUTHORS and (committer_name, committer) in COMMITTERS


def message(text, author=None):
    if not re.fullmatch(r'(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^\r\n()]+\))?!?: .+', text.split('\n', 1)[0]):
        return False
    allowed = set((Path(__file__).parent.parent / 'security/allowed-trailer-emails.txt').read_text().splitlines())
    if author == DEPENDABOT:
        allowed.add(DEPENDABOT_TRAILER)
    for line in text.splitlines():
        if re.match(r'^\s*(Co-authored-by|Signed-off-by)[ \t]*:', line, re.I):
            match = re.fullmatch(r'\s*(?:Co-authored-by|Signed-off-by)[ \t]*:[^<>]*<([^<>]+)>\s*', line, re.I)
            if not match or match[1] not in allowed:
                return False
    return True


def check_commits(revision, include_messages=False):
    revisions = [revision] if isinstance(revision, str) else revision
    commits = subprocess.check_output(['git', 'rev-list', *revisions], text=True).splitlines()
    for commit in commits:
        raw = subprocess.check_output(['git', 'show', '-s', '--format=%ae%x00%ce%x00%an%x00%cn', commit], text=True).strip().split('\0')
        if len(raw) != 4 or not identity(*raw):
            print(f'Commit identity rejected: {commit}. Use the exact project noreply identity; see docs/security-guardrails.md.')
            return 1
        if include_messages:
            body = subprocess.check_output(['git', 'show', '-s', '--format=%B', commit], text=True)
            if not message(body, raw[0]):
                print(f'Commit message or trailer rejected: {commit}. Use Conventional Commits and approved noreply trailers.')
                return 1
    return 0


def scan_history(revision):
    """Scan every commit selected for this push and print locations only."""
    if not shutil.which('gitleaks'):
        print('Secret history scan unavailable; install gitleaks before pushing.')
        return 2
    revisions = [revision] if isinstance(revision, str) else revision
    with tempfile.TemporaryDirectory(prefix='fleethub-hygiene-') as directory:
        report = Path(directory) / 'gitleaks.json'
        command = [
            'gitleaks', 'git', '--redact', '--no-banner', '--ignore-gitleaks-allow',
            '--config', str(Path(__file__).resolve().parent.parent / '.gitleaks.toml'),
            '--report-format', 'json', '--report-path', str(report),
            # Merge commits get their own diff so a secret introduced only by a merge result is scanned too.
            '--log-opts=--diff-merges=separate ' + ' '.join(revisions), '.',
        ]
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # gitleaks exits 1 both for findings and for fatal errors; only a written report proves the scan ran.
        try:
            findings = json.loads(report.read_text())
        except (OSError, json.JSONDecodeError):
            print('Secret history scan failed; check the local gitleaks installation.')
            return 2
        for finding in findings:
            rule = finding.get('RuleID', 'secret')
            path = finding.get('File', 'unknown')
            line = finding.get('StartLine', 0)
            print(f'{rule}: {path}:{line}')
        if findings:
            return 1
        # Exit 1 means leaks were found; with an empty report it can only be a failed or partial scan.
        if result.returncode != 0:
            print('Secret history scan failed; check the local gitleaks installation.')
            return 2
    return 0


def scan_private_identifiers(revision):
    root = Path(__file__).resolve().parent.parent
    revisions = [revision] if isinstance(revision, str) else revision
    command = [
        'python3', str(root / 'scripts/check-private-identifiers.py'),
        '--root', str(root), '--revision=' + ' '.join(revisions),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end='')
    if result.returncode not in (0, 1):
        print('Private identifier history scan failed; check the local deny-list format.')
    return result.returncode


def scan_repository_history(revision):
    root = Path(__file__).resolve().parent.parent
    revisions = [revision] if isinstance(revision, str) else revision
    command = [
        'python3', str(root / 'scripts/check-repository-policy.py'),
        '--revision=' + ' '.join(revisions),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end='')
    if result.returncode not in (0, 1):
        print('Repository policy history scan failed; check Git state and policy files.')
    return result.returncode


def prepush():
    zero = '0' * 40
    for line in sys.stdin:
        local_ref, local_sha, remote_ref, remote_sha = line.split()
        if remote_ref == 'refs/heads/main':
            if local_sha == zero or remote_sha != zero and subprocess.run(['git', 'merge-base', '--is-ancestor', remote_sha, local_sha], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                print('Refusing deletion or non-fast-forward push to main.')
                return 1
        if local_sha == zero:
            continue
        # A new remote branch is checked only for commits no remote-tracking ref already holds;
        # published history (such as GitHub web merges on main) cannot be changed by the pusher.
        revision = [local_sha, '--not', '--remotes'] if remote_sha == zero else f'{remote_sha}..{local_sha}'
        if check_commits(revision) or scan_repository_history(revision) or scan_private_identifiers(revision) or scan_history(revision):
            return 1
    return 0


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--message':
            if message(Path(sys.argv[2]).read_text()):
                return 0
            print('Use Conventional Commits and only approved noreply trailers.')
            return 1
        if sys.argv[1:] == ['--pre-push']:
            return prepush()
        if len(sys.argv) == 3 and sys.argv[1] in {'--range', '--pr-range'}:
            return check_commits(sys.argv[2], include_messages=sys.argv[1] == '--pr-range')
    except (ValueError, OSError, subprocess.SubprocessError):
        print('Commit policy unavailable; fetch the base and check configuration.')
        return 2
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
