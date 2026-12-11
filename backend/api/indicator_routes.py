import asyncio
import re
from datetime import datetime, timezone
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Query, Body

from backend.intelligence.rss_search import search_indicator_rss
from backend.intelligence.world_bank_markets import get_world_bank_benchmarks

router = APIRouter(
    prefix="/api/v1/indicators",
    tags=["Markets and Agricultural Indicators"],
)


def indicator_profile(indicator, category):
    name = indicator.lower()
    group = category.lower()

    if any(x in name for x in ["rainfall", "temperature", "humidity",
        "monsoon", "heatwave", "cold wave", "cyclone", "enso",
        "el niño", "la niña", "drought", "flood", "dip"]):
        return {
            "type": "weather",
            "current": "Latest reported conditions",
            "forecast": "Weather forecast and outlook",
            "change": "Reported weather change",
            "unit": "As reported by source",
        }

    if any(x in name for x in ["reservoir", "groundwater",
        "river water", "soil moisture", "irrigation"]):
        return {
            "type": "water",
            "current": "Latest water level or availability",
            "forecast": "Water availability outlook",
            "change": "Reported change in water levels",
            "unit": "Level, storage or capacity",
        }

    if any(x in name for x in ["disease", "locust", "armyworm",
        "rust", "bollworm", "blast", "red rot", "outbreak"]):
        return {
            "type": "disease",
            "current": "Latest outbreak or disease status",
            "forecast": "Spread and risk outlook",
            "change": "Reported change in outbreak risk",
            "unit": "Affected area, cases or risk status",
        }

    if any(x in name for x in ["policy", "msp", "subsid", "budget",
        "export ban", "import restriction", "taxation",
        "agreement", "sanction", "announcement"]):
        return {
            "type": "policy",
            "current": "Latest policy or announcement",
            "forecast": "Expected policy developments",
            "change": "Latest policy change",
            "unit": "Policy status",
        }

    if any(x in name for x in ["import", "export", "trade",
        "stocks", "reserves", "volume", "food security"]):
        return {
            "type": "trade",
            "current": "Latest trade or stock figures",
            "forecast": "Trade and supply outlook",
            "change": "Reported trade or stock change",
            "unit": "Volume, quantity or value",
        }

    if any(x in name for x in ["shipping", "strait", "canal",
        "port", "freight", "container", "transport",
        "supply-chain", "congestion"]):
        return {
            "type": "logistics",
            "current": "Latest logistics and route status",
            "forecast": "Shipping and transport outlook",
            "change": "Reported logistics change",
            "unit": "Cost, capacity or status",
        }

    if any(x in name for x in ["price", "crude", "brent", "wti",
        "diesel", "petrol", "gas", "lng", "lpg", "coal",
        "electricity", "fertilizer", "urea", "dap", "mop",
        "sulphur", "phosphate", "seed", "tractor", "machinery",
        "wages", "labour", "costs", "coconut", "cotton",
        "rice", "wheat", "maize", "barley", "sorghum",
        "millet", "chana", "urad", "moong", "masoor",
        "tur", "soybean", "groundnut", "mustard", "sunflower",
        "sugarcane", "jute"]):
        return {
            "type": "market",
            "current": "Latest reported market price or value",
            "forecast": "Published price forecast or market outlook",
            "change": "Reported price change",
            "unit": "Currency and unit as reported by source",
        }

    if any(x in name for x in ["inflation", "index", "gdp",
        "exchange rate", "dollar", "commodity prices"]):
        return {
            "type": "economic",
            "current": "Latest reported economic value",
            "forecast": "Economic forecast and outlook",
            "change": "Reported percentage or index change",
            "unit": "Index, percentage or currency",
        }

    if any(x in name for x in ["production", "yield", "land",
        "fertility", "degradation", "erosion", "availability"]):
        return {
            "type": "production",
            "current": "Latest production or resource estimate",
            "forecast": "Production and availability outlook",
            "change": "Reported production or resource change",
            "unit": "Quantity, area or percentage",
        }

    return {
        "type": "general",
        "current": "Latest reported information",
        "forecast": "Forecast and future outlook",
        "change": "Reported change or development",
        "unit": "As reported by source",
    }


def make_query(indicator, category, profile, outlook=False):
    common = f'"{indicator}" India agriculture'

    if profile["type"] == "market":
        subject = "market price rate mandi wholesale retail"
    elif profile["type"] == "weather":
        subject = "observed conditions IMD forecast"
    elif profile["type"] == "water":
        subject = "latest storage water level capacity reservoir"
    elif profile["type"] == "disease":
        subject = "outbreak affected regions surveillance"
    elif profile["type"] == "policy":
        subject = "government announcement official policy"
    elif profile["type"] == "trade":
        subject = "latest trade statistics supply stocks"
    elif profile["type"] == "logistics":
        subject = "route status shipping freight port"
    elif profile["type"] == "economic":
        subject = "latest official data statistics"
    elif profile["type"] == "production":
        subject = "latest estimate agricultural statistics"
    else:
        subject = "latest developments data report"

    if outlook:
        subject += " forecast projection outlook expected trend"
    else:
        subject += " latest report current figures"

    return f"{common} {subject} {category}"


def is_forward_looking_sentence(sentence):
    """Return True only for explicit forward-looking claims."""
    text = sentence.lower()

    patterns = [
        r"\bforecast(?:s|ed|ing)?\b",
        r"\bproject(?:ed|ion|ions)\b",
        r"\bexpected to\b",
        r"\bexpects? to\b",
        r"\bpredict(?:ed|s|ion|ions)\b",
        r"\blikely to\b",
        r"\bunlikely to\b",
        r"\bwill (?:rise|fall|increase|decrease|grow|decline|remain|reach|drop|improve|worsen)\b",
        r"\bmay (?:rise|fall|increase|decrease|grow|decline|remain|reach|drop|improve|worsen)\b",
        r"\bcould (?:rise|fall|increase|decrease|grow|decline|remain|reach|drop|improve|worsen|undermine|affect|impact)\b",
        r"\bnext (?:month|quarter|year|season|week)\b",
        r"\bin the coming (?:months|weeks|years|season)\b",
        r"\bby 20\d{2}\b",
    ]

    return any(re.search(pattern, text) for pattern in patterns)


def sentences_from_results(results, indicator, outlook_only=False):
    """Extract observations only when the sentence directly concerns the indicator."""
    aliases = {
        "rice": ["rice", "paddy", "basmati", "non-basmati", "nonbasmati"],
        "wheat": ["wheat"],
        "maize": ["maize", "corn"],
        "groundnut": ["groundnut", "peanut"],
        "soybean": ["soybean", "soya"],
        "mustard": ["mustard", "rapeseed"],
    }

    normalized_indicator = indicator.lower().strip()
    relevance_terms = aliases.get(
        normalized_indicator,
        [normalized_indicator]
    )

    generic_terms = {
        "price", "prices", "market", "markets", "index", "latest",
        "current", "report", "reported", "india", "agriculture",
        "data", "value", "status", "outlook", "forecast",
        "production", "trade", "level", "levels"
    }

    if normalized_indicator not in aliases:
        words = re.findall(r"[a-zA-Z0-9]+", normalized_indicator)
        meaningful_words = [
            word for word in words
            if word not in generic_terms and len(word) > 1
        ]
        if meaningful_words:
            relevance_terms = meaningful_words

    def matching_terms(sentence):
        lower = sentence.lower()
        return [
            term for term in relevance_terms
            if re.search(
                r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])",
                lower
            )
        ]

    output = []

    for result in results:
        title = result.get("title", "") or ""
        content = result.get("content", "") or ""

        # Do not let a relevant headline make unrelated article sentences qualify.
        sentences = re.split(r"(?<=[.!?])\\s+|\\n+", content)

        for sentence in sentences:
            sentence = re.sub(r"\\s+", " ", sentence).strip()
            if len(sentence) < 35:
                continue

            matched_terms = matching_terms(sentence)

            # Direct sentence-level relevance is mandatory.
            if not matched_terms:
                continue

            if outlook_only and not is_forward_looking_sentence(sentence):
                continue

            lower = sentence.lower()
            has_number = bool(re.search(
                r"\\d[\\d,.]*(?:\\s*(?:%|percent|tonnes?|tons?|kg|"
                r"quintals?|lakh|crore|million|billion|mm|cm|"
                r"metres?|meters?|rupees?|rs\\.?|₹|usd|dollars?|"
                r"barrels?|mw|gw|mcm|tcm))",
                lower
            ))

            output.append({
                "text": sentence[:700],
                "title": title,
                "url": result.get("url"),
                "domain": result.get("domain"),
                "published_date": result.get("published_date"),
                "score": result.get("score"),
                "has_number": has_number,
            })

    output.sort(
        key=lambda item: (
            item["has_number"],
            len(matching_terms(item["text"])),
            item.get("score") or 0,
        ),
        reverse=True,
    )

    unique = []
    seen = set()

    for item in output:
        key = item["text"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)

        if len(unique) >= 5:
            break

    return unique


def find_change_observation(observations):
    change_terms = [
        "increased", "decreased", "rose", "fell", "declined",
        "up by", "down by", "growth of", "drop of",
        "increase of", "decrease of", "higher than",
        "lower than", "compared with", "compared to",
    ]

    for item in observations:
        text = item["text"].lower()
        has_percent = bool(re.search(
            r"\d+(?:\.\d+)?\s*(?:%|percent)", text
        ))
        if has_percent and any(term in text for term in change_terms):
            return item

    return None


@router.get("/research")
async def research_indicator(
    indicator: str = Query(..., min_length=2, max_length=120),
    category: str = Query("Agriculture", max_length=100),
):
    indicator = indicator.strip()
    category = category.strip()
    profile = indicator_profile(indicator, category)

    try:
        rss_data = await search_indicator_rss(indicator, category)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Publisher RSS research failed: {type(exc).__name__}",
        )

    current_results = rss_data.get("results", [])

    current_observations = sentences_from_results(
        current_results, indicator
    )
    forecast_observations = sentences_from_results(
        current_results, indicator, outlook_only=True
    )

    forecast_urls = {
        item.get("url")
        for item in forecast_observations
        if item.get("url")
    }
    forecast_information = [
        result for result in current_results
        if result.get("url") in forecast_urls
    ]

    change_observation = find_change_observation(current_observations)

    return {
        "system": "VIGIL",
        "indicator": indicator,
        "category": category,
        "indicator_type": profile["type"],
        "labels": profile,
        "focus_country": "India",
        "status": "research_complete",
        "research_provider": "publisher_rss",
        "search_errors": rss_data.get("errors", []),
        "current_information": current_results,
        "forecast_information": forecast_information,
        "current_observations": current_observations,
        "forecast_observations": forecast_observations,
        "change_observation": change_observation,
        "current_result_count": len(current_results),
        "forecast_result_count": len(forecast_information),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": (
            "Information is extracted from the linked articles and reports. "
            "Figures are reported values, not independently verified live "
            "market quotations. Forecasts are shown only when sources "
            "publish an explicit forward-looking statement relevant to "
            "the selected indicator. No unsupported figures are generated."
        ),
    }


# Background indicator research jobs.
# Jobs continue independently of the browser connection.
_bulk_research_jobs = {}


async def _run_bulk_indicator_research(job_id, indicators):
    job = _bulk_research_jobs[job_id]
    semaphore = asyncio.Semaphore(3)

    async def research_one(item):
        async with semaphore:
            if job["stop_requested"]:
                return

            name = item["name"]
            category = item["category"]

            try:
                result = await research_indicator(name, category)
                job["results"][name] = result
                job["completed"] += 1

            except Exception as exc:
                job["failed"] += 1
                job["errors"][name] = str(exc)

    try:
        await asyncio.gather(
            *(research_one(item) for item in indicators)
        )

        job["status"] = (
            "stopped" if job["stop_requested"] else "completed"
        )

    except Exception as exc:
        job["status"] = "failed"
        job["error"] = str(exc)

    job["finished_at"] = datetime.now(timezone.utc).isoformat()


@router.post("/research-all")
async def start_bulk_indicator_research(payload: dict = Body(...)):
    indicators = payload.get("indicators")

    if not isinstance(indicators, list) or not indicators:
        raise HTTPException(
            status_code=400,
            detail="A non-empty indicators list is required."
        )

    if len(indicators) > 200:
        raise HTTPException(
            status_code=400,
            detail="A maximum of 200 indicators is allowed."
        )

    cleaned = []

    for item in indicators:
        if not isinstance(item, dict):
            continue

        name = str(item.get("name", "")).strip()
        category = str(item.get("category", "Agriculture")).strip()

        if 2 <= len(name) <= 120 and len(category) <= 100:
            cleaned.append({"name": name, "category": category})

    if not cleaned:
        raise HTTPException(
            status_code=400,
            detail="No valid indicators were supplied."
        )

    job_id = str(uuid4())

    _bulk_research_jobs[job_id] = {
        "job_id": job_id,
        "status": "running",
        "total": len(cleaned),
        "completed": 0,
        "failed": 0,
        "stop_requested": False,
        "results": {},
        "errors": {},
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": None,
    }

    asyncio.create_task(_run_bulk_indicator_research(job_id, cleaned))

    return {
        "job_id": job_id,
        "status": "running",
        "total": len(cleaned),
        "message": "Background research started."
    }


@router.get("/research-all/{job_id}")
async def get_bulk_indicator_research(job_id: str):
    job = _bulk_research_jobs.get(job_id)

    if not job:
        raise HTTPException(status_code=404, detail="Research job not found.")

    return job


@router.post("/research-all/{job_id}/stop")
async def stop_bulk_indicator_research(job_id: str):
    job = _bulk_research_jobs.get(job_id)

    if not job:
        raise HTTPException(status_code=404, detail="Research job not found.")

    if job["status"] == "running":
        job["stop_requested"] = True
        job["status"] = "stopping"

    return {
        "job_id": job_id,
        "status": job["status"],
        "message": "The job will stop after currently running requests finish."
    }

@router.get("/market-benchmarks/world-bank")
async def get_world_bank_market_benchmarks():
    """Return global monthly commodity benchmarks from the World Bank."""
    try:
        return await get_world_bank_benchmarks()

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                "World Bank benchmark source returned HTTP "
                f"{exc.response.status_code}."
            ),
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Unable to connect to the World Bank benchmark source.",
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Unable to process World Bank benchmark data: {exc}",
        )

