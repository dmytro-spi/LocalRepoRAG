"""Download and chunk Confluence pages for RAG indexing.

Supports Confluence Data Center (Bearer token) and Cloud (Basic auth).
"""

import re
import time
from base64 import b64encode
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify as md

from .utils import (
    CONFLUENCE_CLOUD_EMAIL,
    CONFLUENCE_CLOUD_SITE,
    CONFLUENCE_CLOUD_TOKEN,
    CONFLUENCE_DC_HOST,
    CONFLUENCE_DC_TOKEN,
    parse_confluence_page_id,
    setup_logging,
)

log = setup_logging("confluence")

RATE_LIMIT_DELAY = 0.5
PAGE_LIMIT = 25


@dataclass
class ConfluenceChunk:
    content: str
    page_title: str
    page_id: str
    section_heading: str
    url: str


def build_session(instance: str) -> tuple[requests.Session, str]:
    """Build an authenticated session and return (session, base_url)."""
    session = requests.Session()

    if instance == "dc":
        if not CONFLUENCE_DC_HOST or not CONFLUENCE_DC_TOKEN:
            raise SystemExit("Set CONFLUENCE_DC_HOST and CONFLUENCE_DC_TOKEN in .env")
        base_url = f"https://{CONFLUENCE_DC_HOST}"
        session.headers["Authorization"] = f"Bearer {CONFLUENCE_DC_TOKEN}"
    elif instance == "cloud":
        if not CONFLUENCE_CLOUD_SITE or not CONFLUENCE_CLOUD_EMAIL or not CONFLUENCE_CLOUD_TOKEN:
            raise SystemExit("Set CONFLUENCE_CLOUD_SITE, CONFLUENCE_CLOUD_EMAIL, and CONFLUENCE_CLOUD_TOKEN in .env")
        base_url = f"https://{CONFLUENCE_CLOUD_SITE}.atlassian.net/wiki"
        creds = b64encode(f"{CONFLUENCE_CLOUD_EMAIL}:{CONFLUENCE_CLOUD_TOKEN}".encode()).decode()
        session.headers["Authorization"] = f"Basic {creds}"
    else:
        raise SystemExit(f"Unknown Confluence instance type: {instance}")

    session.headers["Accept"] = "application/json"
    return session, base_url


def get_page(session: requests.Session, base_url: str, page_id: str) -> dict:
    """Fetch a single page by ID."""
    resp = session.get(
        f"{base_url}/rest/api/content/{page_id}",
        params={"expand": "body.storage,metadata.labels,space"},
    )
    resp.raise_for_status()
    return resp.json()


def get_child_pages(session: requests.Session, base_url: str, page_id: str) -> list[dict]:
    """Recursively fetch all descendant pages."""
    children = []
    start = 0

    while True:
        resp = session.get(
            f"{base_url}/rest/api/content/{page_id}/child/page",
            params={"expand": "body.storage,metadata.labels,space", "limit": PAGE_LIMIT, "start": start},
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("results", [])
        if not results:
            break

        for child in results:
            children.append(child)
            grandchildren = get_child_pages(session, base_url, child["id"])
            children.extend(grandchildren)
            time.sleep(RATE_LIMIT_DELAY)

        if data.get("size", 0) < PAGE_LIMIT:
            break
        start += PAGE_LIMIT

    return children


def resolve_title_to_id(session: requests.Session, base_url: str, space_key: str, title: str) -> str | None:
    """Resolve a page title in a space to its ID via CQL search."""
    cql = f'space = "{space_key}" AND title = "{title}" AND type = "page"'
    resp = session.get(
        f"{base_url}/rest/api/content/search",
        params={"cql": cql, "limit": 1},
    )
    resp.raise_for_status()
    results = resp.json().get("results", [])
    return results[0]["id"] if results else None


def clean_confluence_html(html: str) -> str:
    """Strip Confluence storage-format macros, keep inner content."""
    soup = BeautifulSoup(html, "html.parser")

    for macro in soup.find_all(re.compile(r"^ac:")):
        if macro.name in ("ac:structured-macro", "ac:rich-text-body"):
            macro.unwrap()
        elif macro.name == "ac:parameter":
            macro.decompose()
        elif macro.name == "ac:plain-text-body":
            macro.replace_with(macro.get_text())
        else:
            macro.unwrap()

    for tag in soup.find_all():
        if not tag.get_text(strip=True) and not tag.find("img"):
            tag.decompose()

    return str(soup)


def html_to_markdown(html: str) -> str:
    """Convert cleaned Confluence HTML to Markdown."""
    cleaned = clean_confluence_html(html)
    markdown = md(cleaned, heading_style="ATX", bullets="-")
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    return markdown.strip()


def extract_sections(markdown: str) -> list[tuple[str, str]]:
    """Extract (heading, section_content) pairs from Markdown."""
    sections = []
    lines = markdown.split("\n")
    current_heading = None
    current_lines = []

    for line in lines:
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading_match:
            if current_heading and current_lines:
                content = "\n".join(current_lines).strip()
                if len(content) > 50:
                    sections.append((current_heading, content))
            current_heading = heading_match.group(2).strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_heading and current_lines:
        content = "\n".join(current_lines).strip()
        if len(content) > 50:
            sections.append((current_heading, content))

    return sections


def _page_url(base_url: str, page: dict) -> str:
    """Construct a viewable URL for a Confluence page."""
    page_id = page.get("id", "")
    space_key = page.get("space", {}).get("key", "")
    if "atlassian.net" in base_url:
        return f"{base_url}/spaces/{space_key}/pages/{page_id}"
    return f"{base_url}/pages/viewpage.action?pageId={page_id}"


def chunk_page(page: dict, base_url: str) -> list[ConfluenceChunk]:
    """Convert a single Confluence page into chunks."""
    title = page.get("title", "Untitled")
    page_id = page.get("id", "")
    body_html = page.get("body", {}).get("storage", {}).get("value", "")
    url = _page_url(base_url, page)

    if not body_html.strip():
        return []

    markdown = html_to_markdown(body_html)
    if len(markdown) < 50:
        return []

    chunks = []

    # Full page chunk
    chunks.append(ConfluenceChunk(
        content=f"# {title}\n\n{markdown}",
        page_title=title,
        page_id=page_id,
        section_heading="",
        url=url,
    ))

    # Per-section chunks
    sections = extract_sections(markdown)
    for heading, content in sections:
        chunks.append(ConfluenceChunk(
            content=f"## {heading}\n\n{content}",
            page_title=title,
            page_id=page_id,
            section_heading=heading,
            url=url,
        ))

    return chunks


def download_and_chunk_pages(config: dict) -> list[ConfluenceChunk]:
    """Download Confluence pages from config and return chunks.

    Config format:
        confluence:
          instance: dc | cloud
          pages:
            - url: https://...
            - id: "12345"
            - id: "67890"
              recursive: true
    """
    conf = config.get("confluence")
    if not conf:
        return []

    pages_spec = conf.get("pages", [])
    if not pages_spec:
        return []

    instance = conf.get("instance", "dc")
    session, base_url = build_session(instance)

    all_pages = []
    seen_ids = set()

    for spec in pages_spec:
        page_id = None

        if "id" in spec:
            page_id = str(spec["id"])
        elif "url" in spec:
            page_id = parse_confluence_page_id(spec["url"])
            if not page_id:
                # Try to resolve display-style URL: /display/SPACE/Title
                m = re.search(r"/display/(\w+)/(.+?)(?:\?|$)", spec["url"])
                if m:
                    space_key = m.group(1)
                    title = m.group(2).replace("+", " ")
                    page_id = resolve_title_to_id(session, base_url, space_key, title)
                if not page_id:
                    log.warning("Could not extract page ID from URL: %s", spec["url"])
                    continue

        if page_id in seen_ids:
            continue

        log.info("Fetching page %s", page_id)
        try:
            page = get_page(session, base_url, page_id)
            seen_ids.add(page_id)
            all_pages.append(page)
        except requests.HTTPError as e:
            log.warning("Failed to fetch page %s: %s", page_id, e)
            continue

        if spec.get("recursive"):
            log.info("Fetching children of %s", page_id)
            children = get_child_pages(session, base_url, page_id)
            for child in children:
                if child["id"] not in seen_ids:
                    seen_ids.add(child["id"])
                    all_pages.append(child)

        time.sleep(RATE_LIMIT_DELAY)

    log.info("Downloaded %d Confluence pages", len(all_pages))

    all_chunks = []
    for page in all_pages:
        chunks = chunk_page(page, base_url)
        all_chunks.extend(chunks)

    log.info("Generated %d Confluence chunks", len(all_chunks))
    return all_chunks
