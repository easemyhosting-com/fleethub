import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { linkProblems } from './check-doc-links.mjs';

const present = new Set(['docs/ROADMAP.md', 'README.md', 'docs/verification/run.md']);
const exists = path => present.has(path);
const check = (text, file = 'docs/README.md') => linkProblems(text, file, exists).map(problem => problem[2]);

test('accepts existing relative links, anchors and external URLs', () => {
  assert.deepEqual(check('[a](ROADMAP.md) [b](../README.md#start) [c](#local) [d](https://example.com/x) [e](mailto:user@example.com)'), []);
  assert.deepEqual(check('[run](run.md "title")', 'docs/verification/index.md'), []);
});

test('rejects missing targets, whitespace, absolute paths and escapes', () => {
  assert.deepEqual(check('[a](missing.md)'), ['missing link target docs/missing.md']);
  assert.deepEqual(check('[a](https://example.com/this public repository)'), ['link target contains whitespace']);
  assert.deepEqual(check('[a](/path/to/project/file.md)'), ['absolute local link']);
  assert.deepEqual(check('[a](../../outside.md)'), ['link leaves the repository']);
  assert.deepEqual(check('[a]()'), ['empty link target']);
});

test('ignores links inside fenced code blocks', () => {
  assert.deepEqual(check('```md\n[a](missing.md)\n```\n'), []);
});

test('staged mode resolves against indexed paths only', () => {
  const indexed = new Set(['docs/ROADMAP.md', 'docs']);
  assert.deepEqual(linkProblems('[a](ROADMAP.md) [b](untracked.md)', 'docs/README.md', path => indexed.has(path)).map(problem => problem[2]), ['missing link target docs/untracked.md']);
});

test('accepts links to tracked directories with a trailing slash', () => {
  const indexed = new Set(['docs/verification', 'docs/verification/run.md']);
  assert.deepEqual(linkProblems('[v](verification/)', 'docs/README.md', path => indexed.has(path)), []);
});

test('ignores links inside inline code spans', () => {
  assert.deepEqual(check('Write `[sample](missing.md)` to link a page.'), []);
  assert.deepEqual(check('``[a](missing.md)`` and [b](missing.md)'), ['missing link target docs/missing.md']);
});
