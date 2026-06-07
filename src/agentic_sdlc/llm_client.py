"""LiteLLM wrapper.

One function, one model name. Returns the response text plus cost/usage so the
orchestrator can budget-track.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import litellm


@dataclass
class LLMResult:
    text: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    model_used: str


def complete(
    *,
    model: str,
    system: str,
    user: str,
    temperature: float = 0.2,
    fallback_model: Optional[str] = None,
    max_tokens: int = 8000,
) -> LLMResult:
    """Single completion. Falls back to `fallback_model` if the primary errors out."""
    models_to_try = [model] + ([fallback_model] if fallback_model else [])
    last_error: Optional[Exception] = None

    for current in models_to_try:
        if not current:
            continue
        try:
            response = litellm.completion(
                model=current,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            text = response.choices[0].message.content or ""
            usage = response.usage
            cost = 0.0
            try:
                cost = float(litellm.completion_cost(completion_response=response))
            except Exception:
                pass
            return LLMResult(
                text=text,
                cost_usd=cost,
                input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                output_tokens=getattr(usage, "completion_tokens", 0) or 0,
                model_used=current,
            )
        except Exception as exc:
            last_error = exc
            continue

    raise RuntimeError(f"All models failed. Last error: {last_error}") from last_error
