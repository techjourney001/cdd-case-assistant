"""The shapes the language model must return."""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Action(StrEnum):
    STANDARD_REVIEW = "standard_review"
    REQUEST_INFORMATION = "request_information"
    ENHANCED_REVIEW = "enhanced_review"
    ESCALATE = "escalate"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Statement(Strict):
    text: str = Field(description="One sentence. Every number and date in it comes from the cited evidence.")
    evidence: list[str] = Field(description="The ids of the evidence that supports the sentence, such as E3 or T1.")


class Report(Strict):
    summary: list[Statement] = Field(description="Two to four sentences: who the customer is and why the case matters.")
    findings: list[Statement] = Field(description="One sentence for each separate issue, the most serious first.")
    recommended_action: Action
    reason: Statement = Field(description="Why this action, in one sentence.")
    next_steps: list[str] = Field(description="Two to five checks for the analyst. No facts or figures.")


class Answer(Strict):
    answered: bool = Field(description="False if the evidence does not answer the question.")
    statements: list[Statement] = Field(description="The answer. Empty if answered is false.")
