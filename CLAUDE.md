# LocalLLM - RAG for Code Repositories

## Overview

Index code repositories and Confluence docs into a vector database (ChromaDB), query them via a local LLM (Ollama) through an MCP server (repo-oracle). No fine-tuning — pure RAG.

## Stack

- **Ollama**: LLM serving (Qwen2.5-Coder-14B) + embeddings (nomic-embed-text)
- **ChromaDB**: Vector database (embedded, persistent)
- **MCP server repo-oracle**: Python, connects Claude Code to Ollama + ChromaDB

## Project Layout

- `indexer/` — Python: code chunking (tree-sitter), Confluence download, embedding, ChromaDB storage
- `mcp_server/` — Python MCP server with 5 tools
- `configs/` — Per-repo YAML configs
- `chroma_data/` — ChromaDB persistent storage (gitignored)

## Common Commands

```bash
make setup                          # Install deps, pull Ollama models
make index REPO=name                # Full index (code + confluence)
make index-file REPO=name FILE=path # Re-index single file
make index-confluence REPO=name     # Re-sync Confluence docs
make status                         # Show all indexed repos
make serve-check                    # Verify Ollama running
make clean REPO=name                # Delete repo index
```

## MCP Tools

- `query_repo(repo, question)` — RAG search + LLM answer
- `list_repos()` — List indexed repos with stats
- `explain_code(repo, code, context?)` — Explain code with RAG context
- `search_code(repo, query, top_k?)` — Pure vector search (no LLM, fast)
- `index_repo(repo, mode?, file_path?)` — Trigger re-indexing

## Adding a New Repo

1. Create `configs/{repo-name}.yaml` (copy from `configs/example-repo.yaml`)
2. Set `repo_path`, optionally add `confluence.pages`
3. Run `make index REPO={repo-name}`

## Confluence

Configure in `.env` (see `.env.example`). Two instance types:
- **DC**: `collab.yourcompanyname.net`, Bearer token auth
- **Cloud**: `{site}.atlassian.net`, Basic auth (email + API token)

Specify pages per-repo in YAML config as URLs or page IDs.
