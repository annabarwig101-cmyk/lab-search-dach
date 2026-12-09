import hashlib
from pathlib import Path
from urllib.parse import urlparse
import logging
from trafilatura import sitemaps, extract, fetch_url

from registry import LANGUAGE, PATH_HINT

logger = logging.getLogger(__name__)


def find_relevant_urls(website: str, limit: int, lang: str = LANGUAGE) -> list[str]:
    """Finds relevant subpages from a website's sitemap based on raw keyword match frequency.

    Ranks deduplicated URLs in descending order by the unnormalized count of `PATH_HINT`
    regex matches in their path. Returns the base `website` followed by up to `limit` top URLs.
    """
    try:
        urls = sitemaps.sitemap_search(website, target_lang=lang) or []
    except Exception as exc:
        logger.warning("Sitemap lookup failed for %s: %s", website, exc)
        urls = []

    scored = [
        (len(PATH_HINT.findall(urlparse(url).path)), url)
        for url in dict.fromkeys(urls)
        if url != website
    ]
    scored = [item for item in scored if item[0] > 0]
    scored.sort(key=lambda item: -item[0])
    return [website, *(url for _, url in scored[:limit])]

def fetch_page_text(url: str, cache_dir: Path = Path("cache")) -> str:
    """Fetches and extracts the main text of a web page, using a local file cache.

    Returns cached text if available; otherwise downloads the page, extracts the content,
    and returns the text (or an empty string on failure).
    """
    cache_dir.mkdir(exist_ok=True)
    cached = cache_dir / f"{hashlib.sha1(url.encode()).hexdigest()}.txt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")

    html = fetch_url(url)
    text = (extract(html) or "") if html else ""
    if text:
        cached.write_text(text, encoding="utf-8")
    return text


