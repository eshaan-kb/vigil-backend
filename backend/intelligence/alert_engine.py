from uuid import uuid4
from datetime import datetime, timezone


CONFIDENCE_ORDER = {
    "high": 3,
    "medium": 2,
    "low": 1,
}

FRESHNESS_ORDER = {
    "recent": 4,
    "aging": 3,
    "unknown": 2,
    "historical": 1,
}


def generate_alerts(event, findings: list) -> list:
    """
    Generate alerts from retrieved evidence only.
    One strongest evidence item is selected per category.
    No source evidence means no alert.
    """

    candidates = {}

    for finding in findings:
        if not finding.get("eligible_for_manual_alert_review"):
            continue

        claim_type = finding.get("source_claim_type")
        if claim_type not in (
            "source_reports_disruption",
            "source_discusses_potential_risk",
        ):
            continue

        category = finding.get("category")
        if not category:
            continue

        confidence = finding.get("evidence_confidence", "low")
        freshness = finding.get("freshness", "unknown")
        relevance = finding.get("event_relevance", "contextual")

        score = (
            CONFIDENCE_ORDER.get(confidence, 1) * 100
            + FRESHNESS_ORDER.get(freshness, 1) * 10
            + (1 if relevance == "direct" else 0)
        )

        previous = candidates.get(category)
        if previous is None or score > previous[0]:
            candidates[category] = (score, finding)

    alerts = []

    for category, (_, finding) in candidates.items():
        confidence = finding.get("evidence_confidence", "low")
        claim_type = finding.get("source_claim_type")

        if claim_type == "source_reports_disruption":
            assessment = "The source reports a disruption."
        else:
            assessment = "The source discusses a potential risk."

        india_relevance = finding.get("india_relevance")
        if india_relevance == "india_mentioned":
            india_note = (
                "India is mentioned in the retrieved evidence; "
                "the exact impact still requires verification."
            )
        else:
            india_note = (
                "The retrieved evidence is global or regional; "
                "a direct impact on India has not been established."
            )

        excerpt = (
            finding.get("evidence_excerpt")
            or finding.get("title")
            or "No article excerpt was returned by the source."
        )

        message = (
            f"{assessment} {india_note} "
            f"Evidence: {excerpt[:900]}"
        )

        alerts.append({
            "alert_id": str(uuid4()),
            "system": "VIGIL",
            "alert_type": "evidence_based_agricultural_risk",
            "category": category,
            "severity": "unassessed",
            "confidence": confidence,
            "status": "pending_manual_review",
            "title": (
                finding.get("title")
                or f"Evidence found: {category.replace('_', ' ')}"
            ),
            "message": message,
            "focus_country": event.focus_country,
            "conflict_name": event.conflict_name,
            "evidence": {
                "claim_type": claim_type,
                "source": finding.get("source"),
                "source_class": finding.get("source_class"),
                "source_url": finding.get("url"),
                "published_date": finding.get("published_date"),
                "excerpt": excerpt,
                "freshness": finding.get("freshness"),
                "age_days": finding.get("age_days"),
                "event_relevance": finding.get("event_relevance"),
                "india_relevance": india_relevance,
                "confidence": confidence,
            },
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "requires_human_approval": True,
            "automatically_published": False,
        })

    return alerts
