// Fails when a repository Markdown file links to a missing local file or contains a malformed link target.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, normalize } from 'node:path';

const args = process.argv.slice(2);
const staged = args.includes('--staged');
// Staged mode checks every indexed document, so deleting or renaming a link target is caught too.
const listed = staged
  ? execFileSync('git', ['ls-files', '--cached', '-z'], { encoding: 'utf8' })
  : execFileSync('git', ['ls-files', '--cached', '--others', '--exclude-standard', '-z'], { encoding: 'utf8' });
const files = listed.split('\0').filter(file => file.endsWith('.md'));
const read = file => staged ? execFileSync('git', ['show', `:${file}`], { encoding: 'utf8' }) : readFileSync(file, 'utf8');
// A staged commit must link to files that are in the index, not merely present in the working tree.
const indexed = () => {
  const entries = execFileSync('git', ['ls-files', '--cached', '-z'], { encoding: 'utf8' }).split('\0').filter(Boolean);
  const paths = new Set(entries);
  for (const entry of entries) for (let dir = dirname(entry); dir !== '.'; dir = dirname(dir)) paths.add(dir);
  return path => paths.has(path);
};

export function linkProblems(text, file, exists = existsSync) {
  const problems = [];
  const blank = code => code.replace(/[^\n]/g, ' ');
  // Fenced blocks and inline code spans are code, not links; blank them while keeping line numbers.
  const body = text.replace(/^(```|~~~)[\s\S]*?^\1/gm, blank).replace(/(`+)[^`\n][\s\S]*?\1/g, blank);
  const pattern = /\[[^\]\n]*\]\(([^)\n]*)\)/g;
  for (const [index, line] of body.split('\n').entries()) {
    for (const match of line.matchAll(pattern)) {
      const target = match[1].trim().replace(/\s+"[^"]*"$/, '');
      if (!target) { problems.push([file, index + 1, 'empty link target']); continue; }
      if (/\s/.test(target)) { problems.push([file, index + 1, 'link target contains whitespace']); continue; }
      if (/^(https?:|mailto:|#)/i.test(target)) continue;
      if (/^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
      const path = decodeURIComponent(target.split('#')[0].split('?')[0]);
      if (path.startsWith('/')) { problems.push([file, index + 1, 'absolute local link']); continue; }
      const resolved = normalize(join(dirname(file), path)).replace(/\/+$/, '');
      if (resolved.startsWith('..')) { problems.push([file, index + 1, 'link leaves the repository']); continue; }
      if (!exists(resolved)) problems.push([file, index + 1, `missing link target ${resolved}`]);
    }
  }
  return problems;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const exists = staged ? indexed() : existsSync;
  const problems = files.flatMap(file => linkProblems(read(file), file, exists));
  for (const [file, line, reason] of problems) console.error(`doc-link: ${file}:${line}: ${reason}`);
  if (problems.length) process.exit(1);
  console.log(`Documentation links checked (${files.length} files).`);
}
