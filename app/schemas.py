"""Request / response models."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator


class AnalyzeRequest(BaseModel):
    description: str = Field(..., min_length=30, max_length=30000)
    company_name: str = Field(..., min_length=1, max_length=300)
    company_website: str = Field("", max_length=500)
    apply_link: str = Field("", max_length=1000)
    country: str = Field("", max_length=100)
    state: str = Field("", max_length=100)
    posted_date: date | None = None

    @field_validator("description", "company_name", "company_website", "apply_link", "country", "state", mode="before")
    @classmethod
    def strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("posted_date", mode="before")
    @classmethod
    def empty_date(cls, v):
        return None if v in ("", None) else v

    @field_validator("posted_date")
    @classmethod
    def not_future(cls, v):
        if v is not None and v > date.today():
            raise ValueError("posted date cannot be in the future")
        return v
