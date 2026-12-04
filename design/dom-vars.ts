export function setCssVars(target: HTMLElement | null | undefined, vars: Record<string, string | number | null | undefined>) {
  if (!target) return;
  const decl = target["style"] as CSSStyleDeclaration;
  Object.entries(vars).forEach(([key, value]) => {
    if (value == null) decl.removeProperty(key);
    else decl.setProperty(key, String(value));
  });
}
