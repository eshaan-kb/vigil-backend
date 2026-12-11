from urllib.parse import urlparse

import httpx

from backend.config import settings
from backend.intelligence.schemas import SearchRequest
from backend.intelligence.source_registry import (
    ALLOWED_SEARCH_DOMAINS,
    classify_source,
    is_allowed_domain,
)

TAVILY_ENDPOINT = "https://api.tavily.com/search"


async def search_web(request: SearchRequest) -> dict:
    if not settings.TAVILY_API_KEY:
        raise RuntimeError("TAVILY_API_KEY is not configured.")

    payload = {
        "query": request.query,
        "search_depth": "basic",
        "topic": request.topic,
        "max_results": request.max_results,
        "include_answer": False,
        "include_raw_content": False,
        "include_published_date": True,

        # Enforce AGRICLOUD's approved-source list.
        "include_domains": ALLOWED_SEARCH_DOMAINS,
    }

    if request.time_range:
        payload["time_range"] = request.time_range

    headers = {
        "Authorization": f"Bearer {settings.TAVILY_API_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            TAVILY_ENDPOINT,
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

    results = []

    # Second security check: reject anything outside the allowlist.
    for item in data.get("results", []):
        url = item.get("url", "")
        domain = urlparse(url).hostname or ""

        if not domain or not is_allowed_domain(domain):
            continue

        domain = domain.lower().removeprefix("www.")
        classification = classify_source(domain)

        results.append({
            "title": item.get("title", "Untitled"),
            "url": url,
            "content": item.get("content", ""),
            "score": item.get("score"),
            "published_date": item.get("published_date"),
            "domain": domain,
            **classification,
        })

    return {
        "query": request.query,
        "provider": "tavily",
        "source_policy": "government_and_intergovernmental_only",
        "approved_domains": len(ALLOWED_SEARCH_DOMAINS),
        "result_count": len(results),
        "results": results,
        "request_id": data.get("request_id"),
    }
