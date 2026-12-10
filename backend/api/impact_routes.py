import httpx

from fastapi import APIRouter, HTTPException

from backend.intelligence.event_schemas import ConflictEvent
from backend.intelligence.agricultural_impact import (
    analyze_agricultural_impact,
)
from backend.intelligence.alert_engine import generate_alerts

router = APIRouter(
    prefix="/api/v1/impact",
    tags=["Agricultural Impact Analysis"],
)


@router.post("/analyze")
async def analyze_conflict_impact(event: ConflictEvent):
    try:
        analysis = await analyze_agricultural_impact(event)

        alerts = generate_alerts(
            event,
            analysis.get("findings", []),
        )

        analysis["alerts"] = alerts
        analysis["generated_alert_count"] = len(alerts)
        analysis["pending_approval_count"] = len(alerts)
        analysis["published_count"] = 0

        return analysis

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
