"""Synthetic policy and actual hook tests; never use a real credential."""
import importlib.util
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


policy = module('repository_policy', 'check-repository-policy.py')
commits = module('commit_policy', 'check-commit-policy.py')
HISTORICAL_FIXTURE_COMMIT = '0af8cd8a5d3de312a639414ec90c6a0aafe6dbb4'
HISTORICAL_FIXTURE_PATHS = ['tests/oci-ignored.test.ts', 'tests/import-and-expiry.test.ts']


def synthetic_key():
    # Built at runtime from random bytes; never a usable credential.
    body = '\n'.join(os.urandom(48).hex()[index:index + 64] for index in range(0, 96, 64))
    kind = 'PRIVATE' + ' KEY'
    return f'-----BEGIN {kind}-----\n{body}\n{body}\n-----END {kind}-----\n'


class Guardrails(unittest.TestCase):
    def test_forbidden_examples(self):
        samples = ['/'.join(['', 'Users', 'x']), 'gh' + 'p_' + 'A' * 36, 'person@' + 'unapproved.invalid', 'person@' + 'private-host', '10.' + '1.2.3', '100.' + '99.1.1', 'node.private.ts.' + 'net', 'C:' + '\\Users\\x', 'C:' + '\\\\Users\\\\x']
        for sample in samples:
            with self.subTest(sample_kind=samples.index(sample)):
                self.assertTrue(policy.forbidden_hits(sample, 'sample.txt'))

    def test_action_and_image_references_are_not_email_addresses(self):
        self.assertFalse(policy.forbidden_hits('actions/setup-node@' + 'a' * 40, 'workflow.yml'))
        self.assertFalse(policy.forbidden_hits('node:24-alpine@sha256:' + 'a' * 64, 'Dockerfile'))

    def test_exact_placeholders_do_not_mask_other_hosts(self):
        self.assertFalse(policy.forbidden_hits('your-tailnet.ts.net user@example.com 192.0.2.10', 'sample.txt'))
        self.assertTrue(policy.forbidden_hits('other.' + 'your-tailnet.ts.net', 'sample.txt'))

    def test_private_address_allowance_is_exact_and_test_scoped(self):
        ip = '.'.join(['10', '99', '88', '77'])
        original = policy.ROOT
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'security', root / 'security', ignore=shutil.ignore_patterns('.local-forbidden*'))
            try:
                policy.ROOT = root
                allowed = root / 'security/allowed-identifiers.txt'
                allowed.write_text(ip + '\tSynthetic test network\ttests/sample.ts\n')
                self.assertFalse(policy.forbidden_hits(ip, 'tests/sample.ts'))
                self.assertTrue(policy.forbidden_hits(ip, 'src/sample.ts'))
                allowed.write_text(ip + '\tInvalid global allowance\n')
                with self.assertRaises(ValueError):
                    policy.allowed_entries()
            finally:
                policy.ROOT = original

    def test_suppression_scope(self):
        token = 'gitleaks:allow'
        self.assertTrue(policy.suppression_hits(token, 'sample.ts'))
        self.assertTrue(policy.suppression_hits(token, 'sample.md'))
        self.assertFalse(policy.suppression_hits('`' + token + '`', 'sample.md'))
        self.assertFalse(policy.suppression_hits('```text\n' + token + '\n```', 'sample.md'))
        self.assertTrue(policy.suppression_hits('```text\nexample\n```\n' + token, 'sample.md'))
        self.assertTrue(policy.suppression_hits(token, '.github/workflows/sample.yml'))

    def test_gitleaks_exception_stays_exact(self):
        config = tomllib.loads((ROOT / '.gitleaks.toml').read_text())
        self.assertEqual(set(config), {'extend', 'allowlists'})
        self.assertEqual(config['extend'], {'useDefault': True})
        self.assertEqual(config['allowlists'], [{
            'description': 'Synthetic key fixtures in the initial public commit only',
            'condition': 'AND',
            'targetRules': ['private-key'],
            'commits': [HISTORICAL_FIXTURE_COMMIT],
            'paths': [r'^tests/oci-ignored\.test\.ts$', r'^tests/import-and-expiry\.test\.ts$'],
        }])

    @unittest.skipUnless(shutil.which('gitleaks'), 'gitleaks is required for the scanner fixture')
    def test_gitleaks_exception_does_not_cover_new_commits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / '.gitleaks.toml', root / '.gitleaks.toml')
            env = {'PATH': os.environ['PATH'], 'HOME': str(root / 'empty-home'), 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_AUTHOR_NAME': commits.NAME, 'GIT_COMMITTER_NAME': commits.NAME, 'GIT_AUTHOR_EMAIL': commits.EMAIL, 'GIT_COMMITTER_EMAIL': commits.EMAIL}
            run = lambda args: subprocess.run(args, cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(run(['git', 'init', '--quiet']).returncode, 0)
            for path in HISTORICAL_FIXTURE_PATHS:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(synthetic_key())
            self.assertEqual(run(['git', 'add', '.']).returncode, 0)
            self.assertEqual(run(['git', 'commit', '--quiet', '-m', 'test: synthetic key at excepted paths']).returncode, 0)
            scan = run(['gitleaks', 'git', '--redact', '--no-banner', '--ignore-gitleaks-allow', '--report-format', 'json', '--report-path', str(root / 'report.json'), '.'])
            self.assertNotEqual(scan.returncode, 0)
            report = json.loads((root / 'report.json').read_text())
            self.assertEqual(sorted({(f['RuleID'], f['File']) for f in report}), sorted(('private-key', path) for path in HISTORICAL_FIXTURE_PATHS))

    def test_sensitive_paths_fail_before_any_read(self):
        for path in ['.env.fixture', 'nested/.env.fixture', 'nested/id_rsa', 'nested/example.key', 'nested/kubeconfig', 'nested/known_hosts', 'nested/access.token', 'nested/access-token.txt', 'nested/local.sqlite3', 'nested/local.db-wal', 'nested/config.kubeconfig', 'nested/.kube/config', '.gitleaksignore', 'security/.local-forbidden.txt']:
            self.assertTrue(policy.sensitive(path))

    def test_identity(self):
        self.assertTrue(commits.identity(commits.EMAIL, commits.EMAIL))
        self.assertTrue(commits.identity(commits.EMAIL, 'noreply@github.com'))
        self.assertTrue(commits.identity('49699333+dependabot[bot]@users.noreply.github.com', 'noreply@github.com', 'dependabot[bot]', 'GitHub'))
        self.assertFalse(commits.identity('synthetic@example.com', commits.EMAIL))
        self.assertFalse(commits.identity(commits.EMAIL, 'synthetic@example.com'))
        self.assertFalse(commits.identity(commits.EMAIL, commits.EMAIL, 'Synthetic Personal Name', commits.NAME))
        self.assertFalse(commits.identity(commits.EMAIL, 'noreply@github.com', commits.NAME, 'Synthetic Personal Name'))
        # Any other noreply address is someone else's identity and must not be accepted.
        self.assertFalse(commits.identity('12345+someone-else@users.noreply.github.com', 'noreply@github.com', 'someone-else', 'GitHub'))

    def test_history_scan_fails_closed_without_gitleaks(self):
        original = commits.shutil.which
        commits.shutil.which = lambda name: None
        try:
            self.assertEqual(commits.scan_history('HEAD'), 2)
        finally:
            commits.shutil.which = original

    def test_history_scan_fails_closed_when_gitleaks_writes_no_report(self):
        original_which, original_run = commits.shutil.which, commits.subprocess.run
        commits.shutil.which = lambda name: '/usr/bin/gitleaks'
        commits.subprocess.run = lambda *args, **kwargs: subprocess.CompletedProcess(args, 1)
        try:
            self.assertEqual(commits.scan_history('HEAD'), 2)
        finally:
            commits.shutil.which, commits.subprocess.run = original_which, original_run

    def test_full_scan_fails_closed_without_gitleaks(self):
        original_which, original_argv = policy.shutil.which, sys.argv
        policy.shutil.which = lambda name: None
        sys.argv = ['check-repository-policy.py']
        try:
            self.assertEqual(policy.main(), 2)
        finally:
            policy.shutil.which, sys.argv = original_which, original_argv

    def test_history_scan_rejects_exit_one_with_an_empty_report(self):
        original_which, original_run = commits.shutil.which, commits.subprocess.run
        def partial(command, **kwargs):
            Path(command[command.index('--report-path') + 1]).write_text('[]')
            return subprocess.CompletedProcess(command, 1)
        commits.shutil.which = lambda name: '/usr/bin/gitleaks'
        commits.subprocess.run = partial
        try:
            self.assertEqual(commits.scan_history('HEAD'), 2)
        finally:
            commits.shutil.which, commits.subprocess.run = original_which, original_run

    @unittest.skipUnless(shutil.which('gitleaks'), 'gitleaks is required for the merge fixture')
    def test_history_scan_covers_secrets_added_only_by_a_merge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = {**os.environ, 'GIT_AUTHOR_NAME': commits.NAME, 'GIT_AUTHOR_EMAIL': commits.EMAIL, 'GIT_COMMITTER_NAME': commits.NAME, 'GIT_COMMITTER_EMAIL': commits.EMAIL, 'GIT_CONFIG_GLOBAL': '/dev/null'}
            git = lambda *args: subprocess.run(['git', *args], cwd=root, env=env, check=True, capture_output=True)
            git('init', '--quiet', '-b', 'main')
            for name, branch in [('base.txt', None), ('side.txt', 'side'), ('main.txt', 'main')]:
                if branch == 'side':
                    git('switch', '--quiet', '-c', 'side')
                elif branch == 'main':
                    git('switch', '--quiet', 'main')
                (root / name).write_text(name + '\n')
                git('add', name)
                git('commit', '--quiet', '-m', 'test: ' + name)
            git('merge', '--quiet', '--no-commit', 'side')
            (root / 'merged.pem').write_text(synthetic_key())
            git('add', 'merged.pem')
            git('commit', '--quiet', '-m', 'test: synthetic merge-only key')
            original = os.getcwd()
            os.chdir(root)
            try:
                self.assertEqual(commits.scan_history('HEAD~2..HEAD'), 1)
            finally:
                os.chdir(original)
    def test_dependabot_sign_off_is_accepted_only_from_dependabot(self):
        text = 'chore(deps): bump the npm group\n\nSigned-off-by: dependabot[bot] <support@github.com>'
        self.assertTrue(commits.message(text, commits.DEPENDABOT))
        self.assertFalse(commits.message(text))
        self.assertFalse(commits.message(text, commits.EMAIL))

    def test_commit_messages(self):
        self.assertTrue(commits.message('fix(auth): reject invalid input'))
        self.assertFalse(commits.message('misc changes'))
        self.assertTrue(commits.message('test: add fixture\n\nCo-authored-by: Example <' + commits.EMAIL + '>'))
        self.assertFalse(commits.message('test: add fixture\n\nSigned-off-by: Example <synthetic@example.com>'))
        self.assertFalse(commits.message('test: add fixture\n\nCo-authored-by: Someone <12345+someone-else@users.noreply.github.com>'))
        for key in ['Signed-off-by', 'Co-authored-by']:
            for gap in [' ', '\t', ' \t ']:
                self.assertFalse(commits.message(f'test: add fixture\n\n{key}{gap}: Example <synthetic@example.com>'))
            self.assertTrue(commits.message(f'test: add fixture\n\n{key} : Example <' + commits.EMAIL + '>'))

    def test_actual_hooks_on_synthetic_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ['scripts', 'security', '.githooks']:
                shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns('.local-forbidden*', '__pycache__'))
            shutil.copyfile(ROOT / '.gitleaks.toml', root / '.gitleaks.toml')
            env = {'PATH': os.environ['PATH'], 'HOME': str(root / 'empty-home'), 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_AUTHOR_NAME': commits.NAME, 'GIT_COMMITTER_NAME': commits.NAME, 'GIT_AUTHOR_EMAIL': commits.EMAIL, 'GIT_COMMITTER_EMAIL': commits.EMAIL}
            def run(args, **kwargs):
                return subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, **kwargs)
            self.assertEqual(run(['git', 'init', '--quiet']).returncode, 0)
            self.assertEqual(run(['git', 'config', '--local', 'core.hooksPath', '.githooks']).returncode, 0)
            for text in ['/'.join(['', 'Users', 'x']), 'gh' + 'p_' + 'A' * 36, 'gitleaks:allow']:
                (root / 'sample.txt').write_text(text)
                self.assertEqual(run(['git', 'add', 'sample.txt']).returncode, 0)
                self.assertNotEqual(run(['git', 'commit', '-m', 'test: synthetic unsafe sample']).returncode, 0)
            (root / 'sample.txt').write_text('safe sample\n')
            self.assertEqual(run(['git', 'add', 'sample.txt']).returncode, 0)
            self.assertEqual(run(['git', 'commit', '-m', 'test: synthetic safe sample']).returncode, 0)
            sha = run(['git', 'rev-parse', 'HEAD']).stdout.strip()
            record = f'refs/heads/sample {sha} refs/heads/sample ' + '0' * 40 + '\n'
            self.assertEqual(run(['bash', '.githooks/pre-push'], input=record).returncode, 0)
            github_env = {**env, 'GIT_COMMITTER_EMAIL': 'noreply@github.com', 'GIT_COMMITTER_NAME': 'GitHub'}
            github = subprocess.run(['git', 'commit-tree', run(['git', 'rev-parse', 'HEAD^{tree}']).stdout.strip(), '-p', sha, '-m', 'test: synthetic web committer'], cwd=root, env=github_env, capture_output=True, text=True)
            self.assertEqual(github.returncode, 0)
            accepted = f'refs/heads/sample {github.stdout.strip()} refs/heads/sample {sha}\n'
            self.assertEqual(run(['bash', '.githooks/pre-push'], input=accepted).returncode, 0)
            self.assertEqual(run(['python3', 'scripts/check-commit-policy.py', '--pr-range', sha + '..' + github.stdout.strip()]).returncode, 0)
            for bad_message in ['misc changes', 'test: synthetic trailer\n\nSigned-off-by: Example <synthetic@example.com>']:
                bad = run(['git', 'commit-tree', run(['git', 'rev-parse', 'HEAD^{tree}']).stdout.strip(), '-p', sha, '-m', bad_message])
                self.assertEqual(bad.returncode, 0)
                self.assertNotEqual(run(['python3', 'scripts/check-commit-policy.py', '--pr-range', sha + '..' + bad.stdout.strip()]).returncode, 0)

            rewind = f'refs/heads/main {sha} refs/heads/main {github.stdout.strip()}\n'
            self.assertNotEqual(run(['bash', '.githooks/pre-push'], input=rewind).returncode, 0)

            tree = run(['git', 'rev-parse', 'HEAD^{tree}']).stdout.strip()
            wrong_env = {**env, 'GIT_AUTHOR_EMAIL': 'synthetic@example.com', 'GIT_COMMITTER_EMAIL': 'noreply@github.com'}
            wrong = subprocess.run(['git', 'commit-tree', tree, '-p', sha, '-m', 'test: synthetic author rejection'], cwd=root, env=wrong_env, capture_output=True, text=True)
            self.assertEqual(wrong.returncode, 0)
            record = f'refs/heads/sample {wrong.stdout.strip()} refs/heads/sample {sha}\n'
            self.assertNotEqual(run(['bash', '.githooks/pre-push'], input=record).returncode, 0)
            deletion = f'refs/heads/main {"0" * 40} refs/heads/main {sha}\n'
            self.assertNotEqual(run(['bash', '.githooks/pre-push'], input=deletion).returncode, 0)

            # A new branch skips commits already published on a remote, but not its own unpublished ones.
            published = wrong.stdout.strip()
            new_branch = lambda tip: f'refs/heads/feature {tip} refs/heads/feature ' + '0' * 40 + '\n'
            self.assertNotEqual(run(['bash', '.githooks/pre-push'], input=new_branch(published)).returncode, 0)
            self.assertEqual(run(['git', 'update-ref', 'refs/remotes/origin/main', published]).returncode, 0)
            child = run(['git', 'commit-tree', tree, '-p', published, '-m', 'test: synthetic work on published base'])
            self.assertEqual(child.returncode, 0)
            self.assertEqual(run(['bash', '.githooks/pre-push'], input=new_branch(child.stdout.strip())).returncode, 0)
            unpublished = subprocess.run(['git', 'commit-tree', tree, '-p', child.stdout.strip(), '-m', 'test: synthetic unpublished rejection'], cwd=root, env=wrong_env, capture_output=True, text=True)
            self.assertEqual(unpublished.returncode, 0)
            self.assertNotEqual(run(['bash', '.githooks/pre-push'], input=new_branch(unpublished.stdout.strip())).returncode, 0)

            # A secret removed later in the same push must still fail the range scan.
            secret_blob = run(['git', 'hash-object', '-w', '--stdin'], input=synthetic_key()).stdout.strip()
            self.assertTrue(secret_blob)
            self.assertEqual(run(['git', 'read-tree', child.stdout.strip() + '^{tree}']).returncode, 0)
            self.assertEqual(run(['git', 'update-index', '--add', '--cacheinfo', '100644,' + secret_blob + ',temporary-secret.txt']).returncode, 0)
            secret_tree = run(['git', 'write-tree']).stdout.strip()
            secret_commit = subprocess.run(['git', 'commit-tree', secret_tree, '-p', child.stdout.strip(), '-m', 'test: synthetic secret introduction'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(secret_commit.returncode, 0)
            safe_tree = run(['git', 'rev-parse', child.stdout.strip() + '^{tree}']).stdout.strip()
            reverted = subprocess.run(['git', 'commit-tree', safe_tree, '-p', secret_commit.stdout.strip(), '-m', 'revert: remove synthetic secret'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(reverted.returncode, 0)
            reverted_sha = reverted.stdout.strip()
            secret_push = f'refs/heads/feature {reverted_sha} refs/heads/feature ' + '0' * 40 + '\n'
            secret_result = run(['bash', '.githooks/pre-push'], input=secret_push)
            self.assertNotEqual(secret_result.returncode, 0, secret_result.stdout + secret_result.stderr)
            self.assertIn('temporary-secret.txt', secret_result.stdout)

            # Local private identifiers committed and removed in one push are also checked.
            (root / 'security').mkdir(exist_ok=True)
            (root / 'security/.local-forbidden.txt').write_text('literal\tSyntheticPrivateOwner\n')
            owner_blob = run(['git', 'hash-object', '-w', '--stdin'], input='SyntheticPrivateOwner\n').stdout.strip()
            self.assertEqual(run(['git', 'read-tree', child.stdout.strip() + '^{tree}']).returncode, 0)
            self.assertEqual(run(['git', 'update-index', '--add', '--cacheinfo', '100644,' + owner_blob + ',temporary-owner.txt']).returncode, 0)
            owner_tree = run(['git', 'write-tree']).stdout.strip()
            owner_commit = subprocess.run(['git', 'commit-tree', owner_tree, '-p', child.stdout.strip(), '-m', 'test: synthetic identifier introduction'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(owner_commit.returncode, 0)
            owner_revert = subprocess.run(['git', 'commit-tree', safe_tree, '-p', owner_commit.stdout.strip(), '-m', 'revert: remove synthetic identifier'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(owner_revert.returncode, 0)
            owner_push = f'refs/heads/feature {owner_revert.stdout.strip()} refs/heads/feature ' + '0' * 40 + '\n'
            owner_revision = owner_revert.stdout.strip() + ' --not --remotes'
            owner_scan = run(['python3', 'scripts/check-private-identifiers.py', '--root', str(root), '--revision=' + owner_revision])
            self.assertEqual(owner_scan.returncode, 1, owner_scan.stdout + owner_scan.stderr)
            self.assertIn('ID-1', owner_scan.stdout)
            self.assertNotIn('SyntheticPrivateOwner', owner_scan.stdout + owner_scan.stderr)
            owner_result = run(['bash', '.githooks/pre-push'], input=owner_push)
            self.assertEqual(owner_result.returncode, 1, f'hook exit {owner_result.returncode}')
            self.assertNotEqual(owner_result.returncode, 0)
            self.assertNotIn('SyntheticPrivateOwner', owner_result.stdout + owner_result.stderr)

            # A forbidden path added and removed in the range is still rejected.
            config_blob = run(['git', 'hash-object', '-w', '--stdin'], input='synthetic config\n').stdout.strip()
            self.assertEqual(run(['git', 'read-tree', child.stdout.strip() + '^{tree}']).returncode, 0)
            self.assertEqual(run(['git', 'update-index', '--add', '--cacheinfo', '100644,' + config_blob + ',temporary/kubeconfig']).returncode, 0)
            config_tree = run(['git', 'write-tree']).stdout.strip()
            config_commit = subprocess.run(['git', 'commit-tree', config_tree, '-p', child.stdout.strip(), '-m', 'test: synthetic forbidden path'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(config_commit.returncode, 0)
            config_revert = subprocess.run(['git', 'commit-tree', safe_tree, '-p', config_commit.stdout.strip(), '-m', 'revert: remove synthetic path'], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(config_revert.returncode, 0)
            config_push = f'refs/heads/feature {config_revert.stdout.strip()} refs/heads/feature ' + '0' * 40 + '\n'
            config_result = run(['bash', '.githooks/pre-push'], input=config_push)
            self.assertNotEqual(config_result.returncode, 0)
            self.assertIn('sensitive-path-or-symlink', config_result.stdout)
            self.assertIn('temporary/kubeconfig', config_result.stdout)


if __name__ == '__main__':
    unittest.main()
