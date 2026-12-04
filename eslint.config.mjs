// Advisory size/complexity gate only -- NOT a general style linter.
// Deliberately excludes @typescript-eslint's own rule set to avoid flooding
// the existing codebase with unrelated warnings; the parser is used only so
// ESLint can read TS/TSX syntax (generics, interfaces, JSX) without erroring.
// react-hooks is registered (rules off) purely so existing
// `eslint-disable ... react-hooks/exhaustive-deps` comments resolve instead
// of erroring with "rule definition not found".
import tsParser from '@typescript-eslint/parser';
import reactHooks from 'eslint-plugin-react-hooks';

const SIZE_THRESHOLD = 500;
const COMPLEXITY_THRESHOLD = 15;

export default [
  {
    files: ['design/**/*.{ts,tsx}'],
    // Keep this gate narrowly scoped to size/complexity -- don't also flag
    // unrelated eslint-disable comments that happen to target rules this
    // minimal config doesn't enable.
    linterOptions: { reportUnusedDisableDirectives: 'off' },
    plugins: { 'react-hooks': reactHooks },
    languageOptions: {
      parser: tsParser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    rules: {
      'max-lines': ['warn', { max: SIZE_THRESHOLD, skipBlankLines: true, skipComments: true }],
      complexity: ['warn', COMPLEXITY_THRESHOLD],
    },
  },
];
