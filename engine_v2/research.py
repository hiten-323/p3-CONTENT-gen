"""Weekly research brief from provenance-tagged seed signals. Fail-closed.

Reel-inspired research agent, lean version: no scraping, no network, no
invented competitor claims. A human/agent records a public signal in
config/research_seeds.json with its source and observation date; this
module turns only well-formed, fact-gate-passing seeds into candidate
ideas for the weekly planner, each carrying its provenance. A seed
without source/date, or whose angle fails facts.validate_text (unverified
price, contradiction, invented anecdote), is rejected with a reason --
never rewritten into a claim.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import facts
from .core import Idea, hook_similarity, DEDUP_SIMILARITY

SEEDS_PATH = Path("config/research_seeds.json")
MAX_SEED_AGE_DAYS = 21


@dataclass(frozen=True)
class ResearchSeed:
    topic: str
    angle: str          # hook candidate, must pass the facts gate
    body: str           # verified-facts body copy
    source: str         # public URL or named source, required
    observed_at: date   # when the signal was seen, required


@dataclass(frozen=True)
class RejectedSeed:
    topic: str
    reason: str


def _parse_seed(raw: dict) -> ResearchSeed:
    return ResearchSeed(
        topic=str(raw["topic"]).strip(),
        angle=str(raw["angle"]).strip(),
        body=str(raw["body"]).strip(),
        source=str(raw["source"]).strip(),
        observed_at=date.fromisoformat(str(raw["observed_at"])),
    )


def load_seeds(path: Path = SEEDS_PATH) -> tuple[list[ResearchSeed], list[RejectedSeed]]:
    """Load seeds; malformed entries are rejected, never guessed at."""
    try:
        data = json.loads(Path(path).read_text())
        raw_seeds = data["seeds"]
    except Exception:
        return [], [RejectedSeed("", "research_seeds_unreadable")]
    seeds, rejected = [], []
    for raw in raw_seeds:
        try:
            seed = _parse_seed(raw)
        except Exception:
            rejected.append(RejectedSeed(str(raw.get("topic", "")), "malformed_seed"))
            continue
        if not seed.source or not seed.angle or not seed.body:
            rejected.append(RejectedSeed(seed.topic, "missing_provenance_or_copy"))
            continue
        seeds.append(seed)
    return seeds, rejected


def seed_to_idea(seed: ResearchSeed) -> Idea:
    digest = hashlib.sha256(
        f"{seed.source}|{seed.observed_at}|{seed.angle}".encode()).hexdigest()[:8]
    return Idea(idea_id=f"research-{digest}", hook=seed.angle, body=seed.body)


def build_research_brief(week_start: date, seeds: list[ResearchSeed] | None = None,
                         history_hooks: list[str] | None = None,
                         ) -> dict:
    """Candidate ideas for the week starting `week_start`, with provenance.

    Returns {"ideas": [Idea...], "provenance": {idea_id: {...}},
    "rejected": [RejectedSeed...]}. Stale (>21d), future-dated,
    fact-gate-failing and near-duplicate seeds are rejected with reasons.
    """
    if seeds is None:
        seeds, rejected = load_seeds()
    else:
        rejected = []
    history = list(history_hooks or [])
    ideas, provenance = [], {}
    for seed in seeds:
        age = (week_start - seed.observed_at).days
        if age < 0:
            rejected.append(RejectedSeed(seed.topic, "future_dated_seed"))
            continue
        if age > MAX_SEED_AGE_DAYS:
            rejected.append(RejectedSeed(seed.topic, "stale_seed"))
            continue
        violations = facts.validate_text(f"{seed.angle}\n\n{seed.body}")
        if violations:
            rejected.append(RejectedSeed(
                seed.topic,
                "safety_gate:" + ",".join(v.rule for v in violations)))
            continue
        if any(hook_similarity(seed.angle, h) >= DEDUP_SIMILARITY
               for h in history):
            rejected.append(RejectedSeed(seed.topic, "dedup_30d"))
            continue
        idea = seed_to_idea(seed)
        ideas.append(idea)
        provenance[idea.idea_id] = {
            "topic": seed.topic, "source": seed.source,
            "observed_at": seed.observed_at.isoformat()}
        history.append(seed.angle)
    return {"ideas": ideas, "provenance": provenance, "rejected": rejected}
