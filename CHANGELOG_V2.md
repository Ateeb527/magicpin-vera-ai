# Vera V2 upgrade

- Added schema-agnostic handling for unseen trigger kinds.
- Added grounding validator for numbers, dates, currency, category taboos, and multiple-question LLM rewrites.
- Kept send/suppress/consent/stop/wait decisions deterministic.
- Added optional LLM classifier only for ambiguous replies.
- Reduced default LLM timeout to 8 seconds to protect the 30 second judge budget.
- Added hidden-judge-style test with an unseen `competitor_offer_spike` trigger.
- Updated metadata/version to 2.0.0.
