# Competitor Comparison (Phase 0 deliverable)

This is a design comparison, not a benchmark. **No competitor number is
reproduced here and no superiority claim is made.** Public descriptions are
taken from the sources named in specification §18.1 and general knowledge of
each project; they have not been independently verified in this repository.

## Hindsight

The specification describes Hindsight's public design as: world facts,
experiences, observations, mental models, evidence-grounded consolidation,
temporal/entity-aware links, hybrid semantic/keyword/graph/temporal recall,
and a `reflect` operation.

| Dimension | Hindsight (public design) | UAMI Phase 1.0 (implemented now) |
|---|---|---|
| Primary unit | facts, experiences, observations, mental models | typed envelope: episodic, semantic, procedural, evidence, decision, … |
| Consolidation | described as evidence-grounded | **not implemented** (Phase 3) |
| Retrieval | hybrid semantic/keyword/graph/temporal | exact + FTS5 lexical only |
| Provenance | present in its model | per-revision actor, operation, session, evidence refs, content hash |
| Authority governance | not characterized here | explicit ladder; human-only `user_confirmed` |
| Shared environment | agent memory bank | one canonical store, logical namespaces, core-enforced authorization |
| Offline writes | not characterized here | durable per-client outbox with atomic sequence and hash chain |
| Storage choice | not characterized here | user-selected local data root, no hidden store |
| History | not characterized here | append-only revisions; rejected/superseded stay retrievable |
| Measured comparison | none | none — evaluation is later-phase work |

## Other systems in the same space

| System | Strength commonly cited | Gap UAMI targets | Phase 1.0 status |
|---|---|---|---|
| Mem0 | simple memory add/search API, hosted and OSS modes | governance, shared authority model, offline durability | no adapter, no comparison run |
| Zep / Graphiti | temporal knowledge graph, graph retrieval | local-first single-host operation with explicit epistemic authority | no adapter, no comparison run |
| Letta (MemGPT) | agent-managed memory hierarchy | model-independent shared infrastructure across agents | no adapter |
| LangMem / framework memory | framework-native tooling | cross-framework, cross-model continuity with one canonical store | no adapter |
| Plain vector stores | fast semantic similarity | provenance, authority, history, authorization, crash safety | deliberately not the architecture |

## What UAMI claims at this gate

Only these, with evidence in `PROGRESS.md` and `docs/benchmarks.md`:

1. One authoritative local store shared by two agent identities.
2. A procedure stored by agent A and retrieved and applied by agent B with
   provenance and authority visible (`uami demo`).
3. Crash-safe acknowledged writes and a quarantining durable outbox.
4. Permission-safe retrieval reasons and actor-bound opaque handles.
5. Measured Phase 1 budgets on the reference machine.

## What UAMI explicitly does not claim

- Better recall or precision than any competitor.
- Lower cost or latency than any competitor.
- Feature parity with mental models, consolidation, or graph retrieval.
- Production readiness: no backup drill, no service reboot test, no soak.

Any future comparative claim must cite a runnable benchmark, dataset
version, model, prompts, configuration, judge, and hardware, and must not
mix incompatible runs.
