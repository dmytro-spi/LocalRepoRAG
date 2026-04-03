"""Shared utilities for the LocalLLM RAG pipeline."""

import logging
import os
import re
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# --- Defaults ---

DEFAULT_EXTENSIONS = {".py", ".ts", ".js", ".tsx", ".jsx", ".go", ".rs", ".md", ".yaml", ".toml", ".sh"}
DEFAULT_MAX_FILE_SIZE = 100_000
DEFAULT_SKIP_DIRS = {
    ".git", "node_modules", "vendor", "__pycache__", ".venv", "venv",
    "dist", "build", ".next", ".nuxt", "target", ".tox", ".mypy_cache",
    ".pytest_cache", "coverage", ".idea", ".vscode",
}

# Ollama
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
DEFAULT_MODEL = "qwen3-coder:30b"
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text"

# ChromaDB
CHROMA_DATA_DIR = Path(os.getenv("CHROMA_DATA_DIR", str(PROJECT_ROOT / "chroma_data")))

# Confluence DC
CONFLUENCE_DC_HOST = os.getenv("CONFLUENCE_DC_HOST", "")
CONFLUENCE_DC_TOKEN = os.getenv("CONFLUENCE_DC_TOKEN", "")

# Confluence Cloud
CONFLUENCE_CLOUD_SITE = os.getenv("CONFLUENCE_CLOUD_SITE", "")
CONFLUENCE_CLOUD_EMAIL = os.getenv("CONFLUENCE_CLOUD_EMAIL", "")
CONFLUENCE_CLOUD_TOKEN = os.getenv("CONFLUENCE_CLOUD_TOKEN", "")


def setup_logging(name: str, level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(level)
    return logger


def load_repo_config(repo_name: str) -> dict:
    """Load per-repo config from configs/{repo_name}.yaml, merged with defaults."""
    config = {
        "repo_name": repo_name,
        "extensions": list(DEFAULT_EXTENSIONS),
        "max_file_size": DEFAULT_MAX_FILE_SIZE,
        "exclude_dirs": list(DEFAULT_SKIP_DIRS),
        "model": DEFAULT_MODEL,
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
    }

    config_path = PROJECT_ROOT / "configs" / f"{repo_name}.yaml"
    if config_path.exists():
        with open(config_path) as f:
            overrides = yaml.safe_load(f) or {}
        config.update(overrides)

    return config


def parse_confluence_page_id(url: str) -> str | None:
    """Extract a Confluence page ID from various URL formats.

    Supports:
      - https://host/pages/viewpage.action?pageId=12345
      - https://site.atlassian.net/wiki/spaces/SPACE/pages/12345/Title
    """
    m = re.search(r"pageId=(\d+)", url)
    if m:
        return m.group(1)

    m = re.search(r"/pages/(\d+)", url)
    if m:
        return m.group(1)

    return None


def collect_files(repo_path: Path, extensions: set[str], max_size: int, skip_dirs: set[str]) -> list[tuple[Path, str]]:
    """Walk a repo and collect (relative_path, content) pairs."""
    files = []
    for filepath in repo_path.rglob("*"):
        if not filepath.is_file():
            continue
        if any(part in skip_dirs for part in filepath.relative_to(repo_path).parts):
            continue
        if filepath.suffix not in extensions:
            continue
        if filepath.stat().st_size > max_size:
            continue

        try:
            content = filepath.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        if content.strip():
            files.append((filepath.relative_to(repo_path), content))

    return files
