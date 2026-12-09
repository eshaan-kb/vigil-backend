from datetime import date
from pydantic import BaseModel, Field


class ConflictEvent(BaseModel):
    conflict_name: str = Field(min_length=3, max_length=200)

    countries_involved: list[str] = Field(
        min_length=1,
        max_length=20
    )

    affected_regions: list[str] = Field(
        default_factory=list,
        max_length=30
    )

    affected_trade_routes: list[str] = Field(
        default_factory=list,
        max_length=20
    )

    description: str = Field(
        min_length=10,
        max_length=3000
    )

    event_date: date | None = None

    focus_country: str = Field(
        default="India",
        min_length=2,
        max_length=100
    )
