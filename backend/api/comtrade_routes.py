import asyncio
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException, Query

from backend.intelligence.comtrade import get_india_trade_data

router = APIRouter(
    prefix="/api/v1/data",
    tags=["Official Government Data", "AGRICLOUD Alerts"],
)

FERTILIZER_GROUPS = {
    "nitrogenous": "3102",
    "phosphatic": "3103",
    "potassic": "3104",
    "other_and_mixed": "3105",
}


async def fetch_fertilizer_categories(period, flow_code):
    categories = {}

    for name, code in FERTILIZER_GROUPS.items():
        try:
            categories[name] = await get_india_trade_data(
                period=period,
                commodity_code=code,
                flow_code=flow_code,
            )
        except httpx.HTTPStatusError as exc:
            categories[name] = {
                "status": "unavailable",
                "error": f"UN Comtrade HTTP {exc.response.status_code}",
                "commodity_code": code,
            }
        except httpx.RequestError:
            categories[name] = {
                "status": "unavailable",
                "error": "Could not connect to UN Comtrade",
                "commodity_code": code,
            }

        await asyncio.sleep(2)

    return categories


@router.get("/comtrade")
async def comtrade_search(
    period: str = Query("2025", pattern=r"^\d{4}$"),
    commodity_code: str = Query(
        "3102",
        pattern=r"^(TOTAL|[0-9]{2,6})$",
    ),
    flow_code: str = Query("M", pattern=r"^(M|X)$"),
):
    try:
        return await get_india_trade_data(
            period=period,
            commodity_code=commodity_code,
            flow_code=flow_code,
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"UN Comtrade returned HTTP {exc.response.status_code}",
        )
    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to UN Comtrade.",
        )


@router.get("/comtrade/fertilizers")
async def fertilizer_trade(
    period: str = Query("2025", pattern=r"^\d{4}$"),
    flow_code: str = Query("M", pattern=r"^(M|X)$"),
):
    categories = await fetch_fertilizer_categories(period, flow_code)

    return {
        "source": "UN Comtrade",
        "country": "India",
        "reporter_code": 699,
        "period": period,
        "trade_flow": flow_code,
        "category_count": len(categories),
        "categories": categories,
    }


@router.get("/comtrade/fertilizers/alert")
async def fertilizer_alert(
    period: str = Query("2025", pattern=r"^\d{4}$"),
    flow_code: str = Query("M", pattern=r"^(M|X)$"),
):
    categories = await fetch_fertilizer_categories(period, flow_code)

    received = []
    unavailable = []
    aggregate = []
    not_reported = []
    quantity_unavailable = []

    for name, result in categories.items():
        if result.get("status") == "unavailable":
            unavailable.append(name)
            continue

        received.append(name)

        for record in result.get("records", []):
            if record.get("isAggregate") is True:
                aggregate.append(name)

            if record.get("isReported") is False:
                not_reported.append(name)

            qty = record.get("qty")
            value = record.get("primaryValue")

            if (qty is None or qty <= 0) and value and value > 0:
                quantity_unavailable.append(name)

    alert = {
        "system": "AGRICLOUD",
        "alert_id": f"FERT-DATA-{period}",
        "alert_type": "data_quality",
        "severity": "warning",
        "status": "active",
        "title": "Fertilizer import data requires verification",
        "message": (
            f"UN Comtrade returned data for {len(received)} of "
            f"{len(FERTILIZER_GROUPS)} fertilizer categories for "
            f"{period}. Some records are aggregate or not directly "
            "reported. These figures should not be treated as "
            "confirmed supply disruptions."
        ),
        "observed_data": {
            "period": period,
            "categories_received": received,
            "categories_unavailable": unavailable,
            "aggregate_categories": sorted(set(aggregate)),
            "not_reported_categories": sorted(set(not_reported)),
            "quantity_unavailable_categories": sorted(
                set(quantity_unavailable)
            ),
        },
        "farmer_impact": (
            "No confirmed fertilizer shortage or price increase "
            "can be inferred from these records alone."
        ),
        "recommended_action": (
            "Cross-check fertilizer availability and prices against "
            "official Indian government sources."
        ),
        "source": "UN Comtrade",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    return alert
