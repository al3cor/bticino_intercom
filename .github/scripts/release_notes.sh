#!/usr/bin/env bash
# Writes the release notes of tag $1 to stdout: its section of CHANGELOG.md
# (from "## <tag>" to the next "## "), or, when there is none, the commit
# subjects since the previous tag, so a release never ships with no notes.
set -euo pipefail
tag="$1"
if [[ -f CHANGELOG.md ]]; then
  section=$(awk -v t="## ${tag}" '
    index($0, t) == 1 && (length($0) == length(t) || substr($0, length(t) + 1, 1) == " ") { on = 1; next }
    on && /^## / { exit }
    on { print }
  ' CHANGELOG.md | sed -e '/./,$!d')
  if [[ -n "${section//[[:space:]]/}" ]]; then
    printf '%s\n' "$section"
    exit 0
  fi
fi
prev=$(git describe --tags --abbrev=0 "${tag}^" 2>/dev/null || true)
echo "Modifiche:"
echo
if [[ -n "$prev" ]]; then
  git log --no-merges --format='- %s' "${prev}..${tag}"
else
  git log --no-merges --format='- %s' "${tag}"
fi
