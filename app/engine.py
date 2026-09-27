from __future__ import annotations



import re

import uuid

from datetime import datetime

from typing import Any



from .grounding import compact_fact_lines, validate_generated_body

from .llm import LLMComposer

from .store import ContextStore





STOP_PATTERNS = [

    r"\bstop\b",

    r"not interested",

    r"no thanks",

    r"don't message",

    r"do not message",

    r"mat bhejo",

    r"band karo",

    r"nahi chahiye",

    r"unsubscribe",

    r"remove me",

]



AUTO_PATTERNS = [

    "thank you for contacting",

    "thanks for contacting",

    "thank you for reaching",

    "we will get back to you",

    "our team will contact",

    "business hours",

    "automated assistant",

    "automatic reply",

    "auto reply",

    "away message",

    "aapki jaankari ke liye",

    "hamari team tak",

    "team tak pahuncha",

]



ACCEPT_PATTERNS = [

    r"\byes\b",

    r"\byeah\b",

    r"\byep\b",

    r"\bok\b",

    r"\bokay\b",

    r"go ahead",

    r"let'?s do it",

    r"whats next",

    r"what'?s next",

    r"proceed",

    r"continue",

    r"do it",

    r"kar do",

    r"kardo",

    r"bhej do",

    r"send it",

    r"show me",

    r"interested",

    r"join magicpin",

    r"magicpin jud",

    r"start it",

    r"book it",

    r"confirm",

    r"\bhaan\b",

    r"ha kar do",

    r"\bsure\b",

]



WAIT_PATTERNS = [

    r"later",

    r"call me later",

    r"busy",

    r"after some time",

    r"tomorrow",

    r"baad me",

    r"baad mein",

    r"\b\d+\s*(min|mins|minute|minutes|hour|hours)\b",

]





def _first_name(merchant: dict[str, Any]) -> str:
    ident = merchant.get("identity", {})
    first = str(
        ident.get("owner_first_name")
        or ident.get("contact_name")
        or ident.get("name")
        or "there"
    ).strip()
    category = str(merchant.get("category_slug") or "").lower()
    if category == "dentists" and first.lower() not in {"there", ""}:
        if not first.lower().startswith("dr"):
            first = f"Dr. {first}"
    return first





def _merchant_name(merchant: dict[str, Any]) -> str:

    return str(

        merchant.get("identity", {}).get("name")

        or merchant.get("merchant_name")

        or "your business"

    )





def _taboos(category: dict[str, Any] | None) -> list[str]:

    if not category:

        return []

    voice = category.get("voice", {})

    vals = voice.get("taboos", voice.get("vocab_taboo", []))

    return [str(x).lower() for x in vals if str(x).strip()]





def _active_offer(merchant: dict[str, Any]) -> dict[str, Any] | None:

    for offer in merchant.get("offers", []) or []:

        if str(offer.get("status", "")).lower() == "active":

            return offer

    return None





def _is_expired(trigger: dict[str, Any], now_iso: str) -> bool:

    exp = trigger.get("expires_at")

    if not exp:

        return False

    try:

        now = datetime.fromisoformat(str(now_iso).replace("Z", "+00:00"))

        expires = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))

        return expires < now

    except Exception:

        return False





def _digest_item(

    category: dict[str, Any] | None,

    trigger: dict[str, Any],

) -> dict[str, Any] | None:

    if not category:

        return None

    item_id = (trigger.get("payload") or {}).get("top_item_id")

    if not item_id:

        return None

    for item in category.get("digest", []) or []:

        if item.get("id") == item_id:

            return item

    return None





def _customer_consent_ok(

    trigger: dict[str, Any],

    customer: dict[str, Any] | None,

) -> bool:

    if trigger.get("scope") != "customer":

        return True

    if not customer:

        return False



    scopes = set(customer.get("consent", {}).get("scope", []) or [])

    kind = str(trigger.get("kind", ""))



    requirements = {

        "recall_due": "recall_reminders",

        "appointment_tomorrow": "appointment_reminders",

        "appointment_reminder": "appointment_reminders",

        "treatment_followup": "treatment_followup",

    }



    required = requirements.get(kind)

    return required in scopes if required else bool(scopes)





def _language(

    merchant: dict[str, Any],

    customer: dict[str, Any] | None,

) -> str:

    if customer:

        pref = str(customer.get("identity", {}).get("language_pref", "")).lower()

        if "hi" in pref or "hinglish" in pref or "mix" in pref:

            return "hinglish"



    langs = [

        str(x).lower()

        for x in merchant.get("identity", {}).get("languages", []) or []

    ]

    return "hinglish" if "hi" in langs else "english"





def _format_value(key: str, value: Any) -> str:

    if isinstance(value, float) and any(

        t in key.lower() for t in ("pct", "ctr", "rate")

    ):

        if abs(value) <= 1.0:

            return f"{value * 100:.0f}%"

    return str(value)





def _priority(trigger: dict[str, Any]) -> int:

    urgency = trigger.get("urgency", 1)

    try:

        urgency = int(urgency)

    except Exception:

        urgency = 1



    known_bonus = {

        "regulation_change": 8,

        "appointment_tomorrow": 8,

        "appointment_reminder": 8,

        "recall_due": 7,

        "perf_dip": 7,

        "renewal_due": 7,

        "perf_spike": 5,

        "review_theme_emerged": 5,

        "research_digest": 4,

        "category_trend_movement": 4,

        "festival_upcoming": 3,

        "ipl_match_today": 4,

        "winback_eligible": 5,

        "active_planning_intent": 5,

        "seasonal_perf_dip": 6,

        "supply_alert": 6,

        "competitor_opened": 5,

        "dormant_with_vera": 3,

        "gbp_unverified": 5,

    }.get(str(trigger.get("kind", "")), 2)



    specificity = min(5, len((trigger.get("payload") or {}).keys()))

    return urgency * 10 + known_bonus + specificity





def _should_defer(trigger: dict[str, Any]) -> bool:

    """Conservative send/no-send gate before composition.



    This is intentionally narrow so we do not overfit the public simulator:

    only very-early, low/medium-urgency festival nudges and explicitly expected

    low-urgency seasonal dips are deferred.

    """

    kind = str(trigger.get("kind") or "")

    payload = trigger.get("payload") or {}

    try:

        urgency = int(trigger.get("urgency", 1))

    except Exception:

        urgency = 1



    if kind == "festival_upcoming":

        days_until = payload.get("days_until")

        if isinstance(days_until, (int, float)) and days_until > 60 and urgency <= 2:

            return True



    if kind == "seasonal_perf_dip":

        if payload.get("is_expected_seasonal") is True and urgency <= 1:

            return True



    return False





def _payload_facts(

    payload: dict[str, Any],

    max_items: int = 4,

) -> list[tuple[str, Any]]:

    preferred: list[tuple[str, Any]] = []

    secondary: list[tuple[str, Any]] = []

    skip = {"merchant_id", "customer_id", "category", "top_item_id"}



    for k, v in payload.items():

        if k in skip or v in (None, "", [], {}):

            continue



        if isinstance(v, (str, int, float, bool)):

            row = (k, v)

            low = k.lower()

            if any(

                t in low

                for t in (

                    "metric",

                    "delta",

                    "date",

                    "deadline",

                    "amount",

                    "count",

                    "avg",

                    "benchmark",

                    "slot",

                    "theme",

                    "query",

                    "title",

                    "reason",

                    "window",

                    "trend",

                    "score",

                    "time",

                    "distance",

                    "status",

                    "availability",

                    "plan",

                )

            ):

                preferred.append(row)

            else:

                secondary.append(row)



    return (preferred + secondary)[:max_items]





def _clean_fact_label(key: str) -> str:

    replacements = {

        "delta_pct": "change",

        "delta_yoy": "year-on-year change",

        "avg": "average",

        "benchmark": "benchmark",

        "count": "count",

        "date": "date",

        "window": "period",

        "theme": "theme",

        "query": "search trend",

        "reason": "reason",

        "score": "score",

        "amount": "amount",

        "distance_km": "distance",

        "days_inactive": "inactive days",

        "days_since_last_visit": "days since last visit",

        "eligible_count": "eligible customers",

    }

    return replacements.get(key, key.replace("_", " ").strip())





def _pretty_topic(value: Any) -> str:

    return str(value or "").replace("_", " ").strip()





def _human_time_iso(value: Any) -> str:

    if not value:

        return ""

    raw = str(value)

    try:

        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))

        hour = dt.strftime("%I:%M %p").lstrip("0")

        day = dt.strftime("%d %b %Y").lstrip("0")

        return f"{day}, {hour}"

    except Exception:

        return raw





def _metric_verb(metric: str) -> str:

    return "have" if metric.lower() in {

        "calls", "views", "clicks", "orders", "bookings", "leads", "visits",

        "directions", "reviews", "members"

    } else "has"





CATEGORY_ACTIONS = {
    "restaurants": "Want me to turn this into one customer message you can use today?",
    "salons": "Want me to turn this into one booking message for the right customers?",
    "dentists": "Want me to turn this into one practical patient or clinic action?",
    "gyms": "Want me to turn this into one member action to test this week?",
    "pharmacies": "Want me to turn this into one precise operational next step?",
}


def _offer_text(offer: dict[str, Any] | None) -> str:
    if not offer:
        return ""
    title = str(offer.get("title") or offer.get("name") or "").strip()
    if title:
        return title
    service = str(offer.get("service") or "").strip()
    price = offer.get("price")
    if service and price is not None:
        return f"{service} @ ₹{price}"
    return service


def _best_metric_fact(merchant: dict[str, Any]) -> str:
    perf = merchant.get("performance", {}) or {}
    for key in ("orders", "bookings", "calls", "views", "leads", "ctr"):
        if perf.get(key) is not None:
            return f"{key}: {_format_value(key, perf[key])}"
    return ""


def _semantic_family(kind: str, payload: dict[str, Any]) -> str:
    """Map unseen trigger schemas to business meaning, not memorized IDs."""
    blob = " ".join(
        [kind]
        + [str(k) for k in payload.keys()]
        + [str(v) for v in payload.values() if isinstance(v, (str, int, float))]
    ).lower()
    families = (
        ("compliance", ("regulation", "compliance", "batch", "supply", "stock", "expiry", "license")),
        ("competitor", ("competitor", "nearby", "market gap", "benchmark")),
        ("review", ("review", "rating", "complaint", "feedback", "theme")),
        ("performance", ("perf", "performance", "spike", "dip", "drop", "growth", "decline", "ctr", "views", "calls", "orders", "bookings")),
        ("event", ("festival", "match", "ipl", "weather", "season", "occasion", "holiday")),
        ("winback", ("winback", "lapsed", "inactive", "dormant", "churn", "return")),
        ("intent", ("intent", "planning", "plan", "asked", "requested")),
        ("trend", ("trend", "search", "demand", "query", "interest")),
        ("profile", ("gbp", "profile", "verified", "verification", "listing")),
        ("knowledge", ("research", "digest", "study", "report", "news")),
        ("appointment", ("appointment", "slot", "booking", "recall_due", "reminder")),
    )
    for family, words in families:
        if any(word in blob for word in words):
            return family
    return "generic"


def _generic_hook(family: str, category_slug: str) -> str:
    hooks = {
        "compliance": "there's a time-sensitive operational check worth handling",
        "competitor": "there's a nearby market change worth responding to",
        "review": "your recent customer feedback shows a pattern worth acting on",
        "performance": "one of your business metrics has moved enough to act on",
        "event": "there's a timely local or seasonal opportunity",
        "winback": "there's a concrete re-engagement opportunity",
        "intent": "I'm picking up the plan you were already working on",
        "trend": "customer demand is showing a useful signal",
        "profile": "there's a profile issue that can affect how customers find you",
        "knowledge": "there's a new category update relevant to your business",
        "appointment": "there's a timely customer follow-up to handle",
        "generic": "there's a concrete business update worth acting on",
    }
    if category_slug == "pharmacies" and family in {"compliance", "generic"}:
        return "there's a precise stock or compliance update worth checking"
    if category_slug == "dentists" and family in {"knowledge", "generic"}:
        return "there's a practice update worth reviewing"
    return hooks.get(family, hooks["generic"])


class VeraEngine:

    def __init__(self, store: ContextStore) -> None:

        self.store = store

        self.llm = LLMComposer()



    def _resolve(self, trigger: dict[str, Any]):

        payload = trigger.get("payload") or {}

        mid = trigger.get("merchant_id") or payload.get("merchant_id")

        cid = trigger.get("customer_id") or payload.get("customer_id")



        merchant = self.store.get("merchant", mid)

        if not merchant:

            return None, None, None



        category = self.store.get("category", merchant.get("category_slug"))

        customer = self.store.get("customer", cid) if cid else None

        return category, merchant, customer



    def _known_strategy(

        self,

        category: dict[str, Any],

        merchant: dict[str, Any],

        trigger: dict[str, Any],

        customer: dict[str, Any] | None,

    ) -> dict[str, Any] | None:

        kind = str(trigger.get("kind", ""))

        p = trigger.get("payload") or {}

        first = _first_name(merchant)

        mname = _merchant_name(merchant)

        offer = _active_offer(merchant)

        perf = merchant.get("performance", {}) or {}

        peer = category.get("peer_stats", {}) or {}

        lang = _language(merchant, customer)

        category_slug = str(

            merchant.get("category_slug") or category.get("slug") or ""

        ).lower()

        locality = merchant.get("identity", {}).get("locality")



        if kind in {"research_digest", "regulation_change"}:

            item = _digest_item(category, trigger)

            if not item:

                return None



            title = item.get("title")

            source = item.get("source")

            actionable = item.get("actionable") or item.get("summary")



            if kind == "regulation_change":

                body = f"{first}, quick compliance heads-up: {title}."

                if source:

                    body += f" Source: {source}."

                if p.get("deadline_iso"):

                    body += f" Deadline: {p['deadline_iso']}."

                if actionable:

                    body += f" Practical next step: {actionable}."

                body += " Want me to turn this into a short checklist?"

            else:

                body = f"{first}, worth a look — {title}."

                if source:

                    body += f" Source: {source}."

                if item.get("trial_n"):

                    body += f" Sample size: {item['trial_n']}."

                if actionable:

                    body += f" For {mname}: {actionable}."

                body += " Want the short takeaway?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    f"Used the trigger-linked digest item and current merchant "

                    f"context for {kind}."

                ),

            }



        if kind in {"perf_dip", "perf_spike"}:

            metric = str(p.get("metric") or "performance")

            delta = p.get("delta_pct")

            current = perf.get(metric)



            direction = "changed"

            if isinstance(delta, (int, float)):

                direction = "down" if delta < 0 else "up"

            elif kind == "perf_dip":

                direction = "down"

            elif kind == "perf_spike":

                direction = "up"



            verb = (

                "are"

                if metric.lower()

                in {

                    "calls",

                    "views",

                    "clicks",

                    "orders",

                    "bookings",

                    "leads",

                    "visits",

                }

                else "is"

            )



            body = f"{first}, {metric} {verb} {direction}"

            if delta is not None:

                body += f" {_format_value('delta_pct', abs(delta))}"

            if p.get("window"):

                body += f" over {p['window']}"

            body += "."



            if current is not None:

                body += f" Current {metric}: {_format_value(metric, current)}."



            peer_key = "avg_ctr" if metric == "ctr" else f"avg_{metric}"

            if peer.get(peer_key) is not None:

                body += (

                    f" Category benchmark: "

                    f"{_format_value(peer_key, peer[peer_key])}."

                )



            if offer and offer.get("title"):

                body += f" Active offer: {offer['title']}."



            if kind == "perf_dip":

                body += " Want me to suggest one recovery action tied to this exact metric?"

            else:

                body += " Want me to suggest one action to convert this momentum into more customer response?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    f"Used the trigger's {metric} movement plus current "

                    "merchant and peer facts."

                ),

            }



        if kind in {

            "recall_due",

            "appointment_tomorrow",

            "appointment_reminder",

        } and customer:

            cname = customer.get("identity", {}).get("name", "there")



            if kind == "recall_due":

                due = p.get("due_date")

                last = p.get("last_service_date") or customer.get(

                    "relationship", {}

                ).get("last_visit")

                slots = p.get("available_slots", []) or []

                slot_labels = [

                    str(s.get("label"))

                    for s in slots[:2]

                    if isinstance(s, dict) and s.get("label")

                ]



                if lang == "hinglish":

                    body = f"Hi {cname}, {mname} se quick reminder"

                    if due:

                        body += f" — aapka recall {due} hai"

                    if last:

                        body += f"; last visit {last} thi"

                    body += "."

                    if slot_labels:

                        body += " Available: " + " or ".join(slot_labels) + "."

                    body += " Slot hold kar doon?"

                else:

                    body = f"Hi {cname}, a quick reminder from {mname}"

                    if due:

                        body += f": your recall is due {due}"

                    if last:

                        body += f"; last visit was {last}"

                    body += "."

                    if slot_labels:

                        body += " Available: " + " or ".join(slot_labels) + "."

                    body += " Shall I hold a slot?"

            else:

                when = (

                    p.get("appointment_time")

                    or p.get("slot_label")

                    or p.get("date")

                    or "tomorrow"

                )

                body = (

                    f"Hi {cname}, reminder from {mname}: your appointment is "

                    f"{when}. Please confirm if this still works for you."

                )



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    "Customer message uses merchant identity, customer "

                    f"relationship and the active {kind} trigger."

                ),

            }



        if kind == "renewal_due":

            days = p.get(

                "days_remaining",

                merchant.get("subscription", {}).get("days_remaining"),

            )

            plan = p.get("plan", merchant.get("subscription", {}).get("plan"))



            body = f"{first}, your {plan or 'subscription'} renewal is coming up"

            if days is not None:

                body += f" in {days} days"

            body += "."



            if p.get("renewal_amount") is not None:

                body += f" Renewal amount: ₹{p['renewal_amount']}."



            body += " Want the renewal steps?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    "Renewal timing and amount are taken directly from current "

                    "trigger and subscription context."

                ),

            }



        if kind == "review_theme_emerged":

            theme = _pretty_topic(p.get("theme") or "the same theme")

            count = p.get("occurrences_30d")

            if count is None:

                count = p.get("count") or p.get("occurrences")

            trend = _pretty_topic(p.get("trend"))

            quote = p.get("common_quote")



            body = f"{first}, "

            if count is not None:

                body += f"{count} reviews in the last 30 days mention {theme}"

            else:

                body += f"recent reviews mention {theme}"

            if trend:

                body += f", and the trend is {trend}"

            body += "."



            if quote:

                body += f' One customer wrote: "{quote}".'



            if category_slug == "restaurants":

                body += " Want me to draft one customer reply plus one operator-side fix?"

            elif category_slug == "salons":

                body += " Want one warm customer reply plus one service fix?"

            elif category_slug == "gyms":

                body += " Want one member reply plus one practical fix?"

            else:

                body += " Want me to draft one response and one practical fix?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used the review count, theme, trend and supplied customer quote from the trigger.",

            }



        if kind == "festival_upcoming":

            festival = p.get("festival") or p.get("title") or "the upcoming occasion"

            date = p.get("date")

            days_until = p.get("days_until")



            body = f"{first}, {festival}"

            if date:

                body += f" is on {date}"

            else:

                body += " is coming up"

            if days_until is not None:

                body += f" ({days_until} days away)"

            body += "."



            if category_slug == "restaurants":

                body += " A festive menu or group-order message is the most natural angle for your category."

            elif category_slug == "salons":

                body += " A festive grooming and advance-booking message is the most natural angle for your salon."

            elif category_slug == "gyms":

                body += " A festive member check-in or short challenge is the most natural angle for your studio."

            elif category_slug == "dentists":

                body += " A holiday-hours or appointment reminder fits better here than a heavy promotion."

            elif category_slug == "pharmacies":

                body += " A practical festive-hours or availability update fits better than a heavy promotion."



            if offer and offer.get("title"):

                body += f" Your active offer is {offer['title']}."



            if days_until is not None and isinstance(days_until, (int, float)) and days_until > 60:

                body += " It is still early, so I would prepare the message now and schedule it closer to the date."

                body += " Want me to draft that message for later use?"

            elif category_slug == "restaurants":

                body += " Want me to draft one festive offer message?"

            elif category_slug == "salons":

                body += " Want me to draft one festive booking message?"

            elif category_slug == "gyms":

                body += " Want me to draft one festive member message?"

            else:

                body += " Want me to draft one timely customer message?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used the supplied festival date/days-until plus category and active-offer context.",

            }



        if kind == "category_trend_movement":

            query = p.get("query") or p.get("trend") or p.get("title") or "a category trend"

            delta = (

                p.get("delta_yoy")

                if p.get("delta_yoy") is not None

                else p.get("delta_pct")

            )



            body = f"{first}, I spotted movement in {query}"

            if delta is not None:

                body += f": {_format_value('delta_pct', delta)}"

            if locality:

                body += f" around {locality}"

            body += "."



            if category_slug == "restaurants":

                body += " Want one menu or customer-message idea matched to this trend?"

            elif category_slug == "salons":

                body += " Want one service-promotion idea matched to this trend?"

            elif category_slug == "gyms":

                body += " Want one member-engagement idea matched to this trend?"

            else:

                body += " Want one content idea matched to this signal?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    "Used the supplied trend signal and merchant locality without "

                    "adding external claims."

                ),

            }



        if kind == "ipl_match_today":

            match = p.get("match") or p.get("title") or p.get("fixture")

            venue = p.get("venue")

            city = p.get("city")

            when = p.get("match_time_iso") or p.get("start_time") or p.get("time") or p.get("match_time")



            body = f"{first}, {match or 'the IPL match'} is today"

            if venue:

                body += f" at {venue}"

            if city:

                body += f", {city}"

            if when:

                body += f" — {_human_time_iso(when)}"

            body += "."



            if locality:

                body += f" {mname} is in {locality}, so this is a same-day restaurant marketing opportunity."

            if offer and offer.get("title"):

                body += f" Your active offer is {offer['title']}."

            body += " Want me to turn your current offer into one match-time customer message for today?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact fixture, venue, city, match time, locality and active offer from context.",

            }



        if kind == "winback_eligible":

            days = p.get("days_since_expiry")

            if days is None:

                days = p.get("days_since_last_visit") or p.get("days_inactive") or p.get("inactive_days")

            dip = p.get("perf_dip_pct")

            added = p.get("lapsed_customers_added_since_expiry")

            if added is None:

                added = p.get("eligible_count") or p.get("customer_count") or p.get("count")



            body = f"{first}, there’s a concrete win-back opportunity."

            details = []

            if days is not None:

                details.append(f"{days} days since your plan expired")

            if dip is not None:

                details.append(f"performance is down {_format_value('delta_pct', abs(dip))}")

            if added is not None:

                details.append(f"{added} customers have moved into the lapsed pool since expiry")

            if details:

                body += " " + "; ".join(details) + "."



            if category_slug == "salons":

                body += " Rather than a broad promo, a warm comeback message to those lapsed customers is the focused next step."

                body += " Want me to draft it?"

            elif category_slug == "gyms":

                body += " A low-pressure member comeback message is the focused next step. Want me to draft it?"

            elif category_slug == "restaurants":

                body += " A simple return-customer message is the focused next step. Want me to draft it?"

            else:

                body += " Want me to draft one low-friction comeback message?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact expiry age, performance dip and lapsed-customer growth from the trigger.",

            }



        if kind == "active_planning_intent":

            topic = p.get("intent_topic") or p.get("query") or p.get("intent") or p.get("theme") or p.get("title")

            last_message = p.get("merchant_last_message")

            topic_text = _pretty_topic(topic) or "the plan we were discussing"



            body = f"{first}, picking up your {topic_text} plan."

            if last_message:

                body += f' Your last message was: "{last_message}".'



            if offer and offer.get("title"):

                body += f" Your current active offer is {offer['title']}."



            if category_slug == "restaurants":

                body += " I can turn this into a simple package outline with the customer-facing copy next."

                body += " Want me to draft that now?"

            elif category_slug == "gyms":

                body += " I can turn this into a simple program outline and member-facing message next."

                body += " Want me to draft that now?"

            elif category_slug == "salons":

                body += " I can turn this into a simple package and booking message next. Want me to draft it?"

            else:

                body += " I can turn this into the next concrete draft now. Want me to proceed?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Continued the merchant's explicit planning intent using the exact topic and last message from context.",

            }



        if kind == "seasonal_perf_dip":

            metric = str(p.get("metric") or "performance")

            delta = p.get("delta_pct")

            window = p.get("window")

            seasonal = p.get("is_expected_seasonal")

            note = _pretty_topic(p.get("season_note"))



            body = f"{first}, your {metric} {_metric_verb(metric)} softened"

            if delta is not None:

                body += f" by {_format_value('delta_pct', abs(delta))}"

            if window:

                body += f" over {window}"

            body += "."



            current = perf.get(metric)

            if current is not None:

                body += f" Current {metric}: {_format_value(metric, current)}."

            if seasonal:

                body += " The trigger marks this as expected seasonal movement"

                if note:

                    body += f" ({note})"

                body += ", so I would avoid overreacting."



            body += " Want one small test tied to this exact seasonal movement?"

            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact seasonal flag, movement, window and current merchant metric.",

            }



        if kind == "supply_alert":

            molecule = p.get("molecule") or p.get("item") or p.get("product") or p.get("medicine") or p.get("title")

            batches = p.get("affected_batches") or []

            manufacturer = p.get("manufacturer")

            alert_id = p.get("alert_id")



            body = f"{first}, urgent stock/compliance check"

            if molecule:

                body += f" for {molecule}"

            body += "."



            if batches:

                batch_text = ", ".join(str(x) for x in batches[:4])

                body += f" Affected batches: {batch_text}."

            if manufacturer:

                body += f" Manufacturer: {manufacturer}."

            if alert_id:

                body += f" Alert reference: {alert_id}."



            if category_slug == "pharmacies":

                body += " First step is to check affected stock and isolate any matching batches before customer outreach."

                body += " Want me to turn this into a short stock-check and customer-contact checklist?"

            else:

                body += " Want me to turn this into one practical stock and customer checklist?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact molecule, affected batch IDs, manufacturer and alert reference from the trigger.",

            }



        if kind == "competitor_opened":

            competitor = p.get("competitor_name") or p.get("name")

            distance = p.get("distance_km") or p.get("distance")

            their_offer = p.get("their_offer")

            opened_date = p.get("opened_date")



            body = f"{first}, a new competitor has opened"

            if competitor:

                body += f": {competitor}"

            if distance is not None:

                body += f", about {distance} km away"

            if locality:

                body += f" from your {locality} market"

            body += "."

            if opened_date:

                body += f" Opened: {opened_date}."

            if their_offer:

                body += f" Their listed offer: {their_offer}."

            if offer and offer.get("title"):

                body += f" Your current offer: {offer['title']}."

            body += " Want one response focused on differentiation rather than blindly cutting price?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact competitor name, distance, opening date, competitor offer and merchant offer.",

            }



        if kind == "dormant_with_vera":

            days = p.get("days_since_last_merchant_message")

            if days is None:

                days = p.get("days_since_engagement") or p.get("days_inactive") or p.get("days")

            last_topic = _pretty_topic(p.get("last_topic"))



            body = f"{first}, it’s been a while since we worked on an action together"

            if days is not None:

                body += f" — {days} days"

            body += "."

            if last_topic:

                body += f" Last topic: {last_topic}."



            perf_bits = []

            for metric in ("calls", "views", "ctr"):

                if perf.get(metric) is not None:

                    perf_bits.append(f"{metric}: {_format_value(metric, perf[metric])}")

            if perf_bits:

                body += " Current snapshot: " + ", ".join(perf_bits[:2]) + "."

            body += " Want me to pick the single highest-value next step from this snapshot?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": "Used exact dormant duration, last topic and current merchant performance.",

            }



        if kind == "gbp_unverified":

            verified = p.get("verified")

            locality = merchant.get("identity", {}).get("locality")

            path = _pretty_topic(p.get("verification_path"))

            uplift = p.get("estimated_uplift_pct")



            body = f"{first}, quick profile check for {mname}"

            if locality:

                body += f" in {locality}"



            if verified is False:

                body += ": the current context marks the business profile as unverified."

            else:

                body += ": profile verification needs attention."



            if path:

                body += f" The supplied verification path is {path}."



            if uplift is not None:

                body += (

                    f" The same trigger estimates "

                    f"{_format_value('uplift_pct', uplift)} uplift after verification."

                )



            if category_slug == "pharmacies":

                body += (

                    " For a neighbourhood pharmacy, this is best treated as a "

                    "precise profile-maintenance task rather than a promotion."

                )



            body += " Want the shortest step-by-step verification checklist?"



            return {

                "body": body,

                "cta": "binary",

                "rationale": (

                    "Used exact verification status, locality, supplied verification "

                    "path and trigger-supplied uplift without adding external claims."

                ),

            }



        return None



    def _generic_strategy(
        self,
        category: dict[str, Any],
        merchant: dict[str, Any],
        trigger: dict[str, Any],
        customer: dict[str, Any] | None,
    ) -> dict[str, Any]:
        kind = str(trigger.get("kind") or "new_signal")
        payload = trigger.get("payload") or {}
        first = _first_name(merchant)
        mname = _merchant_name(merchant)
        category_slug = str(
            merchant.get("category_slug") or category.get("slug") or ""
        ).lower()
        locality = merchant.get("identity", {}).get("locality")
        offer = _active_offer(merchant)
        offer_text = _offer_text(offer)
        family = _semantic_family(kind, payload)
        facts = _payload_facts(payload, 7)

        fact_parts = []
        for key, value in facts[:4]:
            fact_parts.append(
                f"{_clean_fact_label(str(key))}: {_format_value(str(key), value)}"
            )
        fact_text = "; ".join(fact_parts)

        if trigger.get("scope") == "customer" and customer:
            cname = customer.get("identity", {}).get("name") or "there"
            body = f"Hi {cname}, {mname} here."
            if fact_text:
                body += f" {fact_text}."
            if offer_text:
                body += f" Current option: {offer_text}."
            customer_ctas = {
                "dentists": "Would you like help with the next appointment step?",
                "salons": "Want me to help you pick the next suitable booking step?",
                "gyms": "Want help with the next membership or visit step?",
                "restaurants": "Would you like the next available option?",
                "pharmacies": "Would you like help with the next availability step?",
            }
            body += " " + customer_ctas.get(
                category_slug, "Would you like help with the next step?"
            )
            return {
                "body": body,
                "cta": "binary",
                "rationale": (
                    f"Unseen customer trigger '{kind}' mapped to semantic family "
                    f"'{family}' and composed only from supplied context."
                ),
            }

        body = f"{first}, {_generic_hook(family, category_slug)}."
        if fact_text:
            body += f" {fact_text}."
        if locality:
            body += f" This is for {mname} in {locality}."
        if offer_text:
            body += f" Your active offer is {offer_text}."
        elif family in {"performance", "trend", "winback"}:
            metric_fact = _best_metric_fact(merchant)
            if metric_fact:
                body += f" Current snapshot — {metric_fact}."

        action = CATEGORY_ACTIONS.get(
            category_slug, "Want me to turn this into one concrete next step?"
        )
        if family == "competitor":
            action = "Want one response focused on differentiation rather than automatically cutting price?"
        elif family == "review":
            action = "Want me to draft one customer reply and one practical fix?"
        elif family == "compliance":
            action = "Want the shortest checklist to handle this safely?"
        elif family == "intent":
            action = "Want me to turn that plan into the next concrete draft now?"
        elif family == "winback":
            action = "Want me to draft one low-friction comeback message for the eligible customers?"
        elif family == "profile":
            action = "Want the shortest step-by-step fix?"
        body += f" {action}"

        return {
            "body": body,
            "cta": "binary",
            "rationale": (
                f"Unseen trigger '{kind}' mapped to semantic family '{family}'. "
                "Used high-information payload facts plus merchant/category context "
                "without exposing internal labels or inventing facts."
            ),
        }


    def _compose(self, category, merchant, trigger, customer):

        draft = self._known_strategy(

            category,

            merchant,

            trigger,

            customer,

        ) or self._generic_strategy(

            category,

            merchant,

            trigger,

            customer,

        )



        improved = self.llm.compose(

            mode="compose",

            category=category,

            merchant=merchant,

            trigger=trigger,

            customer=customer,

            draft=draft,

        )



        if not improved:

            return draft



        ok, _ = validate_generated_body(

            improved.get("body", ""),

            category=category,

            merchant=merchant,

            trigger=trigger,

            customer=customer,

            draft_body=draft["body"],

            taboos=_taboos(category),

        )



        return {**draft, **improved} if ok else draft



    def tick(

        self,

        now_iso: str,

        available_trigger_ids: list[str],

    ) -> list[dict[str, Any]]:

        candidates = []



        for tid in available_trigger_ids:

            trigger = self.store.get("trigger", tid)



            if not trigger or _is_expired(trigger, now_iso):

                continue



            if _should_defer(trigger):

                continue



            payload = trigger.get("payload") or {}

            mid = trigger.get("merchant_id") or payload.get("merchant_id")



            if not mid:

                continue



            skey = str(trigger.get("suppression_key") or tid)



            if self.store.is_suppressed(str(mid), skey):

                continue



            category, merchant, customer = self._resolve(trigger)



            if not category or not merchant:

                continue



            if not _customer_consent_ok(trigger, customer):

                continue



            candidates.append(

                (

                    _priority(trigger),

                    tid,

                    trigger,

                    category,

                    merchant,

                    customer,

                )

            )



        candidates.sort(key=lambda x: x[0], reverse=True)



        chosen = []

        used_targets = set()



        for item in candidates:

            _, _, trigger, _, _, _ = item

            payload = trigger.get("payload") or {}

            target = (

                trigger.get("merchant_id") or payload.get("merchant_id"),

                trigger.get("customer_id") or payload.get("customer_id"),

            )



            if target in used_targets:

                continue



            used_targets.add(target)

            chosen.append(item)



            if len(chosen) >= 20:

                break



        actions = []



        for _, tid, trigger, category, merchant, customer in chosen:

            final = self._compose(category, merchant, trigger, customer)

            conv = "conv_" + uuid.uuid4().hex[:16]



            payload = trigger.get("payload") or {}

            mid = trigger.get("merchant_id") or payload.get("merchant_id")

            cid = trigger.get("customer_id") or payload.get("customer_id")

            send_as = (

                "merchant_on_behalf"

                if trigger.get("scope") == "customer"

                else "vera"

            )

            skey = str(trigger.get("suppression_key") or tid)



            state = {

                "conversation_id": conv,

                "merchant_id": mid,

                "customer_id": cid,

                "trigger_id": tid,

                "trigger": trigger,

                "category": category,

                "merchant": merchant,

                "customer": customer,

                "messages": [{"from": send_as, "body": final["body"]}],

                "auto_reply_count": 0,

                "stage": "OUTREACH",

            }



            self.store.save_conversation(conv, state)

            self.store.mark_suppressed(str(mid), skey)



            actions.append(

                {

                    "conversation_id": conv,

                    "merchant_id": mid,

                    "customer_id": cid,

                    "send_as": send_as,

                    "trigger_id": tid,

                    "template_name": (

                        f"vera_{str(trigger.get('kind') or 'generic')}_v31"

                    ),

                    "template_params": [

                        _first_name(merchant),

                        str(trigger.get("kind") or "update"),

                    ],

                    "body": final["body"],

                    "cta": final.get("cta", "binary"),

                    "suppression_key": skey,

                    "rationale": final.get(

                        "rationale",

                        "Grounded in current context.",

                    ),

                }

            )



        return actions



    def _accepted_response(

        self,

        state: dict[str, Any],

    ) -> dict[str, Any]:

        trigger = state["trigger"]

        category = state["category"]

        merchant = state["merchant"]

        customer = state.get("customer")



        kind = str(trigger.get("kind", ""))

        p = trigger.get("payload") or {}

        state["stage"] = "ACTION"



        if kind in {"research_digest", "regulation_change"}:

            item = _digest_item(category, trigger)



            if item:

                useful = (

                    item.get("summary")

                    or item.get("actionable")

                    or item.get("title")

                )



                body = f"Here’s the useful part: {useful}"



                if item.get("source"):

                    body += f" Source: {item['source']}."



                return {

                    "action": "send",

                    "body": body,

                    "cta": "none",

                    "rationale": (

                        "User accepted; delivered the requested trigger-linked "

                        "information without re-selling."

                    ),

                }



        if kind == "recall_due" and customer:

            slots = p.get("available_slots", []) or []



            if (

                slots

                and isinstance(slots[0], dict)

                and slots[0].get("label")

            ):

                return {

                    "action": "send",

                    "body": (

                        f"Great — I can hold {slots[0]['label']}. "

                        "Please confirm if that works."

                    ),

                    "cta": "binary",

                    "rationale": (

                        "Customer accepted; moved directly toward booking using "

                        "an available slot from context."

                    ),

                }



            return {

                "action": "send",

                "body": (

                    "Great — please share your preferred day/time and I’ll keep "

                    "this to the booking step."

                ),

                "cta": "open_ended",

                "rationale": (

                    "Customer accepted; no verified slot was provided, so asked "

                    "only for the missing booking detail."

                ),

            }



        offer = _active_offer(merchant)

        body = "Great — moving straight to the next step."



        if offer and offer.get("title"):

            body += f" I’ll keep it anchored to your active offer: {offer['title']}."



        body += " Tell me the one detail needed to complete it."



        return {

            "action": "send",

            "body": body,

            "cta": "open_ended",

            "rationale": (

                "Explicit acceptance detected; advanced the task instead of "

                "repeating qualification."

            ),

        }



    def reply(

        self,

        conversation_id: str,

        message: str,

    ) -> dict[str, Any]:

        text = re.sub(r"\s+", " ", message.strip()).lower()

        state = self.store.get_conversation(conversation_id)



        if not state:

            if any(re.search(p, text, re.I) for p in STOP_PATTERNS):

                return {

                    "action": "end",

                    "rationale": (

                        "User clearly declined or asked messaging to stop."

                    ),

                }



            if any(p in text for p in AUTO_PATTERNS):

                return {

                    "action": "end",

                    "rationale": (

                        "Automated reply detected without an active conversation; "

                        "ending safely."

                    ),

                }



            if any(re.search(p, text, re.I) for p in WAIT_PATTERNS):

                return {

                    "action": "wait",

                    "wait_seconds": 1800,

                    "rationale": (

                        "User asked for time; backing off for 30 minutes."

                    ),

                }



            if any(re.search(p, text, re.I) for p in ACCEPT_PATTERNS):

                return {

                    "action": "send",

                    "body": (

                        "Great — moving straight to the next step. I’ll proceed "

                        "with the action instead of asking you to qualify again."

                    ),

                    "cta": "none",

                    "rationale": (

                        "Explicit commitment detected even though the conversation "

                        "state was unavailable."

                    ),

                }



            if "?" in message or text.startswith(

                (

                    "what",

                    "why",

                    "how",

                    "when",

                    "where",

                    "can ",

                    "kya",

                    "kaise",

                    "kitna",

                )

            ):

                return {

                    "action": "send",

                    "body": (

                        "I can help with that. Share the specific detail you want "

                        "to act on, and I’ll keep the next step focused."

                    ),

                    "cta": "open_ended",

                    "rationale": (

                        "Question received without stored conversation context; "

                        "avoided inventing merchant facts."

                    ),

                }



            return {

                "action": "end",

                "rationale": (

                    "Unknown conversation id and no clear actionable intent; "

                    "ending safely."

                ),

            }



        previous_user = [

            str(m.get("body", "")).strip().lower()

            for m in state["messages"]

            if m.get("from") == "user"

        ]



        state["messages"].append({"from": "user", "body": message})



        if any(re.search(p, text, re.I) for p in STOP_PATTERNS):

            state["stage"] = "END"

            return {

                "action": "end",

                "rationale": (

                    "User clearly declined or asked messaging to stop."

                ),

            }



        is_auto = any(p in text for p in AUTO_PATTERNS) or text in previous_user



        if is_auto:

            state["auto_reply_count"] += 1



            if state["auto_reply_count"] >= 2:

                state["stage"] = "END"

                return {

                    "action": "end",

                    "rationale": (

                        "Repeated/canned auto-reply detected; exiting gracefully."

                    ),

                }



            return {

                "action": "send",

                "body": (

                    "Got it. If the owner or manager wants the exact account "

                    "insight, reply YES and I’ll keep it to one line."

                ),

                "cta": "binary",

                "rationale": (

                    "First likely auto-reply; one low-friction recovery attempt only."

                ),

            }



        if any(re.search(p, text, re.I) for p in WAIT_PATTERNS):

            return {

                "action": "wait",

                "wait_seconds": 1800,

                "rationale": (

                    "User asked for time; backing off for 30 minutes."

                ),

            }



        if any(re.search(p, text, re.I) for p in ACCEPT_PATTERNS):

            return self._accepted_response(state)



        cls = self.llm.classify_reply(

            message=message,

            state=state,

        )



        if cls:

            intent = cls.get("intent")



            if intent == "accept":

                return self._accepted_response(state)



            if intent == "decline":

                state["stage"] = "END"

                return {

                    "action": "end",

                    "rationale": (

                        "Ambiguous wording classified as a decline from the current "

                        "conversation only."

                    ),

                }



            if intent == "wait":

                return {

                    "action": "wait",

                    "wait_seconds": 1800,

                    "rationale": (

                        "Reply indicates the user wants time; backing off."

                    ),

                }



            if intent == "auto_reply":

                state["auto_reply_count"] += 1



                if state["auto_reply_count"] >= 2:

                    state["stage"] = "END"

                    return {

                        "action": "end",

                        "rationale": (

                            "Repeated auto-reply pattern detected."

                        ),

                    }



                return {

                    "action": "send",

                    "body": (

                        "Got it. If the owner or manager wants the exact account "

                        "insight, reply YES and I’ll keep it brief."

                    ),

                    "cta": "binary",

                    "rationale": (

                        "Likely automated response; making only one recovery attempt."

                    ),

                }



        if "?" in message or text.startswith(

            (

                "what",

                "why",

                "how",

                "when",

                "where",

                "can ",

                "kya",

                "kaise",

                "kitna",

            )

        ):

            grounded = self._known_strategy(

                state["category"],

                state["merchant"],

                state["trigger"],

                state.get("customer"),

            ) or self._generic_strategy(

                state["category"],

                state["merchant"],

                state["trigger"],

                state.get("customer"),

            )



            return {

                "action": "send",

                "body": "From the context I have: " + grounded["body"],

                "cta": grounded["cta"],

                "rationale": (

                    "Question answered only from stored category, merchant, trigger "

                    "and customer context."

                ),

            }



        return {

            "action": "send",

            "body": (

                "Understood. Should I turn this into one concrete next step for "

                "your business?"

            ),

            "cta": "binary",

            "rationale": (

                "Reply was unclear; asked one low-friction clarification instead "

                "of inventing intent."

            ),

        }
