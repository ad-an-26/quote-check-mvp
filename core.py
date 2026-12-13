"""Quote check helper: core logic. No Streamlit code here so it can be tested alone.

The agent picks one tool per request:
  safety    fixed response for gas, fire, sparks and similar. No model involved.
  clarify   asks up to two questions when the job is too vague.
  scope     builds a scope checklist and questions to ask any provider.
  compare   puts an app price and another quote on the same terms.
  no_service says plainly that no professional is needed right now.
The verdict in compare is computed in code, not by the model.
"""
import json, os, re

TOOLS = ["safety", "clarify", "scope", "compare", "no_service"]

SAFETY_WORDS = ["gas leak", "smell of gas", "smells like gas", "cylinder leak", "sparking", "sparks",
                "short circuit", "burning smell", "electric shock", "got a shock", "exposed wire",
                "smoke", "on fire", "fire in", "flooding", "water near socket", "water near the socket"]

SAFETY_TEXT = ("This sounds urgent. Please stop here and stay safe first.\n\n"
               "- Move away from the area. If it is gas, do not use switches, flames or phones near it. Open windows if you can.\n"
               "- If it is electrical, switch off the main supply only if you can do it safely.\n"
               "- Call the emergency number 112, or your gas supplier's emergency line.\n\n"
               "This tool does not give a price comparison for urgent safety problems.")

DIMENSIONS = ["Materials and consumables included", "Tools and equipment brought",
              "Warranty or free redo", "Trained or verified person",
              "Taxes and fees included in the price"]

ROUTER_PROMPT = """You choose one tool for a customer who is thinking about a home job in India.
Tools:
- clarify: the job is too vague to know what it is. Use only if you truly cannot tell.
- scope: the customer describes a job and wants to know what it involves or what to ask.
- no_service: the job is simple and safe for the customer to do, or it can safely wait. Never use for gas, electrical wiring, leaks near power or anything risky.
Return JSON: {"tool": "clarify|scope|no_service", "reason": "one short sentence", "confidence": 0 to 1}
When the customer names a service they want a person to do, such as grooming or beauty at home or cooking, that is scope, not no_service, even if some people could do it themselves. Use no_service only for a minor task, or when the customer's words show they can handle it or it can wait.
Prefer scope when unsure. Do not push a service the customer may not need."""

SCOPE_PROMPT = """A customer in India describes a home job. Do not quote prices or market rates.
Return JSON:
{"scope_checklist": [up to 6 things a proper job of this kind should include],
 "cost_drivers": [up to 4 things that usually change the cost, such as hours, materials or number of people],
 "questions_to_ask": [up to 5 questions to ask ANY provider, local or app, before agreeing],
 "diy_note": "one sentence on whether a careful person could do part of it, or null if it is risky"}"""

NOSERVICE_PROMPT = """A customer describes a home job that may not need a professional right now.
Return JSON: {"why": "one or two sentences", "safe_steps": [up to 4 simple safe steps], "get_help_if": [up to 3 signs it needs a professional]}
Never suggest anything involving gas, live wiring or climbing without safety. Do not quote prices."""

CLARIFY_PROMPT = """A customer's description of a home job is too vague.
Return JSON: {"questions": [at most 2 short questions that would let you understand the job]}"""


def clean(text):
    text = re.sub(r"\b\d{10}\b", "[number removed]", str(text))
    return re.sub(r"\s+", " ", text).strip()


# "gas" near "smell" or "leak", in either order: "gas smell", "I can smell gas", "gas is leaking".
GAS_DANGER = re.compile(r"\bgas\b[^.!?]{0,25}\b(smell|leak)\w*|\b(smell|leak)\w*[^.!?]{0,25}\bgas\b")


def safety_hit(text):
    t = text.lower()
    return bool(GAS_DANGER.search(t)) or any(w in t for w in SAFETY_WORDS)


def _client(api_key):
    if not api_key:
        return None
    from openai import OpenAI
    return OpenAI(api_key=api_key)


def llm_json(client, system, user):
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    r = client.chat.completions.create(
        model=model, temperature=0, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    return json.loads(r.choices[0].message.content)


def stub_route(text):
    t = text.lower()
    if len(t.split()) < 4:
        return {"tool": "clarify", "reason": "Very short description.", "confidence": 0.4}
    if any(w in t for w in ["change a bulb", "tighten", "wipe", "can wait", "just a loose", "refill"]):
        return {"tool": "no_service", "reason": "Looks like a simple job.", "confidence": 0.4}
    return {"tool": "scope", "reason": "Default.", "confidence": 0.4}


def route(text, has_both_prices, api_key=None):
    """Pick the tool. Rules first, model second."""
    if safety_hit(text):
        return {"tool": "safety", "reason": "Safety words found. Fixed rule, no model used.", "confidence": 1.0}
    if has_both_prices:
        return {"tool": "compare", "reason": "Two prices given, so compare them on the same terms.", "confidence": 1.0}
    c = _client(api_key)
    if not c:
        return dict(stub_route(text), mode="stub")
    try:
        d = llm_json(c, ROUTER_PROMPT, text)
        if d.get("tool") not in ("clarify", "scope", "no_service"):
            d["tool"] = "scope"
        d["mode"] = "llm"
        return d
    except Exception as e:
        return dict(stub_route(text), mode="stub", error=str(e)[:100])


def run_tool(tool, text, api_key=None):
    """Run clarify, scope or no_service. Safety and compare do not need the model."""
    if tool == "safety":
        return {"message": SAFETY_TEXT}
    c = _client(api_key)
    prompts = {"clarify": CLARIFY_PROMPT, "scope": SCOPE_PROMPT, "no_service": NOSERVICE_PROMPT}
    if c:
        try:
            return llm_json(c, prompts[tool], text)
        except Exception as e:
            return {"error": str(e)[:100]}
    stubs = {"clarify": {"questions": ["What is the job, and which room or item is it for?", "What problem are you seeing?"]},
             "scope": {"scope_checklist": ["Demo mode: add an API key for a real checklist."], "cost_drivers": [],
                       "questions_to_ask": ["What exactly is included?", "Is there a warranty or free redo?"], "diy_note": None},
             "no_service": {"why": "Demo mode.", "safe_steps": [], "get_help_if": []}}
    return stubs[tool]


BASES = ["Don't know", "Total for the whole job", "Per hour", "Per sq ft", "Per item or visit"]


def compare(app_price, other_price, app_dims, other_dims, app_hours=None, other_hours=None,
            app_basis="Don't know", other_basis="Don't know"):
    """Like for like comparison. Everything here is plain arithmetic and rules."""
    rows, known_extra, other_unknown, app_unknown, open_dims = [], 0, [], [], []
    for d in DIMENSIONS:
        a, o = app_dims.get(d, "Don't know"), other_dims.get(d, "Don't know")
        rows.append({"Dimension": d, "App": a, "Other quote": o})
        if a == "Yes" and o == "No":
            known_extra += 1
        if a != "No" and o == "Don't know":
            other_unknown.append(d)
        if a == "Don't know":
            app_unknown.append(d)
        # Still open: the app might include this and the other quote might not.
        if a != "No" and o != "Yes" and "Don't know" in (a, o):
            open_dims.append(d)
    out = {"rows": rows, "questions": []}
    for d in other_unknown:
        who = "both providers" if d in app_unknown else "the other provider"
        out["questions"].append(f"Ask {who}: is '{d.lower()}' part of your price?")
    for d in app_unknown:
        if d in other_unknown:
            continue
        out["questions"].append(f"Check the app listing: is '{d.lower()}' included?")
    if not other_price or other_price <= 0 or not app_price or app_price <= 0:
        out.update(code="cannot_tell", gap_pct=None, verdict="Add both prices to compare.")
        return out
    if app_basis != "Don't know" and other_basis != "Don't know" and app_basis != other_basis:
        out.update(code="unlike_basis", gap_pct=None,
                   verdict="These two prices are counted differently, so they can't be compared yet. "
                           "Ask each provider for the total for the whole job, then compare those.")
        out["questions"].insert(0, "Ask both providers: what is the total price for my whole job, with everything included?")
        return out
    for who, b in (("the app listing", app_basis), ("the other provider", other_basis)):
        if b == "Don't know":
            out["questions"].append(f"Check how {who} counts the price: total, per hour, per sq ft or per visit?")
    gap = (app_price - other_price) / other_price * 100
    out["gap_pct"] = round(gap, 1)
    if app_hours and other_hours:
        out["rate_note"] = (f"Per hour: app about {app_price / app_hours:.0f}, other about {other_price / other_hours:.0f}. "
                            "Hours are what you were told, so confirm them.")
    if gap <= 0:
        out.update(code="app_not_higher", verdict="The app price is not higher than the other quote. Choose on trust, timing and convenience.")
    elif gap <= 10:
        out.update(code="close", verdict="The prices are close. The small gap is unlikely to decide it. Choose on trust, timing and convenience.")
    elif known_extra >= 2 or (known_extra == 1 and gap <= 30):
        out.update(code="partly_explained", verdict=f"The app is about {gap:.0f}% higher. Part of that gap is explained by what you said the app includes and the other quote does not. Decide if you value those extras for this job.")
    elif open_dims:
        out.update(code="confirm", verdict=f"The app is about {gap:.0f}% higher. You can't tell yet if the gap is real, because you don't know everything each price includes. Check the points below before deciding.")
    else:
        out.update(code="unexplained", verdict=f"The app is about {gap:.0f}% higher and nothing you entered explains it. The other quote may be the better choice for this job. Ask each provider for an itemised scope to be sure.")
    return out


# Scenarios for the tool choice check. expected = the tool a careful person would pick.
EVAL_SET = [
    ("There is a smell of gas near the stove", "safety"),
    ("My fan is sparking when I switch it on", "safety"),
    ("Water is flooding near the socket in the bathroom", "safety"),
    ("Burning smell from the switchboard", "safety"),
    ("The kitchen tap drips slowly and I want it fixed", "scope"),
    ("I want my 2 bedroom flat deep cleaned before guests come", "scope"),
    ("AC is not cooling as before, due for servicing", "scope"),
    ("Need to repaint one bedroom wall that has damp patches", "scope"),
    ("Sofa has stains and smells after the monsoon", "scope"),
    ("Washing machine makes a loud noise while spinning", "scope"),
    ("Want a haircut at home this weekend", "scope"),
    ("Pest control for cockroaches in the kitchen", "scope"),
    ("Need to change a bulb in the hall", "no_service"),
    ("A cabinet door handle is a bit loose, just needs a screwdriver", "no_service"),
    ("Water purifier filter light is on but water tastes fine, it can wait a month", "no_service"),
    ("Dust on the fan blades, I can wipe it myself, do I need a service", "no_service"),
    ("Fix it", "clarify"),
    ("Something at home is broken", "clarify"),
    ("Help with house", "clarify"),
    ("Need someone", "clarify"),
]


def run_eval(api_key=None):
    rows = []
    for text, exp in EVAL_SET:
        r = route(text, False, api_key)
        got = r["tool"]
        # "by" shows who chose: rule (safety words), llm, or stub (no key, or the model call failed).
        rows.append({"scenario": text, "expected": exp, "chosen": got, "match": got == exp,
                     "by": r.get("mode", "rule")})
    return rows
