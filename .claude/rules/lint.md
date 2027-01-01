# Lint must pass

After any change to Python or Markdown files, and before saying it is done or
committing, both commands must report nothing:

```bash
flake8
git ls-files '*.md' | xargs npx markdownlint-cli2
```

- In every linter, ignore the maximum line length.
- Fix the code or the text. Do not silence a rule without saying why, in the
  linter's settings (`.flake8`, `.markdownlint-cli2.jsonc`) or beside the line.
- A linter that is not installed is downloaded only with the maintainer's OK,
  to a temporary folder, not into the system or the project.
