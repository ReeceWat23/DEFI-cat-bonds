"""The structuring agent's harness and tools, with Claude and the data source
stubbed: a scripted fake client plays the model, so no API calls are made.
Run: pytest ui/api/test_agent.py"""
import copy, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
import pytest
import _agent as agent
import _history as history
import _sources as src
import _spec
import index
from _sources import Reading
from test_structuring import mta


@pytest.fixture(autouse=True)
def data(monkeypatch, tmp_path):
    def fetch(source_id, metric, start, end, resolution):
        peak = {"8518750": "14.055", "8531680": "13.231"}[source_id]
        return [Reading(datetime(y, 10, 30, tzinfo=timezone.utc), Decimal(peak if y == 2012 else "6.5"), "verified")
                for y in range(1990, 2026)]
    monkeypatch.setitem(src.ADAPTERS, "water_level_api", fetch)
    monkeypatch.setitem(src.CATALOGS, "water_level_api", lambda: {
        "locations": [{"id": "nyc", "name": "New York City", "source_ids": ["8518750"]}],
        "sources": [{"id": "8518750", "name": "The Battery", "region": "NY"},
                    {"id": "8531680", "name": "Sandy Hook", "region": "NJ"},
                    {"id": "8443970", "name": "Boston", "region": "MA"}]})
    monkeypatch.setenv("HISTORY_CACHE_DIR", str(tmp_path))
    history._memory.clear(); history._catalogs.clear()
    yield
    history._memory.clear(); history._catalogs.clear()


# ── a fake Claude ────────────────────────────────────────────────────────────

def use(_tool, **args):
    return ("tool_use", _tool, args)


def reasons(spec):
    return [{"source_id": l["source_id"], "gauge_reason": "next to the tunnels",
             "threshold_reason": "only 2012 reached it"} for l in spec["legs"]]


def submit(spec, legs=None, **over):
    return use("submit_draft", **{"spec_json": json.dumps(spec), "name": "NYC surge", "summary": "Pays on a Sandy.",
                                 "structure_reason": "both gauges guard against one bad sensor",
                                 "legs": reasons(spec) if legs is None else legs, **over})


class FakeClaude:
    """Plays back one scripted turn per call: a list of tool calls, or a stop reason."""

    def __init__(self, *turns):
        self.turns, self.requests = list(turns), []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.requests.append(copy.deepcopy(kw["messages"]))
        turn = self.turns.pop(0)
        usage = NS(input_tokens=100, output_tokens=10, cache_read_input_tokens=50)
        if isinstance(turn, str):
            return NS(stop_reason=turn, content=[NS(type="text", text="done")], usage=usage, stop_details=None)
        content = [NS(type="tool_use", id=f"t{len(self.requests)}_{i}", name=n, input=a)
                   for i, (_, n, a) in enumerate(turn)]
        return NS(stop_reason="tool_use", content=content, usage=usage, stop_details=None)

    def results(self, n):
        """The tool results sent back in request n (0-based)."""
        return self.requests[n][-1]["content"]


# ── the run ──────────────────────────────────────────────────────────────────

def test_brief_to_draft_with_our_replay():
    spec = mta()
    claude = FakeClaude(
        [use("list_products")],
        [use("search_sources", product_id="noaa_water_level", version=1, query="new york")],
        [use("source_history", product_id="noaa_water_level", version=1, source_id="8518750", metric="water_level"),
         use("source_history", product_id="noaa_water_level", version=1, source_id="8531680", metric="water_level")],
        [use("validate_spec", spec_json=json.dumps(spec))],
        [use("replay_spec", spec_json=json.dumps(spec))],
        [submit(spec)],
    )
    r = agent.draft("Cover the MTA's tunnels against a Sandy-class surge.", client=claude)

    assert r["spec"] == spec and r["hash"] == _spec.spec_hash(spec)
    assert r["author_kind"] == "agent" and r["model"] == agent.MODEL
    assert r["units_label"] == {"water_level": "ft"}
    assert [x["source_id"] for x in r["reasons"]] == ["8518750", "8531680"]
    assert r["replay"]["years_paid"] == [2012] and r["replay_error"] is None   # from _replay, not the model
    assert [s["tool"] for s in r["steps"]] == ["list_products", "search_sources", "source_history", "source_history",
                                               "validate_spec", "replay_spec", "submit_draft"]
    assert r["usage"]["input_tokens"] == 600

    products = json.loads(claude.results(1)[0]["content"])["products"]
    assert {p["product_id"] for p in products} == {"noaa_water_level", "weather_station_temp"}
    found = json.loads(claude.results(2)[0]["content"])
    assert [s["id"] for s in found["sources"]] == ["8518750"] and found["sources"][0]["markets"] == ["New York City"]
    hist = json.loads(claude.results(3)[0]["content"])
    assert hist["biggest_years"][0] == {"year": 2012, "value": 14.055, "date": "2012-10-30"}
    assert len(claude.results(3)) == 2                     # both results in one message
    assert json.loads(claude.results(4)[0]["content"]) == {"ok": True, "hash": r["hash"]}
    assert json.loads(claude.results(5)[0]["content"])["years_paid"] == [2012]


def test_mistakes_go_back_to_the_model_to_fix():
    spec = mta()
    bad = {**spec, "combine": "most"}
    claude = FakeClaude(
        [use("validate_spec", spec_json=json.dumps(bad)), use("validate_spec", spec_json="{not json")],
        [use("search_sources", product_id="nope", version=1, query="")],
        [use("source_history", product_id="noaa_water_level", version=1, source_id="8518750", metric="wind")],
        [use("replay_spec", spec_json=json.dumps(bad)), use("drop_table", x=1)],
        [submit(spec, legs=reasons(spec)[:1])],            # a leg with no reason
        [submit(spec, name="  ")],
        [submit(spec)],
    )
    r = agent.draft("brief", client=claude)
    first = claude.results(1)
    assert first[0]["is_error"] and "combine" in first[0]["content"]
    assert first[1]["is_error"] and "not valid JSON" in first[1]["content"]
    assert claude.results(2)[0]["is_error"] and "list_products" in claude.results(2)[0]["content"]
    assert "no metric 'wind'" in claude.results(3)[0]["content"]
    assert claude.results(4)[0]["is_error"] and "no tool 'drop_table'" in claude.results(4)[1]["content"]
    assert "one reason entry per leg" in claude.results(5)[0]["content"]
    assert "fill in: name" in claude.results(6)[0]["content"]
    assert r["hash"] == _spec.spec_hash(spec)


def test_a_source_that_is_down_is_reported_not_raised(monkeypatch):
    def down(*a):
        raise src.SourceError("water-level-api didn't answer")
    monkeypatch.setitem(src.ADAPTERS, "water_level_api", down)
    spec = mta()
    claude = FakeClaude(
        [use("source_history", product_id="noaa_water_level", version=1, source_id="8518750", metric="water_level")],
        [submit(spec)])
    r = agent.draft("brief", client=claude)
    assert claude.results(1)[0]["is_error"] and "data source failed" in claude.results(1)[0]["content"]
    assert r["replay"] is None and "didn't answer" in r["replay_error"]


def test_it_is_asked_once_to_submit_then_gives_up():
    spec = mta()
    r = agent.draft("brief", client=FakeClaude("end_turn", [submit(spec)]))
    assert r["hash"] == _spec.spec_hash(spec)
    with pytest.raises(agent.AgentError, match="end_turn"):
        agent.draft("brief", client=FakeClaude("end_turn", "end_turn"))


def test_stops_without_a_draft():
    with pytest.raises(agent.AgentError, match="refusal"):
        agent.draft("brief", client=FakeClaude("refusal"))
    with pytest.raises(agent.AgentError, match="max_tokens"):
        agent.draft("brief", client=FakeClaude("max_tokens"))
    with pytest.raises(agent.AgentError, match="turns"):
        agent.draft("brief", client=FakeClaude(*[[use("list_products")]] * agent.MAX_TURNS))
    with pytest.raises(agent.AgentError, match="brief"):
        agent.draft("  ", client=FakeClaude())


def test_a_schema_failure_is_discarded_and_retried_once():
    spec = mta()
    claude = FakeClaude("schema_enforcement_failed", [submit(spec)])
    agent.draft("brief", client=claude)
    assert claude.requests[0] == claude.requests[1]           # nothing from the failed turn was kept


def test_it_can_only_read():
    assert {t["name"] for t in agent.TOOLS} == {"list_products", "search_sources", "source_history",
                                               "validate_spec", "replay_spec", "submit_draft"}
    assert set(agent.HANDLERS) == {t["name"] for t in agent.TOOLS} - {"submit_draft"}
    for t in agent.TOOLS:
        assert t["strict"] and t["input_schema"]["additionalProperties"] is False


def test_notes_name_every_leg():
    spec = mta()
    r = agent.draft("brief", client=FakeClaude([submit(spec)]))
    text = agent.notes(r)
    assert "The Battery (8518750)" in text and "Sandy Hook (8531680)" in text and "Pays on a Sandy." in text


# ── the route ────────────────────────────────────────────────────────────────

def test_route_needs_the_admin_key_and_returns_the_draft(monkeypatch):
    api = index.app.test_client()
    monkeypatch.delenv("ADMIN_API_KEY", raising=False)
    assert api.post("/api/structuring/agent", json={"brief": "x"}).status_code == 503
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    assert api.post("/api/structuring/agent", json={"brief": "x"}).status_code == 401

    seen = []
    monkeypatch.setattr(agent, "draft", lambda brief: seen.append(brief) or {"hash": "h"})
    r = api.post("/api/structuring/agent", json={"brief": "cover NYC"}, headers={"X-Admin-Key": "k"})
    assert r.status_code == 200 and r.json == {"hash": "h"} and seen == ["cover NYC"]

    def fails(brief):
        raise agent.AgentError("the agent stopped without a draft (refusal)")
    monkeypatch.setattr(agent, "draft", fails)
    r = api.post("/api/structuring/agent", json={"brief": "x"}, headers={"X-Admin-Key": "k"})
    assert r.status_code == 422 and "refusal" in r.json["error"]

    def no_credentials(brief):
        raise agent.anthropic.AnthropicError("no API key")
    monkeypatch.setattr(agent, "draft", no_credentials)
    r = api.post("/api/structuring/agent", json={"brief": "x"}, headers={"X-Admin-Key": "k"})
    assert r.status_code == 503 and "can't run here" in r.json["error"]
