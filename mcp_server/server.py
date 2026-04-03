"""repo-oracle MCP server — connects Claude Code to local LLM + ChromaDB RAG."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from .tools import query_repo, list_repos, explain_code, search_code, index_repo

server = Server("repo-oracle")


TOOLS = [
    Tool(
        name="query_repo",
        description="Ask a question about a repository's code and documentation using RAG. Returns an LLM-generated answer with context from the indexed codebase and Confluence docs.",
        inputSchema={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository name (matches configs/{name}.yaml)"},
                "question": {"type": "string", "description": "Question about the codebase or documentation"},
            },
            "required": ["repo", "question"],
        },
    ),
    Tool(
        name="list_repos",
        description="List all indexed repositories with chunk counts (code and confluence).",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    Tool(
        name="explain_code",
        description="Explain a code snippet using RAG context from the indexed repository. Finds similar code in the index to provide richer explanations.",
        inputSchema={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository name"},
                "code": {"type": "string", "description": "Code snippet to explain"},
                "context": {"type": "string", "description": "Optional additional context about where this code is used"},
            },
            "required": ["repo", "code"],
        },
    ),
    Tool(
        name="search_code",
        description="Search the indexed repository using semantic vector search. Returns matching code chunks and Confluence doc sections with file paths, line numbers, and relevance scores. No LLM call — fast and cheap.",
        inputSchema={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository name"},
                "query": {"type": "string", "description": "Search query (natural language)"},
                "top_k": {"type": "integer", "description": "Number of results (default: 10)", "default": 10},
            },
            "required": ["repo", "query"],
        },
    ),
    Tool(
        name="index_repo",
        description="Trigger re-indexing of a repository. Supports full re-index, single file re-index, or Confluence-only re-sync.",
        inputSchema={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository name"},
                "mode": {
                    "type": "string",
                    "enum": ["full", "file", "confluence"],
                    "description": "Indexing mode (default: full)",
                    "default": "full",
                },
                "file_path": {"type": "string", "description": "File path (required when mode=file, relative to repo root)"},
            },
            "required": ["repo"],
        },
    ),
]


@server.list_tools()
async def handle_list_tools() -> list[Tool]:
    return TOOLS


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict) -> list[TextContent]:
    try:
        if name == "query_repo":
            result = query_repo.run(arguments["repo"], arguments["question"])
        elif name == "list_repos":
            result = list_repos.run()
        elif name == "explain_code":
            result = explain_code.run(
                arguments["repo"],
                arguments["code"],
                arguments.get("context", ""),
            )
        elif name == "search_code":
            result = search_code.run(
                arguments["repo"],
                arguments["query"],
                arguments.get("top_k", 10),
            )
        elif name == "index_repo":
            result = index_repo.run(
                arguments["repo"],
                arguments.get("mode", "full"),
                arguments.get("file_path", ""),
            )
        else:
            result = f"Unknown tool: {name}"
    except Exception as e:
        result = f"Error: {e}"

    return [TextContent(type="text", text=result)]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
