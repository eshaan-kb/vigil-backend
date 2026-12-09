import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

COMTRADE_URL = (
    "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
)

MAX_ATTEMPTS = 4
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def get_retry_delay(response, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After")

    if retry_after:
        try:
            return min(float(retry_after), 60.0)
        except ValueError:
            try:
                retry_date = parsedate_to_datetime(retry_after)

                if retry_date.tzinfo is None:
                    retry_date = retry_date.replace(
                        tzinfo=timezone.utc
                    )

                seconds = (
                    retry_date - datetime.now(timezone.utc)
                ).total_seconds()

                return max(1.0, min(seconds, 60.0))

            except (TypeError, ValueError):
                pass

    return min(5.0 * (2 ** attempt), 30.0)


def analyze_data_quality(records: list) -> dict:
    reported = sum(
        1 for r in records
        if r.get("isReported") is True
    )

    not_reported = sum(
        1 for r in records
        if r.get("isReported") is False
    )

    aggregate = sum(
        1 for r in records
        if r.get("isAggregate") is True
    )

    estimated_quantity = sum(
        1 for r in records
        if r.get("isQtyEstimated") is True
    )

    estimated_weight = sum(
        1 for r in records
        if r.get("isNetWgtEstimated") is True
        or r.get("isGrossWgtEstimated") is True
    )

    estimated_alternate_quantity = sum(
        1 for r in records
        if r.get("isAltQtyEstimated") is True
    )

    estimated_records = sum(
        1 for r in records
        if any(
            r.get(flag) is True
            for flag in (
                "isQtyEstimated",
                "isNetWgtEstimated",
                "isGrossWgtEstimated",
                "isAltQtyEstimated",
            )
        )
    )

    return {
        "total_records": len(records),
        "reported_records": reported,
        "not_reported_records": not_reported,
        "estimated_records": estimated_records,
        "estimated_quantity_records": estimated_quantity,
        "estimated_weight_records": estimated_weight,
        "estimated_alternate_quantity_records": (
            estimated_alternate_quantity
        ),
        "aggregate_records": aggregate,
        "warning": (
            "Not-reported and aggregate records must not be "
            "treated as directly reported observations. "
            "Estimated quantity and weight flags are tracked "
            "separately."
        ),
    }


async def get_india_trade_data(
    period: str = "2025",
    commodity_code: str = "3102",
    flow_code: str = "M",
) -> dict:

    params = {
        "reporterCode": 699,
        "period": period,
        "partnerCode": 0,
        "cmdCode": commodity_code,
        "flowCode": flow_code,
    }

    async with httpx.AsyncClient(timeout=40.0) as client:

        for attempt in range(MAX_ATTEMPTS):

            response = await client.get(
                COMTRADE_URL,
                params=params,
            )

            if (
                response.status_code in RETRYABLE_STATUS_CODES
                and attempt < MAX_ATTEMPTS - 1
            ):
                delay = get_retry_delay(response, attempt)
                await asyncio.sleep(delay)
                continue

            response.raise_for_status()
            data = response.json()
            break

    records = data.get("data", [])

    return {
        "source": "UN Comtrade",
        "source_url": str(response.url),
        "country": "India",
        "reporter_code": 699,
        "period": period,
        "commodity_code": commodity_code,
        "trade_flow": flow_code,
        "record_count": len(records),
        "records": records,
        "data_quality": analyze_data_quality(records),
        "retrieved_from_official_api": True,
    }
