import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from backend.intelligence.source_registry import (
    classify_source,
    is_allowed_domain,
)

FEEDS = (
    "https://www.thehindu.com/sci-tech/agriculture/feeder/default.rss",
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://www.fao.org/feeds/fao-newsroom-rss",
)

USER_AGENT = "VIGIL/1.0 (publisher article verification)"
MAX_ARTICLES_PER_FEED = 12
MAX_ARTICLE_AGE_DAYS = 30
MIN_ARTICLE_LENGTH = 500


def _valid_publisher_url(url):
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and is_allowed_domain(parsed.hostname)
    )


async def _get_approved_url(client, url, max_redirects=5):
    current = url

    for _ in range(max_redirects + 1):
        if not _valid_publisher_url(current):
            raise ValueError("URL is not an approved HTTPS publisher URL.")

        response = await client.get(
            current,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )

        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            if not location:
                raise ValueError("Publisher redirect has no location.")
            current = urljoin(str(response.url), location)
            continue

        response.raise_for_status()

        if not _valid_publisher_url(str(response.url)):
            raise ValueError("Final URL is outside the approved publisher list.")

        return response

    raise ValueError("Too many publisher redirects.")


def _plain_text(value):
    return BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True)


def _jsonld_article_bodies(soup):
    bodies = []

    def visit(value):
        if isinstance(value, dict):
            article_body = value.get("articleBody")
            kind = value.get("@type", "")
            if article_body and (
                kind == "NewsArticle"
                or "NewsArticle" in (kind if isinstance(kind, list) else [])
                or "Article" in str(kind)
            ):
                bodies.append(str(article_body))

            for child in value.values():
                if isinstance(child, (dict, list)):
                    visit(child)

        elif isinstance(value, list):
            for child in value:
                visit(child)

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            visit(json.loads(script.string or script.get_text()))
        except (ValueError, TypeError):
            continue

    return bodies


def _extract_article_text(html):
    soup = BeautifulSoup(html, "html.parser")

    # The Hindu's tested article-body container.
    hindu_body = soup.select_one(".articlebodycontent")
    if hindu_body:
        text = " ".join(hindu_body.stripped_strings)
        if len(text) >= MIN_ARTICLE_LENGTH:
            return text

    # Structured NewsArticle metadata is a second extraction path.
    for body in _jsonld_article_bodies(soup):
        text = _plain_text(body)
        if len(text) >= MIN_ARTICLE_LENGTH:
            return text

    # FAO's tested newsroom article-body container.
    fao_body = soup.select_one(".news-detail__body")
    if fao_body:
        text = " ".join(fao_body.stripped_strings)
        if len(text) >= MIN_ARTICLE_LENGTH:
            return text

    # BBC's tested article structure.
    article = soup.find("article")
    if article:
        text = " ".join(article.stripped_strings)
        if len(text) >= MIN_ARTICLE_LENGTH:
            return text

    # Generic publisher fallback, restricted to main article content.
    for selector in (
        '[itemprop="articleBody"]',
        "main",
    ):
        element = soup.select_one(selector)
        if element:
            text = " ".join(element.stripped_strings)
            if len(text) >= MIN_ARTICLE_LENGTH:
                return text

    return ""


def _parse_date(value):
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _event_anchors(event):
    values = [
        event.conflict_name,
        *event.countries_involved,
        *event.affected_regions,
        *event.affected_trade_routes,
    ]
    return [value.strip().lower() for value in values if value and value.strip()]


async def search_publisher_rss(event):
    anchors = _event_anchors(event)
    candidates = []
    seen = set()
    errors = []
    now = datetime.now(timezone.utc)

    timeout = httpx.Timeout(25.0, connect=10.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        for feed_url in FEEDS:
            try:
                response = await _get_approved_url(client, feed_url)
                root = ET.fromstring(response.content)

                feed_candidates = 0

                for item in root.findall(".//item"):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    description = _plain_text(
                        item.findtext("description") or ""
                    )
                    pub_date = item.findtext("pubDate")
                    published_at = _parse_date(pub_date)

                    if not published_at:
                        continue

                    article_age = now - published_at
                    if (
                        article_age < timedelta(0)
                        or article_age > timedelta(days=MAX_ARTICLE_AGE_DAYS)
                    ):
                        continue

                    if not title or not link:
                        continue

                    if not _valid_publisher_url(link):
                        continue

                    if link in seen:
                        continue

                    # Headlines and summaries are used only for discovery.
                    searchable = f"{title} {description}".lower()
                    if not any(anchor in searchable for anchor in anchors):
                        continue

                    seen.add(link)
                    candidates.append({
                        "title": title,
                        "url": link,
                        "published_date": pub_date,
                    })
                    feed_candidates += 1

                    if feed_candidates >= MAX_ARTICLES_PER_FEED:
                        break

            except Exception as exc:
                errors.append({
                    "feed": urlparse(feed_url).hostname,
                    "error": f"{type(exc).__name__}: {str(exc)[:250]}",
                })

        verified = []

        for candidate in candidates:
            try:
                response = await _get_approved_url(
                    client, candidate["url"]
                )

                final_url = str(response.url)
                parsed = urlparse(final_url)
                domain = (parsed.hostname or "").lower().removeprefix("www.")

                if not is_allowed_domain(domain):
                    continue

                content = _extract_article_text(response.text)
                if len(content) < MIN_ARTICLE_LENGTH:
                    continue

                verified.append({
                    "title": candidate["title"],
                    "url": final_url,
                    "content": content,
                    "published_date": candidate["published_date"],
                    "domain": domain,
                    **classify_source(domain),
                })

            except Exception as exc:
                errors.append({
                    "url": candidate["url"],
                    "error": f"{type(exc).__name__}: {str(exc)[:250]}",
                })

    return {
        "provider": "publisher_rss",
        "result_count": len(verified),
        "results": verified,
        "errors": errors,
    }

async def search_indicator_rss(indicator, category):
    """Search approved publisher RSS feeds and verify full article content."""
    stopwords = {
        "the", "and", "for", "from", "with", "latest", "india",
        "indian", "agriculture", "agricultural", "market", "markets",
        "status", "data", "report", "reports", "current",
    }

    terms = [
        term for term in re.findall(r"[^\W_]{3,}", indicator.lower())
        if term not in stopwords
    ]

    if not terms:
        return {
            "provider": "publisher_rss",
            "result_count": 0,
            "results": [],
            "outlook_results": [],
            "errors": [{"error": "No usable indicator search terms."}],
        }

    outlook_terms = (
        "forecast", "outlook", "projection", "projected", "expected",
        "expect", "anticipate", "prospects", "predict", "prediction",
        "likely to", "is likely", "will rise", "will fall",
    )

    candidates = []
    seen = set()
    errors = []
    now = datetime.now(timezone.utc)
    timeout = httpx.Timeout(25.0, connect=10.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        for feed_url in FEEDS:
            try:
                response = await _get_approved_url(client, feed_url)
                root = ET.fromstring(response.content)
                feed_candidates = 0

                for item in root.findall(".//item"):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    description = _plain_text(
                        item.findtext("description") or ""
                    )
                    pub_date = item.findtext("pubDate")
                    published_at = _parse_date(pub_date)

                    if not published_at or not title or not link:
                        continue

                    age = now - published_at
                    if age < timedelta(0) or age > timedelta(
                        days=MAX_ARTICLE_AGE_DAYS
                    ):
                        continue

                    if not _valid_publisher_url(link) or link in seen:
                        continue

                    searchable = f"{title} {description}".lower()
                    if not any(term in searchable for term in terms):
                        continue

                    seen.add(link)
                    candidates.append({
                        "title": title,
                        "url": link,
                        "published_date": pub_date,
                    })
                    feed_candidates += 1

                    if feed_candidates >= MAX_ARTICLES_PER_FEED:
                        break

            except Exception as exc:
                errors.append({
                    "feed": urlparse(feed_url).hostname,
                    "error": f"{type(exc).__name__}: {str(exc)[:250]}",
                })

        verified = []
        outlook_results = []

        for candidate in candidates:
            try:
                response = await _get_approved_url(
                    client, candidate["url"]
                )

                final_url = str(response.url)
                parsed = urlparse(final_url)
                domain = (
                    parsed.hostname or ""
                ).lower().removeprefix("www.")

                if not is_allowed_domain(domain):
                    continue

                content = _extract_article_text(response.text)
                if len(content) < MIN_ARTICLE_LENGTH:
                    continue

                result = {
                    "title": candidate["title"],
                    "url": final_url,
                    "content": content,
                    "published_date": candidate["published_date"],
                    "domain": domain,
                    "score": None,
                    **classify_source(domain),
                }
                verified.append(result)

                combined = (
                    f"{candidate['title']} {content}"
                ).lower()
                if any(term in combined for term in outlook_terms):
                    outlook_results.append(result)

            except Exception as exc:
                errors.append({
                    "url": candidate["url"],
                    "error": f"{type(exc).__name__}: {str(exc)[:250]}",
                })

    return {
        "provider": "publisher_rss",
        "result_count": len(verified),
        "results": verified,
        "outlook_results": outlook_results,
        "errors": errors,
    }

async def search_rss_query(query, max_results=8, include_domains=None, topic="general"):
    """Search approved publisher RSS feeds and return verified full articles."""
    data = await search_indicator_rss(query, topic)

    results = data.get("results", [])
    allowed_domains = {
        str(domain).strip().lower().removeprefix("www.")
        for domain in (include_domains or [])
        if str(domain).strip()
    }

    if allowed_domains:
        results = [
            item for item in results
            if any(
                (item.get("domain") or "").lower().removeprefix("www.") == domain
                or (item.get("domain") or "").lower().removeprefix("www.").endswith("." + domain)
                for domain in allowed_domains
            )
        ]

    results = results[:max_results]

    return {
        "provider": "publisher_rss",
        "result_count": len(results),
        "results": results,
        "errors": data.get("errors", []),
        "search_window_days": MAX_ARTICLE_AGE_DAYS,
        "time_range_note": (
            "RSS discovery uses the configured feed-age limit; "
            "the requested custom time range is not applied."
        ),
    }

