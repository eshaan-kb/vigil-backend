from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re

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
            "sunflower", "edible oil", "grain",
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
    "closed port", "export ban", "shipping delays",
]

RISK_TERMS = [
    "may affect", "could affect", "risk of",
    "at risk", "potential impact", "potential disruption",
    "may disrupt", "could disrupt", "uncertain supply",
    "threatens supply", "risk to exports",
]


def parse_publication_date(value):
    if not value:
        return None

    try:
        # Tavily commonly returns ISO-style dates.
        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError, OverflowError):
        pass

    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError, OverflowError):
        return None



def classify_evidence(result, event, category):
    title = result.get("title", "") or ""
    content = result.get("content", "") or ""
    full_text = f"{title}. {content}"

    def normalize(value):
        return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()

    def contains(text, phrase):
        normalized_text = normalize(text)
        normalized_phrase = normalize(phrase)
        return bool(normalized_phrase) and (
            f" {normalized_phrase} " in f" {normalized_text} "
        )

    conflict_name = event.conflict_name.strip()

    countries = [
        item.strip()
        for item in event.countries_involved
        if item.strip()
    ]

    geography = [
        item.strip()
        for item in (
            event.affected_regions + event.affected_trade_routes
        )
        if item.strip()
    ]

    keywords = IMPACT_CATEGORIES[category]["keywords"]

    # Keep title as its own sentence so a relevant headline can
    # support a nearby passage without matching the whole article.
    sentences = [
        item.strip()
        for item in re.split(r"(?<=[.!?])\s+|\n+", full_text)
        if item.strip()
    ]

    if not sentences:
        return None

    def has_event_anchor(sentence):
        if contains(sentence, conflict_name):
            return True

        if any(contains(sentence, term) for term in geography):
            return True

        country_count = sum(
            1 for country in countries
            if contains(sentence, country)
        )

        return country_count >= 2

    def has_category(sentence):
        return any(
            contains(sentence, keyword)
            for keyword in keywords
        )

    def claim_in_sentence(sentence):
        if any(
            contains(sentence, term)
            for term in DISRUPTION_TERMS
        ):
            return "source_reports_disruption"

        if any(
            contains(sentence, term)
            for term in RISK_TERMS
        ):
            return "source_discusses_potential_risk"

        return None

    # A relevant passage must connect an agricultural category
    # with disruption/risk language. An unrelated sentence elsewhere
    # in the article cannot supply the missing claim.
    relevant_passages = []

    for index, sentence in enumerate(sentences):
        if not has_category(sentence):
            continue

        claim_type = claim_in_sentence(sentence)
        if not claim_type:
            continue

        # Direct: event, category and impact in the same sentence.
        if has_event_anchor(sentence):
            relevant_passages.append({
                "index": index,
                "sentence": sentence,
                "claim_type": claim_type,
                "relevance": "direct",
            })
            continue

        # Contextual: the event anchor is in the immediately
        # adjacent sentence, not somewhere else in the article.
        adjacent_anchor = any(
            has_event_anchor(sentences[other])
            for other in (index - 1, index + 1)
            if 0 <= other < len(sentences)
        )

        if adjacent_anchor:
            relevant_passages.append({
                "index": index,
                "sentence": sentence,
                "claim_type": claim_type,
                "relevance": "contextual",
            })

    if not relevant_passages:
        return None

    # Prefer direct evidence. If relevance is equal, prefer a
    # reported disruption over a potential-risk statement.
    relevant_passages.sort(
        key=lambda item: (
            item["relevance"] == "direct",
            item["claim_type"] == "source_reports_disruption",
        ),
        reverse=True,
    )

    selected = relevant_passages[0]
    claim_type = selected["claim_type"]
    event_relevance = selected["relevance"]

    india_match = (
        contains(full_text, "India")
        or contains(full_text, "Indian")
    )

    india_relevance = (
        "india_mentioned"
        if india_match
        else "global_context_only"
    )

    published = parse_publication_date(
        result.get("published_date")
    )
    now = datetime.now(timezone.utc)

    if published is None:
        freshness = "unknown"
        age_days = None
    elif published > now:
        freshness = "future_or_invalid"
        age_days = None
    else:
        age_days = (now - published).days

        if age_days <= 90:
            freshness = "recent"
        elif age_days <= 365:
            freshness = "aging"
        else:
            freshness = "historical"

    if freshness == "future_or_invalid":
        return None

    if (
        freshness == "recent"
        and event_relevance == "direct"
        and india_match
        and claim_type == "source_reports_disruption"
    ):
        confidence = "high"
    elif (
        freshness in ("recent", "aging")
        and event_relevance in ("direct", "contextual")
    ):
        confidence = "medium"
    else:
        confidence = "low"

    if freshness == "historical":
        evidence_role = "historical_background"
    elif freshness == "unknown":
        evidence_role = "date_requires_verification"
    elif not india_match:
        evidence_role = "global_context_only"
    elif event_relevance == "contextual":
        evidence_role = "contextual_india_evidence"
    else:
        evidence_role = "current_india_relevant_evidence"

    return {
        "title": title,
        "url": result.get("url"),
        "published_date": result.get("published_date"),
        "source": result.get("domain"),
        "source_class": result.get("source_class"),
        "category": category,
        "conflict_relevance": event_relevance,
        "event_relevance": event_relevance,
        "india_relevance": india_relevance,
        "freshness": freshness,
        "age_days": age_days,
        "source_claim_type": claim_type,
        "evidence_role": evidence_role,
        "evidence_confidence": confidence,
        "eligible_for_manual_alert_review": True,
        "evidence_excerpt": selected["sentence"][:1500],
    }


async def analyze_agricultural_impact(event) -> dict:
    from backend.intelligence.rss_search import search_publisher_rss

    countries = ", ".join(event.countries_involved)
    regions = ", ".join(event.affected_regions) or "Not specified"
    routes = ", ".join(event.affected_trade_routes) or "Not specified"

    all_findings = []
    search_count = 0
    search_errors = []
    seen_urls = set()
    providers_used = []
    tavily_quota_exhausted = False

    for category, details in IMPACT_CATEGORIES.items():
        if tavily_quota_exhausted:
            break

        query = (
            f"{event.conflict_name} {countries} "
            f"impact on {event.focus_country} agriculture farmers "
            f"{details['query']} "
            f"{regions} {routes} "
            "latest developments trade supply market"
        )[:400]

        try:
            search_result = await search_web(
                SearchRequest(
                    query=query,
                    topic="general",
                    max_results=8,
                )
            )

            search_count += 1
            if "tavily" not in providers_used:
                providers_used.append("tavily")

            for result in search_result.get("results", []):
                url = result.get("url")

                if not url or url in seen_urls:
                    continue

                seen_urls.add(url)

                finding = classify_evidence(result, event, category)
                if finding:
                    all_findings.append(finding)

        except Exception as exc:
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)

            if status_code == 432:
                tavily_quota_exhausted = True
                search_errors.append({
                    "provider": "tavily",
                    "error": "HTTP 432: provider quota exhausted; switching to publisher RSS.",
                })
                break

            search_errors.append({
                "provider": "tavily",
                "category": category,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
            })

    if tavily_quota_exhausted:
        try:
            rss_result = await search_publisher_rss(event)
            search_count += 1
            providers_used.append("publisher_rss")

            search_errors.extend(rss_result.get("errors", []))

            # One verified article can be evaluated against every category.
            for result in rss_result.get("results", []):
                url = result.get("url")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)

                for category in IMPACT_CATEGORIES:
                    finding = classify_evidence(result, event, category)
                    if finding:
                        all_findings.append(finding)

        except Exception as exc:
            search_errors.append({
                "provider": "publisher_rss",
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
            })

    category_summary = {}

    for category, details in IMPACT_CATEGORIES.items():
        matching = [
            item for item in all_findings
            if item["category"] == category
        ]

        category_summary[category] = {
            "description": details["description"],
            "evidence_count": len(matching),
            "high_confidence_count": sum(
                item["evidence_confidence"] == "high"
                for item in matching
            ),
            "medium_confidence_count": sum(
                item["evidence_confidence"] == "medium"
                for item in matching
            ),
            "low_confidence_count": sum(
                item["evidence_confidence"] == "low"
                for item in matching
            ),
            "status": (
                "evidence_found"
                if matching else "no_supporting_evidence_found"
            ),
        }

    return {
        "system": "VIGIL",
        "analysis_type": "conflict_to_agricultural_impact",
        "conflict_name": event.conflict_name,
        "focus_country": event.focus_country,
        "analysis_method": "tiered_evidence_assessment",
        "source_policy": "official_and_selected_established_sources",
        "searches_completed": search_count,
        "search_providers_used": providers_used,
        "search_errors": search_errors,
        "agricultural_evidence_count": len(all_findings),
        "category_summary": category_summary,
        "findings": all_findings,
        "farmer_alerts_generated": False,
        "important_notice": (
            "Evidence is classified by relevance, freshness and "
            "confidence. Low-confidence evidence is retained for "
            "information but is not proof of an impact on India. "
            "All farmer-facing alerts require human approval."
        ),
    }
