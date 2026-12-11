import asyncio
import time
from datetime import datetime, timezone
from io import BytesIO

import httpx
from openpyxl import load_workbook


WORLD_BANK_URL = (
    "https://thedocs.worldbank.org/en/doc/"
    "74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/"
    "CMO-Historical-Data-Monthly.xlsx"
)

CACHE_SECONDS = 6 * 60 * 60

COMMODITIES = {
    "crude_oil": ("Crude oil, average", "USD/barrel"),
    "brent_crude": ("Crude oil, Brent", "USD/barrel"),
    "maize": ("Maize", "USD/metric tonne"),
    "rice_thai_5_percent": ("Rice, Thai 5%", "USD/metric tonne"),
    "rice_vietnamese_5_percent": ("Rice, Viet Namese 5%", "USD/metric tonne"),
    "wheat_us_srw": ("Wheat, US SRW", "USD/metric tonne"),
    "wheat_us_hrw": ("Wheat, US HRW", "USD/metric tonne"),
    "cotton_a_index": ("Cotton, A Index", "USD/kg"),
    "urea": ("Urea", "USD/metric tonne"),
    "dap": ("DAP", "USD/metric tonne"),
    "tsp": ("TSP", "USD/metric tonne"),
    "phosphate_rock": ("Phosphate rock", "USD/metric tonne"),
    "potassium_chloride": ("Potassium chloride **", "USD/metric tonne"),
}

_cache = None
_cache_expires_at = 0.0
_cache_lock = asyncio.Lock()


def _parse_workbook(content):
    workbook = load_workbook(
        BytesIO(content),
        read_only=True,
        data_only=True,
    )

    try:
        if "Monthly Prices" not in workbook.sheetnames:
            raise ValueError("World Bank workbook is missing Monthly Prices.")

        sheet = workbook["Monthly Prices"]

        header_row = next(
            sheet.iter_rows(min_row=5, max_row=5, values_only=True)
        )
        unit_row = next(
            sheet.iter_rows(min_row=6, max_row=6, values_only=True)
        )

        columns = {
            str(value).strip(): index
            for index, value in enumerate(header_row)
            if value is not None
        }

        date_column = 0
        observations = []

        for row in sheet.iter_rows(min_row=7, values_only=True):
            if not row or len(row) <= date_column:
                continue

            period = row[date_column]
            if not isinstance(period, str):
                continue

            period = period.strip()
            if len(period) != 7 or "M" not in period:
                continue

            year, month = period.split("M", 1)
            if not year.isdigit() or not month.isdigit():
                continue

            month_number = int(month)
            if not 1 <= month_number <= 12:
                continue

            observations.append((period, row))

        if not observations:
            raise ValueError("No monthly observations found in World Bank workbook.")

        observations.sort(key=lambda item: item[0])

        results = {}

        for key, (column_name, expected_unit) in COMMODITIES.items():
            column_index = columns.get(column_name)

            if column_index is None:
                # Handle source labels that may include footnote markers.
                normalized = column_name.replace(" **", "").strip().lower()
                column_index = next(
                    (
                        index for name, index in columns.items()
                        if name.replace(" **", "").strip().lower() == normalized
                    ),
                    None,
                )

            if column_index is None:
                continue

            actual_unit = (
                str(unit_row[column_index]).strip()
                if column_index < len(unit_row)
                and unit_row[column_index] is not None
                else expected_unit
            )

            series = []
            for period, row in observations:
                if column_index >= len(row):
                    continue

                value = row[column_index]
                if isinstance(value, (int, float)):
                    year, month = period.split("M", 1)
                    series.append({
                        "period": f"{year}-{month}",
                        "value": float(value),
                    })

            if not series:
                continue

            latest = series[-1]
            previous = series[-2] if len(series) >= 2 else None

            change = None
            percentage_change = None

            if previous is not None:
                change = latest["value"] - previous["value"]
                if previous["value"] != 0:
                    percentage_change = (
                        change / previous["value"]
                    ) * 100

            results[key] = {
                "name": column_name.replace(" **", ""),
                "unit": actual_unit,
                "latest": latest,
                "previous": previous,
                "absolute_change": change,
                "percentage_change": percentage_change,
                "history": series[-24:],
            }

        if not results:
            raise ValueError("No supported commodity series could be extracted.")

        return {
            "system": "VIGIL",
            "provider": "World Bank Commodity Markets (Pink Sheet)",
            "source_type": "global_monthly_benchmark",
            "source_url": WORLD_BANK_URL,
            "focus_country": "India",
            "country_price_data": False,
            "causal_attribution": False,
            "observation_count": len(observations),
            "latest_observation_period": observations[-1][0],
            "commodities": results,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "notice": (
                "These are global monthly benchmark prices, not Indian "
                "mandi, wholesale or retail prices. Price movements alone "
                "do not establish that a conflict caused a change."
            ),
        }
    finally:
        workbook.close()


async def get_world_bank_benchmarks():
    global _cache, _cache_expires_at

    if _cache is not None and time.monotonic() < _cache_expires_at:
        return _cache

    async with _cache_lock:
        if _cache is not None and time.monotonic() < _cache_expires_at:
            return _cache

        async with httpx.AsyncClient(
            timeout=35,
            follow_redirects=True,
            headers={"User-Agent": "VIGIL agricultural market monitoring"},
        ) as client:
            response = await client.get(WORLD_BANK_URL)
            response.raise_for_status()

        if not response.content.startswith(b"PK"):
            raise ValueError("World Bank response is not a valid XLSX workbook.")

        parsed = await asyncio.to_thread(
            _parse_workbook,
            response.content,
        )

        _cache = parsed
        _cache_expires_at = time.monotonic() + CACHE_SECONDS

        return _cache
