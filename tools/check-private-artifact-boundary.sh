#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

private_root="artifacts/mainnet/market-making-wallets-1000"

# These checks operate on the ignore rules and Git tree/index metadata only.
# They deliberately never traverse, list, stat, hash, or read the private tree.
git check-ignore -q -- "$private_root/" || {
  echo "private wallet artifact root is not protected by .gitignore" >&2
  exit 1
}

if git cat-file -e "HEAD:$private_root" 2>/dev/null; then
  echo "private wallet artifact root is present in the committed Git tree" >&2
  exit 1
fi

if ! git diff --cached --quiet -- "$private_root" ":(glob)$private_root/**"; then
  echo "private wallet artifact content is staged" >&2
  exit 1
fi

echo "private wallet artifact boundary green"
