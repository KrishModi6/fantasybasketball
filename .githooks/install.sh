#!/bin/sh
# Turns the private-data check on for this clone and every worktree of it. It is copied, not linked, so it
# also covers branches that don't have this folder. Run it again after changing pre-commit.
set -e
here=$(cd "$(dirname "$0")" && pwd)
hooks=$(git rev-parse --path-format=absolute --git-common-dir)/hooks
if [ -e "$hooks/pre-commit" ] && ! grep -q "Stops a commit that would publish something private" "$hooks/pre-commit"; then
  echo "There is already a different pre-commit hook in $hooks; not replacing it." >&2
  exit 1
fi
if [ -n "$(git config core.hooksPath || true)" ]; then
  echo "Not on: core.hooksPath is set, so Git ignores $hooks. Add pre-commit to the folder it names." >&2
  exit 1
fi
mkdir -p "$hooks"
cp "$here/pre-commit" "$hooks/pre-commit"
chmod +x "$hooks/pre-commit"
echo "On: $hooks/pre-commit"
