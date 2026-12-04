/**
 * CSS layer concat: design/css/*.css → web/styles.css
 *
 * Layer order is intentional — do NOT reorder.
 * Each layer file is standalone; no cascade dependency across layers
 * (except reset variables which must come first).
 */
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import path from "node:path";
import { layers } from "./css-layers.mjs";
import { pointerOnlyHover } from "./hover-gate.mjs";

const root = process.cwd();

const chunks = await Promise.all(
  layers.map((f) => readFile(path.join(root, f), "utf8"))
);

const combined = pointerOnlyHover(chunks.join("\n"));

await mkdir(path.join(root, "web"), { recursive: true });
await writeFile(path.join(root, "web", "styles.css"), combined, "utf8");

const kb = (Buffer.byteLength(combined) / 1024).toFixed(1);
console.log(`Built web/styles.css from ${layers.length} layers (${kb} KB)`);
