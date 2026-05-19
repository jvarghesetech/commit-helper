"""
Smart Git Commit Helper
Analyzes staged changes and suggests a conventional commit message.
No API required — fully rule-based.
"""
import subprocess
import sys
import re
import os
import json
import tempfile
from pathlib import Path
from collections import Counter

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.prompt import Prompt
    from rich import box
except ImportError:
    print("Run: pip install rich")
    sys.exit(1)

console = Console()
CONFIG_FILE = Path.home() / ".commithelp.json"
HISTORY_FILE = Path.home() / ".commithelp_history.json"

# ── Commit type rules ─────────────────────────────────────────────────────────

FILE_TYPE_RULES = [
    (r"(test_|_test)\.(py|js|ts)$|\.spec\.(js|ts)$|tests?/", "test"),
    (r"(README|CHANGELOG|CONTRIBUTING|LICENSE|\.md|\.rst)(\.|$)", "docs"),
    (r"(requirements.*\.txt|setup\.py|pyproject\.toml|package\.json|Pipfile|poetry\.lock|go\.mod)$", "build"),
    (r"(\.github/|Makefile|Dockerfile|docker-compose|\.yml$|\.yaml$|\.env\.example|\.circleci)", "ci"),
    (r"(\.css$|\.scss$|\.less$|\.html$|templates/|static/)", "style"),
    (r"(migration|migrate|schema|\.sql$)", "refactor"),
]

TYPE_EMOJIS = {
    "feat":     "✨",
    "fix":      "🐛",
    "docs":     "📝",
    "style":    "💄",
    "refactor": "♻️",
    "test":     "✅",
    "build":    "📦",
    "ci":       "👷",
    "chore":    "🔧",
    "perf":     "⚡",
}

TYPE_DESCRIPTIONS = {
    "feat":     "New feature",
    "fix":      "Bug fix",
    "docs":     "Documentation",
    "style":    "Formatting / style",
    "refactor": "Code restructure",
    "test":     "Tests",
    "build":    "Build / dependencies",
    "ci":       "CI / config",
    "chore":    "Maintenance",
    "perf":     "Performance improvement",
}

# ── Config ────────────────────────────────────────────────────────────────────

def load_config():
    if not CONFIG_FILE.exists():
        return {"emoji": True, "breaking_prompt": True, "scope_suggest": True}
    with open(CONFIG_FILE) as f:
        return json.load(f)


def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


# ── History ───────────────────────────────────────────────────────────────────

def load_history():
    if not HISTORY_FILE.exists():
        return []
    with open(HISTORY_FILE) as f:
        return json.load(f)


def save_to_history(message):
    history = load_history()
    history.insert(0, {"message": message, "date": __import__("datetime").datetime.now().isoformat()[:10]})
    history = history[:50]  # keep last 50
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2)


# ── Git helpers ───────────────────────────────────────────────────────────────

def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.stdout.strip(), result.returncode


def get_staged_files():
    out, code = run(["git", "diff", "--staged", "--name-status"])
    if code != 0:
        console.print("[red]Not inside a git repository.[/red]")
        sys.exit(1)
    files = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0][0]
        path = parts[-1]
        files.append((status, path))
    return files


def get_diff():
    out, _ = run(["git", "diff", "--staged"])
    return out


def get_unstaged_files():
    out, _ = run(["git", "diff", "--name-only"])
    return [l.strip() for l in out.splitlines() if l.strip()]


def get_recent_commits(n=5):
    out, _ = run(["git", "log", f"--oneline", f"-{n}"])
    return out.splitlines()


def get_branch():
    out, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    return out


def get_repo_name():
    out, _ = run(["git", "rev-parse", "--show-toplevel"])
    return Path(out).name if out else ""


# ── Analysis ──────────────────────────────────────────────────────────────────

def detect_type(files):
    paths = [p for _, p in files]
    for path in paths:
        for pattern, commit_type in FILE_TYPE_RULES:
            if re.search(pattern, path, re.IGNORECASE):
                return commit_type
    statuses = [s for s, _ in files]
    if all(s == "A" for s in statuses):
        return "feat"
    if all(s == "D" for s in statuses):
        return "refactor"
    return "fix" if len(files) == 1 else "feat"


def detect_scope(files):
    paths = [p for _, p in files]
    dirs = [Path(p).parent.name for p in paths if Path(p).parent.name not in (".", "")]
    if not dirs:
        return None
    most_common = Counter(dirs).most_common(1)[0][0]
    return most_common or None


def diff_stats(diff):
    lines_added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    lines_removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    return lines_added, lines_removed


def detect_breaking_change(diff):
    breaking_patterns = [
        r"BREAKING[_\s]CHANGE",
        r"def\s+\w+.*removed",
        r"drop\s+column",
        r"rename.*table",
        r"remove.*api",
    ]
    for pattern in breaking_patterns:
        if re.search(pattern, diff, re.IGNORECASE):
            return True
    return False


def suggest_scope_from_branch():
    branch = get_branch()
    # e.g. feature/auth-login -> auth
    parts = re.split(r"[/_\-]", branch)
    skip = {"main", "master", "dev", "develop", "feature", "fix", "hotfix", "release", "chore"}
    for part in parts:
        if part.lower() not in skip and len(part) > 2:
            return part
    return None


def generate_message(files, diff):
    if not files:
        return None, None, None

    cfg = load_config()
    commit_type = detect_type(files)
    scope = detect_scope(files)

    # Try branch-based scope if no dir scope
    if not scope and cfg.get("scope_suggest", True):
        scope = suggest_scope_from_branch()

    added = sum(1 for s, _ in files if s == "A")
    modified = sum(1 for s, _ in files if s == "M")
    deleted = sum(1 for s, _ in files if s == "D")
    renamed = sum(1 for s, _ in files if s == "R")
    lines_added, lines_removed = diff_stats(diff)
    is_breaking = detect_breaking_change(diff)

    if len(files) == 1:
        status, path = files[0]
        name = Path(path).stem
        if status == "A":
            subject = f"add {name}"
        elif status == "D":
            subject = f"remove {name}"
        elif status == "R":
            subject = f"rename {name}"
        else:
            subject = f"update {name}"
    else:
        parts = []
        if added:
            parts.append(f"add {added} file{'s' if added > 1 else ''}")
        if modified:
            parts.append(f"update {modified} file{'s' if modified > 1 else ''}")
        if deleted:
            parts.append(f"remove {deleted} file{'s' if deleted > 1 else ''}")
        if renamed:
            parts.append(f"rename {renamed} file{'s' if renamed > 1 else ''}")
        subject = ", ".join(parts)

    scope_str = f"({scope})" if scope else ""
    breaking_str = "!" if is_breaking else ""
    header = f"{commit_type}{scope_str}{breaking_str}: {subject}"

    paths_str = ", ".join(p for _, p in files[:5])
    if len(files) > 5:
        paths_str += f" ... and {len(files) - 5} more"
    body = f"Files: {paths_str}\nChanges: +{lines_added} -{lines_removed} lines"
    if is_breaking:
        body += "\n\nBREAKING CHANGE: review changes before merging"

    footer = None
    branch = get_branch()
    ticket = re.search(r"([A-Z]+-\d+|#\d+)", branch)
    if ticket:
        footer = f"Refs: {ticket.group(1)}"

    return header, body, footer


# ── Display ───────────────────────────────────────────────────────────────────

def show_diff_summary(files, diff):
    added = sum(1 for s, _ in files if s == "A")
    modified = sum(1 for s, _ in files if s == "M")
    deleted = sum(1 for s, _ in files if s == "D")
    lines_added, lines_removed = diff_stats(diff)

    table = Table(box=box.SIMPLE, show_header=False)
    table.add_column("", width=20)
    table.add_column("", width=20)
    if added:
        table.add_row("New files:", f"[green]{added}[/green]")
    if modified:
        table.add_row("Modified:", f"[yellow]{modified}[/yellow]")
    if deleted:
        table.add_row("Deleted:", f"[red]{deleted}[/red]")
    table.add_row("Lines added:", f"[green]+{lines_added}[/green]")
    table.add_row("Lines removed:", f"[red]-{lines_removed}[/red]")
    console.print(table)


def show_type_picker():
    console.print("\n[bold]Choose commit type:[/bold]")
    types = list(TYPE_DESCRIPTIONS.keys())
    for i, t in enumerate(types, 1):
        emoji = TYPE_EMOJIS.get(t, "")
        console.print(f"  [{i}] {emoji}  [cyan]{t}[/cyan] — {TYPE_DESCRIPTIONS[t]}")
    choice = Prompt.ask("Type number", default="")
    if choice.isdigit() and 1 <= int(choice) <= len(types):
        return types[int(choice) - 1]
    return None


def show_history():
    history = load_history()
    if not history:
        console.print("[yellow]No commit history yet.[/yellow]")
        return
    table = Table(title="Recent Commits", box=box.ROUNDED, header_style="bold cyan")
    table.add_column("#", width=4)
    table.add_column("Date", width=12)
    table.add_column("Message")
    for i, h in enumerate(history[:10], 1):
        table.add_row(str(i), h["date"], h["message"])
    console.print(table)


def show_recent_log():
    commits = get_recent_commits(5)
    if commits:
        console.print("\n[dim]Recent commits:[/dim]")
        for c in commits:
            console.print(f"  [dim]{c}[/dim]")


# ── Editor / commit ───────────────────────────────────────────────────────────

def open_editor(default_text):
    editor = os.environ.get("EDITOR", "nano")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write(default_text + "\n")
        tmp = f.name
    subprocess.run([editor, tmp])
    with open(tmp) as f:
        result = f.read().strip()
    os.unlink(tmp)
    return result


def do_commit(message):
    _, code = run(["git", "commit", "-m", message])
    if code == 0:
        save_to_history(message.splitlines()[0])
        console.print("[green]Committed successfully![/green]")
        show_recent_log()
    else:
        console.print("[red]Commit failed.[/red]")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    args = sys.argv[1:]

    if args and args[0] == "history":
        show_history()
        return

    if args and args[0] == "config":
        cfg = load_config()
        if len(args) == 3:
            key, val = args[1], args[2]
            cfg[key] = val.lower() in ("true", "1", "yes")
            save_config(cfg)
            console.print(f"[green]Config updated:[/green] {key} = {cfg[key]}")
        else:
            console.print(Panel(
                "\n".join(f"{k}: [cyan]{v}[/cyan]" for k, v in cfg.items()),
                title="Current Config", expand=False
            ))
        return

    if args and args[0] == "types":
        table = Table(title="Conventional Commit Types", box=box.ROUNDED, header_style="bold cyan")
        table.add_column("Type", width=12)
        table.add_column("Emoji", width=6)
        table.add_column("When to use")
        for t, desc in TYPE_DESCRIPTIONS.items():
            table.add_row(f"[cyan]{t}[/cyan]", TYPE_EMOJIS.get(t, ""), desc)
        console.print(table)
        return

    files = get_staged_files()
    diff = get_diff()
    cfg = load_config()

    if not files:
        console.print("[yellow]No staged changes. Run: git add <files>[/yellow]")
        unstaged = get_unstaged_files()
        if unstaged:
            console.print(f"\n[dim]Unstaged files:[/dim]")
            for f in unstaged[:5]:
                console.print(f"  [dim]{f}[/dim]")
        sys.exit(0)

    console.print(f"\n[bold cyan]Staged Changes[/bold cyan]  [dim](branch: {get_branch()})[/dim]")
    show_diff_summary(files, diff)

    header, body, footer = generate_message(files, diff)
    emoji = TYPE_EMOJIS.get(header.split(":")[0].split("(")[0].rstrip("!"), "")

    full_msg = header
    if body:
        full_msg += f"\n\n{body}"
    if footer:
        full_msg += f"\n\n{footer}"

    display = f"[bold green]{emoji} {header}[/bold green]"
    if body:
        display += f"\n\n[dim]{body}[/dim]"
    if footer:
        display += f"\n\n[dim]{footer}[/dim]"

    console.print(Panel(display, title="[bold]Suggested Commit[/bold]", expand=False))

    console.print("\n[bold cyan]Options:[/bold cyan]")
    console.print("  [1] Use this message")
    console.print("  [2] Edit in $EDITOR")
    console.print("  [3] Pick a different type")
    console.print("  [4] Cancel")

    choice = Prompt.ask("Choice", choices=["1", "2", "3", "4"], default="1")

    if choice == "1":
        do_commit(full_msg)

    elif choice == "2":
        edited = open_editor(full_msg)
        if not edited:
            console.print("[red]Empty message, aborting.[/red]")
            sys.exit(1)
        do_commit(edited)

    elif choice == "3":
        new_type = show_type_picker()
        if new_type:
            scope = detect_scope(files)
            scope_str = f"({scope})" if scope else ""
            subject = header.split(": ", 1)[1] if ": " in header else header
            new_header = f"{new_type}{scope_str}: {subject}"
            new_msg = new_header
            if body:
                new_msg += f"\n\n{body}"
            if footer:
                new_msg += f"\n\n{footer}"
            console.print(f"\n[green]New message:[/green] {new_msg.splitlines()[0]}")
            if Prompt.ask("Commit?", choices=["y", "n"], default="y") == "y":
                do_commit(new_msg)

    else:
        console.print("[dim]Cancelled.[/dim]")


if __name__ == "__main__":
    main()
