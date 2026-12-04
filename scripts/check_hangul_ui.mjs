/**
 * Advisory report: Hangul (Korean) literals in UI-string positions.
 *
 * Never fails (always exits 0) -- read the output. Companion to
 * lint:size / lint:css:dup (see .claude/CLAUDE.md Anti-Spaghetti Rule 1).
 *
 * Context: BookChive's UI went English-only (2026-09-09/10 -- "UI language
 * migration", DEVLOG-2026-09.md). Library *content* (book titles, authors,
 * tags, highlights, crawled body text) stays Korean; only chrome is
 * English. Nothing enforced that, so this flags NEW Korean that lands in a
 * component string or an API error/label response, where it would render
 * as untranslated UI.
 *
 * Scope:
 *   design/**\/*.tsx      -- any non-comment line with a Hangul syllable
 *   server/api/*.py       -- non-comment, non-docstring lines with Hangul
 *
 * NOT scanned: comments and Python docstrings (the "don't retroactively
 * translate Korean comments" rule), .test files, and every path in
 * ALLOW below -- the known-intentional data-literal sites. A hit that is
 * really content (e.g. a Korean default string that is stored, not shown
 * as chrome) should be added to ALLOW with a one-line reason, not silenced
 * by weakening the scan.
 */
import { readFile } from "node:fs/promises";
import { glob } from "node:fs/promises";
import path from "node:path";

const root = process.cwd();
const HANGUL = /[가-힣]/;

// path-substring -> why it is allowed to contain Hangul in code
const ALLOW = [
  ["design/reader-utils.tsx", "body-block parser markers ([갤러리:] etc.) -- a stored data format"],
  ["design/components/LibraryCommon.tsx", "adult-marker-stripping regex over crawled titles"],
  ["design/components/LibrarySheets.tsx", "adult-marker-stripping regex over crawled titles"],
  ["design/components/BookDetailScreen.tsx", 'crawled tag-value checks: .includes("단편"), _categoryLabel'],
  ["design/screens/reader/article/ArticleHeader.tsx", "STATUS_TAGS Set -- compared against crawled Korean tag values"],
  ["design/screens/admin/components/StagedImport.tsx", 'split-point hint shows "(e.g. 1화)" -- a literal example of the number pattern the detector matches in Korean files'],
  ["server/api/import_files.py", "filename sanitizer keeps Hangul in uploaded filenames"],
  ["server/api/books.py", "adult-marker regex + [목차] output.txt storage token"],
];

function allowReason(rel) {
  const norm = rel.replace(/\\/g, "/");
  for (const [frag, why] of ALLOW) if (norm.includes(frag)) return why;
  return null;
}

async function collect(patterns) {
  const files = [];
  for (const p of patterns) {
    for await (const f of glob(p)) {
      const rel = path.relative(root, path.resolve(root, f)).replace(/\\/g, "/");
      if (/\.test\.[tj]sx?$/.test(rel)) continue;
      files.push(rel);
    }
  }
  return files.sort();
}

function scanTsx(text) {
  const hits = [];
  let inBlockComment = false;
  text.split("\n").forEach((line, i) => {
    let code = line;
    if (inBlockComment) {
      const end = code.indexOf("*/");
      if (end === -1) return;
      code = code.slice(end + 2);
      inBlockComment = false;
    }
    code = code.replace(/\/\*.*?\*\//g, "");
    const openBlock = code.indexOf("/*");
    if (openBlock !== -1) { inBlockComment = true; code = code.slice(0, openBlock); }
    const lineComment = code.indexOf("//");
    if (lineComment !== -1) code = code.slice(0, lineComment);
    if (HANGUL.test(code)) hits.push({ line: i + 1, text: line.trim() });
  });
  return hits;
}

function scanPy(text) {
  const hits = [];
  let inDoc = false;
  let docQuote = "";
  text.split("\n").forEach((line, i) => {
    // Rebuild the line as "code only": drop any spans inside triple-quoted
    // docstrings, then drop a trailing # comment.
    let rest = line;
    let code = "";
    while (rest.length) {
      if (inDoc) {
        const idx = rest.indexOf(docQuote);
        if (idx === -1) { rest = ""; break; }        // still inside the docstring
        rest = rest.slice(idx + 3);
        inDoc = false;
      } else {
        const m = rest.match(/("""|''')/);
        if (!m) { code += rest; rest = ""; break; }
        code += rest.slice(0, m.index);
        docQuote = m[1];
        rest = rest.slice(m.index + 3);
        inDoc = true;
      }
    }
    code = code.replace(/#.*/, "");                  // strip line comment
    if (HANGUL.test(code)) hits.push({ line: i + 1, text: line.trim() });
  });
  return hits;
}

async function main() {
  const tsxFiles = await collect(["design/**/*.tsx"]);
  const pyFiles = await collect(["server/api/*.py"]);

  const flagged = [];
  const allowedHits = [];

  for (const rel of tsxFiles) {
    const hits = scanTsx(await readFile(path.join(root, rel), "utf8"));
    if (!hits.length) continue;
    (allowReason(rel) ? allowedHits : flagged).push({ rel, hits, why: allowReason(rel) });
  }
  for (const rel of pyFiles) {
    const hits = scanPy(await readFile(path.join(root, rel), "utf8"));
    if (!hits.length) continue;
    (allowReason(rel) ? allowedHits : flagged).push({ rel, hits, why: allowReason(rel) });
  }

  if (!flagged.length) {
    console.log(`OK: no new Hangul UI literals in design/**/*.tsx or server/api/*.py.`);
    console.log(`(${allowedHits.length} allow-listed file(s) skipped -- known data-literal sites.)`);
    return 0;
  }

  console.log(`${flagged.length} file(s) with Hangul in a code (non-comment) position -- confirm each is`);
  console.log(`stored content, not UI chrome. If it is chrome, translate it; if it is content,`);
  console.log(`add the path to ALLOW in scripts/check_hangul_ui.mjs with a one-line reason.\n`);
  for (const { rel, hits } of flagged) {
    console.log(`  ${rel}`);
    for (const h of hits.slice(0, 8)) console.log(`      ${h.line}: ${h.text.slice(0, 100)}`);
    if (hits.length > 8) console.log(`      ... +${hits.length - 8} more`);
  }
  return 0;
}

process.exitCode = await main();
