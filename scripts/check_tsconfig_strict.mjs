/**
 * Advisory report: runs `tsc -p tsconfig.strict.json --noEmit` and prints
 * whatever it finds. Never fails (always exits 0) -- read the output.
 *
 * tsconfig.strict.json's `include` allowlist (noImplicitAny/strictNullChecks/
 * noImplicitReturns) isn't wired into typecheck or CI, so a file could sit in
 * that list failing all three flags with nothing ever surfacing it -- which is
 * exactly what happened to 5 files for an unknown period until a 2026-10-06
 * TODO sweep found and fixed all 10 errors by hand (devlogs/DEVLOG-2026-10.md).
 * This script is that TODO's own Maintenance plan: turn the one-off manual
 * `npx tsc -p tsconfig.strict.json --noEmit` check into a standing part of
 * `npm run lint:size` so the allowlist can't silently go stale again.
 */
import { spawnSync } from "node:child_process";

const tscBin = process.platform === "win32" ? "tsc.cmd" : "tsc";
const result = spawnSync(tscBin, ["-p", "tsconfig.strict.json", "--noEmit"], {
  cwd: process.cwd(),
  encoding: "utf8",
  shell: false,
});

const output = (result.stdout || "") + (result.stderr || "");
const errorLines = output.split(/\r?\n/).filter((line) => /: error TS\d+:/.test(line));

if (errorLines.length === 0) {
  console.log("OK: every file in tsconfig.strict.json's include list passes noImplicitAny/strictNullChecks/noImplicitReturns.");
} else {
  console.log(`${errorLines.length} strict-mode error(s) in tsconfig.strict.json's include list (advisory, not proof -- read each before trusting the allowlist again):`);
  for (const line of errorLines) console.log(`  ${line}`);
}

process.exitCode = 0;
