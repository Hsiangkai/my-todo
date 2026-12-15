# Contributing

Thanks for helping improve my-todo!

## Setup

Requirements: Python 3.10+.

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
export TODO_DB=/tmp/my-todo-demo.db          # keep your real tasks out of development
.venv/bin/todo import examples/sample-tasks.json
.venv/bin/todo list --tree
.venv/bin/todo web                            # http://127.0.0.1:8000/todo/
.venv/bin/pytest -q
```

## Making changes

- **Write tests first.** Add or extend a test in `tests/` that fails, then implement. Keep logic in
  the modules (`tasks.py`, `history.py`, `stats.py`, ...) and keep `cli.py`, the TUIs and the web
  views thin.
- **One logical change per commit.** Keep refactors separate from features and fixes. Explain the
  why in the commit body.
- **Update the README** when you change features, commands, settings or the API.
- **Check UI changes in a browser** at desktop and phone widths, in light and dark mode, using demo
  data (`examples/sample-tasks.json` with `TODO_DB` pointing at a scratch database).
- **No personal data.** Tests, fixtures, examples, screenshots and docs must not contain real names,
  emails, domains, paths or tasks. Use placeholders such as `example.com`. Personal settings belong
  in `~/.config/my-todo/config.env`, outside the repository. `scripts/check_personal.sh` scans for
  strings listed in your own git-ignored `.personal-patterns`.

## Pull requests

Run `pytest -q` before opening a pull request, describe what changed and why, and include
screenshots for UI changes.
