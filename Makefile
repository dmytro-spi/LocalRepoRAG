.PHONY: help setup index index-file index-confluence status serve-check clean clean-all

REPO ?=
FILE ?=
VENV ?= .venv
PYTHON = $(VENV)/bin/python3

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-24s\033[0m %s\n", $$1, $$2}'

# ── Setup ──────────────────────────────────────────────

$(VENV):
	python3 -m venv $(VENV)

setup: $(VENV) ## Install deps, pull Ollama models
	$(PYTHON) -m pip install -r requirements.txt
	@echo "--- Pulling Ollama models ---"
	ollama pull nomic-embed-text
	ollama pull qwen3-coder:30b
	@echo "Setup complete."

# ── Indexing ───────────────────────────────────────────

index: ## Full index a repo (REPO= required)
	@test -n "$(REPO)" || (echo "ERROR: REPO= required" && exit 1)
	$(PYTHON) -m indexer.index --repo-name $(REPO) --full

index-file: ## Re-index a single file (REPO=, FILE= required)
	@test -n "$(REPO)" || (echo "ERROR: REPO= required" && exit 1)
	@test -n "$(FILE)" || (echo "ERROR: FILE= required" && exit 1)
	$(PYTHON) -m indexer.index --repo-name $(REPO) --file $(FILE)

index-confluence: ## Re-sync Confluence docs (REPO= required)
	@test -n "$(REPO)" || (echo "ERROR: REPO= required" && exit 1)
	$(PYTHON) -m indexer.index --repo-name $(REPO) --confluence

# ── Status ─────────────────────────────────────────────

status: ## Show indexing status for all repos
	$(PYTHON) -m indexer.index --status

serve-check: ## Verify Ollama is running and models available
	@ollama list 2>/dev/null | head -5 || echo "Ollama not running. Start with: ollama serve"
	@echo "--- Testing embedding ---"
	@curl -s http://localhost:11434/api/embed -d '{"model":"nomic-embed-text","input":["test"]}' | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'Embedding dim: {len(d[\"embeddings\"][0])}')" 2>/dev/null || echo "Embedding test failed"

# ── Cleanup ────────────────────────────────────────────

clean: ## Remove index data for a repo (REPO= required)
	@test -n "$(REPO)" || (echo "ERROR: REPO= required" && exit 1)
	$(PYTHON) -m indexer.index --repo-name $(REPO) --delete

clean-all: ## Remove all index data
	rm -rf chroma_data/
	@echo "All index data removed."
