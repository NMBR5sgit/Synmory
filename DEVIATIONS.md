# Deviation & Interpretation Log — Synmory Roadmap

Ongoing log, updated per section. Source of truth for the deviations section
of the final Phase 7 consolidated report.

Categories:
- **D-xx** — spec interpretation (spec under-specified; a decision was made and is documented here)
- **P-xx** — plan-vs-spec mismatch (spec authoritative; plan corrected)
- **B-xx** — implementation gap/bug found and fixed (spec was correct; code lagged)

## Entries

### D-01 — Definition of a "derived record" (P3-3, §11.3)
§11.3: "Committed derived records — including observations, abstractions,
procedures, mental models, and materialized views — MUST be immutable."
**Decision:** a record is a *derived record* iff it carries a `derivation`
block on the envelope. A hand-written record of a derived-layer type without
a block (e.g., a human-authored procedure) is an atomic memory; §11.3 rules
do not apply to it.
**Rationale:** non-breaking for all pre-P3-3 records (existing procedure
fixtures); the spec's rules attach to synthesized content, which is exactly
what a derivation block marks.

### D-02 — External references are canonical evidence anchors (P3-3, §11.3)
§11.3: "A derived record MUST retain at least one traceable path to canonical
evidence." §6.3's source/evidence layer includes "document references".
**Decision:** an `input_refs` entry that does not resolve to a stored record
(e.g., `doc://reports/q3.pdf`) counts as a canonical evidence root.
**Rationale:** external references cannot be "chains of derived summaries";
only stored records can form such chains.

### D-03 — `reproducibility: lost` exempts from citation rules (P3-3, §11.3)
§11.3: "`lost` means required inputs or processing capability are
unavailable."
**Decision:** a record with `reproducibility: lost` is exempt from the
input-citation and canonical-path requirements (the inputs are unavailable by
definition); it is instead flagged `rederivation_required: true` and is
excluded from high-stakes retrieval without warning (enforced in retrieval
refinement, P3-6).
**Rationale:** a record that has lost its inputs cannot cite them; the flag
preserves the §11.3 requirement ("MUST be flagged for re-derivation").

### D-04 — Derivation DAG edge semantics (P3-3, §11.3)
§11.3: the DAG includes "`derived_from`, and any `supports`, `generalizes`,
or `specializes` edge when used as a derivation dependency".
**Decision:**
1. Every `derivation.input_refs` citation is a DAG edge (citations ARE
   dependencies; otherwise a summary-only circular chain could evade the
   acyclicity rule by citing without a relation edge).
2. "`used as a derivation dependency`" for supports/generalizes/specializes
   is interpreted as: the source record cites the target as an input
   (input_refs or derived_from target). Uncited supports/g/s edges stay
   ordinary semantic edges and may form cycles (spec: "This rule does not
   prohibit legitimate cycles in ordinary semantic relationships").
**Rationale:** literal reading of the spec leaves "when used as a derivation
dependency" undefined; the input-citation test is the only mechanically
decidable criterion.

### D-05 — Envelope schema 1.1.0 reused for additive derivation property (P3-3)
**Decision:** `rederivation_required` added to the `derivation` block without
a schema version bump (1.0.0 → 1.1.0 happened in P3-1; this is a further
additive optional property within 1.1.0, re-published).
**Rationale:** additive optional property with `additionalProperties: true`;
1.1.0 had no external consumers yet (published in the same phase).

### D-06 — Predictive promotion rule (P3-4, §11.7)
§11.7: "Never promote a prediction to fact without validation."
**Decision:** "promote to fact" = assigning authority `established`,
`verified`, or `user_confirmed` to a hypothesis/prediction record. Enforced:
- `retain`: promotion requires `payload.evaluation` or `evidence_refs`;
- `revise`: promotion requires `payload.evaluation` on the new payload or
  `validation_state == "validated"` (the validation workflow is the
  validation mechanism).
**Rationale:** the spec does not define which actions constitute "promotion";
the authority ladder (§7.5) is the only machine-checkable notion of a claim
being treated as fact.

### D-07 — Creative records carry hypothetical authority only (P3-4, §7.2/§11.7)
§11.7's never-promote rule and the creative payload description ("Hypothetical
authority only; promotion requires the validation workflow").
**Decision:** a creative record may be retained only with authority in
{proposed, hypothesis, agent_observed}; later promotion requires
`validation_state == "validated"`.
**Rationale:** ideas/analogies/candidate explanations are by nature
unvalidated; this mirrors the prediction rule.

### D-08 — Negative-knowledge completeness per state (P3-4, §11.6)
§11.6: "Store tested failures with conditions, environment, attempted method,
error/outcome, and evidence."
**Decision:** state-specific enforcement instead of all-fields-for-all-states:
- `tested_and_failed`: requires `method` + (`error`|`outcome`) + evidence
  (payload `evidence_refs` or retain `evidence_refs`);
- `failed_under_conditions`: adds required `conditions`;
- `unsafe_or_prohibited`: requires `conditions`;
- `deprecated_or_superseded`: requires evidence;
- `not_tested`, `unknown_outcome`: no additions.
`environment` is not strictly required (recorded when available).
**Rationale:** the spec's field list describes tested failures; requiring
error/evidence on `not_tested` records would be contradictory.

### D-09 — Self-model model-filter semantics (P3-4, §11.8)
§11.8: "Separate agent identity from model identity. New models do not
automatically inherit demonstrated capabilities from prior models."
**Decision:** `self_model_summary(actor_id, model=...)` includes only records
attributed to that model. Records with no model attribution are never
silently presented as the model's capabilities; they are reported separately
as `unattributed`.
**Rationale:** inclusion would be exactly the automatic inheritance the spec
forbids; silent exclusion would lose data.

### D-10 — Goals recovery view (P3-4, §11.9)
§11.9: "Recover incomplete tasks after restart without inventing progress."
**Decision:** `active_tasks()` returns only stored state (objective, status,
progress strings, blockers, next actions, due) for goals with lifecycle
`active` and payload status not in {completed, abandoned}. No field is
synthesized; progress is the stored string verbatim.
**Rationale:** direct reading of the spec.

### D-11 — Sync replay requires full envelope equality (P2-6, §12)
**Decision:** a replayed sync operation is accepted as idempotent only when
the full envelope matches the stored one; any mismatch becomes a conflict
record instead of a silent accept.
**Rationale:** hardening beyond a lenient idempotency reading — prevents a
forged replay from silently rewriting committed content.

### P-01 — §7.3 relationship vocabulary count (P3-2)
The plan listed 28 relationship terms; the spec lists 30.
**Resolution:** spec authoritative; `RELATION_TYPES` has 30 terms.

### B-01 — `core.revise()` dropped relationships and derivation block (P3-3)
Revisions previously lost `relationships` and the `derivation` block,
violating §7.3 (relation records must carry revision history) and §11.3
("retain prior revisions"; corrections carry `derived_from` links to prior
revisions and canonical evidence).
**Resolution:** both are carried forward on every revision; derived
corrections additionally gain a `derived_from` link to the prior revision.

### B-02 — `store.current_id()` returns the head revision id, not the root (P3-2)
Bitemporal root resolution must use `get_record_row(id)["root_id"]`.
**Resolution:** documented; all root resolution goes through `_resolve_root`.

### B-03 — `records` INSERT placeholder count (P3-2)
Adding migration-3 columns shifted the INSERT binding count.
**Resolution:** fixed; kept aligned in P3-3 (no new columns added).

### D-12 — Erasure envelope shape (P3-5, CM-24, §15.5)
The CM-24 design doc says L1 erasure writes `records.doc` → `{"erased": true,
"erased_at": <ts>, "erased_by": <actor>}`.
**Decision:** the doc cell is rewritten as a schema-valid envelope with the
original structure preserved, `payload = {}`, `extensions["erased"] =
{erased_at, erased_by}`, and a recomputed `content_hash`. A bare
`{"erased": true}` would not pass `validate_record` (missing envelope fields)
and would corrupt the recovery/FTS parity invariants.
**Rationale:** the spec's hard requirement is "remove the payload" and keep the
store recoverable; the exact erasure marker shape is a design-doc detail that
conflicts with envelope validation.

### D-13 — Whole-root tombstone (P3-5, CM-24, §15.5)
**Decision:** `tombstone_root` sets `deleted = 1` on **every** revision row of
the root (not just the head revision), so all retrieval surfaces (which filter
`deleted = 0`) drop the entire chain at once.
**Rationale:** §15.5 — "Derived records depending on deleted evidence MUST be
marked stale"; leaving superseded revisions visible would keep a deleted
record's history retrievable.

### D-14 — Backup manifest counts + deletion ledger source (P3-5, CM-24)
**Decision:** the manifest's counts/recovery describe the backup DB itself (a
consistent point-in-time snapshot) instead of the live source, and the
deletion ledger is captured from the LIVE source's current state (not the
snapshot), written to `deletion-ledger.json` and digested into the manifest.
**Rationale:** manifest counts must match exactly what the restore verifies;
reading the ledger live catches TOCTOU deletions committed after the DB
snapshot, and restore replay reconciles the gap.

### D-15 — Fail-closed retention sweep on start (P3-5, §15.5)
**Decision:** `MemoryService.start()` runs the retention sweep after recovery
succeeds; if the sweep raises, the service transitions to
SYNC_BLOCKED_LOCAL_CORRUPTION and refuses to serve rather than serving
possibly-expired records.
**Rationale:** §15.5 — a restart MUST NOT re-expose an expired record; if the
enforcement cannot be guaranteed, serving is the wrong choice.

### D-16 — Restore replay verification uses row-level counts (P3-5, CM-24)
**Decision:** restore verification compares `stats().records` against
`manifest.counts.records − rows_replayed` (record rows tombstoned by replay),
not against a root count. `deletions_replayed` = roots applied; `rows_replayed`
= record rows tombstoned.
**Rationale:** `stats().records` counts ALL `deleted = 0` rows, including
superseded revisions, so a root count would understate the expected record
count by the number of superseded revisions.

### B-04 — `_resolve_root` filters deleted=0, hiding deleted sources (P3-5)
After a tombstone, a derived record's dependency could no longer resolve to
the deleted source's root, so stale-marking of dependents was skipped.
**Resolution:** added `Store.root_id_any()` (no deleted filter) and used it in
`_dependency_roots`.

### B-05 — `content_hash` not imported at storage.py top level (P3-5)
`tombstone_root` recomputed a doc's `content_hash` but the name was not in the
top-level canonical import (NameError).
**Resolution:** added `content_hash` to the top-level import from `.canonical`.

### D-17 — Generalization ladder values and method-fit table (P3-6, §11.4)
§11.4 gives the progression "Observation → candidate pattern → hypothesis →
experiment/corroboration → validated finding → reusable principle/procedure"
and requires validation fit to claim type, but provides no machine values, no
validation-method vocabulary, and no fit mapping.
**Decision:** GENERALIZATION_STAGES = (observation, candidate_pattern,
hypothesis, experiment_corroboration, validated_finding, reusable_principle)
with a rank; VALIDATION_METHODS = {synthesis, repeated_observation,
experiment, corroboration, authoritative_source}; STAGE_VALIDATION fit table
with synthesis explicitly NOT fit for validated_finding (the spec's example:
"a hypothesis requires different validation than a validated finding");
EMPIRICAL_METHODS = {experiment, corroboration} must cite evidence_refs
(payload or retain/revise provenance level). Only *upward* moves trigger
validation (non-linear ladder; a downward or sideways move never requires a
method), and an authoritative_source jump to validated_finding+ requires
PROMOTED authority (user_confirmed/verified/established) — "A single
authoritative source may establish some facts" is a human action.
**Rationale:** the spec's normative content (fit-to-claim-type, non-linear
progression, authoritative-source exception) is preserved exactly; the table
values are a faithful instantiation of the one example the spec gives plus
the minimum fit mapping consistent with its wording.

### D-18 — High-stakes suppression semantics and stale definition (P3-6,
§11.3)
§11.3: "Stale derived records MUST be excluded from high-stakes retrieval OR
presented with an explicit stale warning."
**Decision:** both options are implemented as one parameter: stakes="high"
excludes the record from results and reports it under `suppressed[]` with
reasons; stakes="standard" (default) includes it with `stale_warning` on the
result and a "STALE WARNING" line in context. "Stale" := lifecycle ∈ {stale,
disputed} (reason stale_dependency) OR derivation.reproducibility == "lost"
(reason rederivation_required). Suppressed records do not consume the token
budget and do not count toward limit.
**Rationale:** the spec offers a choice; making it caller-selectable satisfies
both readings, and the default (include + warn) is the less destructive
option. reproducibility=="lost" is included because §6.3/§11.3 require such a
record to be flagged for re-derivation — presenting it as current in
high-stakes retrieval would violate that.

### D-19 — Meta-memory facet definitions (P3-6, §11.1/§11.3)
§11.1: "Each result in the context block MUST carry a meta-memory facet
(known/unknown/weakly supported/stale/contradictory)." The facet values are
listed but not defined.
**Decision:** a record can carry multiple facets. known = carries evidence
citations (provenance.evidence_refs or derivation.input_refs) AND promoted
authority (user_confirmed/verified/established); weakly_supported = carries
evidence citations but non-promoted authority; unknown = no evidence
citations at all; stale = _stale_reasons non-empty; contradictory = has one or
more active `contradicts` relations (surfaced as `contradictions` ids).
**Rationale:** §7.5 separates authority from confidence; "known" without an
authority requirement would let an agent-promoted claim appear as known.
Citations alone = weakly supported; citations + promoted authority = known.
This keeps the facet a statement about the record's evidentiary position, not
a score.

### B-06 — `_STR` referenced before definition in `_COMMON_PROPS` (P3-6)
Adding generalization_stage/validation_method to `_COMMON_PROPS` referenced
`_STR`, which is defined later in payloads.py (NameError at import).
**Resolution:** inlined `{"type": ["string", "null"]}` in `_COMMON_PROPS`.

### B-07 — P2-6 soak harness over-asserted ONLINE_READY after offline phase
**Decision:** the 4h P2-6 soak (H:\UAMI\p26-soak) reported ok:false with 98
errors, all `offline phase failed: ... state=SYNC_BLOCKED_CONFLICT`. The
product behaved per §12.3: the offline phase (every 15 ticks) collides with
conflict rounds (every 20 ticks) at multiples of 60; agent-b's recovery sync
pushes the just-queued conflict-revise, which conflicts server-side and is
acked (pending_count 0) — the outbox drains, no last-write-wins, and
SYNC_BLOCKED_CONFLICT is the correct availability state (explicit
reconciliation required). The harness had asserted ONLINE_READY only.
**Resolution:** harness `recovered_ok` (and the final state check) now accept
ONLINE_READY or SYNC_BLOCKED_CONFLICT with pending_count == 0. No product
code changed. Re-verified with a 600s soak (H:\UAMI\p26-soak-reverify).

### D-20 — Sync chain requires exact schema_version equality (P3-7, §7.1)
The local read/write contract (`assert_schema_compatible`) accepts any same-
major version and enforces `required_features`. The sync-chain validation
(`sync.py`) is stricter: it rejects any push op whose `schema_version` differs
from the server's current version, including older minors.
**Decision:** kept the strict equality check. A 1.0.0 client pushing to a
1.1.0 server gets a structured `SyncChainError`, and nothing is applied
(fail-closed).
**Rationale:** the chain is an integrity-protected log; strictness costs an
old client only the ability to WRITE until upgraded, while reads remain
additively compatible. Relaxing to same-major would accept ops the server
cannot attribute to a known contract revision (a future client may stamp a
version this build has never seen, with required features this build cannot
quarantine at the chain level). The spec's mandatory behaviors — unknown major
rejected, unsupported required feature rejected/quarantined — are all
satisfied, twice over.

### D-22 — Band-2 lexical score replaces tier weights (P4-1, §10.1)
**Decision:** the pre-P4-1 scoring used fixed per-tier weights (exact 1.0,
lexical 0.8, semantic 0.45). The P4-1 rewrite uses bands: band 0 (identifier/
explicit targets) = fixed 1.0; band 1 = reciprocal-rank-fusion score (k=60)
over metadata-directed strategies; band 2 = 0.45 × normalized BM25 score.
Band precedence is absolute (band 0 > 1 > 2 regardless of score value).
**Rationale:** §10.1 requires fusion of candidate sets with a documented
method (RRF is named); per-tier scalar weights would let one strategy's
absolute score dominate all others. The 0.45 factor keeps the legacy lexical
weight as the band-2 scale anchor so band-2 scores remain comparable to
band-1 RRF scores (max 1.0) in fusion reports.

### D-23 — `score_band` and fusion-rank reporting semantics (P4-1, §10.1)
**Decision:** `retrieval_reason.score_components` carries `band`, `fusion`
(the raw RRF score, 0 for band-0/2 entries absent from the band-1 pool), and
`band_score` (the per-band score actually used for ordering).
`retrieval_reason.fusion_rank` = the record's position (1-based) in the
ordered candidate pool BEFORE limit slicing. `retrieval_reason` also carries
`strategies` (band-1 list membership), `matched_terms` (quoted from the
caller's own query), `token_estimate`, and `relationship_path` when every
hop endpoint is authorized or the caller's explicit target.
**Rationale:** §10.3 requires the reason object to carry strategy, score
components, fusion rank, and token estimate without echoing restricted
metadata; separate raw/used scores make the band ordering auditable.

### D-24 — Deterministic intent parse instead of §10.2 step-1 LLM parse (P4-1,
§10.2)
**Decision:** step 1 ("parse the task into intent, entities, domain, project,
time constraints, and requested memory types") is implemented as a
deterministic regex-based intent classifier (procedure/episodic/causal) with
documented patterns; entities come from explicit filters; time constraints
from explicit filters/as_of. No LLM call, ever.
**Rationale:** the roadmap mandates zero-LLM retrieval; the three intents map
1:1 to §10.1 tiers 8–10 record types (procedure / episodic /
causal_explanation) and are the only ones the strategy set needs.

### D-25 — Filters are hard constraints, not strategy inputs (P4-1, §10.2)
**Decision:** every result — regardless of which band produced it — must
pass the structured filter checks (record_types/subtypes/authorities/
lifecycles/owners/min_importance field checks; entity_id/relates_to/
counterevidence_for bounding results to the target/neighborhood/walk/
counter-evidence set; as_of and time windows as point-in-time constraints).
Unknown filter keys raise InvalidQuery (fail-closed).
**Rationale:** §10.2 step 2 ("determine authorized scopes") plus the spec's
repeated MUST language for filtering make this the only safe reading: a
lexical hit bypassing a metadata filter would violate the filter contract.
Strategy input alone would let band-2 noise override an explicit filter.

### D-26 — `reranker_calls` telemetry is 1 when rerank is requested (P4-1,
§10.1 tier 12)
**Decision:** `rerank=True` runs a deterministic weighted re-score (0.45×
fusion + 0.20× authority + 0.15× confidence + 0.10× importance + 0.10×
freshness, components normalized over the candidate pool; no LLM, no extra
I/O) and reports `reranker_calls = 1`. The rerank is opt-in and documented.
**Rationale:** §10.1 lists optional reranking and requires latency/cost
justification; a single in-memory re-score of the fused pool is the minimal
honest cost model (one pass over the pool).

### D-27 — Entry deduplication by resolved current id (P4-1, §10.1)
**Decision:** candidate ids resolving to the same current revision (e.g. an
old FTS row for a superseded revision AND the current row) merge into ONE
entry per current id: min band, max score, max fused, union of strategies,
append of relationship paths.
**Rationale:** the FTS index retains superseded rows for point-in-time
queries; without merging, one logical record could occupy multiple limit
slots and its strategies/paths would be under-reported.

### D-28 — Freshness tie-break within equal band+score (P4-1, §10.1)
**Decision:** ordering is (band asc, score desc), then updated_at desc as a
stable tie-break, then id asc.
**Rationale:** identical duplicate records (e.g. a procedure re-stored by
repeated demo runs on a persistent root) tie on every strategy score; the
most recently updated one must surface first so the newest evidence wins
without changing any documented score.

### D-29 — `core.retain` duplicate path resolves to the current revision
(P4-1)
**Decision:** an idempotent replay now returns the CURRENT revision id/record
(the key registered at first store time may be superseded by a later revise).
**Rationale:** returning the superseded original would report a record whose
payload no longer matches the stored document and whose id no longer resolves
as current in search results.

### D-30 — Demo idempotency + top-10 window + check renames (P4-1, regression
fix, not spec)
**Decision:** the demo retains its procedure with
`idempotency_key="demo-restart-procedure"`, accepts status
"stored"|"duplicate", revises with the current revision number, and its
acceptance window is top-10; the history check became
`history_keeps_revision_history` (count >= 2) and
`current_points_to_latest_revision`.
**Rationale:** repeated demo runs on the persistent acceptance root
H:\UAMI\data legitimately accumulate same-titled procedure artifacts (data is
preserved by policy, never deleted), and each revised procedure outranks the
original text under BM25; a limit-5 window could never again contain the
original once 6+ revised duplicates existed. The check still proves
meaning-based retrieval (no id filter; the procedure must rank within the
window), and the idempotency key keeps the count stable from now on.

### D-31 — "Smallest useful package" = budget-filled, capped (P4-2, §10.3)
**Decision:** the context package is filled in fused-rank order until the
caller-supplied token budget (safe default 1500) is exhausted, then capped
at MAX_CONTEXT_RECORDS=25 records regardless of budget.
**Rationale:** §10.3 requires the smallest useful package, not a fixed top-K
dump, and a caller-supplied budget with safe defaults. Rank-ordered budget
filling is the direct reading; the cap bounds work for unbounded budgets.

### D-32 — `exclude_ids` semantics: resolve to current, report authorized (P4-2,
§10.3)
**Decision:** exclude ids are normalized to their current revision before
filtering (a superseded id the caller holds still excludes the logical
record), and `telemetry.deduplicated` reports the resolved current ids, only
for records the actor may read.
**Rationale:** "avoid returning records already supplied in the current task
context where adapter metadata permits" — the record, not its revision, is
the unit of task context; reporting the current id lets the caller refresh a
stale copy. Reporting only authorized exclusions keeps the dedupe channel
from leaking the existence of restricted records.

### D-33 — Feedback is an append-only audit ledger with zero ranking
feedback (P4-2, §10.4)
**Decision:** feedback signals (used/not_used, relevant/irrelevant,
helped/prevented_error, outcome_success/outcome_failure, correction,
explicit) are stored in a `retrieval_feedback` table plus an integrity
event; no code path reads feedback into authority, confidence, lifecycle,
or any retrieval score. `store.feedback_stats()` exposes per-actor and
per-(actor,signal) counts for future analysis.
**Rationale:** §10.4 — "Do not treat retrieval frequency as truth or
usefulness. Protect against feedback loops and popularity bias." Zero
feedback into ranking makes loops and popularity bias structurally
impossible in Phase 4; distinct-actor counts give the P4-6 analysis the
normalization it needs.

### D-34 — Source class, auto-merge boundary, and quarantine rule (P4-3,
§11.1)
**Decision:** "source class" is `provenance.source` if set, else
`provenance.method` (default retain → "memory_retain"), else "unknown".
The automatic-merge gate requires ALL of: same namespace, same source
class, same authority tier, same access scope, AND a non-empty intersection
of normalized name/alias/identifier sets. The quarantine flag on a
`merge_proposal` is set when (authority tiers differ AND one side carries a
promoted authority user_confirmed/verified/established) OR (the requester
is not human AND the pair crosses a namespace boundary). Approving a
cross-namespace proposal is rejected (AuthorizationError) and the proposal
is left open for audit; `same_as` relations are same-namespace only.
**Rationale:** §11.1 mandates automatic merges "restricted to candidates
within the same namespace, source class, and authority tier" and that a
proposal crossing "an agent, namespace, scope, or authority boundary" be a
review record "MUST NOT be applied automatically." Adding access scope to
the gate and promoting-authority + non-human-cross-namespace as the
quarantine triggers makes "looks adversarial" concrete and testable while
keeping every auto-merge inside one trust boundary. Same-namespace-only
relations follow the existing `relate` authorization (relations cannot span
namespaces), so an approved cross-namespace merge is deliberately
unapplicable rather than silently dropped.

### D-35 — Consolidation scope, queue semantics, and proposal surface (P4-4,
§11.1/§11.2/§11.3)
**Decision:** §11.1 lists 14 background engine tasks; P4-4 implements the
deterministic core — stale derived-view invalidation, mental-model refresh,
contradiction detection, temporal reconciliation, observation consolidation —
behind one prioritized job queue. The queue implements §11.2's worker
discipline exactly: leases (TTL + heartbeats), retries with exponential
backoff (base × 2^attempts), bounded concurrency (claim limit per pass),
dead-letter after max_attempts, expired-lease reaping, and idle-gated
scheduling (store quiet for min_idle_seconds, measured from MAX(events.ts)).
Candidate detection is pure and deterministic: content tokens (payload text
fields + procedure steps, casefolded, len>=3), Jaccard >= 0.5 for observation
clusters, >= 2 shared tokens + Jaccard >= 0.34 + strictly later event_time
for temporal pairs, explicit contradicts/refutes edges or a same-anchor
refuted/expired-vs-active conflict for contradictions. Every candidate has a
stable `candidate_id` (SHA256 of kind + sorted refs), making enqueue idempotent.
The engine NEVER invents derived content: a stale record whose source
fingerprint (per-input content hash + revision) still matches is revalidated
(stale → active, event logged); any fingerprint mismatch, missing fingerprint,
or non-stale candidate becomes a `review` proposal record declaring
`synmory.consolidation.proposal`, never auto-applied. Revalidation honors
`assert_can_modify` so user_confirmed records are never touched by agents.
Priority = kind base (stale 5.0, mental-model 4.5, contradiction 4.0, temporal
3.0, observation 2.0) + 0.5 per affected record + 0.25 per record with
confidence >= 0.7 — a deterministic impact proxy standing in for §11.2's
"agents affected / freshness risk / compute cost".
**Rationale:** §11.2 requires resource-awareness and the full retry/lease
discipline, which a deterministic queue delivers without a model in the loop;
§11.3 forbids in-place correction of derived content and requires
reproducibility metadata — the fingerprint revalidation/re-derivation split is
the only fully deterministic resolution that preserves both. The remaining
§11.1 tasks (causal hypotheses, procedural skill extraction, failure-pattern
analysis, prediction evaluation, knowledge gaps, retrieval-feedback analysis)
are deferred to P4-5/P4-6, which add their own detectors on the same queue.

### D-36 — P4-5 abstraction: verbatim skill extraction, deterministic
independence, proposal-only abstraction (P4-5, §11.4/§11.5)
**Decision:** §11.4 requires "procedural skill extraction from
episodic/semantic history" and §11.5 requires cross-agent pattern discovery
with an independence check. The engine is deterministic, so:
- Skill extraction transcribes the episodic records' `procedure_followed`
  VERBATIM (order-preserving dedupe) into a derived `procedure` —
  reproducibility `exact`, pipeline `p45-skill/1`, input_refs + evidence_refs
  set to the source episodes, immutable + source-fingerprinted. It does NOT
  paraphrase or synthesize; where episodes carry no procedure content it
  emits a review proposal (basis `no_procedure_content_in_evidence`) instead
  of inventing steps. "Episodic/semantic history" is read as the *source of
  the abstraction*; the procedure text lives only in the episodic
  `procedure_followed` payload, so only episodic records feed skill
  extraction.
- Cross-agent independence is computed deterministically, not assumed: two
  records are NOT independent witnesses when both carry the same explicit
  `provenance.source` OR a relation edge links the two records (either
  direction). A pair of agents is independent if any of its record pairs is
  independent. Clusters are namespace-scoped (same rule as observation
  consolidation), so every candidate's namespace_id stays unambiguous.
- Per-agent comparison profiles expose the §11.5 comparison surface —
  models, frameworks, namespaces, outcome evidence, record count — on the
  review proposal, so a generalized lesson is proposed only against evidence.
- Generalization candidates (repeated evidence at the same declared stage,
  or a single promoted-authority record at observation/candidate_pattern/
  hypothesis) become review proposals; the fit-validated upward ladder move
  stays with the reviewer via `revise` + `validate_generalization` (P3-6).
  The engine never auto-advances a stage.
**Rationale:** §11.4/§11.5 require evidence-based generalization and an
explicit independence check ("Independence must not be assumed when agents
used the same source or copied one another"). Verbatim transcription is the
only extraction a deterministic engine can guarantee is faithful (reproduci
bility `exact`), matching §11.3's derived-content rules; same-source /
relation-edge is the deterministic proxy for "used the same source or copied
one another"; and keeping every upward move as a review proposal preserves
§11.3's never-auto-apply contract. Priority bases (skill 2.5, cross-agent
3.5, generalization 3.0) follow §11.2's impact ordering.

### D-37 — P4-6 evaluation semantics: no promotion, on-read calibration,
feedback guard thresholds (P4-6, §11.7/§10.4)
**Decision:** §11.7 says "Never promote a prediction to fact without
validation. Track calibration by agent/model/task class where sufficient
evidence exists." Implementation choices:
- `evaluate_prediction` NEVER changes authority. Evaluating a prediction
  stamps `payload.evaluation` (outcome ∈ hit/miss/partial, evaluated_by,
  optional note/evidence_refs) and `status=evaluated` on a new revision, and
  sets the envelope event_time to the evaluation moment (per the hypothesis
  payload schema). Promotion of an evaluated prediction remains an explicit
  `revise` with promoted authority, and the existing P3-4 rule (promoted
  hypothesis needs `validation_state == "validated"` OR an evaluation result
  on the new payload) makes the evaluation the validation evidence for that
  later explicit promotion. Guards: unknown outcome → SchemaError;
  non-hypothesis → SchemaError; already evaluated or status abandoned →
  ConflictError ("revise it instead").
- Stale-id resolution: a record id may point at an older revision; the
  evaluation resolves to the current revision before reading guards and
  stamping, so re-evaluation is rejected on the current state rather than
  branching from a superseded revision. (The store deliberately allows
  revising any non-deleted revision; this resolution matches the pattern
  already used by consolidation actions.)
- Calibration is computed on read, not maintained incrementally:
  `calibration_report()` is pure over the store — Brier score per
  agent/model/task-class group over evaluated hypotheses with a recognized
  outcome (hit/miss/partial); other evaluation outcomes are excluded;
  brier rounded to 6 decimals; `calibrated = brier < 0.25` (a working
  heuristic, not a spec value). `revise()` gained an optional `event_time`
  parameter (default: preserve the original happened-when) so evaluations
  can carry their moment without rewriting other records' semantics.
- `feedback_analysis()` is read-only aggregation of `store.feedback_stats()`:
  per-signal count/distinct actors/distinct records/distinct_actor_ratio,
  per-record signal mix with `loop_suspect = total >= 5 and
  distinct_actors == 1` (a deterministic, conservative threshold standing in
  for §10.4's "protect against feedback loops and popularity bias"; volume
  below 5 is assumed too small to be a loop), `unknown_signals` reporting,
  and an explicit `affects_ranking: False` + policy string. Nothing — not
  even this analysis — feeds retrieval scoring, authority, confidence, or
  lifecycle (D-33). Zero ranking effect is proven by a test: 12 feedback rows
  on the top search hit leave ids and scores unchanged.
**Rationale:** "never promote without validation" is enforced by making
evaluation an append-only revision that touches only payload fields the
authority rule ignores; on-read calibration keeps the report trivially
consistent with the append-only store (no incremental state to corrupt or
migrate); the loop-suspect threshold is the minimal deterministic guard the
spec mandates — it flags, it never suppresses, and the flagged data remains
available for human review.

### D-38 — P4-7 Reflect semantics: verbatim synthesis, authority-weighted
confidence, external conflicts non-blocking (P4-7, §10.5)
**Decision:** §10.5 requires a "separate synthesis operation" that returns
"an answer with supporting memory IDs, evidence, confidence, and unresolved
conflicts" and must not silently mutate canonical beliefs. Implementation
choices:
- `reflect(actor, query, *, limit=5, create_derived=False)` is a thin,
  pure composition over the existing search: it runs the normal authorized
  search and assembles the result. The answer is the VERBATIM content
  statement of the most authoritative supporting record (tie-break:
  retrieval score, then id) — never a paraphrase or invented sentence.
  Per-record evidence carries authority, confidence, retrieval score,
  verbatim statement, and contradiction ids.
- The returned confidence is the authority-weighted mean of the supports'
  own confidences, weight = RANK[authority] (hypothesis 1 … user_confirmed
  6). Retrieval score is relevance, not truth, so it never contributes to
  confidence. Empty support → confidence 0.0, answer "".
- Unresolved conflicts: `contradicts` edges between two supporting records
  are `internal` and BLOCK derived-conclusion creation; edges from a support
  to a record outside the support set are `external` — surfaced to the
  caller but non-blocking, because the evidence set itself is internally
  consistent (the caller sees both sides' ids and can weigh them).
- No silent mutation: reflect writes nothing by default. With
  `create_derived=True` and no internal conflict it retains a derived
  `reflective` record (kind "explanation") whose summary transcribes the
  supporting statements verbatim (order-preserving dedupe), with
  reproducibility exact, pipeline p47-reflect/1, input_refs + evidence_refs
  = the support ids, and agent-level authority — a derived conclusion never
  outruns its creator. Refusal reasons: not_requested / no_support /
  unresolved_conflicts. Canonical belief records are never revised by
  reflect (verified by test: source revision numbers unchanged).
**Rationale:** a deterministic engine can only "synthesize" faithfully by
transcription and ordering, so verbatim statements + authority weighting
are the strongest honest reading of §10.5; the ladder-rank weight keeps
"confidence" on the epistemic axis the spec reserves it for; and blocking
only internal contradictions matches §11.3's "unresolved conflict" concept
while still surfacing external tension instead of hiding it.

### D-40 — P5-4 provider registry knows only the built-in "none" provider per
slot (P5-4, principle 12, §20)
**Decision:** Principle 12 requires that the engine not be locked to one model
provider and that model-backed stages be explicit slots (embedding, reranker,
llm). The deterministic engine has no external models yet, so the registry
(`BUILTIN_PROVIDERS`) currently lists exactly one provider per slot:
`none` (version 1) — the engine's built-in behavior (lexical+vector-free
fusion search, the documented deterministic reranker weights, verbatim
reflect synthesis). The spec's §20 wording asks for "provider portability"
mechanism, not for external models in Phase 5.
- The providers document is configuration, validated before it is trusted:
  unknown slot, unknown provider, or wrong version fails visibly (CLI rc 2 /
  validation problem list) — no silent fallback.
- Portability is proven where it matters: the providers document is stored on
  the data root (config/synmory.json) and is identical for every agent
  identity; records retained by one framework/model are retrieved by another.
- The deterministic reranker (retrieval._apply_rerank, documented weights) is
  an engine feature, not a pluggable provider — the "none" reranker means
  "the built-in deterministic reranker is available on demand", not "no
  reranking possible".
**Rationale:** shipping external model integration would add dependency and
network surface the roadmap defers; the registry + validation + slot layout
means adding a real provider later is a registry entry and a thin adapter,
not a data migration. Honesty: the registry says exactly what runs.

### D-39 — P5-3 A2A minimal implementation: message-level response, no task
lifecycle, static loopback identity (P5-3, §13.3)
**Decision:** §13.3 says "Support A2A only where it provides a real benefit,
such as agent capability discovery, task collaboration, or structured
delegation … Use the current stable A2A release (research identified v1.0.0
at document date; verify before implementation). Expose an Agent Card only if
UAMI offers A2A-facing agent capabilities. Keep A2A disabled unless
configured." Implementation choices:
- A2A v1.0.0 verified as the current stable release 2026-12-02
  (a2aproject/A2A specification v1.0.0). The Agent Card carries the §4.4.1
  required fields (name, description, version, supportedInterfaces,
  capabilities, defaultInputModes, defaultOutputModes, skills) with
  protocolBinding "JSONRPC" and protocolVersion "1.0" per interface; the
  provider/documentationUrl use the placeholder domain
  https://schemas.synmory.dev, consistent with SCHEMA_URI. Four skills are
  derived from the MCP tool groups (memory.retain, memory.retrieve,
  memory.entities, memory.diagnostics) and cover all 13 MCP tools exactly
  once, so capability discovery mirrors the MCP surface.
- Only `SendMessage` is implemented (PascalCase method name per the JSONRPC
  binding, §9.4) and it routes to the §10.5 reflect operation. The result is
  a **Message** (ROLE_AGENT; verbatim answer text part plus a structured
  application/json part with confidence / supporting_memory_ids /
  unresolved_conflicts), not a Task: no task lifecycle states, no
  GetTask/ListTasks/CancelTask/SubscribeToTask, no SendStreamingMessage, no
  push notifications, no extended agent card — the card's capabilities
  declare all of these false. A full task lifecycle would require model
  execution beyond the deterministic engine's scope; §13.3 caps A2A at
  "real benefit" (capability discovery + structured delegation).
- Disabled unless configured: `is_a2a_enabled()` requires SYNMORY_A2A ∈
  {1,true,yes}; CLI `synmory a2a serve` refuses to start otherwise and
  refuses non-loopback `--host` (owner-gated, same policy as the Phase 2
  remote service).
- Identity: the A2A endpoint uses the static env-derived actor
  (SYNMORY_AGENT_ID/SYNMORY_AGENT_FRAMEWORK/SYNMORY_AGENT_MODEL/
  SYNMORY_NAMESPACES) — the same pattern as the stdio MCP server. There is
  no per-request authentication on the A2A endpoint; the trust model is
  OS-level (loopback-only binding), identical to the stdio adapter.
**Rationale:** §13.3 deliberately makes A2A optional and minimal; a verbatim
reflect answer with provenance is the strongest honest "delegation" a
deterministic engine can provide; message-level responses keep the surface
testable and honest (the card declares exactly what is supported); default-
off plus loopback-only satisfies "Keep A2A disabled unless configured" and
the owner-gated exposure policy.

### D-21 — Pre-upgrade backup is a DB snapshot in an adjacent directory
(P3-7, §7.1)
**Decision:** when `Store` detects pending migrations on an existing
database, it snapshots the whole database (online backup API, including
uncheckpointed WAL pages) to `<data-root-parent>/<data-root-name>-backups/
pre-upgrade-<utcstamp>/synmory.db` with a `receipt.json`, before running
migrations. The backup is a database snapshot, not a full data-root backup.
**Rationale:** §7.1 requires migrations to be "backed up" before running —
the database is the only artifact the migration changes, so a consistent DB
snapshot is the complete rollback unit. A full `create_backup()` data-root
backup cannot be used here: it calls `MemoryCore.open` three times, which
would re-trigger the upgrade check and recurse; and backups are never written
inside the data root (recursive backup/restore hazard). The adjacent
directory is outside the protected root, never recursed into, and a failed
backup aborts startup before the schema changes.

### B-08 — `portable` CLI subcommand missing from `_DISPATCH` (P7-2)
The `portable` subparser and `cmd_portable` handler existed, but `_DISPATCH`
in `cli.py` had no `"portable"` entry, so `synmory portable ...` reported
"unknown command portable" even though `synmory --help` listed it.
**Resolution:** added `"portable": cmd_portable` to `_DISPATCH`; covered by
`tests/test_portable.py::test_cli_roundtrip` (in-process) and `p72_smoke.py`
(real subprocess CLI, 16/16).

### B-09 — `MemoryCore.open(create=False)` mutated the filesystem on failure
(P7-1)
`MemoryCore.open` created `<root>/database/` BEFORE checking whether the
database file exists, so a failed open (e.g. `synmory status` on a
non-existent/empty root) left an empty `database/` directory behind. During
the P7-1 three-device setup this stray directory made `restore_backup`
refuse the target as "not empty", and it silently changed which error a
caller saw.
**Resolution:** the `database/` mkdir moved to AFTER the create=False
existence check; a failed open now leaves the filesystem untouched. Covered
by the existing backup/restore tests and the portable suite (763 passed).

### D-22 — Schema code edited while the 24 h soak was running (CM-41)
**What happened:** the first CM-41 soak (2026-12-02T08:16:45Z–2026-12-03T08:16:45Z, H:\UAMI\soak-root) ran while roadmap work continued in parallel. MIGRATIONS v2–v6 were added to storage.py at ~08:31Z/~11:54Z/~12:16Z/~14:05Z/~15:16Z (live-store schema_migrations timestamps prove it; the soak store applied them at its next hourly crash burst). Each such burst is the store's first concurrent open (3 writer subprocesses) after a new migration landed, so the losers of the race died: "duplicate column name" at 09:16Z/12:16Z and FileExistsError on the pre-upgrade backup dir at 14:16Z/15:16Z. 4 of 24 bursts had failing writers; the store itself survived every burst (all recovery_ok + event_chain_ok true).
**Why it matters:** a soak measures a fixed build; a moving codebase invalidates the result — and in this case exposed real concurrency bugs in the migration path that a single-writer test suite could not.
**Resolution:** (1) product fix — idempotent, concurrent-safe migrate(), atomic pre-upgrade backup dir, WAL-switch/backup retries (see PROGRESS.md 2026-12-03 entry; 799 tests + readiness gate green); (2) process fix — CODE FROZEN for the re-run soak (H:\UAMI\soak-root-r2, started 2026-12-03T09:03:17Z): no schema/migration/soak edits until the report lands. The failed run's report is preserved as evidence.

### D-23 — Host reboot during re-run soak + read-only phantom DB bug (CM-41)
**What happened:** (1) The host rebooted 2026-12-03T13:21:33Z (owner: no power cut; suspected Windows Update) ~10 min after the last re-run soak telemetry (13:11:21Z). Soak session 1 on H:\UAMI\soak-root-r2 (24 h, started 09:03:17Z) died at 4h08m; both watchers died with it. (2) A first post-reboot probe used a read-only URI open (`?mode=ro`) and reported an EMPTY database for the soak store. File evidence (18.4 MB DB, WAL header 0202, pre-reboot mtimes) and a normal open disproved it: WAL replay recovered 100% of the committed rows (3,172 -> 3,181 records; integrity ok). The phantom matches the known fragility of read-only opens of WAL stores whose wal-index (`-shm`) is stale — here unflushed to disk for hours while the WAL grew. A controlled reproduction of the exact phantom (SQLite 3.50.4) was not achieved: the `-shm` file stays writable even in `?mode=ro`, so the wal-index recovered — the precise internal trigger is unexplained, but the product pattern was unsafe regardless.
**Why it matters:** a 24 h acceptance run must not be silently lost to an OS reboot; and the storage layer must never report a phantom empty database instead of committed rows (spec principle: a broken chain fails readiness instead of pretending health).
**Resolution:** (1) durability proven — zero data loss through the reboot (WAL+FULL held; session 1 telemetry preserved); (2) product fix — all `?mode=ro` opens of WAL stores removed: `open_wal_database()` in `backup.py` (normal open + busy timeout = standard WAL recovery, fails loudly) now used by `create_backup`/`export_portable` (via `_open_source`) and by the admin registry/outbox summaries; regression test `test_backup_after_abrupt_shutdown_captures_wal_tail`; suite 800 passed; (3) soak session 2 resumed on the same r2 root 2026-12-03T20:51Z with reboot resilience: detached guardian (relaunch on absence, 3-strike anomaly backoff, 30 h deadline, log `H:\UAMI\soak-guardian-r2.log`) + Startup-folder bat at user logon (scheduled-task registration denied — no admin rights; accepted limitation); (4) owner rule 2026-12-04: cumulative active soak time counts toward the 24 h requirement and externally caused restarts do not restart the 24 h clock (session 1's 4h08m credited; cumulative 24 h crossed 2026-12-04T16:43Z; final report is a full clean 24 h session-2 run, PASSED).
