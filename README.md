# Smart Git Commit Helper

Analyzes your staged changes and suggests a conventional commit message. No API, no internet — fully local and rule-based.

## Setup

```bash
pip install -r requirements.txt
```

## Usage

```bash
# Stage your changes first
git add myfile.py

# Run the helper
python main.py
```

The tool will:
1. Detect commit type (`feat`, `fix`, `docs`, `test`, `build`, `ci`, `style`, `refactor`)
2. Detect scope from directory names
3. Suggest a conventional commit message
4. Let you use it as-is, edit it, or cancel

## Conventional Commit Format

```
type(scope): subject

body
```
