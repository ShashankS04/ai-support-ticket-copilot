"""Pydantic models describing a taxonomy config file (PRD 5.3).

This is the validated, in-memory representation of a client's taxonomy YAML.
Phase 1 builds the triage agent's dynamic output schema and system prompt from
these objects, so keeping them strongly typed pays off downstream.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Category(BaseModel):
    id: str
    label: str
    # `description` gives the LLM semantic grounding, not just a bare label to guess at.
    description: str


class UrgencyLevel(BaseModel):
    id: str
    sla_hours: int
    escalation_required: bool = False


class TaxonomyConfig(BaseModel):
    version: int
    client: str
    categories: list[Category] = Field(min_length=1)
    urgency_levels: list[UrgencyLevel] = Field(min_length=1)

    @property
    def category_ids(self) -> list[str]:
        return [c.id for c in self.categories]

    @property
    def urgency_ids(self) -> list[str]:
        return [u.id for u in self.urgency_levels]
