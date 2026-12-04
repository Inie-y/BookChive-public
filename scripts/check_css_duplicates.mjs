/**
 * Advisory report: class selectors defined in 2+ design/ CSS layer files.
 *
 * Never fails (always exits 0) — read the output. Companion to
 * lint:size:ts / lint:size:py (see .claude/CLAUDE.md Anti-Spaghetti Rule 1).
 *
 * This exists because of a real bug found 2026-08-19: .adm-op-card--danger
 * was defined in admin.css, then redefined later in the same file with a
 * different value that silently canceled the first — whichever definition
 * scripts/build-css.mjs concatenates last wins, for any property both
 * definitions set. 9 more instances of the same pattern were found across
 * design/screens/**, all fixed the same day (see devlogs/DEVLOG-2026-08.md).
 *
 * Deliberately does NOT try to auto-classify findings as "safe" vs "real
 * bug" — an early version of this script did (shared-layer-file vs
 * screen-file heuristic) and it would have misclassified the already-known
 * .op-item leftover-duplicate as benign, because a grouped selector can be
 * either a legitimate shared trait OR an accidental leftover from a split
 * that was never cleaned up, and telling those apart requires reading the
 * actual properties, not just counting files. Each finding below is
 * annotated with how many classes it's grouped with at that occurrence
 * (comma-separated selector list) as a hint, not a verdict — "grouped"
 * often means shared trait, "solo x2" often means two full, possibly-
 * conflicting definitions, but read both before assuming either.
 *
 * Related review note (not checked by this script): a NEW screen rule that
 * sets only prose typography -- `font-size: var(--font-sm|xs|compact)` +
 * `color: var(--ink|--ink-soft|--ink-faint)` (+ optional line-height) on a
 * paragraph/description/caption/empty-state element -- is a duplicate of the
 * `.p` / `.p--soft` / `.p--faint` / `.p--sm` / `.p--compact` primitive
 * (design/css/1-primitives.css). Put those classes on the element and keep
 * only the real deltas in screen CSS. UI-control sizing (buttons, chips,
 * inputs, menu items, TOC rows) is NOT prose and stays ad-hoc. Reference:
 * design/DESIGN-primitives.md "Body / prose text"; the screen-by-screen
 * migration finished 2026-10-01 (devlogs/DEVLOG-2026-10.md).
 */
import { readFile } from "node:fs/promises";
import path from "node:path";
import { layers } from "./css-layers.mjs";

const root = process.cwd();

// Matches a top-level class selector starting a rule or a comma-separated
// selector list entry: ".name {" or ".name," at the start of a line.
const SELECTOR_RE = /^\.([a-zA-Z0-9_-]+)[ \t]*[,{]/;

async function scanFile(relPath) {
  const text = await readFile(path.join(root, relPath), "utf8");
  const lines = text.split("\n");
  // className -> [{ line, groupSize }] (groupSize = size of the comma-group
  // this occurrence belongs to; 1 = solo rule, not grouped with anything)
  const definitions = new Map();

  let i = 0;
  while (i < lines.length) {
    const m = lines[i].match(SELECTOR_RE);
    if (!m) {
      i++;
      continue;
    }
    const group = [{ name: m[1], line: i + 1 }];
    let j = i;
    while (lines[j].trimEnd().endsWith(",")) {
      j++;
      const m2 = lines[j].match(SELECTOR_RE);
      if (!m2) break;
      group.push({ name: m2[1], line: j + 1 });
    }
    for (const entry of group) {
      if (!definitions.has(entry.name)) definitions.set(entry.name, []);
      definitions.get(entry.name).push({ line: entry.line, groupSize: group.length });
    }
    i = j + 1;
  }
  return definitions;
}

async function main() {
  const perFile = new Map();
  for (const relPath of layers) {
    perFile.set(relPath, await scanFile(relPath));
  }

  const byClass = new Map(); // className -> [{ file, line, groupSize }]
  for (const [relPath, definitions] of perFile) {
    for (const [className, occurrences] of definitions) {
      if (!byClass.has(className)) byClass.set(className, []);
      for (const occ of occurrences) {
        byClass.get(className).push({ file: relPath, ...occ });
      }
    }
  }

  const findings = [];
  for (const [className, occurrences] of byClass) {
    const files = new Set(occurrences.map((o) => o.file));
    if (files.size < 2) continue; // dup within one file's own comma-group isn't cross-file
    findings.push({ className, occurrences });
  }
  findings.sort((a, b) => a.className.localeCompare(b.className));

  if (findings.length === 0) {
    console.log("OK: no class is defined in 2+ design/ CSS files.");
    return 0;
  }

  console.log(`${findings.length} class(es) defined in 2+ files. Read the actual properties before assuming either is dead or safe:\n`);
  for (const { className, occurrences } of findings) {
    const parts = occurrences.map((o) =>
      `${o.file}:${o.line}${o.groupSize > 1 ? ` (grouped x${o.groupSize})` : " (solo)"}`
    );
    console.log(`  .${className}`);
    for (const p of parts) console.log(`      ${p}`);
  }
  console.log(
    "\nHint: \"grouped\" at a shared-layer file (design/css/*.css) + \"solo\" at a screen file is " +
    "usually the intentional shared-trait pattern (base properties + per-screen extension, no " +
    "overlapping properties). \"solo\" at 2+ files, or \"grouped\" reappearing after a file split, is " +
    "worth reading closely -- that shape is exactly how the 2026-08-19 .adm-op-card--danger bug happened."
  );
  return 0;
}

process.exitCode = await main();
