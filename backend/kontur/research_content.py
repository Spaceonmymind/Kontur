"""Deterministic extraction of source excerpts, with explicit provenance."""

from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser
import re
from urllib.parse import urljoin

from .document_jobs import isolated
from .research_fetch import FetchError, normalize


class Extractor(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.hidden = []
        self.blocks = []
        self.nodes = []
        self.links = []
        self.meta = {}
        self.current = None
        self.table = 0
        self.row = 0
        self.cell = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "iframe", "template", "noscript"):
            self.hidden.append(tag)
        if self.hidden:
            return
        data = dict(attrs)
        if tag == "table":
            self.table += 1
            self.row = 0
        if tag == "tr":
            self.row += 1
            self.cell = 0
        if tag in ("td", "th"):
            self.cell += 1
        if tag in ("title", "h1", "h2", "h3", "p", "li", "td", "th"):
            self.current = (tag, [])
        if tag == "meta":
            key = {
                "article:published_time": "publication_date",
                "article:modified_time": "updated_date",
                "author": "author",
            }.get(data.get("property") or data.get("name"))
            value = data.get("content")
            if key and value:
                if key != "author":
                    try:
                        datetime.fromisoformat(value) if "T" in value else date.fromisoformat(value)
                    except ValueError:
                        return
                self.meta[key] = value[:200]
        if tag == "a" and len(self.links) < 30 and data.get("href"):
            try:
                self.links.append(normalize(urljoin(self.base, data["href"])))
            except FetchError:
                pass

    def handle_data(self, data):
        if not self.hidden and len(self.nodes) < 5000 and data.strip():
            self.nodes.append(" ".join(data.split())[:500])
        if not self.hidden and self.current:
            self.current[1].append(data)

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
            return
        if self.current and self.current[0] == tag:
            quote = " ".join("".join(self.current[1]).split())[:1200]
            self.current = None
            if tag == "title" and quote:
                self.meta["title"] = quote
            if quote and len(self.blocks) < 60:
                self.blocks.append(
                    dict(
                        locator={
                            "element": tag,
                            "ordinal": len(self.blocks) + 1,
                            **(
                                {"table": self.table, "row": self.row, "cell": self.cell}
                                if tag in ("td", "th")
                                else {}
                            ),
                        },
                        quote=quote,
                        status="UNVERIFIED",
                    )
                )


def extract(page, limits):
    if page.mime == "application/pdf":
        result = isolated("pdf", page.body, limits)
        if result.get("error"):
            raise FetchError("PARSE_FAILED")
        return {
            "metadata": {"warnings": result["warnings"]},
            "evidence": [
                dict(locator=b["locator"], quote=str(b["content"])[:1200], status="UNVERIFIED")
                for b in result["blocks"][:60]
            ],
        }
    if page.mime == "text/plain":
        return {
            "metadata": {},
            "evidence": [
                dict(locator={"line": i}, quote=line[:1200], status="UNVERIFIED")
                for i, line in enumerate(page.body.decode("utf-8", "replace").splitlines(), 1)
                if line.strip()
            ][:60],
        }
    parser = Extractor(page.url)
    parser.feed(page.body.decode("utf-8", "replace"))
    parser.close()
    # Tariff cards often consist entirely of div/span nodes after long navigation menus.
    prices = []
    for i, node in enumerate(parser.nodes):
        if not re.search(r"₽|\bруб", node, re.I):
            continue
        start = max(0, i - 2)
        quote = " ".join(parser.nodes[start:i])[-110:]
        quote = " ".join([quote, node, *parser.nodes[i+1:i+3]]).strip()[:500]
        if re.search(r"\d[\d\s.,]{0,20}(?:₽|руб)", quote, re.I):
            prices.append(dict(locator={"element": "text", "ordinal": i + 1},
                               quote=quote, status="UNVERIFIED"))
        if len(prices) == 6:
            break
    return {"metadata": {**parser.meta, "links": parser.links}, "evidence": (prices + parser.blocks)[:60]}


def conflicts(sources):
    """Only explicit observations with identical keys qualify for comparison."""

    groups = {}
    pattern = re.compile(
        r"metric=([^;]{1,60}); region=([^;]{1,50}); date=(\d{4}-\d{2}-\d{2}); unit=([^;]{1,25}); value=(-?\d{1,15}(?:\.\d{1,8})?)"
    )

    for url, digest, data in sources:
        if not digest:
            continue
        for item in data["evidence"]:
            match = pattern.fullmatch(item["quote"])
            if not match:
                continue
            metric, region, day, unit, value = match.groups()
            try:
                date.fromisoformat(day)
            except ValueError:
                continue
            item.update(metric=metric, region=region, applicable_on=day, unit=unit, value=value)
            groups.setdefault((metric, region, day, unit), {}).setdefault(digest, []).append(
                (url, Decimal(value), item)
            )
    for variants in groups.values():
        for digest, observations in variants.items():
            for url, value, item in observations:
                peers = {
                    other_url
                    for other, entries in variants.items()
                    if other != digest
                    for other_url, other_value, _ in entries
                    if value != other_value
                }
                if peers:
                    item["conflicts_with"] = sorted(peers - {url})
    return sources
