from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter

from backend.intelligence.event_schemas import ConflictEvent

router = APIRouter(
    prefix="/api/v1/events",
    tags=["Conflict Events"],
)


@router.post("/")
async def submit_conflict_event(event: ConflictEvent):
    return {
        "system": "AGRICLOUD",
        "status": "event_received",
        "event_id": str(uuid4()),
        "received_at": datetime.now(timezone.utc).isoformat(),
        "message": (
            "Conflict details received. "
            "Ready for agricultural impact analysis."
        ),
        "event": event.model_dump(mode="json"),
        "next_stage": "agricultural_impact_analysis",
        "storage": "not_configured"
    }
