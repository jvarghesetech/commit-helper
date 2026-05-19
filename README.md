# Smart Git Commit Helper

Analyzes your staged changes and suggests a conventional commit message. No API, no internet — fully local and rule-based.

## Setup

```bash
pip install -r requirements.txt

# Install as a global command
pip install .
```

## Usage

### Generate a commit message
```bash
git add myfile.py
commithelp
```

The tool will:
1. Show a diff summary (files changed, lines added/removed)
2. Detect the commit type automatically
3. Suggest a scope from the directory or branch name
4. Detect breaking changes from the diff
5. Auto-detect ticket numbers from the branch (e.g. `feature/JIRA-123` → `Refs: JIRA-123`)
6. Let you use, edit, or override the message

### View all commit types
```bash
commithelp types
```

### View commit history
```bash
commithelp history
```
Shows the last 10 messages you committed with this tool.

### Configure settings
```bash
commithelp config emoji true       # toggle emojis on/off
commithelp config breaking_prompt true
commithelp config              # show current config
```

## Commit Types Detected

| Type | Emoji | Detected when |
|------|-------|--------------|
| `feat` | ✨ | New files added |
| `fix` | 🐛 | Single file modified |
| `docs` | 📝 | README, .md, .rst files |
| `style` | 💄 | CSS, SCSS, HTML, templates |
| `refactor` | ♻️ | Migrations, schema, SQL |
| `test` | ✅ | test_ files, tests/ folder |
| `build` | 📦 | requirements, package.json, pyproject.toml |
| `ci` | 👷 | .github/, Dockerfile, .yml config |

## Conventional Commit Format

```
type(scope)!: subject

body

footer
```

The `!` is added automatically when breaking changes are detected.

## Options During Prompt

- **[1]** Use the suggested message as-is
- **[2]** Open in `$EDITOR` to edit before committing
- **[3]** Pick a different commit type from the list
- **[4]** Cancel
