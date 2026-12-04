import React from "react";

const DESKTOP_MIN_WIDTH_QUERY = "(min-width: 768px)";

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = React.useState(() => window.matchMedia(query).matches);
  React.useEffect(() => {
    const mq = window.matchMedia(query);
    const handler = (e: MediaQueryListEvent) => setMatches(e.matches);
    mq.addEventListener("change", handler);
    return () => mq.removeEventListener("change", handler);
  }, [query]);
  return matches;
}

export function useIsDesktop(): boolean {
  return useMediaQuery(DESKTOP_MIN_WIDTH_QUERY);
}

// Non-hook variant for one-time reads outside a component (e.g. a lazy
// useState initializer, where calling the useIsDesktop hook itself would
// violate rules-of-hooks). Not reactive to viewport changes -- callers that
// need to track resizing across the breakpoint must use useIsDesktop instead.
export function isMobileViewport(): boolean {
  return !window.matchMedia(DESKTOP_MIN_WIDTH_QUERY).matches;
}
