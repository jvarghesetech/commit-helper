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
from datetime import datetime
from pathlib import Path
from collections import Counter, defaultdict

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.prompt import Prompt
    from rich.syntax import Syntax
    from rich import box
except ImportError:
    print("Run: pip install rich")
    sys.exit(1)

console = Console()
CONFIG_FILE = Path.home() / ".commithelp.json"
HISTORY_FILE = Path.home() / ".commithelp_history.json"

# ── Rules ─────────────────────────────────────────────────────────────────────

FILE_TYPE_RULES = [
    (r"(test_|_test)\.(py|js|ts)$|\.spec\.(js|ts)$|tests?/", "test"),
    (r"(README|CHANGELOG|CONTRIBUTING|LICENSE|\.md|\.rst)(\.|$)", "docs"),
    (r"(requirements.*\.txt|setup\.py|pyproject\.toml|package\.json|Pipfile|poetry\.lock|go\.mod)$", "build"),
    (r"(\.github/|Makefile|Dockerfile|docker-compose|\.yml$|\.yaml$|\.env\.example|\.circleci)", "ci"),
    (r"(\.css$|\.scss$|\.less$|\.html$|templates/|static/)", "style"),
    (r"(migration|migrate|schema|\.sql$)", "refactor"),
]

PERF_PATTERNS = [r"cache", r"memo", r"O\(n", r"lru_cache", r"batch", r"index", r"lazy"]
FIX_PATTERNS  = [r"\bfix\b", r"\bbug\b", r"\berror\b", r"\bcrash\b", r"\bissue\b", r"\bpatch\b"]
WIP_PATTERNS  = [r"\bTODO\b", r"\bFIXME\b", r"\bHACK\b", r"\bXXX\b", r"\.\.\."]

TYPE_EMOJIS = {
    "feat": "✨", "fix": "🐛", "docs": "📝", "style": "💄",
    "refactor": "♻️", "test": "✅", "build": "📦", "ci": "👷",
    "chore": "🔧", "perf": "⚡",
}

TYPE_DESCRIPTIONS = {
    "feat": "New feature", "fix": "Bug fix", "docs": "Documentation",
    "style": "Formatting / style", "refactor": "Code restructure",
    "test": "Tests", "build": "Build / dependencies", "ci": "CI / config",
    "chore": "Maintenance", "perf": "Performance improvement",
}

MAX_SUBJECT_LEN = 72

# ── Config ────────────────────────────────────────────────────────────────────

def load_config():
    defaults = {"emoji": True, "breaking_prompt": True, "scope_suggest": True}
    if not CONFIG_FILE.exists():
        return defaults
    with open(CONFIG_FILE) as f:
        return {**defaults, **json.load(f)}


def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


# ── History ───────────────────────────────────────────────────────────────────

def load_history():
    if not HISTORY_FILE.exists():
        return []
    with open(HISTORY_FILE) as f:
        return json.load(f)


def save_to_history(message, commit_type):
    history = load_history()
    history.insert(0, {
        "message": message,
        "type": commit_type,
        "date": datetime.now().isoformat()[:10],
        "dow": datetime.now().strftime("%A"),
    })
    history = history[:100]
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
    out, _ = run(["git", "log", "--oneline", f"-{n}"])
    return out.splitlines()


def get_branch():
    out, _ = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    return out


def get_repo_name():
    out, _ = run(["git", "rev-parse", "--show-toplevel"])
    return Path(out).name if out else ""


def get_last_commit_message():
    out, _ = run(["git", "log", "-1", "--format=%B"])
    return out.strip()


# ── Analysis ──────────────────────────────────────────────────────────────────

def detect_type(files, diff=""):
    paths = [p for _, p in files]
    for path in paths:
        for pattern, commit_type in FILE_TYPE_RULES:
            if re.search(pattern, path, re.IGNORECASE):
                return commit_type
    # perf detection
    if any(re.search(p, diff, re.IGNORECASE) for p in PERF_PATTERNS):
        return "perf"
    # fix detection from diff content
    if any(re.search(p, diff, re.IGNORECASE) for p in FIX_PATTERNS):
        return "fix"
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
    return Counter(dirs).most_common(1)[0][0] or None


def diff_stats(diff):
    added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    return added, removed


def detect_breaking_change(diff):
    patterns = [r"BREAKING[_\s]CHANGE", r"drop\s+column", r"rename.*table", r"remove.*api"]
    return any(re.search(p, diff, re.IGNORECASE) for p in patterns)


def detect_wip(diff):
    return any(re.search(p, diff) for p in WIP_PATTERNS)


def detect_multi_type(files, diff):
    types_found = set()
    paths = [p for _, p in files]
    for path in paths:
        for pattern, commit_type in FILE_TYPE_RULES:
            if re.search(pattern, path, re.IGNORECASE):
                types_found.add(commit_type)
    if any(re.search(p, diff, re.IGNORECASE) for p in PERF_PATTERNS):
        types_found.add("perf")
    return types_found if len(types_found) > 1 else set()


def suggest_scope_from_branch():
    branch = get_branch()
    parts = re.split(r"[/_\-]", branch)
    skip = {"main", "master", "dev", "develop", "feature", "fix", "hotfix", "release", "chore"}
    for part in parts:
        if part.lower() not in skip and len(part) > 2:
            return part
    return None


def generate_message(files, diff, override_type=None, override_scope=None):
    if not files:
        return None, None, None, None

    cfg = load_config()
    commit_type = override_type or detect_type(files, diff)
    scope = override_scope or detect_scope(files)
    if not scope and cfg.get("scope_suggest", True):
        scope = suggest_scope_from_branch()

    added   = sum(1 for s, _ in files if s == "A")
    modified= sum(1 for s, _ in files if s == "M")
    deleted = sum(1 for s, _ in files if s == "D")
    renamed = sum(1 for s, _ in files if s == "R")
    lines_added, lines_removed = diff_stats(diff)
    is_breaking = detect_breaking_change(diff)

    if len(files) == 1:
        status, path = files[0]
        name = Path(path).stem
        subject = {"A": f"add {name}", "D": f"remove {name}", "R": f"rename {name}"}.get(status, f"update {name}")
    else:
        parts = []
        if added:    parts.append(f"add {added} file{'s' if added > 1 else ''}")
        if modified: parts.append(f"update {modified} file{'s' if modified > 1 else ''}")
        if deleted:  parts.append(f"remove {deleted} file{'s' if deleted > 1 else ''}")
        if renamed:  parts.append(f"rename {renamed} file{'s' if renamed > 1 else ''}")
        subject = ", ".join(parts)

    scope_str    = f"({scope})" if scope else ""
    breaking_str = "!" if is_breaking else ""
    header = f"{commit_type}{scope_str}{breaking_str}: {subject}"

    paths_str = ", ".join(p for _, p in files[:5])
    if len(files) > 5:
        paths_str += f" ... and {len(files) - 5} more"
    body = f"Files: {paths_str}\nChanges: +{lines_added} -{lines_removed} lines"
    if is_breaking:
        body += "\n\nBREAKING CHANGE: review carefully before merging"

    footer = None
    ticket = re.search(r"([A-Z]+-\d+|#\d+)", get_branch())
    if ticket:
        footer = f"Refs: {ticket.group(1)}"

    return header, body, footer, commit_type


# ── Lint ──────────────────────────────────────────────────────────────────────

def lint_message(msg):
    lines = msg.strip().splitlines()
    header = lines[0] if lines else ""
    issues = []
    score = 100

    pattern = r"^(feat|fix|docs|style|refactor|test|build|ci|chore|perf)(\(.+\))?(!)?: .+"
    if not re.match(pattern, header):
        issues.append(("[red]✗[/red]", "Header doesn't follow conventional commit format"))
        score -= 30
    else:
        issues.append(("[green]✓[/green]", "Conventional commit format"))

    if len(header) > MAX_SUBJECT_LEN:
        issues.append(("[yellow]⚠[/yellow]", f"Subject too long ({len(header)} chars, max {MAX_SUBJECT_LEN})"))
        score -= 15
    else:
        issues.append(("[green]✓[/green]", f"Subject length OK ({len(header)} chars)"))

    subject_part = header.split(": ", 1)[-1] if ": " in header else ""
    if subject_part and subject_part[0].isupper():
        issues.append(("[yellow]⚠[/yellow]", "Subject should start lowercase"))
        score -= 10
    else:
        issues.append(("[green]✓[/green]", "Subject case OK"))

    if header.endswith("."):
        issues.append(("[yellow]⚠[/yellow]", "Subject should not end with a period"))
        score -= 5
    else:
        issues.append(("[green]✓[/green]", "No trailing period"))

    if len(lines) > 1 and lines[1].strip():
        issues.append(("[yellow]⚠[/yellow]", "Blank line missing between header and body"))
        score -= 10
    elif len(lines) > 2:
        issues.append(("[green]✓[/green]", "Has body"))

    color = "green" if score >= 80 else "yellow" if score >= 60 else "red"
    table = Table(title=f"Commit Lint — Score: [{color}]{score}/100[/{color}]", box=box.ROUNDED)
    table.add_column("", width=4)
    table.add_column("Check")
    for icon, text in issues:
        table.add_row(icon, text)
    console.print(table)
    return score


# ── Stats ─────────────────────────────────────────────────────────────────────

def show_stats():
    history = load_history()
    if not history:
        console.print("[yellow]No history yet. Make some commits first.[/yellow]")
        return

    type_counts = Counter(h.get("type", "unknown") for h in history)
    dow_counts  = Counter(h.get("dow", "") for h in history)
    by_date     = Counter(h["date"] for h in history)
    total = len(history)
    dates = sorted(by_date.keys())
    weeks = max((len(dates)) / 7, 1)

    table = Table(title="Your Commit Stats", box=box.ROUNDED, header_style="bold cyan")
    table.add_column("Metric", width=25)
    table.add_column("Value", width=20)
    table.add_row("Total commits tracked", str(total))
    table.add_row("Avg per week", f"{total / weeks:.1f}")
    table.add_row("Most active day", dow_counts.most_common(1)[0][0] if dow_counts else "N/A")
    table.add_row("Most used type", type_counts.most_common(1)[0][0] if type_counts else "N/A")
    console.print(table)

    type_table = Table(title="Commits by Type", box=box.ROUNDED, header_style="bold magenta")
    type_table.add_column("Type", width=14)
    type_table.add_column("Count", justify="right", width=8)
    type_table.add_column("Bar", width=25)
    for t, count in type_counts.most_common():
        emoji = TYPE_EMOJIS.get(t, "")
        bar = f"[cyan]{'█' * count}[/cyan]"
        type_table.add_row(f"{emoji} {t}", str(count), bar)
    console.print(type_table)


# ── Display ───────────────────────────────────────────────────────────────────

def show_diff_summary(files, diff):
    added    = sum(1 for s, _ in files if s == "A")
    modified = sum(1 for s, _ in files if s == "M")
    deleted  = sum(1 for s, _ in files if s == "D")
    la, lr   = diff_stats(diff)
    table = Table(box=box.SIMPLE, show_header=False)
    table.add_column("", width=20)
    table.add_column("", width=20)
    if added:    table.add_row("New files:",     f"[green]{added}[/green]")
    if modified: table.add_row("Modified:",      f"[yellow]{modified}[/yellow]")
    if deleted:  table.add_row("Deleted:",       f"[red]{deleted}[/red]")
    table.add_row("Lines added:",   f"[green]+{la}[/green]")
    table.add_row("Lines removed:", f"[red]-{lr}[/red]")
    console.print(table)


def show_diff_preview(diff, max_lines=30):
    lines = diff.splitlines()[:max_lines]
    preview = "\n".join(lines)
    if len(diff.splitlines()) > max_lines:
        preview += f"\n[dim]... {len(diff.splitlines()) - max_lines} more lines[/dim]"
    syntax = Syntax(preview, "diff", theme="monokai", line_numbers=False)
    console.print(Panel(syntax, title="Diff Preview", expand=False))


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
    table.add_column("Type", width=10)
    table.add_column("Message")
    for i, h in enumerate(history[:15], 1):
        emoji = TYPE_EMOJIS.get(h.get("type", ""), "")
        table.add_row(str(i), h["date"], f"{emoji} {h.get('type','')}", h["message"])
    console.print(table)


def show_recent_log():
    commits = get_recent_commits(5)
    if commits:
        console.print("\n[dim]Recent commits:[/dim]")
        for c in commits:
            console.print(f"  [dim]{c}[/dim]")


def copy_to_clipboard(text):
    try:
        subprocess.run(["pbcopy"], input=text.encode(), check=True)
        console.print("[green]Copied to clipboard![/green]")
    except FileNotFoundError:
        try:
            subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode(), check=True)
            console.print("[green]Copied to clipboard![/green]")
        except FileNotFoundError:
            console.print("[yellow]Clipboard not available on this system.[/yellow]")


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


def do_commit(message, commit_type, amend=False):
    cmd = ["git", "commit"]
    if amend:
        cmd.append("--amend")
    cmd += ["-m", message]
    _, code = run(cmd)
    if code == 0:
        save_to_history(message.splitlines()[0], commit_type)
        action = "Amended" if amend else "Committed"
        console.print(f"[green]{action} successfully![/green]")
        show_recent_log()
    else:
        console.print("[red]Commit failed.[/red]")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    args = sys.argv[1:]

    # ── Subcommands ──────────────────────────────────────────────────────────

    if args and args[0] == "history":
        show_history()
        return

    if args and args[0] == "stats":
        show_stats()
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

    if args and args[0] == "lint":
        msg = args[1] if len(args) > 1 else get_last_commit_message()
        if not msg:
            console.print("[red]No commit message found.[/red]")
            return
        console.print(f"[dim]Linting: {msg.splitlines()[0]}[/dim]\n")
        lint_message(msg)
        return

    if args and args[0] == "undo":
        console.print("[yellow]Undo last commit? Changes will stay staged. (y/n)[/yellow]", end=" ")
        if input().strip().lower() == "y":
            _, code = run(["git", "reset", "HEAD~1"])
            if code == 0:
                console.print("[green]Last commit undone. Changes are staged.[/green]")
            else:
                console.print("[red]Nothing to undo.[/red]")
        return

    if args and args[0] == "stash":
        files = get_staged_files()
        diff = get_diff()
        header, _, _, _ = generate_message(files, diff)
        stash_msg = f"WIP: {header}" if header else "WIP: stash"
        _, code = run(["git", "stash", "push", "-m", stash_msg])
        if code == 0:
            console.print(f"[green]Stashed:[/green] {stash_msg}")
        else:
            console.print("[red]Stash failed.[/red]")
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
                title="Current Config", expand=False,
            ))
        return

    # ── Parse flags ───────────────────────────────────────────────────────────

    dry_run        = "--dry-run" in args
    auto_yes       = "--yes" in args
    amend          = "--amend" in args
    show_preview   = "--preview" in args
    override_type  = None
    override_scope = None

    i = 0
    while i < len(args):
        if args[i] == "--type" and i + 1 < len(args):
            override_type = args[i + 1]; i += 2
        elif args[i] == "--scope" and i + 1 < len(args):
            override_scope = args[i + 1]; i += 2
        else:
            i += 1

    # ── Core flow ─────────────────────────────────────────────────────────────

    files = get_staged_files()
    diff  = get_diff()

    if not files and not amend:
        console.print("[yellow]No staged changes. Run: git add <files>[/yellow]")
        unstaged = get_unstaged_files()
        if unstaged:
            console.print("\n[dim]Unstaged files:[/dim]")
            for f in unstaged[:5]:
                console.print(f"  [dim]{f}[/dim]")
        sys.exit(0)

    console.print(f"\n[bold cyan]Staged Changes[/bold cyan]  [dim](branch: {get_branch()} | repo: {get_repo_name()})[/dim]")
    if files:
        show_diff_summary(files, diff)

    # Warnings
    multi = detect_multi_type(files, diff)
    if multi:
        console.print(f"[yellow]⚠ Multiple types detected: {', '.join(multi)} — consider splitting this commit[/yellow]")

    if detect_wip(diff):
        console.print("[yellow]⚠ WIP markers found (TODO/FIXME/HACK) — are you sure this is ready?[/yellow]")

    if show_preview and diff:
        show_diff_preview(diff)

    header, body, footer, commit_type = generate_message(files, diff, override_type, override_scope)

    if len(header) > MAX_SUBJECT_LEN:
        console.print(f"[yellow]⚠ Subject is {len(header)} chars (max {MAX_SUBJECT_LEN})[/yellow]")

    cfg   = load_config()
    emoji = TYPE_EMOJIS.get(commit_type, "") if cfg.get("emoji", True) else ""
    full_msg = header
    if body:   full_msg += f"\n\n{body}"
    if footer: full_msg += f"\n\n{footer}"

    display = f"[bold green]{emoji} {header}[/bold green]"
    if body:   display += f"\n\n[dim]{body}[/dim]"
    if footer: display += f"\n\n[dim]{footer}[/dim]"
    if amend:  display += "\n\n[yellow](will amend last commit)[/yellow]"

    console.print(Panel(display, title="[bold]Suggested Commit[/bold]", expand=False))

    if dry_run:
        console.print("[dim]--dry-run: not committing.[/dim]")
        return

    if auto_yes:
        do_commit(full_msg, commit_type, amend)
        return

    console.print("\n[bold cyan]Options:[/bold cyan]")
    console.print("  [1] Use this message")
    console.print("  [2] Edit in $EDITOR")
    console.print("  [3] Pick a different type")
    console.print("  [4] Copy to clipboard")
    console.print("  [5] Cancel")

    choice = Prompt.ask("Choice", choices=["1", "2", "3", "4", "5"], default="1")

    if choice == "1":
        do_commit(full_msg, commit_type, amend)

    elif choice == "2":
        edited = open_editor(full_msg)
        if not edited:
            console.print("[red]Empty message, aborting.[/red]")
            sys.exit(1)
        do_commit(edited, commit_type, amend)

    elif choice == "3":
        new_type = show_type_picker()
        if new_type:
            scope = override_scope or detect_scope(files)
            scope_str = f"({scope})" if scope else ""
            subject = header.split(": ", 1)[1] if ": " in header else header
            new_header = f"{new_type}{scope_str}: {subject}"
            new_msg = new_header
            if body:   new_msg += f"\n\n{body}"
            if footer: new_msg += f"\n\n{footer}"
            console.print(f"\n[green]New message:[/green] {new_msg.splitlines()[0]}")
            if Prompt.ask("Commit?", choices=["y", "n"], default="y") == "y":
                do_commit(new_msg, new_type, amend)

    elif choice == "4":
        copy_to_clipboard(full_msg)

    else:
        console.print("[dim]Cancelled.[/dim]")


if __name__ == "__main__":
    main()
