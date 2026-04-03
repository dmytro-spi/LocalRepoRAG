"""Main indexing orchestrator — CLI entry point.

Usage:
    python -m indexer.index --repo-name my-repo --full
    python -m indexer.index --repo-name my-repo --file src/main.py
    python -m indexer.index --repo-name my-repo --confluence
    python -m indexer.index --status
    python -m indexer.index --repo-name my-repo --delete
"""

import argparse
import hashlib
from pathlib import Path

import chromadb
from tqdm import tqdm

from .chunker import CodeChunk, chunk_file
from .confluence import ConfluenceChunk, download_and_chunk_pages
from .embedder import embed_texts
from .utils import CHROMA_DATA_DIR, collect_files, load_repo_config, setup_logging

log = setup_logging("index")


def _collection_name(repo_name: str) -> str:
    return f"repo_{repo_name}"


def _chunk_id(repo_name: str, chunk: CodeChunk | ConfluenceChunk) -> str:
    """Generate a deterministic ID for a chunk."""
    if isinstance(chunk, CodeChunk):
        key = f"{repo_name}:code:{chunk.file_path}:{chunk.start_line}:{chunk.end_line}"
    else:
        section = chunk.section_heading or "__full__"
        # Include a content hash to disambiguate sections with duplicate headings on the same page
        content_hash = hashlib.sha256(chunk.content.encode()).hexdigest()[:8]
        key = f"{repo_name}:confluence:{chunk.page_id}:{section}:{content_hash}"
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def _get_client() -> chromadb.PersistentClient:
    CHROMA_DATA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_DATA_DIR))


def index_full(repo_name: str):
    """Full index: code repo + Confluence pages."""
    config = load_repo_config(repo_name)
    repo_path = Path(config.get("repo_path", ""))

    if not repo_path.is_dir():
        raise SystemExit(
            f"Repo path not found: {repo_path}\n"
            f"Set repo_path in configs/{repo_name}.yaml"
        )

    extensions = set(config.get("extensions", []))
    max_size = config.get("max_file_size", 100_000)
    skip_dirs = set(config.get("exclude_dirs", []))
    embedding_model = config.get("embedding_model", "nomic-embed-text")

    # Collect and chunk code files
    log.info("Scanning %s", repo_path)
    files = collect_files(repo_path, extensions, max_size, skip_dirs)
    log.info("Found %d files", len(files))

    code_chunks: list[CodeChunk] = []
    for rel_path, content in tqdm(files, desc="Chunking files"):
        chunks = chunk_file(str(rel_path), content)
        code_chunks.extend(chunks)
    log.info("Generated %d code chunks", len(code_chunks))

    # Download and chunk Confluence pages
    confluence_chunks = download_and_chunk_pages(config)

    # Embed everything
    all_texts = [c.content for c in code_chunks] + [c.content for c in confluence_chunks]
    if not all_texts:
        log.warning("No chunks to index")
        return

    log.info("Embedding %d chunks...", len(all_texts))
    embeddings = embed_texts(all_texts, model=embedding_model)

    # Store in ChromaDB
    client = _get_client()
    col_name = _collection_name(repo_name)

    # Delete existing collection and recreate
    try:
        client.delete_collection(col_name)
    except Exception:
        pass

    collection = client.create_collection(
        name=col_name,
        metadata={"repo_name": repo_name, "embedding_model": embedding_model},
    )

    # Prepare documents
    ids = []
    documents = []
    metadatas = []
    emb_list = []

    for i, chunk in enumerate(code_chunks):
        ids.append(_chunk_id(repo_name, chunk))
        documents.append(chunk.content)
        metadatas.append({
            "source_type": "code",
            "file_path": chunk.file_path,
            "chunk_type": chunk.chunk_type,
            "symbol_name": chunk.symbol_name,
            "start_line": chunk.start_line,
            "end_line": chunk.end_line,
            "language": chunk.language,
            "repo_name": repo_name,
        })
        emb_list.append(embeddings[i])

    offset = len(code_chunks)
    for i, chunk in enumerate(confluence_chunks):
        ids.append(_chunk_id(repo_name, chunk))
        documents.append(chunk.content)
        metadatas.append({
            "source_type": "confluence",
            "page_title": chunk.page_title,
            "page_id": chunk.page_id,
            "section_heading": chunk.section_heading,
            "url": chunk.url,
            "repo_name": repo_name,
        })
        emb_list.append(embeddings[offset + i])

    # Upsert in batches (ChromaDB limit: 41666 per batch)
    batch_size = 5000
    for start in range(0, len(ids), batch_size):
        end = min(start + batch_size, len(ids))
        collection.upsert(
            ids=ids[start:end],
            documents=documents[start:end],
            metadatas=metadatas[start:end],
            embeddings=emb_list[start:end],
        )

    log.info("Indexed %d code chunks + %d confluence chunks for '%s'",
             len(code_chunks), len(confluence_chunks), repo_name)


def index_file(repo_name: str, file_path: str):
    """Re-index a single file."""
    config = load_repo_config(repo_name)
    repo_path = Path(config.get("repo_path", ""))
    embedding_model = config.get("embedding_model", "nomic-embed-text")

    full_path = repo_path / file_path
    if not full_path.is_file():
        raise SystemExit(f"File not found: {full_path}")

    content = full_path.read_text(encoding="utf-8", errors="ignore")
    chunks = chunk_file(file_path, content)

    if not chunks:
        log.warning("No chunks generated for %s", file_path)
        return

    embeddings = embed_texts([c.content for c in chunks], model=embedding_model)

    client = _get_client()
    col_name = _collection_name(repo_name)
    try:
        collection = client.get_collection(col_name)
    except Exception:
        raise SystemExit(f"Collection '{col_name}' not found. Run --full first.")

    # Delete existing chunks for this file
    existing = collection.get(where={"file_path": file_path})
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    ids = [_chunk_id(repo_name, c) for c in chunks]
    documents = [c.content for c in chunks]
    metadatas = [{
        "source_type": "code",
        "file_path": c.file_path,
        "chunk_type": c.chunk_type,
        "symbol_name": c.symbol_name,
        "start_line": c.start_line,
        "end_line": c.end_line,
        "language": c.language,
        "repo_name": repo_name,
    } for c in chunks]

    collection.upsert(ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings)
    log.info("Re-indexed %d chunks for %s", len(chunks), file_path)


def index_confluence(repo_name: str):
    """Re-sync Confluence docs only."""
    config = load_repo_config(repo_name)
    embedding_model = config.get("embedding_model", "nomic-embed-text")

    chunks = download_and_chunk_pages(config)
    if not chunks:
        log.warning("No Confluence chunks generated")
        return

    embeddings = embed_texts([c.content for c in chunks], model=embedding_model)

    client = _get_client()
    col_name = _collection_name(repo_name)
    try:
        collection = client.get_collection(col_name)
    except Exception:
        raise SystemExit(f"Collection '{col_name}' not found. Run --full first.")

    # Delete existing confluence chunks
    existing = collection.get(where={"source_type": "confluence"})
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    ids = [_chunk_id(repo_name, c) for c in chunks]
    documents = [c.content for c in chunks]
    metadatas = [{
        "source_type": "confluence",
        "page_title": c.page_title,
        "page_id": c.page_id,
        "section_heading": c.section_heading,
        "url": c.url,
        "repo_name": repo_name,
    } for c in chunks]

    collection.upsert(ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings)
    log.info("Re-indexed %d Confluence chunks for '%s'", len(chunks), repo_name)


def show_status():
    """Show indexing status for all repos."""
    client = _get_client()
    collections = client.list_collections()

    if not collections:
        print("No indexed repos found.")
        return

    print(f"\n{'Repo':<25} {'Code':<10} {'Confluence':<12} {'Total':<8} {'Model'}")
    print("-" * 70)

    for col in collections:
        collection = client.get_collection(col.name)
        meta = collection.metadata or {}
        total = collection.count()

        code_count = 0
        conf_count = 0
        try:
            code_results = collection.get(where={"source_type": "code"}, limit=1, include=[])
            # Get actual count by querying
            code_results = collection.get(where={"source_type": "code"}, include=[])
            code_count = len(code_results["ids"])
            conf_count = total - code_count
        except Exception:
            code_count = total

        repo_name = meta.get("repo_name", col.name.replace("repo_", ""))
        emb_model = meta.get("embedding_model", "?")
        print(f"{repo_name:<25} {code_count:<10} {conf_count:<12} {total:<8} {emb_model}")

    print()


def delete_repo(repo_name: str):
    """Delete index data for a repo."""
    client = _get_client()
    col_name = _collection_name(repo_name)
    try:
        client.delete_collection(col_name)
        log.info("Deleted collection '%s'", col_name)
    except Exception:
        log.warning("Collection '%s' not found", col_name)


def main():
    parser = argparse.ArgumentParser(description="LocalLLM RAG Indexer")
    parser.add_argument("--repo-name", help="Repository name (matches configs/{name}.yaml)")
    parser.add_argument("--full", action="store_true", help="Full index (code + confluence)")
    parser.add_argument("--file", help="Re-index a single file (relative path in repo)")
    parser.add_argument("--confluence", action="store_true", help="Re-sync Confluence docs only")
    parser.add_argument("--status", action="store_true", help="Show indexing status")
    parser.add_argument("--delete", action="store_true", help="Delete index for a repo")
    args = parser.parse_args()

    if args.status:
        show_status()
        return

    if not args.repo_name:
        parser.error("--repo-name is required (except for --status)")

    if args.delete:
        delete_repo(args.repo_name)
    elif args.file:
        index_file(args.repo_name, args.file)
    elif args.confluence:
        index_confluence(args.repo_name)
    elif args.full:
        index_full(args.repo_name)
    else:
        # Default to full index
        index_full(args.repo_name)


if __name__ == "__main__":
    main()
