"""One small interface over the language models: OpenAI, Claude, or an offline template that needs no account."""
from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import ValidationError

from case_assistant.config import MAX_OUTPUT_TOKENS, MODELS, PRICES
from case_assistant.evidence import Evidence
from case_assistant.schemas import Action, Answer, Report, Statement


class ModelError(RuntimeError):
    """The provider gave no usable answer. The person sees this message; nothing is saved as a report."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        price_in, price_out = PRICES[self.model]
        return (self.input_tokens * price_in + self.output_tokens * price_out) / 1_000_000


class OpenAIModel:
    def __init__(self, model: str):
        import openai
        self.errors, self.model, self.client = openai.OpenAIError, model, openai.OpenAI(timeout=90)

    def generate(self, system: str, user: str, schema: type, **_) -> tuple[Report | Answer, Usage]:
        try:
            response = self.client.responses.parse(model=self.model, instructions=system, input=user, text_format=schema,
                                                   max_output_tokens=MAX_OUTPUT_TOKENS, store=False)
        except (self.errors, ValidationError) as error:
            raise ModelError(f"OpenAI: {type(error).__name__}") from error
        usage = Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.status != "completed" or response.output_parsed is None:
            raise ModelError(f"OpenAI gave no usable answer ({response.status})", usage)
        return response.output_parsed, usage


class ClaudeModel:
    def __init__(self, model: str):
        import anthropic
        self.errors, self.model, self.client = anthropic.AnthropicError, model, anthropic.Anthropic(timeout=90)

    def generate(self, system: str, user: str, schema: type, **_) -> tuple[Report | Answer, Usage]:
        try:
            response = self.client.beta.messages.parse(
                model=self.model, max_tokens=MAX_OUTPUT_TOKENS, system=system, output_format=schema,
                output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": user}])
        except (self.errors, ValidationError, ValueError) as error:
            raise ModelError(f"Claude: {type(error).__name__}") from error
        usage = Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ModelError(f"Claude gave no usable answer ({response.stop_reason})", usage)
        return response.parsed_output, usage


class OfflineModel:
    """Writes the report from templates. For demos, tests, and as the fallback when a model's report fails the checks."""

    KEYWORDS = {"structuring": r"9,?000|threshold|structur|just below", "high_risk_country": r"high.?risk countr|country [abc]\b",
                "large": r"large|biggest|unusual", "overdue": r"overdue|last review|review due|next review",
                "review": r"overdue|last review|review due|next review", "gap": r"missing|incomplete",
                "owners": r"owner", "activity": r"how many payments|total received|total sent",
                "link": r"shared address|same address"}

    def __init__(self, model: str = MODELS["offline"]):
        self.model = model

    def generate(self, system: str, user: str, schema: type, *, evidence: list[Evidence], minimum: Action | None = None,
                 question: str = "") -> tuple[Report | Answer, Usage]:
        if schema is Answer:
            found = [e for e in evidence if re.search(self.KEYWORDS.get(e.kind, r"(?!)"), question, re.I)]
            return Answer(answered=bool(found), statements=[self._short(e) for e in found]), Usage(self.model)
        order = ["structuring", "high_risk_country", "large", "overdue", "gap", "link", "name_match"]
        issues = sorted((e for e in evidence if e.kind in order), key=lambda e: order.index(e.kind))
        profile = [e for e in evidence if e.kind in ("profile", "activity")]
        serious = [e for e in issues if e.kind in order[:5]]
        cited = [e.id for e in serious] or [evidence[0].id]
        reasons = {Action.ESCALATE: "The pattern of incoming payments needs a decision by the nominated officer.",
                   Action.ENHANCED_REVIEW: "The risk rating or the payments call for a closer review.",
                   Action.REQUEST_INFORMATION: "Required information is missing.",
                   Action.STANDARD_REVIEW: "The periodic review needs to be completed."}
        steps = {"structuring": "Ask the relationship manager for the expected source of the incoming payments.",
                 "high_risk_country": "Check the purpose of the payments with the listed country.",
                 "large": "Compare the large payment with the customer's known business or income.",
                 "overdue": "Complete the periodic review and record the date.",
                 "gap": "Obtain and verify the missing information.",
                 "name_match": "Confirm the identity of the beneficial owner before relying on the name match."}
        kinds = [k for k in steps if any(e.kind == k for e in issues)]
        if len(kinds) < 2:
            kinds += [k for k in ("overdue", "gap") if k not in kinds][:2 - len(kinds)]
        return Report(summary=[self._short(e) for e in profile], findings=[self._short(e) for e in issues],
                      recommended_action=minimum, reason=Statement(text=reasons[minimum], evidence=cited),
                      next_steps=[steps[k] for k in kinds][:5]), Usage(self.model)

    @staticmethod
    def _short(e: Evidence) -> Statement:
        return Statement(text=e.text.split(" Payments: ")[0], evidence=[e.id])


def get_model(provider: str):
    classes = {"openai": OpenAIModel, "claude": ClaudeModel, "offline": OfflineModel}
    if provider not in classes:
        raise ValueError(f"LLM_PROVIDER must be one of {', '.join(classes)}, not {provider!r}")
    if MODELS[provider] not in PRICES:
        raise ValueError(f"Add the price of {MODELS[provider]} to PRICES in config.py, so its cost can be limited")
    return classes[provider](MODELS[provider])
