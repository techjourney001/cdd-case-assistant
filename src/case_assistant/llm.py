"""One small interface over the language models: OpenAI, Claude, a model on your own server, or an offline template."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

from pydantic import ValidationError

from case_assistant.config import LOCAL_URL, MAX_AGENT_TURNS, MAX_OUTPUT_TOKENS, MODELS, PRICES
from case_assistant.evidence import Evidence
from case_assistant.schemas import Action, Answer, Report, Statement
from case_assistant.telemetry import span
from case_assistant.tools import TOOLS, Toolbox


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


class Meter(Protocol):
    """Stops a call that could pass the spending limit, and records what each call cost."""

    def check(self, characters: int) -> None: ...
    def add(self, usage: Usage) -> None: ...


def model_call(provider: str, model: str):
    """One request in the trace, with the names that OpenTelemetry has agreed for language models."""
    return span(f"chat {model}", **{"gen_ai.operation.name": "chat", "gen_ai.provider.name": provider,
                                    "gen_ai.request.model": model})


def counted(current, usage: Usage) -> Usage:
    current.set_attributes({"gen_ai.usage.input_tokens": usage.input_tokens, "gen_ai.usage.output_tokens": usage.output_tokens,
                            "case_assistant.cost_usd": usage.cost_usd})
    return usage


class OpenAIModel:
    def __init__(self, model: str):
        import openai
        self.errors, self.model, self.client = openai.OpenAIError, model, openai.OpenAI(timeout=90)

    def generate(self, system: str, user: str, schema: type, **_) -> tuple[Report | Answer, Usage]:
        with model_call("openai", self.model) as current:
            try:
                response = self.client.responses.parse(model=self.model, instructions=system, input=user, text_format=schema,
                                                       max_output_tokens=MAX_OUTPUT_TOKENS, store=False)
            except (self.errors, ValidationError) as error:
                raise ModelError(f"OpenAI: {type(error).__name__}") from error
            usage = counted(current, Usage(self.model, response.usage.input_tokens, response.usage.output_tokens))
        if response.status != "completed" or response.output_parsed is None:
            raise ModelError(f"OpenAI gave no usable answer ({response.status})", usage)
        return response.output_parsed, usage

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, **_) -> Answer:
        from openai import pydantic_responses_function_tool
        offered = [pydantic_responses_function_tool(model, name=name) for name, model in TOOLS.items()]
        items: list = [{"role": "user", "content": user}]
        for turn in range(1, MAX_AGENT_TURNS + 1):
            meter.check(len(system) + len(json.dumps([items, offered])))
            with model_call("openai", self.model) as current:
                try:
                    response = self.client.responses.parse(
                        model=self.model, instructions=system, input=items, text_format=Answer, tools=offered, store=False,
                        tool_choice="none" if turn == MAX_AGENT_TURNS else "auto", include=["reasoning.encrypted_content"],
                        max_output_tokens=MAX_OUTPUT_TOKENS)
                except (self.errors, ValidationError) as error:
                    raise ModelError(f"OpenAI: {type(error).__name__}") from error
                meter.add(counted(current, Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)))
            calls = [o for o in response.output if o.type == "function_call"]
            if response.status != "completed" or (not calls and response.output_parsed is None):
                break
            if not calls:
                return response.output_parsed
            # Nothing is stored by the provider, so its reasoning is sent back in encrypted form
            items += [o.model_dump(exclude_none=True, exclude={"parsed_arguments"}) for o in response.output
                      if o.type in ("reasoning", "function_call")]
            items += [{"type": "function_call_output", "call_id": c.call_id, "output": tools.call(c.name, c.arguments)}
                      for c in calls]
        raise ModelError(f"OpenAI gave no usable answer ({response.status})")


class ClaudeModel:
    def __init__(self, model: str):
        import anthropic
        self.errors, self.model, self.client = anthropic.AnthropicError, model, anthropic.Anthropic(timeout=90)

    def generate(self, system: str, user: str, schema: type, **_) -> tuple[Report | Answer, Usage]:
        with model_call("anthropic", self.model) as current:
            try:
                response = self.client.beta.messages.parse(
                    model=self.model, max_tokens=MAX_OUTPUT_TOKENS, system=system, output_format=schema,
                    output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                    messages=[{"role": "user", "content": user}])
            except (self.errors, ValidationError, ValueError) as error:
                raise ModelError(f"Claude: {type(error).__name__}") from error
            usage = counted(current, Usage(self.model, response.usage.input_tokens, response.usage.output_tokens))
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ModelError(f"Claude gave no usable answer ({response.stop_reason})", usage)
        return response.parsed_output, usage

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, **_) -> Answer:
        from anthropic import transform_schema
        offered = [{"name": name, "description": model.__doc__, "input_schema": transform_schema(model), "strict": True}
                   for name, model in TOOLS.items()]
        messages: list = [{"role": "user", "content": user}]
        length = len(system) + len(user) + len(json.dumps(offered))
        for turn in range(1, MAX_AGENT_TURNS + 1):
            meter.check(length)
            with model_call("anthropic", self.model) as current:
                try:
                    response = self.client.beta.messages.create(
                        model=self.model, max_tokens=MAX_OUTPUT_TOKENS, system=system, messages=messages, tools=offered,
                        tool_choice={"type": "none" if turn == MAX_AGENT_TURNS else "auto"},
                        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": transform_schema(Answer)}},
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default")
                except self.errors as error:
                    raise ModelError(f"Claude: {type(error).__name__}") from error
                meter.add(counted(current, Usage(self.model, response.usage.input_tokens, response.usage.output_tokens)))
            if response.stop_reason == "end_turn":
                texts = [b.text for b in response.content if b.type == "text"]
                try:
                    return Answer.model_validate_json(texts[-1] if texts else "")
                except ValidationError as error:
                    raise ModelError("Claude: the answer has the wrong format") from error
            if response.stop_reason != "tool_use":       # a refusal or a cut answer can hold calls that must not run
                break
            results = [{"type": "tool_result", "tool_use_id": b.id, "content": tools.call(b.name, b.input)}
                       for b in response.content if b.type == "tool_use"]
            messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": results}]
            length += response.usage.output_tokens * 4 + len(json.dumps(results))
        raise ModelError(f"Claude gave no usable answer ({response.stop_reason})")


class LocalModel:
    """A model on your own server. Nothing leaves the organisation. The checks are the same, but a small model fails more."""

    def __init__(self, model: str):
        import openai
        self.errors, self.model = openai.OpenAIError, model
        self.client = openai.OpenAI(base_url=LOCAL_URL, api_key="not-needed", timeout=300)

    def _ask(self, messages: list, schema: type, **more):
        with model_call("local", self.model) as current:
            try:
                response = self.client.chat.completions.parse(model=self.model, messages=messages, response_format=schema,
                                                              max_tokens=MAX_OUTPUT_TOKENS, **more)
            except (self.errors, ValidationError) as error:
                raise ModelError(f"Local model: {type(error).__name__}") from error
            used = response.usage
            return response.choices[0], counted(current, Usage(self.model, used.prompt_tokens, used.completion_tokens)
                                                if used else Usage(self.model))

    def generate(self, system: str, user: str, schema: type, **_) -> tuple[Report | Answer, Usage]:
        choice, usage = self._ask([{"role": "system", "content": system}, {"role": "user", "content": user}], schema)
        if choice.finish_reason != "stop" or choice.message.parsed is None:
            raise ModelError(f"The local model gave no usable answer ({choice.finish_reason})", usage)
        return choice.message.parsed, usage

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, **_) -> Answer:
        from openai import pydantic_function_tool
        offered = [pydantic_function_tool(model, name=name) for name, model in TOOLS.items()]
        messages: list = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for turn in range(1, MAX_AGENT_TURNS + 1):
            choice, usage = self._ask(messages, Answer, tools=offered,
                                      tool_choice="none" if turn == MAX_AGENT_TURNS else "auto")
            meter.add(usage)
            if not choice.message.tool_calls:
                if choice.finish_reason == "stop" and choice.message.parsed is not None:
                    return choice.message.parsed
                break
            calls = [{"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
                     for c in choice.message.tool_calls]
            messages.append({"role": "assistant", "content": None, "tool_calls": calls})
            messages += [{"role": "tool", "tool_call_id": c["id"],
                          "content": tools.call(c["function"]["name"], c["function"]["arguments"])} for c in calls]
        raise ModelError(f"The local model gave no usable answer ({choice.finish_reason})")


class OfflineModel:
    """Writes the report from templates. For demos, tests, and as the fallback when a model's report fails the checks."""

    KEYWORDS = {"structuring": r"9,?000|threshold|structur|just below", "high_risk_country": r"high.?risk countr|country [abc]\b",
                "large": r"large|biggest|unusual", "overdue": r"overdue|last review|review due|next review",
                "review": r"overdue|last review|review due|next review", "gap": r"missing|incomplete",
                "owners": r"owner", "activity": r"how many payments|total received|total sent",
                "link": r"shared address|same address"}
    LAW = (r"\bregulations?\b|\blaws?\b|\blegal|\bmust (?:we|a bank|the bank)\b|"
           r"\bkeep\b.*\brecords?\b|\brecords?\b.*\b(?:keep|kept)\b")

    def __init__(self, model: str = MODELS["offline"]):
        self.model = model

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, *, question: str) -> Answer:
        """A few fixed patterns that choose a tool. Enough to try the application, not a language model."""
        direction = "IN" if re.search(r"receiv|incoming", question, re.I) else "OUT" if re.search(
            r"\bsent\b|outgoing", question, re.I) else None
        amounts = [float(a.replace(",", "")) for a in re.findall(r"£\s?([\d,]+(?:\.\d+)?)", question)]
        country = next((t.country for t in tools.case.transactions if t.country.lower() in question.lower()), None)
        below = re.search(r"below|under|at most|less than", question, re.I)
        if re.search(self.LAW, question, re.I):
            tools.call("search_regulations", {"query": question[:300]})
            best = [e for e in tools.evidence if e.kind == "regulation"][:3]       # it cannot judge them, so it quotes three
            return Answer(answered=bool(best), statements=[self._short(e) for e in best])
        if group := re.search(r"\b(?:each|which|by) (month|country)", question, re.I):
            tools.call("payment_totals", {"group_by": group[1].lower(), "direction": direction})
        elif re.search(r"\blinked\b", question, re.I):
            tools.call("linked_customers", {})
        elif amounts or country:
            low, high = (amounts[0], amounts[1]) if len(amounts) > 1 else (None, amounts[0]) if amounts and below else (
                amounts[0] if amounts else None, None)
            tools.call("search_payments", {"direction": direction, "country": country, "min_amount": low, "max_amount": high,
                                           "from_date": None, "to_date": None})
        found = [e for e in tools.evidence if e.id.startswith("T")] or [
            e for e in tools.evidence if re.search(self.KEYWORDS.get(e.kind, r"(?!)"), question, re.I)]
        return Answer(answered=bool(found), statements=[self._short(e) for e in found])

    def generate(self, system: str, user: str, schema: type, *, evidence: list[Evidence],
                 minimum: Action | None = None) -> tuple[Report, Usage]:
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
    classes = {"openai": OpenAIModel, "claude": ClaudeModel, "local": LocalModel, "offline": OfflineModel}
    if provider not in classes:
        raise ValueError(f"LLM_PROVIDER must be one of {', '.join(classes)}, not {provider!r}")
    if not MODELS[provider]:
        raise ValueError("Set LOCAL_MODEL to the name of the model on your server")
    if MODELS[provider] not in PRICES:
        raise ValueError(f"Add the price of {MODELS[provider]} to PRICES in config.py, so its cost can be limited")
    return classes[provider](MODELS[provider])
