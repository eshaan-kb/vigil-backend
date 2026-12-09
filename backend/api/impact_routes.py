import httpx

from fastapi import APIRouter, HTTPException

from backend.intelligence.event_schemas import ConflictEvent
from backend.intelligence.agricultural_impact import (
    analyze_agricultural_impact,
)

router = APIRouter(
    prefix="/api/v1/impact",
    tags=["Agricultural Impact Analysis"],
)


@router.post("/analyze")
async def analyze_conflict_impact(event: ConflictEvent):
    try:
        return await analyze_agricultural_impact(event)

    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "Official-source search returned HTTP "
                f"{exc.response.status_code}."
            ),
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Unable to connect to the intelligence search provider.",
        )
