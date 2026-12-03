#!/bin/sh
# A wayfinder map's frontier: its open children with no open blocker and no
# assignee, in map order. Reads GitHub's native sub-issues and dependencies
# through `gh api`, so any gh version works.
# Usage: frontier.sh [map] [--all]   (--all also lists blocked and claimed children)
set -eu
map="" all=""
for a in "$@"; do
  case $a in
    --all) all=1 ;;
    *) map=${a#\#} ;;
  esac
done
if [ -z "$map" ]; then
  maps=$(gh issue list --label wayfinder:map --state open --json number --jq '.[].number')
  count=$(printf '%s\n' "$maps" | grep -c . || true)
  if [ "$count" = 0 ]; then
    echo "frontier: no open wayfinder:map issues"
    exit 0
  fi
  if [ "$count" != 1 ]; then
    echo "frontier: $count open wayfinder:map issues; name one: just frontier <map>" >&2
    exit 1
  fi
  map=$maps
fi
tab=$(printf '\t')
others=""
rows=$(gh api --paginate "repos/{owner}/{repo}/issues/$map/sub_issues?per_page=100" --jq '
  .[] | select(.state == "open")
  | [.number,
     ([.labels[].name | select(startswith("wayfinder:")) | ltrimstr("wayfinder:")] | first // "-"),
     .issue_dependencies_summary.blocked_by,
     ([.assignees[].login] | join(",") | if . == "" then "-" else . end),
     .title]
  | @tsv')
while IFS=$tab read -r num type blocked who title; do
  [ -n "$num" ] || continue
  line=$(printf '#%-4s %-10s %s' "$num" "$type" "$title")
  if [ "$blocked" = 0 ] && [ "$who" = - ]; then
    echo "$line"
  elif [ -n "$all" ]; then
    why=""
    if [ "$blocked" != 0 ]; then
      by=$(gh api "repos/{owner}/{repo}/issues/$num/dependencies/blocked_by" \
        --jq '[.[] | select(.state == "open") | "#\(.number)"] | join(" ")')
      why="blocked by $by"
    fi
    [ "$who" = - ] || why="${why:+$why; }claimed by $who"
    others="$others$line  ($why)
"
  fi
done <<ROWS
$rows
ROWS
if [ -n "$others" ]; then
  printf '\nNot takeable:\n%s' "$others"
fi
