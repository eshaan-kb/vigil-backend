from pydantic import BaseModel, Field
from typing import Literal


class SearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=400)

    topic: Literal["general", "news", "finance"] = "general"

    time_range: Literal[
        "day", "week", "month", "year"
    ] | None = None

    max_results: int = Field(default=8, ge=1, le=10)

    include_domains: list[str] = Field(
        default_factory=list,
        max_length=20
    )


class SearchResult(BaseModel):
    title: str
    url: str
    content: str
    score: float | None = None
    published_date: str | None = None
    domain: str
    source_class: str
    is_official_indian_source: bool
