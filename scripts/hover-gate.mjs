/**
 * Limit every `:hover` selector of the built stylesheet to devices that can point (`@media (hover: hover)`).
 * A touch screen keeps the hover state of whatever was tapped last, so hover looks and hover-only controls leaked into the
 * app. Done once at build time, so no stylesheet has to remember it. A rule's other selectors stay as they are.
 */
import postcss from "postcss";

const POINTING = /\(\s*(?:any-)?(?:hover\s*:|pointer\s*:\s*fine)/;
const isHover = (selector) => selector.includes(":hover") && !/:not\([^)]*:hover/.test(selector);

function alreadyGated(rule) {
  for (let node = rule.parent; node && node.type !== "root"; node = node.parent) {
    if (node.type !== "atrule") continue;
    if (/keyframes$/.test(node.name) || (node.name === "media" && POINTING.test(node.params))) return true;
  }
  return false;
}

export function pointerOnlyHover(css) {
  const root = postcss.parse(css);
  const rules = [];
  root.walkRules((rule) => { if (rule.selectors.some(isHover) && !alreadyGated(rule)) rules.push(rule); });
  for (const rule of rules) {
    const hover = rule.selectors.filter(isHover);
    const rest = rule.selectors.filter((s) => !isHover(s));
    const media = postcss.atRule({ name: "media", params: "(hover: hover)" });
    media.append(rule.clone({ selectors: hover }));
    rule.after(media);                 // same place in the cascade
    if (rest.length) rule.selectors = rest; else rule.remove();
  }
  return root.toString();
}
