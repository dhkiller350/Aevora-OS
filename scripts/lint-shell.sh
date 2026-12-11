#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Keep the lint inventory repository-wide without traversing generated or
# dependency directories. Git's tracked executable mode is the source of truth
# in a checkout; copied archives use executable bits and shebangs instead.
shell_files=()
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  while IFS= read -r -d '' record; do
    metadata="${record%%$'\t'*}"
    path="${record#*$'\t'}"
    mode="${metadata%% *}"

    [[ "$mode" == 1007* && -f "$path" ]] || continue

    shebang="$(head -n 1 -- "$path" || true)"
    if [[ "$shebang" =~ (^|[[:space:]])([^[:space:]]*/)?(sh|bash|dash|ksh|zsh|ash)([[:space:]]|$) ]]; then
      shell_files+=("$path")
    fi
  done < <(git ls-files --stage -z)
else
  while IFS= read -r -d '' path; do
    shebang="$(head -n 1 -- "$path" || true)"
    if [[ "$shebang" =~ (^|[[:space:]])([^[:space:]]*/)?(sh|bash|dash|ksh|zsh|ash)([[:space:]]|$) ]]; then
      shell_files+=("${path#"$ROOT"/}")
    fi
  done < <(
    find "$ROOT" \
      \( -name .git -o -name .local -o -name .cache -o -name .agents \
        -o -name .conversation -o -name .config -o -name node_modules \) -prune -o \
      -type f -perm /111 -print0
  )
fi

if ((${#shell_files[@]} == 0)); then
  printf '[shellcheck] No executable shell entrypoints found.\n'
  exit 0
fi

printf '[shellcheck] Checking %d executable shell entrypoint(s).\n' "${#shell_files[@]}"
shellcheck -x -- "${shell_files[@]}"