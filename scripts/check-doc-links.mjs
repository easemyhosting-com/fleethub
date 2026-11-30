// Fails when a repository Markdown file links to a missing local file or contains a malformed link target.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, normalize } from 'node:path';

const blank = code => code.replace(/[^\n]/g, ' ');

// Fenced blocks (up to three spaces of indentation, ``` or ~~~, closed by a fence at least as long) and inline
// code spans are code, not links. Blank them while keeping line numbers.
export function maskCode(text) {
  const lines = text.split('\n');
  let fence = null;
  for (const [index, line] of lines.entries()) {
    if (fence) {
      const close = /^ {0,3}(`+|~+)[ \t]*$/.exec(line);
      if (close && close[1][0] === fence[0] && close[1].length >= fence.length) fence = null;
      lines[index] = blank(line);
      continue;
    }
    const open = /^ {0,3}(`{3,}|~{3,})/.exec(line);
    if (open && !(open[1][0] === '`' && line.slice(open[0].length).includes('`'))) {
      fence = open[1];
      lines[index] = blank(line);
    }
  }
  return lines.join('\n').replace(/(`+)[^`\n][\s\S]*?\1/g, blank);
}

// Reads an inline link destination starting after "](": either <...> or a run with balanced, escapable parentheses.
// Returns the destination and whether the rest is a valid optional title followed by ")".
export function readDestination(line, start) {
  let position = start;
  while (line[position] === ' ' || line[position] === '\t') position++;
  let target = '';
  if (line[position] === '<') {
    const end = line.indexOf('>', position);
    if (end < 0) return { target: line.slice(position), valid: false };
    target = line.slice(position + 1, end);
    position = end + 1;
  } else {
    let depth = 0;
    for (; position < line.length; position++) {
      const character = line[position];
      if (character === '\\' && position + 1 < line.length) { target += line[++position]; continue; }
      if (character === ' ' || character === '\t') break;
      if (character === '(') depth++;
      if (character === ')') { if (depth === 0) break; depth--; }
      target += character;
    }
  }
  const rest = line.slice(position).trimStart();
  const valid = rest.startsWith(')') || /^("[^"]*"|'[^']*'|\([^)]*\))\s*\)/.test(rest);
  return { target, valid };
}

function destinations(line) {
  const found = [];
  for (const match of line.matchAll(/\[[^\]\n]*\]\(/g)) found.push(readDestination(line, match.index + match[0].length));
  // Reference definitions: [label]: destination "optional title"
  const reference = /^ {0,3}\[[^\]\n]+\]:[ \t]*(<[^>\n]*>|\S+)/.exec(line);
  if (reference) found.push({ target: reference[1].replace(/^<|>$/g, ''), valid: true });
  return found;
}

export function linkProblems(text, file, exists = existsSync) {
  const problems = [];
  for (const [index, line] of maskCode(text).split('\n').entries()) {
    for (const { target, valid } of destinations(line)) {
      const report = reason => problems.push([file, index + 1, reason]);
      if (!valid) { report('link target contains whitespace'); continue; }
      if (!target) { report('empty link target'); continue; }
      if (/^(https?:|mailto:|#)/i.test(target)) continue;
      if (/^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
      const path = decodeURIComponent(target.split('#')[0].split('?')[0]);
      if (path.startsWith('/')) { report('absolute local link'); continue; }
      const resolved = normalize(join(dirname(file), path)).replace(/\/+$/, '');
      if (resolved.startsWith('..')) { report('link leaves the repository'); continue; }
      if (!exists(resolved)) report(`missing link target ${resolved}`);
    }
  }
  return problems;
}

// import.meta.main avoids comparing an encoded module URL with a filesystem path, and keeps imports side-effect free.
if (import.meta.main) {
  const staged = process.argv.slice(2).includes('--staged');
  const git = args => execFileSync('git', args, { encoding: 'utf8' });
  // Staged mode checks every indexed document, so deleting or renaming a link target is caught too.
  const listed = staged ? git(['ls-files', '--cached', '-z']) : git(['ls-files', '--cached', '--others', '--exclude-standard', '-z']);
  const files = listed.split('\0').filter(file => file.endsWith('.md'));
  const read = file => staged ? git(['show', `:${file}`]) : readFileSync(file, 'utf8');
  let exists = existsSync;
  if (staged) {
    // A staged commit must link to files that are in the index, not merely present in the working tree.
    const entries = git(['ls-files', '--cached', '-z']).split('\0').filter(Boolean);
    const paths = new Set(entries);
    for (const entry of entries) for (let dir = dirname(entry); dir !== '.'; dir = dirname(dir)) paths.add(dir);
    exists = path => paths.has(path);
  }
  const problems = files.flatMap(file => linkProblems(read(file), file, exists));
  for (const [file, line, reason] of problems) console.error(`doc-link: ${file}:${line}: ${reason}`);
  if (problems.length) process.exit(1);
  console.log(`Documentation links checked (${files.length} files).`);
}
