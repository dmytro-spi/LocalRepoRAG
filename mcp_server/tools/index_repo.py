"""index_repo tool — Trigger re-indexing from MCP."""

import subprocess
import sys
from pathlib import Path


def run(repo: str, mode: str = "full", file_path: str = "") -> str:
    python = sys.executable
    project_root = Path(__file__).resolve().parent.parent.parent

    cmd = [python, "-m", "indexer.index", "--repo-name", repo]

    if mode == "file" and file_path:
        cmd.extend(["--file", file_path])
    elif mode == "confluence":
        cmd.append("--confluence")
    else:
        cmd.append("--full")

    try:
        result = subprocess.run(
            cmd,
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=600,
        )
        output = result.stderr.strip() or result.stdout.strip()
        if result.returncode != 0:
            return f"Indexing failed (exit {result.returncode}):\n{output}"
        return f"Indexing completed:\n{output}"
    except subprocess.TimeoutExpired:
        return "Indexing timed out after 10 minutes."
