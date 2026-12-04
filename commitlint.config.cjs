// Enforces the commit format defined in .claude/CLAUDE.md -> "Git Commit Rules".
// Wired into git via .husky/commit-msg (runs on every `git commit`).
module.exports = {
  extends: ['@commitlint/config-conventional'],
  rules: {
    // Only the types documented in CLAUDE.md are allowed -- keep docs and
    // enforcement from drifting apart.
    'type-enum': [2, 'always', ['fix', 'feat', 'refactor', 'chore', 'docs', 'test']],
    // Chris Beams' 50/72 rule: subject <=50 chars, body wrapped at 72.
    'header-max-length': [2, 'always', 50],
    'body-max-line-length': [2, 'always', 72],
    'body-leading-blank': [2, 'always'],
  },
};
