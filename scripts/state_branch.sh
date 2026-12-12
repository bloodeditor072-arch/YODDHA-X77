#!/usr/bin/env bash
set -euo pipefail

action="${1:?usage: state_branch.sh load|save}"
state_directory="${STATE_DIRECTORY:-.state}"
state_branch="${STATE_BRANCH:-yoddha-state}"
workspace="${GITHUB_WORKSPACE:-$PWD}"
origin_url="$(git -C "$workspace" remote get-url origin)"

case "$action" in
  load)
    set +e
    git ls-remote --exit-code --heads "$origin_url" "refs/heads/$state_branch" >/dev/null
    branch_status=$?
    set -e
    if [[ "$branch_status" -eq 0 ]]; then
      if [[ -d "$state_directory" ]]; then
        rmdir "$state_directory"
      fi
      git clone --depth 1 --branch "$state_branch" "$origin_url" "$state_directory"
    elif [[ "$branch_status" -eq 2 ]]; then
      mkdir -p "$state_directory"
      git -C "$state_directory" init --initial-branch="$state_branch"
      git -C "$state_directory" config user.name "github-actions[bot]"
      git -C "$state_directory" config user.email "41898282+github-actions[bot]@users.noreply.github.com"
      printf '[]\n' > "$state_directory/history.json"
      printf '{}\n' > "$state_directory/uploads.json"
      git -C "$state_directory" add history.json uploads.json
      git -C "$state_directory" commit -m "Initialize production state"
      git -C "$state_directory" remote add origin "$origin_url"
      git -C "$state_directory" push --set-upstream origin "$state_branch"
    else
      echo "Unable to check whether the persistent state branch exists (git exit $branch_status)." >&2
      exit "$branch_status"
    fi
    ;;
  save)
    git -C "$state_directory" add history.json uploads.json
    if git -C "$state_directory" diff --cached --quiet; then
      exit 0
    fi
    git -C "$state_directory" config user.name "github-actions[bot]"
    git -C "$state_directory" config user.email "41898282+github-actions[bot]@users.noreply.github.com"
    git -C "$state_directory" commit -m "Persist automated production state"
    for delay in 1 2 4; do
      if git -C "$state_directory" push origin "HEAD:$state_branch"; then
        exit 0
      fi
      sleep "$delay"
    done
    echo "Unable to persist production state after three push attempts." >&2
    exit 1
    ;;
  *)
    echo "Unknown state action: $action (expected load or save)" >&2
    exit 2
    ;;
esac
