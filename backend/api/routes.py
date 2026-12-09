import httpx

from fastapi import APIRouter, HTTPException

from backend.config import settings
from backend.intelligence.schemas import SearchRequest
from backend.intelligence.tavily import search_web


router = APIRouter(
    prefix="/api/v1/intelligence",
    tags=["Intelligence"],
)


@router.get("/status")
async def intelligence_status():
    return {
        "module": "Live Web Intelligence",
        "provider": "Tavily",
        "configured": bool(settings.TAVILY_API_KEY),
    }


@router.post("/search")
async def intelligence_search(request: SearchRequest):
    try:
        return await search_web(request)

    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "Search provider returned HTTP "
                f"{exc.response.status_code}. "
                "Check API credentials and usage limits."
            ),
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Unable to connect to the search provider.",
        )
