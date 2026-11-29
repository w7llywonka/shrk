"""web_search and web_fetch for models that only have an API.

Search uses DuckDuckGo's HTML endpoint, so it needs no key. Fetching refuses
private and loopback addresses (also after redirects) so a page can't point the
model at services on your own machine or network.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

UA = "Mozilla/5.0 (compatible; shrk; +https://shrk.online)"
MAX_BYTES = 1_500_000
MAX_REDIRECTS = 5
SEARCH_URL = "https://html.duckduckgo.com/html/"


def _check_public(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Only http(s) URLs can be fetched")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Can't resolve {parts.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError(f"Refusing to fetch {parts.hostname}: it is a private or local address")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "form", "iframe"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    parser = _Text()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return " ".join(parser.title.split()), text


async def web_fetch(args: dict[str, Any], cwd: str) -> str:
    url = str(args["url"]).strip()
    limit = max(500, min(int(args.get("max_chars") or 20_000), 60_000))
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, headers={"User-Agent": UA}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_public(url)
            async with client.stream("GET", url) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    return f"HTTP {r.status_code} from {url}"
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                kind = r.headers.get("content-type", "").lower()
                text = body.decode(r.encoding or "utf-8", errors="replace")
                break
        else:
            return "Too many redirects"
    if "html" in kind or text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        title, text = html_to_text(text)
        text = (f"# {title}\n\n" if title else "") + text
    elif kind and not any(k in kind for k in ("text", "json", "xml", "javascript")):
        return f"Can't read {kind or 'binary'} content from {url}"
    if len(text) > limit:
        text = text[:limit] + f"\n… [truncated, {len(text) - limit} more characters]"
    return f"{url}\n\n{text}"


class _Results(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._field: str | None = None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self.results.append({"title": "", "url": _real_url(a.get("href") or ""), "snippet": ""})
            self._field = "title"
        elif "result__snippet" in classes and self.results:
            self._field = "snippet"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("a", "td", "div") and self._field:
            self._field = None

    def handle_data(self, data: str) -> None:
        if self._field and self.results:
            self.results[-1][self._field] += data


def _real_url(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    qs = parse_qs(urlparse(href).query)
    return unquote(qs["uddg"][0]) if "uddg" in qs else href


def parse_results(html: str) -> list[dict[str, str]]:
    parser = _Results()
    parser.feed(html)
    return [
        {k: " ".join(v.split()) for k, v in r.items()}
        for r in parser.results
        if r["url"] and "duckduckgo.com/y.js" not in r["url"]
    ]


async def web_search(args: dict[str, Any], cwd: str) -> str:
    query = str(args["query"]).strip()
    count = max(1, min(int(args.get("count") or 6), 10))
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": UA}, follow_redirects=True) as client:
        r = await client.post(SEARCH_URL, data={"q": query})
        r.raise_for_status()
    results = parse_results(r.text)[:count]
    if not results:
        return f"No results for {query!r} (the search engine may be rate limiting; try again shortly)."
    return "\n\n".join(f"{i}. {x['title']}\n   {x['url']}\n   {x['snippet']}" for i, x in enumerate(results, 1))
