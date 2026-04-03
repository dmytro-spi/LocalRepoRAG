# LocalLLM

RAG system for code repositories. Index your codebase and Confluence docs into ChromaDB, query via local LLM (Ollama), expose to Claude Code through an MCP server.

```
Claude Code  →  repo-oracle MCP  →  Ollama (qwen3-coder:30b)
                                 →  ChromaDB (nomic-embed-text)
                                 ↑
                        Indexed repo + Confluence docs
```

## Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) installed (`brew install ollama`)
- Claude Code (for MCP integration)

## Quick Start

### 1. Install

```bash
git clone <repo-url> && cd LocalLLM
cp .env.example .env          # edit if you need Confluence
make setup                     # creates venv, installs deps, pulls models
```

This pulls two Ollama models:
- `nomic-embed-text` — embedding model
- `qwen3-coder:30b` — LLM for answering queries // change the model if needed in the Makefile

### 2. Create a repo config

```bash
cp configs/example-repo.yaml configs/my-repo.yaml
```

Edit `configs/my-repo.yaml`:

```yaml
repo_name: my-repo
repo_path: /Users/you/Projects/my-repo

extensions: [.py, .ts, .js, .tsx, .go, .md, .yaml]
max_file_size: 100000
exclude_dirs: [node_modules, .git, dist, build, .venv]

model: qwen3-coder:30b
embedding_model: nomic-embed-text
```

`configs/*.yaml` is gitignored by default (except `configs/example-repo.yaml`) so each teammate can keep local paths and private Confluence targets safely on their machine.

### 3. Index your repo

```bash
brew services start ollama                   # start Ollama (if not running)
make index REPO=my-repo        # full index: chunks code, embeds, stores in ChromaDB
```

### 4. Verify

```bash
make status                    # shows indexed repos with chunk counts
make serve-check               # tests Ollama connectivity + embedding
```

### 5. Connect to Claude Code

The MCP server is already registered in `~/.claude/.mcp.json`. Restart Claude Code and the `repo-oracle` tools become available:

| Tool | Description | Uses LLM |
|------|-------------|----------|
| `query_repo(repo, question)` | Ask about code/docs, get an answer with sources | Yes |
| `search_code(repo, query)` | Semantic search — returns matching chunks | No |
| `explain_code(repo, code)` | Explain a code snippet with repo context | Yes |
| `list_repos()` | List all indexed repos with stats | No |
| `index_repo(repo, mode)` | Trigger re-indexing | No |

## Adding Confluence Docs

### 1. Configure credentials

Edit `.env`:

```bash
# Data Center (Bearer token)
CONFLUENCE_DC_HOST=collab.yourcompanyname.net
CONFLUENCE_DC_TOKEN=your-token

# Cloud (Basic auth)
CONFLUENCE_CLOUD_SITE=your-site
CONFLUENCE_CLOUD_EMAIL=your@email.com
CONFLUENCE_CLOUD_TOKEN=your-api-token
```

### 2. Add pages to repo config

In `configs/my-repo.yaml`:

```yaml
confluence:
  instance: dc                # dc or cloud
  pages:
    - url: https://collab.yourcompanyname.net/pages/viewpage.action?pageId=12345
    - id: "67890"
    - id: "11111"
      recursive: true         # also fetch child pages
```

Supported URL formats:
- `https://host/pages/viewpage.action?pageId=12345` (DC)
- `https://site.atlassian.net/wiki/spaces/SPACE/pages/12345/Title` (Cloud)

### 3. Index (or re-sync)

```bash
make index REPO=my-repo              # indexes code + confluence together
make index-confluence REPO=my-repo   # re-sync confluence only
```

Confluence pages are chunked by headings and embedded alongside code. When you query via `query_repo`, both code and doc chunks are searched.

## Day-to-Day Usage

### Re-index after changes

```bash
make index REPO=my-repo                       # full re-index
make index-file REPO=my-repo FILE=src/main.py  # single file
make index-confluence REPO=my-repo             # confluence only
```

### Multiple repos

Each repo gets its own ChromaDB collection. Index and query independently:

```bash
make index REPO=backend
make index REPO=frontend
make status
# Repo                      Code       Confluence   Total    Model
# backend                   502        0            502      nomic-embed-text
# frontend                  831        45           876      nomic-embed-text
```

### Cleanup

```bash
make clean REPO=my-repo    # delete one repo's index
make clean-all             # delete all indexes
```

## How It Works

### Indexing pipeline

1. **Collect** — walks repo, filters by extension/size/exclusions
2. **Chunk** — AST-based splitting via tree-sitter (functions, classes, methods). Markdown split by headings. Fallback: line-based sliding window
3. **Embed** — each chunk embedded via Ollama `nomic-embed-text` (768-dim vectors)
4. **Store** — ChromaDB persistent collection per repo with full metadata

Supported languages for AST chunking: Python, TypeScript, JavaScript, Go, Rust.
All other file types use line-based chunking (200 lines, 50 overlap).

### RAG query flow

1. User question embedded via `nomic-embed-text`
2. Top-k similar chunks retrieved from ChromaDB
3. Chunks formatted as context with file paths and line numbers
4. Context + question sent to `qwen3-coder:30b` via Ollama
5. LLM response returned through MCP

## Project Structure

```
LocalLLM/
├── indexer/              # Code + Confluence indexing
│   ├── chunker.py        # AST chunking (tree-sitter)
│   ├── confluence.py     # Confluence download + chunking
│   ├── embedder.py       # Ollama embedding client
│   ├── index.py          # CLI orchestrator
│   └── utils.py          # Config, constants, helpers
├── mcp_server/           # Python MCP server
│   ├── server.py         # Entry point (stdio transport)
│   ├── rag.py            # Retrieve + generate pipeline
│   ├── ollama_client.py  # Ollama API client
│   └── tools/            # 5 MCP tool implementations
├── configs/              # Per-repo YAML configs
├── chroma_data/          # Vector DB storage (gitignored)
├── Makefile
├── requirements.txt
└── .env.example
```

## Team Setup Notes

- Keep secrets in `.env` only (never commit `.env`)
- Create a local config per repo in `configs/` by copying `configs/example-repo.yaml`
- Run `make help` to see all available commands

## Performance (M4 24GB)

| Operation | Time |
|-----------|------|
| Full index (~1000 files) | 2-5 min |
| Single file re-index | seconds |
| Embedding one chunk | ~50ms |
| Query answer (RAG + LLM) | 3-8 sec |
| Vector search (no LLM) | <1 sec |
