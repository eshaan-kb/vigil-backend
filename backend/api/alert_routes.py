from fastapi import APIRouter, HTTPException

from backend.intelligence.event_schemas import ConflictEvent
from backend.intelligence.agricultural_impact import (
    analyze_agricultural_impact,
)
from backend.intelligence.alert_engine import generate_alerts

router = APIRouter(
    prefix="/api/v1/alerts",
    tags=["VIGIL Alert Engine"],
)


@router.post("/generate")
async def generate_agricultural_alerts(event: ConflictEvent):
    try:
        analysis = await analyze_agricultural_impact(event)

        alerts = generate_alerts(
            event,
            analysis.get("findings", []),
        )

        return {
            "system": "VIGIL",
            "engine": "evidence_based_alert_generation",
            "status": (
                "drafts_generated"
                if alerts
                else "no_eligible_alerts"
            ),
            "generated_count": len(alerts),
            "pending_approval_count": len(alerts),
            "published_count": 0,
            "alerts": alerts,
            "analysis_summary": {
                "searches_completed": analysis.get(
                    "searches_completed", 0
                ),
                "evidence_count": analysis.get(
                    "agricultural_evidence_count", 0
                ),
                "search_errors": analysis.get("search_errors", []),
            },
            "notice": (
                "Alerts are evidence-based drafts. "
                "Human verification and approval are required "
                "before publication."
            ),
        }

    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Alert generation failed: {str(exc)}",
        )
