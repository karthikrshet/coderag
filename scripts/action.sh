#!/usr/bin/env bash
# The part of action.yml that compares, writes the summary, and keeps one comment on the pull request up to date.
set -euo pipefail

report="$RUNNER_TEMP/coderag-impact.md"
echo "report=$report" >> "$GITHUB_OUTPUT"

if [ -z "$BASE" ]; then
  # The usual checkout is the pull request merged into its base, with no history. One commit more shows the base.
  git fetch --quiet --deepen=1 origin 2>/dev/null || true
  if git rev-parse --quiet --verify 'HEAD^2' > /dev/null; then
    BASE='HEAD^1'
  elif [ -n "$BASE_SHA" ]; then
    git fetch --quiet --depth=1 origin "$BASE_SHA" 2>/dev/null || true
    BASE="$BASE_SHA"
  else
    BASE='HEAD^1'
  fi
fi

failed=0
options=(--base "$BASE" --format markdown --link "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/blob/$HEAD_SHA")
if [ "$FAIL" = "true" ]; then options+=(--fail-on-broken); fi
{ echo "<!-- coderag -->"; "$CODERAG" impact "${options[@]}"; } > "$report" || failed=$?
if [ "$failed" -gt 1 ]; then exit "$failed"; fi
cat "$report" >> "$GITHUB_STEP_SUMMARY"

if [ "$COMMENT" = "true" ] && [ -n "$PULL_REQUEST" ]; then
  comments="repos/$GITHUB_REPOSITORY/issues/$PULL_REQUEST/comments"
  old=$(gh api "$comments" --paginate --jq '.[] | select(.user.type == "Bot" and (.body | startswith("<!-- coderag -->"))) | .id' 2>/dev/null | head -n 1) || old=""
  if [ -n "$old" ]; then
    target=(--method PATCH "repos/$GITHUB_REPOSITORY/issues/comments/$old")
  else
    target=(--method POST "$comments")
  fi
  # Pull requests from forks get a token that cannot write. The summary of the run then has the result.
  gh api "${target[@]}" -F "body=@$report" > /dev/null 2>&1 || echo "::notice::No permission to comment. The result is in the summary of this run."
fi
exit "$failed"
