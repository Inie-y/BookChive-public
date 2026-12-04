import React from 'react'
import ReactDOM from 'react-dom/client'
import { App, screenFromPath } from './app'
import { applyDisplayScale } from './data/displayScale'

class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (this.state.error) {
      return (
        <div className="error-boundary">
          <strong>App error</strong>
          <pre className="error-boundary__trace">
            {(this.state.error as Error).message}
          </pre>
          <button onClick={() => window.location.reload()}>Reload</button>
        </div>
      );
    }
    return this.props.children;
  }
}

applyDisplayScale()      // the saved "Display size", before the first paint
const path = window.location.pathname
// screenFromPath() is app.tsx's own single source of truth for path ->
// screen mapping (also used by its popstate handler and its own URL-
// canonicalization effect) -- this used to be a second, hand-maintained
// copy of the same if/else chain here, which had silently drifted out of
// sync (missing the /search branch entirely, so a page refresh on /search
// booted into the library screen while the URL bar still showed /search).
const initialScreen = screenFromPath(path)
ReactDOM.createRoot(document.getElementById('root')!).render(
  <ErrorBoundary>
    <React.Suspense fallback={null}>
      <App initialScreen={initialScreen} />
    </React.Suspense>
  </ErrorBoundary>
)
