// Rebuild into a temporary directory and compare it with the committed build in
// src/ozagia/console_web/. Fails when the committed files are stale or edited.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = fileURLToPath(new URL('..', import.meta.url));
const committed = fileURLToPath(new URL('../../src/ozagia/console_web', import.meta.url));
const fresh = mkdtempSync(join(tmpdir(), 'ozagia-web-build-'));

function files(root) {
  const out = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else out.push(relative(root, path));
    }
  };
  walk(root);
  return out.sort();
}

try {
  execFileSync(join(web, 'node_modules/.bin/vite'), ['build', '--outDir', fresh, '--emptyOutDir', '--logLevel', 'warn'], {
    cwd: web,
    stdio: 'inherit',
  });
  const expected = files(fresh);
  const actual = files(committed);
  const problems = [];
  for (const name of new Set([...expected, ...actual])) {
    if (!expected.includes(name)) problems.push(`extra committed file: ${name}`);
    else if (!actual.includes(name)) problems.push(`missing committed file: ${name}`);
    else if (!readFileSync(join(fresh, name)).equals(readFileSync(join(committed, name)))) {
      problems.push(`differs from a fresh build: ${name}`);
    }
  }
  if (problems.length) {
    console.error(problems.join('\n'));
    console.error('Run `npm --prefix web run build` and commit src/ozagia/console_web/.');
    process.exit(1);
  }
  console.log(`committed build matches a fresh build (${actual.length} files)`);
} finally {
  rmSync(fresh, { recursive: true, force: true });
}
