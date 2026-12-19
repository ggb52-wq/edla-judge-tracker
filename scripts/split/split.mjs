import { createRequire } from 'node:module';
const require = createRequire('/opt/node-tools/node_modules/');
const acorn = require('acorn'); const escope = require('eslint-scope');
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
const [,, srcPath, rangesPath, outDir, forcePath] = process.argv;
const SRC = readFileSync(srcPath, 'utf8');
const ast = acorn.parse(SRC, { ecmaVersion: 'latest', sourceType: 'script', ranges: true, locations: true });
const sm = escope.analyze(ast, { ecmaVersion: 2022, sourceType: 'script' });
const iife = ast.body[0].expression.callee; const stmts = iife.body.body; const iscope = sm.acquire(iife);
const RANGES = JSON.parse(readFileSync(rangesPath, 'utf8'));
const FORCE = forcePath ? JSON.parse(readFileSync(forcePath, 'utf8')) : {};
const modOfLine = (l) => { let m = null; for (const [s, n] of RANGES) if (l >= s) m = n; return m; };
const stmtOf = (pos) => { let lo = 0, hi = stmts.length - 1; while (lo <= hi) { const mid = (lo + hi) >> 1; const s = stmts[mid]; if (pos < s.start) hi = mid - 1; else if (pos >= s.end) lo = mid + 1; else return mid; } return -1; };
const stmtMod = stmts.map((s) => modOfLine(s.loc.start.line));
const varStmt = {};
for (const v of iscope.variables) { if (!v.defs.length) continue; varStmt[v.name] = stmtOf(v.defs[0].name.start); }
for (const [name, mod] of Object.entries(FORCE)) { if (!(name in varStmt)) throw new Error('no ' + name); stmtMod[varStmt[name]] = mod; }
// implicit globals
const gw = sm.globalScope.through.filter((r) => r.isWrite()).map((r) => r.identifier.name); if (gw.length) console.error('IMPLICIT GLOBAL WRITES', gw);
const imports = {}; const exportsOf = {}; const problems = [];
for (const v of iscope.variables) {
  if (!v.defs.length) continue; const dm = stmtMod[varStmt[v.name]];
  for (const r of v.references) {
    const si = stmtOf(r.identifier.start); if (si < 0) continue; const um = stmtMod[si];
    if (um === dm) continue;
    ((imports[um] ||= {})[dm] ||= new Set()).add(v.name); (exportsOf[dm] ||= new Set()).add(v.name);
    if (r.isWrite()) problems.push('write ' + v.name + ' ' + dm + '<-' + um);
    let s = r.from; while (s && s.type !== 'function') s = s.upper;
    const kind = v.defs[0].type;
    if (s === iscope && kind !== 'FunctionName' && !(um !== 'shared' && dm === 'shared')) problems.push('eval ' + v.name + ' ' + dm + '<-' + um + ' L' + r.identifier.loc.start.line);
  }
}
if (imports.shared) problems.push('shared imports ' + JSON.stringify(Object.fromEntries(Object.entries(imports.shared).map(([k, s]) => [k, [...s]]))));
console.error(problems.join('\n'));
// text of each statement with its leading comments: from end of previous stmt (next line) to its end
const lines = SRC.split('\n');
const lineStart = []; { let p = 0; for (const l of lines) { lineStart.push(p); p += l.length + 1; } }
const pieces = {};
let prevEndLine = iife.body.loc.start.line; // line of '(() => {'
stmts.forEach((s, i) => {
  const from = prevEndLine + 1; const to = s.loc.end.line; prevEndLine = to;
  const txt = lines.slice(from - 1, to).map((l) => l.startsWith('  ') ? l.slice(2) : l).join('\n');
  (pieces[stmtMod[i]] ||= []).push(txt);
});
mkdirSync(outDir, { recursive: true });
const ORDER = JSON.parse(readFileSync(rangesPath, 'utf8')).map((r) => r[1]).filter((m, i, a) => a.indexOf(m) === i);
for (const [mod, arr] of Object.entries(pieces)) {
  const imp = Object.entries(imports[mod] || {}).sort((a, b) => ORDER.indexOf(a[0]) - ORDER.indexOf(b[0]))
    .map(([d, s]) => `import { ${[...s].sort().join(', ')} } from './${d}.js';`).join('\n');
  const ex = exportsOf[mod] ? `\nexport { ${[...exportsOf[mod]].sort().join(', ')} };\n` : '\n';
  writeFileSync(`${outDir}/${mod}.js`, (imp ? imp + '\n' : '') + arr.join('\n').replace(/^\n+/, '') + '\n' + ex);
}
console.error('modules', Object.keys(pieces).join(' '));
