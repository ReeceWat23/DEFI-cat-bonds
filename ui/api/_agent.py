"""
The structuring agent (DEAL 011/PLAN.md §6): a plain-English brief in, a draft
trigger spec out, with our evaluator's replay and a short reason for each gauge
and threshold.

It is one more author of the same spec file. Its tools only read: the product
list, the sources, their history, validate and replay. It cannot save, approve,
deploy, report or add an API; a person does those from the dashboard. Every
replay number it sees or returns comes from _replay.py, never from the model.

    python3 ui/api/_agent.py "Protect the MTA's tunnels against a Sandy-class surge"
    python3 ui/api/_agent.py --file brief.txt --json

Needs Claude credentials (ANTHROPIC_API_KEY, or an `ant auth login` profile) and
whatever the product's adapter needs (water-level-api for NOAA tide gauges).
"""

import json
import statistics
import sys
from typing import Callable

import anthropic

import _history as history
import _replay
import _sources
import _spec

MODEL = "claude-opus-5-6"
MAX_TOKENS = 16000
EFFORT = "high"
MAX_TURNS = 24          # model calls per brief; a normal draft takes 6-12
SEARCH_LIMIT = 25
TOP_YEARS = 15
AUTHOR = f"structuring agent ({MODEL})"


class AgentError(RuntimeError):
    pass


# ── What the agent is told ───────────────────────────────────────────────────

SYSTEM = f"""You structure parametric catastrophe bonds for RHODEX. A person gives you a brief in plain English; you draft the trigger: the exact rule, on public data, that decides whether the bond pays.

What investors buy is protection against a true catastrophe: a trigger that pays rarely and only when something genuinely severe happens. A trigger that would have paid once in decades is doing its job, so never describe a rare trigger as weak. Do not tune a threshold to make payouts more frequent unless the brief asks for that.

## The spec

A draft is one JSON object, the spec. It looks like this (angle brackets mark values you choose):

{{
  "spec_version": {_spec.SPEC_VERSION},
  "product": {{"id": "<product_id>", "version": <version>}},
  "combine": "all" | "any",
  "event_window_hours": <integer, {_spec.EVENT_WINDOW_HOURS[0]} to {_spec.EVENT_WINDOW_HOURS[1]}>,
  "legs": [
    {{"source_id": "<id from search_sources>", "label": "<short human name>", "metric": "<metric from the product>",
      "aggregate": "max", "op": ">=", "threshold": "<decimal string, e.g. \\"8.5\\">",
      "units": "<the metric's units>", "resolution": "<one of the metric's resolutions>"}}
  ],
  "rules": {{"source_offline": "keep_peak_so_far", "review_window_days": <integer, {_spec.REVIEW_WINDOW_DAYS[0]} to {_spec.REVIEW_WINDOW_DAYS[1]}>}}
}}

- A leg is one source (a gauge or station) and a threshold on its peak reading. One to {_spec.MAX_LEGS} legs, all from the same product.
- "combine": "all" pays only when every leg reaches its threshold inside the same event window; "any" pays when one leg does. "all" across nearby gauges guards against one faulty sensor; "any" spreads cover across separate sites.
- "event_window_hours" is how far apart in time the legs' peaks may be and still count as one event.
- The threshold is a decimal string in the metric's units, at most 6 decimal places. Write the level a person would write: "8.5", not "8.4999".
- "review_window_days" is the time the company has to check a crossing before it pays. Use {_spec.DEFAULT_REVIEW_WINDOW_DAYS} unless the brief says otherwise.
- Cover starts as soon as the bond is live; there is no waiting period to add.

## How to work

1. Call list_products and pick the product whose data measures the peril in the brief. Only these products exist; you cannot add a data source or point at a URL.
2. Call search_sources to find the gauges or stations that matter for the exposure in the brief. Prefer sources close to the exposure with long records.
3. Call source_history on each candidate to see its yearly peaks, then choose thresholds from that record, not from memory.
4. Call validate_spec, then replay_spec, and adjust until the replay matches the brief. The replay counts past events with the same evaluator that settles real bonds; it is a sanity check, not a modelled expected loss.
5. Finish by calling submit_draft exactly once, with the spec, a name, a summary and a reason for every leg.

All numbers you cite must come from tool results. Do not compute return periods, averages or counts yourself; quote the replay. If the brief cannot be met with the products here, say so in the summary and submit the closest honest draft.

You draft only. You cannot save, approve, deploy, post reports or add an API; a person reviews your draft and does those."""


def _tool(name: str, description: str, properties: dict) -> dict:
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(properties), "additionalProperties": False}}


_PRODUCT = {"product_id": {"type": "string"}, "version": {"type": "integer"}}
_SPEC_JSON = {"spec_json": {"type": "string", "description": "The whole spec as a JSON object, serialized to a string."}}

TOOLS = [
    _tool("list_products", "Every data product a spec can use: its metrics, units and resolutions.", {}),
    _tool("search_sources",
          f"Sources (gauges or stations) of a product whose id, name, region or market matches the query. "
          f"Returns at most {SEARCH_LIMIT}; an empty query lists the first ones and the total.",
          {**_PRODUCT, "query": {"type": "string", "description": "e.g. a city, state code, station name or id."}}),
    _tool("source_history",
          "One source's record: years covered, the highest reading of each of its "
          f"{TOP_YEARS} biggest years with dates, and the median yearly peak.",
          {**_PRODUCT, "source_id": {"type": "string"}, "metric": {"type": "string"}}),
    _tool("validate_spec", "Checks a spec. Returns its hash, or every problem found.", _SPEC_JSON),
    _tool("replay_spec",
          "Replays a valid spec against history with the settlement evaluator: the years it would have paid, "
          "how often, the closest misses and what each leg adds.", _SPEC_JSON),
    _tool("submit_draft", "Hands the finished draft to a person for review. Call it once, at the end.", {
        **_SPEC_JSON,
        "name": {"type": "string", "description": "Short deal name, e.g. \"NYC tunnels storm surge\"."},
        "summary": {"type": "string", "description": "Two to four sentences: what it covers and how rarely the replay says it pays."},
        "structure_reason": {"type": "string", "description": "Why this combine rule and event window."},
        "legs": {"type": "array", "description": "One entry per leg in the spec.", "items": {
            "type": "object", "additionalProperties": False, "required": ["source_id", "gauge_reason", "threshold_reason"],
            "properties": {"source_id": {"type": "string"},
                           "gauge_reason": {"type": "string", "description": "Why this source."},
                           "threshold_reason": {"type": "string", "description": "Why this level, citing its record."}}}},
    }),
]


# ── The tools: read-only, and every number from our code ────────────────────

class ToolError(ValueError):
    """Goes back to the model as an error result, so it can fix its call."""


def _product(args: dict) -> dict:
    try:
        product = _spec.get_product(args["product_id"], args["version"])
    except _spec.ProductNotFound:
        raise ToolError(f"no product {args['product_id']!r} version {args['version']}; call list_products")
    if product.get("status") != "active":
        raise ToolError(f"{product['product_id']} is not active")
    return product


def _parse(text: str) -> dict:
    try:
        return _spec.parse(text)
    except _spec.SpecError as e:
        raise ToolError("the spec has problems:\n- " + "\n- ".join(e.errors))


def list_products(_args: dict) -> dict:
    return {"products": [
        {"product_id": p["product_id"], "version": p["version"], "name": p["name"],
         "description": p.get("data_source_description", ""),
         "metrics": {k: {f: m[f] for f in ("units", "units_label", "description", "resolutions")}
                     for k, m in p["metrics"].items()}}
        for p in _spec.list_products() if p.get("status") == "active"]}


def search_sources(args: dict) -> dict:
    cat = history.catalog(_product(args))
    q = args["query"].strip().lower()
    markets: dict[str, list[str]] = {}
    for loc in cat["locations"]:
        for sid in loc["source_ids"]:
            markets.setdefault(sid, []).append(loc["name"])
    hits = [dict(s, markets=markets.get(s["id"], [])) for s in cat["sources"]
            if not q or q in " ".join([s["id"], s["name"], s.get("region") or "", *markets.get(s["id"], [])]).lower()]
    return {"total": len(hits), "sources": hits[:SEARCH_LIMIT]}


def source_history(args: dict) -> dict:
    product = _product(args)
    if args["metric"] not in product["metrics"]:
        raise ToolError(f"{product['product_id']} has no metric {args['metric']!r}")
    years = history.annual_peaks(history.get(product, args["source_id"], args["metric"]))
    m = product["metrics"][args["metric"]]
    if not years:
        return {"source_id": args["source_id"], "years_with_data": 0, "note": "no readings; a bond on it could never pay"}
    return {
        "source_id": args["source_id"], "units": m["units"], "resolution_used": m["replay_resolution"],
        "first_year": years[0]["year"], "last_year": years[-1]["year"], "years_with_data": len(years),
        "median_yearly_peak": statistics.median(y["value"] for y in years),
        "biggest_years": sorted(years, key=lambda y: -y["value"])[:TOP_YEARS],
    }


def validate_spec(args: dict) -> dict:
    spec = _parse(args["spec_json"])
    errors = _spec.validate(spec, new_deal=True)
    if errors:
        raise ToolError("the spec has problems:\n- " + "\n- ".join(errors))
    return {"ok": True, "hash": _spec.spec_hash(spec)}


def run_replay(spec: dict, top: int | None = None) -> dict:
    """The dashboard's replay, exactly: same history, same period, same evaluator."""
    _spec.require_valid(spec)
    product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
    readings = [history.get(product, leg["source_id"], leg["metric"]) for leg in spec["legs"]]
    result = _replay.replay(spec, readings, history.START, history._now())
    if top is not None:
        result = {**result, "payouts": result["payouts"][:top]}
    return result


def replay_spec(args: dict) -> dict:
    spec = _parse(args["spec_json"])
    errors = _spec.validate(spec, new_deal=True)
    if errors:
        raise ToolError("validate it first; the spec has problems:\n- " + "\n- ".join(errors))
    return run_replay(spec, top=10)


def check_submission(args: dict) -> dict:
    """The submitted draft, checked. Raises ToolError so the model can fix it."""
    validate_spec(args)
    spec = _spec.parse(args["spec_json"])
    given = [l["source_id"] for l in args["legs"]]
    wanted = [l["source_id"] for l in spec["legs"]]
    if sorted(given) != sorted(wanted):
        raise ToolError(f"give exactly one reason entry per leg: the spec's legs are {wanted}, the reasons cover {given}")
    empty = [k for k in ("name", "summary", "structure_reason") if not args[k].strip()]
    empty += [f"a reason for {l['source_id']}" for l in args["legs"]
              if not (l["gauge_reason"].strip() and l["threshold_reason"].strip())]
    if empty:
        raise ToolError("fill in: " + ", ".join(empty))
    return spec


HANDLERS: dict[str, Callable[[dict], dict]] = {
    "list_products": list_products, "search_sources": search_sources, "source_history": source_history,
    "validate_spec": validate_spec, "replay_spec": replay_spec,
}


def _call_tool(name: str, args: dict) -> tuple[str, bool]:
    """(result text, is_error). Expected failures go back to the model to fix."""
    try:
        if name not in HANDLERS:
            raise ToolError(f"no tool {name!r}")
        return json.dumps(HANDLERS[name](args), default=str), False
    except (ToolError, _spec.SpecError) as e:
        return str(e), True
    except _sources.SourceError as e:
        return f"the data source failed: {e}", True
    except (KeyError, TypeError) as e:
        return f"bad arguments ({e!r})", True


# ── The loop ─────────────────────────────────────────────────────────────────

def _create(client, messages: list) -> object:
    return client.beta.messages.create(
        model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, tools=TOOLS, messages=messages,
        output_config={"effort": EFFORT},
        cache_control={"type": "ephemeral"},          # each turn re-reads the last one's prefix
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    )


def draft(brief: str, client=None, on_step: Callable[[str], None] | None = None) -> dict:
    """Runs the agent on a brief. Returns the draft with our own replay of it.
    Raises AgentError if it stops without a valid draft."""
    if not isinstance(brief, str) or not brief.strip():
        raise AgentError("write a brief first")
    client = client or anthropic.Anthropic()
    step = on_step or (lambda _: None)
    messages: list = [{"role": "user", "content": brief.strip()}]
    steps: list[dict] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    nudged = schema_retry = False

    for _ in range(MAX_TURNS):
        resp = _create(client, messages)
        for k in usage:
            usage[k] += getattr(resp.usage, k, 0) or 0
        if resp.stop_reason == "schema_enforcement_failed" and not schema_retry:
            schema_retry = True       # discard it, run none of its calls, ask again
            continue
        if resp.stop_reason == "end_turn" and not nudged:
            nudged = True
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": "Finish by calling submit_draft with your draft."}]
            continue
        if resp.stop_reason != "tool_use":
            detail = getattr(getattr(resp, "stop_details", None), "explanation", None)
            raise AgentError(f"the agent stopped without a draft ({resp.stop_reason}{': ' + detail if detail else ''})")

        messages.append({"role": "assistant", "content": resp.content})
        results, submitted = [], None
        for block in resp.content:
            if block.type != "tool_use":
                continue
            args = block.input if isinstance(block.input, dict) else {}
            if block.name == "submit_draft":
                try:
                    submitted = (check_submission(args), args)
                    text, is_error = "Received. A person will review it.", False
                except (ToolError, KeyError, TypeError) as e:
                    text, is_error = str(e), True
            else:
                text, is_error = _call_tool(block.name, args)
            steps.append({"tool": block.name, "ok": not is_error,
                          "input": {k: v for k, v in args.items() if k != "spec_json"}})
            step(f"{block.name}{' (error)' if is_error else ''}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error})
        messages.append({"role": "user", "content": results})
        if submitted:
            spec, args = submitted
            return _result(spec, args, steps, usage)
    raise AgentError(f"the agent used its {MAX_TURNS} turns without submitting a draft")


def _result(spec: dict, args: dict, steps: list, usage: dict) -> dict:
    out = {
        "spec": spec, "hash": _spec.spec_hash(spec), "name": args["name"].strip(), "summary": args["summary"].strip(),
        "structure_reason": args["structure_reason"].strip(),
        "reasons": [{k: l[k].strip() if k != "source_id" else l[k] for k in ("source_id", "gauge_reason", "threshold_reason")}
                    for l in args["legs"]],
        "units_label": {l["metric"]: _spec.get_product(spec["product"]["id"], spec["product"]["version"])
                        ["metrics"][l["metric"]]["units_label"] for l in spec["legs"]},
        "author": AUTHOR, "author_kind": "agent", "model": MODEL, "steps": steps, "usage": usage,
        "replay": None, "replay_error": None,
    }
    out["notes"] = notes(out)
    try:   # ours, not the agent's: run it again rather than trust anything it said
        out["replay"] = run_replay(spec)
    except (_sources.SourceError, _spec.SpecError) as e:
        out["replay_error"] = str(e)
    return out


def notes(result: dict) -> str:
    """The reasons as one block of text, for the draft's notes field."""
    lines = [result["summary"], "", f"Structure: {result['structure_reason']}"]
    labels = {l["source_id"]: l["label"] for l in result["spec"]["legs"]}
    for r in result["reasons"]:
        lines += ["", f"{labels.get(r['source_id'], r['source_id'])} ({r['source_id']})",
                  f"Gauge: {r['gauge_reason']}", f"Threshold: {r['threshold_reason']}"]
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    import os

    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))
    except ImportError:
        pass
    ap = argparse.ArgumentParser(description="Draft a trigger spec from a brief.")
    ap.add_argument("brief", nargs="?")
    ap.add_argument("--file")
    ap.add_argument("--json", action="store_true", help="print the whole result as JSON")
    a = ap.parse_args()
    text = open(a.file, encoding="utf-8").read() if a.file else a.brief
    try:
        r = draft(text or "", on_step=lambda s: print(f"  {s}", file=sys.stderr))
    except (AgentError, anthropic.AnthropicError) as e:
        sys.exit(f"error: {e}")
    if a.json:
        print(json.dumps(r, indent=2, default=str))
        sys.exit(0)
    print(f"\n{r['name']}  (terms ID {r['hash'][:12]})\n")
    print(json.dumps(r["spec"], indent=2))
    print("\n" + notes(r))
    if r["replay"]:
        print("\nOur replay")
        _replay._print_replay(r["replay"])
    else:
        print(f"\nReplay failed: {r['replay_error']}")
