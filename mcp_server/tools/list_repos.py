"""list_repos tool — List all indexed repos with stats."""

import chromadb

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from indexer.utils import CHROMA_DATA_DIR


def run() -> str:
    client = chromadb.PersistentClient(path=str(CHROMA_DATA_DIR))
    collections = client.list_collections()

    if not collections:
        return "No indexed repos found. Run: make index REPO=<name>"

    lines = []
    for col in collections:
        collection = client.get_collection(col.name)
        meta = collection.metadata or {}
        total = collection.count()
        repo_name = meta.get("repo_name", col.name.replace("repo_", ""))

        try:
            code_results = collection.get(where={"source_type": "code"}, include=[])
            code_count = len(code_results["ids"])
            conf_count = total - code_count
        except Exception:
            code_count = total
            conf_count = 0

        line = f"- {repo_name}: {code_count} code chunks"
        if conf_count > 0:
            line += f" + {conf_count} confluence chunks"
        line += f" ({total} total)"
        lines.append(line)

    return "\n".join(lines)
