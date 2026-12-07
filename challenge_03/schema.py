from typing import Literal
from pydantic import BaseModel, Field, field_validator


IntentType = Literal["order", "status", "complaint", "return", "other"]
UrgencyType = Literal["low", "normal", "high", "urgent"]


class LineItem(BaseModel):
    sku: str | None = Field(
        default=None,
        description="Exact Meridian SKU if written in email (e.g. MS-VLV-0200), else null.",
    )
    description: str = Field(..., min_length=1, description="Product description.")
    quantity: int | None = Field(default=None, ge=1, description="Integer qty or null.")
    unit: str | None = Field(default=None, description="Unit (each, kit, box) or null.")


class OrderRequest(BaseModel):
    customer: str = Field(..., min_length=1, description="Customer company or sender name.")
    order_id: str | None = Field(default=None, description="Order ID like MS-10501, else null.")
    intent: IntentType = Field(..., description="Primary intent.")
    secondary_intents: list[IntentType] = Field(
        default_factory=list,
        description="Extra intents for multi-intent emails (excluding primary).",
    )
    line_items: list[LineItem] = Field(default_factory=list)
    requested_date: str | None = Field(default=None, description="YYYY-MM-DD or null.")
    urgency: UrgencyType = Field(default="normal")
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("secondary_intents")
    @classmethod
    def deduplicate_secondary(cls, v: list[IntentType], info) -> list[IntentType]:
        primary = info.data.get("intent")
        seen: list[IntentType] = []
        for item in v:
            if item != primary and item not in seen:
                seen.append(item)
        return seen
