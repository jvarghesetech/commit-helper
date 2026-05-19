# Smart Git Commit Helper

Analyzes staged git changes and generates conventional commit messages. Detects type, scope, breaking changes, WIP markers, and ticket numbers — all locally, no API needed.

## Setup

```bash
pip install -r requirements.txt
pip install .   # global command
```

## Usage

### Generate a commit message
```bash
git add myfile.py
commithelp
```

### Flags
```bash
commithelp --dry-run              # preview without committing
commithelp --yes                  # skip prompt, commit immediately
commithelp --amend                # amend the last commit
commithelp --preview              # show colored diff before committing
commithelp --type fix             # override detected type
commithelp --scope auth           # override detected scope
```

### Subcommands

```bash
commithelp types          # list all conventional commit types
commithelp history        # view last 15 commits made with this tool
commithelp stats          # commit frequency, type breakdown, busiest day
commithelp lint           # lint the last commit message (scored 0-100)
commithelp lint "feat: add thing"  # lint a specific message
commithelp undo           # undo last commit, keep changes staged
commithelp stash          # stash with an auto-generated message
commithelp config         # show config
commithelp config emoji false     # toggle emojis off
```

## What it detects automatically

| Signal | Action |
|--------|--------|
| test_ files, tests/ folder | → `test` type |
| README, .md files | → `docs` type |
| Dockerfile, .yml, .github/ | → `ci` type |
| requirements.txt, package.json | → `build` type |
| cache/memo/batch patterns in diff | → `perf` type |
| bug/fix/error keywords in diff | → `fix` type |
| BREAKING CHANGE in diff | → adds `!` to header |
| TODO/FIXME/HACK in diff | → WIP warning |
| feature/JIRA-123 branch | → `Refs: JIRA-123` footer |
| feature/auth-login branch | → `auth` scope |
| Multiple type signals | → split commit warning |
| Subject > 72 chars | → length warning |

## Commit Format

```
type(scope)!: subject

body

Refs: TICKET-123
```

## Interactive Options

| Key | Action |
|-----|--------|
| 1 | Use suggested message |
| 2 | Edit in $EDITOR |
| 3 | Pick a different type |
| 4 | Copy to clipboard |
| 5 | Cancel |
