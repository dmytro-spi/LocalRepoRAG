#!/usr/bin/env bash
# Git post-merge hook for auto re-indexing.
# Install with: make install-hook REPO=<name>
#
# This hook runs after `git pull` / `git merge` and triggers
# a full re-index of the repository in the background.

REPO_NAME="__REPO_NAME__"
LOCALLLM_DIR="__LOCALLLM_DIR__"

if [ -z "$REPO_NAME" ] || [ "$REPO_NAME" = "__REPO_NAME__" ]; then
    echo "[repo-oracle] post-merge hook: REPO_NAME not configured, skipping"
    exit 0
fi

echo "[repo-oracle] Re-indexing $REPO_NAME in background..."
"$LOCALLLM_DIR/.venv/bin/python" -m indexer.index --repo-name "$REPO_NAME" --full \
    >> "$LOCALLLM_DIR/chroma_data/reindex.log" 2>&1 &
