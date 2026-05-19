"""
Smart Git Commit Helper
Analyzes staged changes and suggests a conventional commit message.
No API required — fully rule-based.
"""
import subprocess
import sys
import re
import os
import tempfile
from pathlib import Path

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.prompt import Prompt
except ImportError:
    print("Run: pip install rich")
    sys.exit(1)

console = Console()

FILE_TYPE_RULES = [
    (r"(test_|_test)\.(py|js|ts)$|\.spec\.(js|ts)$", "test"),
    (r"(README|CHANGELOG|CONTRIBUTING|LICENSE|\.md|\.rst)$", "docs"),
    (r"(requirements.*\.txt|setup\.py|pyproject\.toml|package\.json|Pipfile|poetry\.lock)$", "build"),
    (r"(\.github/|Makefile|Dockerfile|docker-compose|\.yml$|\.yaml$|\.env\.example)", "ci"),
    (r"(\.css$|\.scss$|\.less$|\.html$|templates/)", "style"),
]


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
    from collections import Counter
    most_common = Counter(dirs).most_common(1)[0][0]
    return most_common if most_common else None


def diff_stats(diff):
    lines_added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
    lines_removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    return lines_added, lines_removed


def generate_message(files, diff):
    if not files:
        return None, None

    commit_type = detect_type(files)
    scope = detect_scope(files)
    added = sum(1 for s, _ in files if s == "A")
    modified = sum(1 for s, _ in files if s == "M")
    deleted = sum(1 for s, _ in files if s == "D")
    lines_added, lines_removed = diff_stats(diff)

    if len(files) == 1:
        status, path = files[0]
        name = Path(path).stem
        if status == "A":
            subject = f"add {name}"
        elif status == "D":
            subject = f"remove {name}"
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
        subject = ", ".join(parts)

    scope_str = f"({scope})" if scope else ""
    header = f"{commit_type}{scope_str}: {subject}"

    paths_str = ", ".join(p for _, p in files[:5])
    if len(files) > 5:
        paths_str += f" ... and {len(files) - 5} more"
    body = f"Files: {paths_str}\nChanges: +{lines_added} -{lines_removed} lines"

    return header, body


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


def main():
    files = get_staged_files()
    diff = get_diff()

    if not files:
        console.print("[yellow]No staged changes found. Run: git add <files>[/yellow]")
        sys.exit(0)

    header, body = generate_message(files, diff)

    console.print(Panel(
        f"[bold green]{header}[/bold green]\n\n[dim]{body}[/dim]",
        title="[bold]Suggested Commit Message[/bold]",
        expand=False,
    ))

    console.print("\n[bold cyan]Options:[/bold cyan]")
    console.print("  [1] Use this message and commit")
    console.print("  [2] Edit in $EDITOR then commit")
    console.print("  [3] Cancel")

    choice = Prompt.ask("\nChoice", choices=["1", "2", "3"], default="1")

    if choice == "1":
        msg = f"{header}\n\n{body}"
        _, code = run(["git", "commit", "-m", msg])
        if code == 0:
            console.print("[green]Committed successfully![/green]")
        else:
            console.print("[red]Commit failed. Check git output above.[/red]")
    elif choice == "2":
        edited = open_editor(f"{header}\n\n{body}")
        if not edited:
            console.print("[red]Empty message, aborting.[/red]")
            sys.exit(1)
        _, code = run(["git", "commit", "-m", edited])
        if code == 0:
            console.print("[green]Committed successfully![/green]")
        else:
            console.print("[red]Commit failed.[/red]")
    else:
        console.print("[dim]Cancelled.[/dim]")


if __name__ == "__main__":
    main()
