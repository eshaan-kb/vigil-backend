from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from backend.intelligence.schemas import SearchRequest
from backend.intelligence.tavily import search_web


IMPACT_CATEGORIES = {
    "fertilizers": {
        "query": "fertilizer urea ammonia potash phosphate production exports imports supply",
        "keywords": [
            "fertilizer", "fertiliser", "urea", "ammonia",
            "potash", "phosphate", "nitrogen fertilizer",
        ],
        "description": "Fertilizer production, imports and supply",
    },
    "fuel_and_energy": {
        "query": "diesel crude oil petroleum natural gas energy prices fuel supply",
        "keywords": [
            "diesel", "crude oil", "petroleum", "natural gas",
            "fuel prices", "energy prices", "oil supply",
        ],
        "description": "Fuel and energy costs affecting farming",
    },
    "crop_and_food_trade": {
        "query": "wheat rice maize soybean sunflower edible oil grain agricultural exports imports",
        "keywords": [
            "wheat", "rice", "maize", "corn", "soybean",
            "sunflower", "edible oil", "grain exports",
            "agricultural exports", "food imports",
        ],
        "description": "Crop production and agricultural commodity trade",
    },
    "shipping_and_transport": {
        "query": "agricultural cargo grain fertilizer shipping ports freight trade routes",
        "keywords": [
            "shipping", "maritime", "freight", "port disruption",
            "shipping route", "cargo", "transport costs",
        ],
        "description": "Transport routes used for agricultural goods",
    },
    "farm_inputs": {
        "query": "seeds pesticides agrochemicals farm machinery agricultural equipment supply",
        "keywords": [
            "seeds", "pesticides", "agrochemicals",
            "farm machinery", "agricultural equipment",
            "farm inputs",
        ],
        "description": "Seeds, pesticides and machinery supply",
    },
}


DISRUPTION_TERMS = [
    "disrupted", "disruption", "blocked", "suspended",
    "shortage", "reduced exports", "halted", "interrupted",
    "restricted exports", "supply declined", "supply fell",
    "higher prices", "increased costs",
]

RISK_TERMS = [
    "may affect", "could affect", "risk of",
    "at risk", "potential impact", "potential disruption",
    "may disrupt", "could disrupt", "uncertain supply",
]


def parse_publication_date(value):
    if not value:
        return None

    try:
        parsed = parsedate_to_datetime(value)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed
    except (TypeError, ValueError, OverflowError):
        return None


def classify_evidence(result, event, category):
    title = result.get("title", "")
    content = result.get("content", "")
    text = f"{title} {content}".lower()

    conflict_terms = [
        event.conflict_name.lower(),
        *[country.lower() for country in event.countries_involved],
        *[region.lower() for region in event.affected_regions],
        *[route.lower() for route in event.affected_trade_routes],
    ]

    conflict_match = any(
        term and term in text for term in conflict_terms
    )

    if not conflict_match:
        return None

    category_keywords = IMPACT_CATEGORIES[category]["keywords"]

    if not any(keyword in text for keyword in category_keywords):
        return None

    india_match = "india" in text or "indian" in text

    published = parse_publication_date(
        result.get("published_date")
    )

    if published is None:
        freshness = "unknown"
    else:
        age_days = (
            datetime.now(timezone.utc) - published
        ).days

        freshness = (
            "recent"
            if age_days <= 365
            else "historical"
        )

    reported_disruption = any(
        term in text for term in DISRUPTION_TERMS
    )

    potential_risk = any(
        term in text for term in RISK_TERMS
    )

    if reported_disruption:
        claim_type = "source_reports_disruption"
    elif potential_risk:
        claim_type = "source_discusses_potential_risk"
    else:
        claim_type = "background_or_unclear"

    if not india_match:
        india_relevance = "global_context_only"
    else:
        india_relevance = "india_mentioned"

    if freshness == "historical":
        evidence_role = "historical_background"
    elif freshness == "unknown":
        evidence_role = "date_requires_verification"
    elif not india_match:
        evidence_role = "global_background"
    else:
        evidence_role = "current_india_relevant_evidence"

    eligible_for_review = (
        freshness == "recent"
        and india_match
        and claim_type in (
            "source_reports_disruption",
            "source_discusses_potential_risk",
        )
    )

    return {
        "title": title,
        "url": result.get("url"),
        "published_date": result.get("published_date"),
        "source": result.get("domain"),
        "source_class": result.get("source_class"),
        "category": category,
        "conflict_relevance": "matched",
        "india_relevance": india_relevance,
        "freshness": freshness,
        "source_claim_type": claim_type,
        "evidence_role": evidence_role,
        "eligible_for_manual_alert_review": eligible_for_review,
        "evidence_excerpt": content,
    }


async def analyze_agricultural_impact(event) -> dict:
    countries = ", ".join(event.countries_involved)
    regions = ", ".join(event.affected_regions) or "Not specified"
    routes = ", ".join(event.affected_trade_routes) or "Not specified"

    all_findings = []
    search_count = 0
    search_errors = []
    seen_urls = set()

    for category, details in IMPACT_CATEGORIES.items():
        query = (
            f"{event.conflict_name} {countries} "
            f"impact on {event.focus_country} farmers agriculture "
            f"{details['query']} "
            f"{regions} {routes} "
            "official government UN FAO sources"
        )[:400]

        try:
            search_result = await search_web(
                SearchRequest(
                    query=query,
                    topic="general",
                    max_results=5,
                )
            )

            search_count += 1

            for result in search_result.get("results", []):
                url = result.get("url")

                if not url or url in seen_urls:
                    continue

                seen_urls.add(url)

                finding = classify_evidence(
                    result,
                    event,
                    category,
                )

                if finding:
                    all_findings.append(finding)

        except Exception as exc:
            search_errors.append({
                "category": category,
                "error": str(exc),
            })

    category_summary = {}

    for category, details in IMPACT_CATEGORIES.items():
        matching = [
            item for item in all_findings
            if item["category"] == category
        ]

        current_india = [
            item for item in matching
            if item["evidence_role"]
            == "current_india_relevant_evidence"
        ]

        review_candidates = [
            item for item in matching
            if item["eligible_for_manual_alert_review"]
        ]

        if review_candidates:
            status = "evidence_requires_manual_review"
        elif any(
            item["freshness"] == "historical"
            and item["india_relevance"] == "india_mentioned"
            for item in matching
        ):
            status = "historical_india_evidence_only"
        elif matching:
            status = "global_or_unverified_context_only"
        else:
            status = "no_supporting_evidence_found"

        category_summary[category] = {
            "description": details["description"],
            "evidence_count": len(matching),
            "current_india_relevant_count": len(current_india),
            "manual_review_candidates": len(review_candidates),
            "status": status,
        }

    return {
        "system": "AGRICLOUD",
        "analysis_type": "conflict_to_agricultural_impact",
        "conflict_name": event.conflict_name,
        "focus_country": event.focus_country,
        "analysis_method": "targeted_official_source_evidence_screening",
        "source_policy": "government_and_intergovernmental_only",
        "searches_completed": search_count,
        "search_errors": search_errors,
        "agricultural_evidence_count": len(all_findings),
        "category_summary": category_summary,
        "findings": all_findings,
        "farmer_alerts_generated": False,
        "important_notice": (
            "Evidence matches are not proof of an impact on farmers. "
            "Historical information is retained as background. "
            "Potential and reported disruptions require manual "
            "verification before farmer-facing alerts are approved."
        ),
    }
