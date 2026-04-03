"""AST-based code chunking using tree-sitter.

Splits source files into semantic chunks (functions, classes, methods).
Falls back to line-based splitting for unsupported languages.
Markdown files are split by headings.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from .utils import setup_logging

log = setup_logging("chunker")

EXTENSION_TO_LANGUAGE = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
}

# tree-sitter node types that represent top-level definitions
DEFINITION_TYPES = {
    "python": {"function_definition", "class_definition", "decorated_definition"},
    "typescript": {"function_declaration", "class_declaration", "export_statement",
                   "lexical_declaration", "method_definition"},
    "tsx": {"function_declaration", "class_declaration", "export_statement",
            "lexical_declaration", "method_definition"},
    "javascript": {"function_declaration", "class_declaration", "export_statement",
                   "lexical_declaration", "method_definition"},
    "go": {"function_declaration", "method_declaration", "type_declaration"},
    "rust": {"function_item", "impl_item", "struct_item", "enum_item", "trait_item"},
}

FALLBACK_CHUNK_LINES = 200
FALLBACK_OVERLAP_LINES = 50


@dataclass
class CodeChunk:
    content: str
    file_path: str
    chunk_type: str       # "function", "class", "method", "section", "file", "block"
    symbol_name: str
    start_line: int
    end_line: int
    language: str


def _get_parser(language: str):
    """Get a tree-sitter parser for the given language."""
    import tree_sitter_python
    import tree_sitter_javascript
    import tree_sitter_typescript
    import tree_sitter_go
    import tree_sitter_rust
    from tree_sitter import Language, Parser

    lang_modules = {
        "python": tree_sitter_python.language(),
        "javascript": tree_sitter_javascript.language(),
        "typescript": tree_sitter_typescript.language_typescript(),
        "tsx": tree_sitter_typescript.language_tsx(),
        "go": tree_sitter_go.language(),
        "rust": tree_sitter_rust.language(),
    }

    lang = lang_modules.get(language)
    if not lang:
        return None

    parser = Parser(Language(lang))
    return parser


def _extract_symbol_name(node, source_lines: list[str]) -> str:
    """Extract the name of a function/class/method from a tree-sitter node."""
    for child in node.children:
        if child.type in ("identifier", "property_identifier", "type_identifier"):
            return child.text.decode("utf-8")
        if child.type == "name":
            return child.text.decode("utf-8")
    # For export_statement, look deeper
    if node.type == "export_statement":
        for child in node.children:
            name = _extract_symbol_name(child, source_lines)
            if name:
                return name
    return ""


def _node_to_chunk_type(node_type: str) -> str:
    if "function" in node_type or "method" in node_type:
        return "function"
    if "class" in node_type or "struct" in node_type or "impl" in node_type:
        return "class"
    if "type" in node_type or "enum" in node_type or "trait" in node_type:
        return "class"
    return "function"


def chunk_code_ast(file_path: str, content: str, language: str) -> list[CodeChunk]:
    """Chunk a source file using tree-sitter AST parsing."""
    try:
        parser = _get_parser(language)
    except ImportError:
        log.debug("tree-sitter-%s not installed, falling back to line-based", language)
        return chunk_code_lines(file_path, content, language)

    if parser is None:
        return chunk_code_lines(file_path, content, language)

    tree = parser.parse(content.encode("utf-8"))
    root = tree.root_node
    source_lines = content.split("\n")
    definition_types = DEFINITION_TYPES.get(language, set())

    chunks = []
    covered_lines = set()

    for node in root.children:
        if node.type in definition_types:
            start_line = node.start_point[0]
            end_line = node.end_point[0]
            symbol = _extract_symbol_name(node, source_lines)
            chunk_text = "\n".join(source_lines[start_line : end_line + 1])

            if chunk_text.strip():
                chunks.append(CodeChunk(
                    content=chunk_text,
                    file_path=file_path,
                    chunk_type=_node_to_chunk_type(node.type),
                    symbol_name=symbol or node.type,
                    start_line=start_line + 1,
                    end_line=end_line + 1,
                    language=language,
                ))
                covered_lines.update(range(start_line, end_line + 1))

    # Collect uncovered lines (imports, module-level code) as a preamble chunk
    uncovered = []
    for i, line in enumerate(source_lines):
        if i not in covered_lines and line.strip():
            uncovered.append((i, line))

    if uncovered and len(uncovered) >= 3:
        start = uncovered[0][0]
        end = uncovered[-1][0]
        preamble = "\n".join(source_lines[start : end + 1])
        if preamble.strip():
            chunks.insert(0, CodeChunk(
                content=preamble,
                file_path=file_path,
                chunk_type="file",
                symbol_name="preamble",
                start_line=start + 1,
                end_line=end + 1,
                language=language,
            ))

    if not chunks:
        return chunk_code_lines(file_path, content, language)

    return chunks


def chunk_code_lines(file_path: str, content: str, language: str) -> list[CodeChunk]:
    """Fallback: chunk a file by sliding window over lines."""
    lines = content.split("\n")

    if len(lines) <= FALLBACK_CHUNK_LINES:
        return [CodeChunk(
            content=content,
            file_path=file_path,
            chunk_type="file",
            symbol_name=Path(file_path).name,
            start_line=1,
            end_line=len(lines),
            language=language,
        )]

    chunks = []
    start = 0
    while start < len(lines):
        end = min(start + FALLBACK_CHUNK_LINES, len(lines))
        chunk_text = "\n".join(lines[start:end])
        if chunk_text.strip():
            chunks.append(CodeChunk(
                content=chunk_text,
                file_path=file_path,
                chunk_type="block",
                symbol_name=f"{Path(file_path).name}:{start + 1}-{end}",
                start_line=start + 1,
                end_line=end,
                language=language,
            ))
        start += FALLBACK_CHUNK_LINES - FALLBACK_OVERLAP_LINES

    return chunks


def chunk_markdown(file_path: str, content: str) -> list[CodeChunk]:
    """Chunk a Markdown file by headings (h1/h2/h3)."""
    sections = []
    lines = content.split("\n")
    current_heading = Path(file_path).stem
    current_lines = []

    for line in lines:
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading_match:
            if current_lines:
                text = "\n".join(current_lines).strip()
                if len(text) > 50:
                    sections.append((current_heading, text, current_lines))
            current_heading = heading_match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        text = "\n".join(current_lines).strip()
        if len(text) > 50:
            sections.append((current_heading, text, current_lines))

    if not sections:
        return [CodeChunk(
            content=content,
            file_path=file_path,
            chunk_type="file",
            symbol_name=Path(file_path).name,
            start_line=1,
            end_line=len(lines),
            language="markdown",
        )]

    chunks = []
    line_offset = 1
    for heading, text, sec_lines in sections:
        chunks.append(CodeChunk(
            content=text,
            file_path=file_path,
            chunk_type="section",
            symbol_name=heading,
            start_line=line_offset,
            end_line=line_offset + len(sec_lines) - 1,
            language="markdown",
        ))
        line_offset += len(sec_lines)

    return chunks


def chunk_file(file_path: str, content: str) -> list[CodeChunk]:
    """Chunk a file using the appropriate strategy based on extension."""
    ext = Path(file_path).suffix
    language = EXTENSION_TO_LANGUAGE.get(ext)

    if ext == ".md":
        return chunk_markdown(file_path, content)

    if language:
        return chunk_code_ast(file_path, content, language)

    # Unknown language — use line-based
    return chunk_code_lines(file_path, content, ext.lstrip(".") or "text")
