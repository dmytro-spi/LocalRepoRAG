"""explain_code tool — Explain a code snippet using RAG context."""

from ..rag import retrieve, _format_context
from ..ollama_client import chat


def run(repo: str, code: str, context: str = "") -> str:
    # Find similar code in the index for additional context
    query = code[:500]  # use beginning of code as search query
    chunks = retrieve(repo, query, top_k=5)
    rag_context = _format_context(chunks) if chunks else "No additional context found."

    prompt = f"Code to explain:\n```\n{code}\n```"
    if context:
        prompt += f"\n\nAdditional context: {context}"
    prompt += f"\n\nRelevant code from the repository:\n{rag_context}"

    messages = [
        {
            "role": "system",
            "content": f"You are an expert on the {repo} codebase. Explain the given code snippet clearly and concisely, referencing related code from the repository when relevant.",
        },
        {"role": "user", "content": prompt},
    ]

    return chat(messages)
