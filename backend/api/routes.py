from fastapi import APIRouter, HTTPException

from backend.intelligence.schemas import SearchRequest
from backend.intelligence.rss_search import (
    FEEDS,
    MAX_ARTICLE_AGE_DAYS,
    search_rss_query,
)


router = APIRouter(
    prefix="/api/v1/intelligence",
    tags=["Intelligence"],
)


@router.get("/status")
async def intelligence_status():
    return {
        "module": "Live Web Intelligence",
        "provider": "Publisher RSS",
        "configured": True,
        "feed_count": len(FEEDS),
        "article_age_limit_days": MAX_ARTICLE_AGE_DAYS,
    }


@router.post("/search")
async def intelligence_search(request: SearchRequest):
    try:
        return await search_rss_query(
            query=request.query,
            max_results=request.max_results,
            include_domains=request.include_domains,
            topic=request.topic,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Publisher RSS search failed: {type(exc).__name__}",
        )
