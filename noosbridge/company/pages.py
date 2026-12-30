"""Public pages as text, read slowly and within robots.txt."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from .. import watch
from ..drafts import Source

REASONS = {"máy chủ": "the server refused or did not answer", "robots.txt": "robots.txt does not allow it", "JavaScript": "the page has no text without JavaScript or a login",
           "đăng nhập": "the page needs a login", "không phải https": "the page moved to an address without https", "trả về kiểu": "the page is not HTML, JSON, YAML or plain text",
           "tên miền": "there is no such host, or no network"}


def reason(e: watch.Unreadable) -> str:
    return next((en for vi, en in REASONS.items() if vi in str(e)), str(e))


def by_host(urls, work) -> dict:
    """url -> work(web, url). Hosts in parallel, one request at a time for each host."""
    hosts: dict[str, list[str]] = {}
    for url in dict.fromkeys(urls):
        hosts.setdefault(urlsplit(url).hostname or "", []).append(url)

    def group(some):
        web = watch.Web()
        return {url: work(web, url) for url in some}
    with ThreadPoolExecutor(12) as pool:
        return {k: v for part in pool.map(group, hosts.values()) for k, v in part.items()}


def _read(web: watch.Web, url: str) -> Source | str:
    try:
        final, reply = web.get(url)
        return Source(url, watch.read(url, final, reply), final)
    except watch.Unreadable as e:
        return reason(e)


def fetch(urls) -> dict[str, Source | str]:
    """url -> its text, or the reason it could not be read."""
    return by_host(urls, _read)
