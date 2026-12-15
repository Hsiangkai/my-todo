#!/bin/sh
# Scan tracked files (and, given a revision range, outgoing commits) for personal strings
# before publishing. Patterns come from the git-ignored file .personal-patterns, one
# extended regex per line (e.g. your name, email, domain, home path, service labels, ports),
# so the list itself is never published.
#
#   scripts/check_personal.sh                 # tracked files only
#   scripts/check_personal.sh origin/main..   # also commit messages, authors and diffs
set -eu
cd "$(git rev-parse --show-toplevel)"
patterns=.personal-patterns
if [ ! -s "$patterns" ]; then
    echo "No $patterns file: add one regex per line (it is git-ignored)." >&2
    exit 2
fi
status=0
if git grep -n -I -i -E -f "$patterns" -- . ':!.personal-patterns'; then
    echo "^ personal strings in tracked files" >&2
    status=1
fi
if [ $# -gt 0 ]; then
    if git log --format='%an <%ae> %cn <%ce>%n%B' -p "$1" | grep -n -i -E -f "$patterns"; then
        echo "^ personal strings in commits $1" >&2
        status=1
    fi
fi
[ $status -eq 0 ] && echo "No personal strings found."
exit $status
