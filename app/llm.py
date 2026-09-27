from __future__ import annotations

import json
import os
from typing import Any


class LLMComposer:
    """Optional LiteLLM composer.

    The deterministic engine remains the source of truth for decisions and facts.
    The model is used only for wording/interpretation. If it is unavailable, slow,
    malformed, or ungrounded, the caller falls back to deterministic output.
    """

    def __init__(self) -> None:
        self.model = os.getenv("LLM_MODEL", "").strip()
        self.enabled = bool(self.model)
        self.timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "8"))

    def _call(self, system: str, payload: dict[str, Any], max_tokens: int = 420) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        try:
            from litellm import completion
        except Exception:
            return None

        try:
            response = completion(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)},
                ],
                temperature=0,
                max_tokens=max_tokens,
                timeout=self.timeout,
            )
            text = (response.choices[0].message.content or "").strip()
            if text.startswith("```"):
                text = text.strip("`")
                if text.lower().startswith("json"):
                    text = text[4:].strip()
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    def compose(
        self,
        *,
        mode: str,
        category: dict[str, Any],
        merchant: dict[str, Any],
        trigger: dict[str, Any],
        customer: dict[str, Any] | None,
        draft: dict[str, Any],
    ) -> dict[str, Any] | None:
        system = (
            "You are Vera, magicpin's concise WhatsApp assistant. Rewrite the supplied deterministic draft. "
            "The JSON is the ONLY source of factual truth. Never invent or infer a new name, number, price, date, "
            "location, offer, benchmark, research claim, slot, competitor fact, or outcome. Keep exactly one primary CTA. "
            "Preserve the reason for messaging now. Match category voice and language preference. Do not add hype. "
            "Return ONLY JSON with body, cta, rationale."
        )
        parsed = self._call(system, {
            "mode": mode,
            "category": category,
            "merchant": merchant,
            "trigger": trigger,
            "customer": customer,
            "deterministic_draft": draft,
        })
        if not parsed:
            return None
        body = str(parsed.get("body", "")).strip()
        if not body:
            return None
        return {
            "body": body,
            "cta": str(parsed.get("cta", draft.get("cta", "open_ended"))).strip(),
            "rationale": str(parsed.get("rationale", draft.get("rationale", ""))).strip(),
        }

    def classify_reply(self, *, message: str, state: dict[str, Any]) -> dict[str, Any] | None:
        system = (
            "Classify a merchant/customer reply in an existing Vera conversation. Use only the supplied conversation. "
            "Return ONLY JSON: intent one of accept, decline, wait, question, clarify, auto_reply, other; "
            "and a short reason. Do not answer the user and do not invent facts."
        )
        compact_state = {
            "message": message,
            "trigger": state.get("trigger"),
            "last_messages": state.get("messages", [])[-4:],
        }
        parsed = self._call(system, compact_state, max_tokens=120)
        if not parsed:
            return None
        intent = str(parsed.get("intent", "other"))
        if intent not in {"accept", "decline", "wait", "question", "clarify", "auto_reply", "other"}:
            return None
        return {"intent": intent, "reason": str(parsed.get("reason", ""))}
