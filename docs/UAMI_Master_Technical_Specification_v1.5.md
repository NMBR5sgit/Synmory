# UAMI --- Unified Agent Memory Infrastructure

## Master Technical Specification

**Document ID:** UAMI-MTS-001\
**Version:** 1.5\
**Date:** 2026-12-01\
**Status:** Foundational design specification for research,
architecture, and phased implementation\
**System identity:** UAMI — Unified Agent Memory Infrastructure.\
**Audience:** Autonomous coding agents, architects, maintainers,
security reviewers, and future adapter developers.

------------------------------------------------------------------------

# 0. Executive direction

UAMI is a standalone, model-independent, agent-agnostic, persistent memory
and collective-knowledge infrastructure. It is a separate research and
software project with its own repository, implementation, data environment,
release history, and roadmap. It must give compatible
agents durable individual experience, shared knowledge, reliable
retrieval, and evidence-grounded learning across sessions, models,
computers, local networks, VPNs, and authorized remote connections.

The system is not a human-facing wiki with an AI interface. It is
machine-native cognitive infrastructure. Human-readable Markdown, a
browser dashboard, and other human-oriented interfaces may be useful
optional interfaces, but they are not the canonical data model and must
never be required for correct operation.

The architecture combines:

1.  **Individual cognitive continuity:** each agent can preserve its own
    experiences, working state, skills, hypotheses, self-model, and
    learning history.
2.  **Collective knowledge:** authorized agents share verified facts,
    reusable procedures, project knowledge, relationships, discoveries,
    and lessons through one authoritative logical memory environment.
3.  **Evidence-grounded learning:** raw experiences support derived
    observations, abstractions, procedures, and hypotheses. Derived
    knowledge retains traceable evidence and history.
4.  **Universal connectivity:** agent integrations use open standards
    where they exist and thin framework-specific adapters where they do
    not.
5.  **Distributed reliability:** remote clients have durable local
    caches and outboxes, synchronize incrementally, and recover after
    disconnection or restart.
6.  **Efficient operation:** storage, indexing, model inference, network
    traffic, and context consumption are minimized without sacrificing
    useful information or provenance.
7.  **Power-failure resilience:** host and remote clients must preserve
    acknowledged writes and recover automatically after unexpected power
    loss, brownouts, forced termination, or other unclean shutdowns.

The system should compete seriously with advanced agent-memory systems
such as Hindsight. It must evaluate itself against current memory
benchmarks and capabilities rather than assuming that a large collection
of stored records constitutes intelligence.

## 0.1 Independent project identity and boundaries

UAMI is an independent project. It is not a rename, branch, continuation,
replacement, or implementation task for AgentWiki. UAMI must have its own
source repository, codebase, project documentation, configuration namespace,
installation, data store, tests, release process, and roadmap.

Research and design work previously performed for AgentWiki may be consulted
as reference material when it contains generally useful architecture,
requirements, lessons, or research. Such material is reference input only:
it does not make AgentWiki's source code, repository, product identity,
project-specific workflows, schemas, storage paths, integrations, or existing
implementation requirements part of UAMI. Any proposed reuse must be
individually evaluated, justified, and explicitly specified as a UAMI design
choice. Do not inspect, modify, migrate, or depend on the AgentWiki codebase
unless the owner separately and explicitly requests a specific comparison or
reuse task.

UAMI must be designed from its own goals and validated requirements. It may
adopt, adapt, or reject ideas from AgentWiki research and from other systems.
It must not inherit assumptions merely because they appeared in earlier
AgentWiki documents.

## 0.2 Normative language

The words MUST, MUST NOT, REQUIRED, SHOULD, SHOULD NOT, and MAY express
requirement strength. MUST-level requirements are release gates unless
this specification explicitly marks them as later-phase requirements.

## 0.3 Core product promise

An authorized agent should be able to join a UAMI environment,
identify itself, consult relevant shared knowledge, contribute new
experiences or findings, and benefit from knowledge accumulated by other
agents without accessing their conversation histories.

A remote agent should use the same logical memory environment as a local
agent. It must not create a second authoritative database merely because
it is remote or temporarily offline.

------------------------------------------------------------------------

# 1. Design principles

1.  **One authoritative logical memory environment.** Interfaces and
    adapters are clients of one memory engine and one canonical store.
2.  **Agent-specific experience, collective knowledge.** Private
    experiences remain scoped; suitable validated discoveries can be
    promoted to shared knowledge.
3.  **Machine-native first.** Optimize schemas, retrieval, graph
    traversal, and lifecycle operations for agents, not document
    browsing.
4.  **Evidence before assertion.** Preserve the difference between
    observations, source claims, inferences, hypotheses, verified
    findings, and user decisions.
5.  **History is not disposable.** Updates append revisions or
    superseding records. They do not erase the path by which
    understanding changed.
6.  **No memory poisoning by authority escalation.** A contributor
    cannot grant its own content higher authority.
7.  **Automatic but selective.** Capture and consultation should be
    integrated into agent lifecycles where supported, but must avoid
    indiscriminate transcript retention.
8.  **Retrieval is part of reasoning.** Retrieval combines lexical,
    semantic, entity, graph, temporal, causal, procedural, and episodic
    methods.
9.  **No mandatory LLM in the critical path.** Deterministic code
    handles validation, storage, authorization, deduplication,
    synchronization, and ordinary search. Models are invoked only when
    they add value.
10. **Local-first operation.** The core works without cloud services, a
    GPU, or an always-online dependency.
11. **Remote by service, never by shared database files.** Remote
    clients communicate with the authoritative service over
    authenticated protocols.
12. **Open interfaces, replaceable internals.** Public contracts are
    versioned; storage engines, embedding models, rerankers, and LLM
    providers are replaceable.
13. **Fail visibly and safely.** No silent fallback to an empty
    database, no hidden data relocation, and no false healthy status.
14. **Optimize useful memory, not raw memory volume.** Measure utility
    per byte, utility per compute unit, retrieval quality, and outcome
    impact.
15. **Security applies to every derived output.** Search, graph
    traversal, summaries, counts, reflections, and exports must obey the
    same authorization boundaries as direct record reads.

------------------------------------------------------------------------

# 2. Scope and non-goals

## 2.1 In scope

-   Universal agent memory and knowledge management.
-   Cognitive memory categories and specialized record schemas.
-   Shared and agent-specific memory scopes.
-   Agent identity and authorization.
-   MCP server and agent adapters.
-   Optional A2A interoperability for agent discovery/collaboration, not
    as the canonical memory transport.
-   OpenAPI-described administration and service API.
-   LAN and VPN access.
-   Optional provider-independent secure tunneling for off-site clients.
-   Durable offline cache and write outbox.
-   Incremental synchronization and conflict resolution.
-   Memory extraction, consolidation, abstraction, and learning.
-   Hybrid retrieval and context construction.
-   Evidence/provenance, authority, versioning, audit, and review
    workflows.
-   Windows boot-start background service, automatic MCP startup, and automatic agent-adapter initialization.
-   User-selected persistent data directory.
-   Backups, migrations, diagnostics, and recovery.
-   Benchmarking and quality evaluation.

## 2.2 Non-goals

-   Replacing the underlying LLM or agent framework.
-   Requiring a particular model provider, GPU, vector database, graph
    database, cloud account, or agent vendor.
-   Storing every token or every conversation verbatim by default.
-   Treating model-generated content as authoritative merely because it
    was generated by an agent.
-   Making Markdown or a human-facing wiki mandatory.
-   Allowing remote clients to mount or directly edit the canonical
    database files.
-   Treating A2A as a substitute for the memory API or synchronization
    protocol.
-   Claiming consciousness, personhood, or subjective identity.
    "Continuity" means durable operational, experiential, and knowledge
    continuity across runtime/model changes.


### What UAMI is not

UAMI does not replace an agent's context window, and it does not automatically
store every conversation by default. It is not a claim that an agent is
conscious or possesses human-like understanding. It does not require a cloud
account, GPU, specific model provider, Markdown, or a wiki interface. Content
does not become authoritative merely because an agent generated or stored it.

------------------------------------------------------------------------

# 3. System architecture

## 3.1 Logical architecture

The system MUST separate the following components while ensuring they
use the same domain rules and canonical data:

1.  **Memory Core:** canonical domain operations, record lifecycle,
    validation, authority, relationships, and policy enforcement.
2.  **Storage Layer:** database, event history, blob storage,
    transactions, migrations, backups.
3.  **Retrieval Engine:** lexical, structured, semantic, temporal,
    graph, causal, and hybrid ranking.
4.  **Ingestion and Capture:** adapter events, explicit retain
    operations, source import, selective extraction.
5.  **Cognitive Learning Engine:** consolidation, abstraction, skill
    extraction, contradiction detection, hypothesis management, and
    feedback.
6.  **Identity and Authorization:** users, organizations, agents,
    instances, clients, namespaces, roles, attributes, scopes, and
    audit.
7.  **MCP Interface:** agent tools, resources, and prompts.
8.  **HTTP Service/API:** remote client operations, administration,
    synchronization, health, and OpenAPI contract.
9.  **Agent Adapters:** thin integration packages for agent frameworks
    and their lifecycle hooks.
10. **Synchronization Engine:** durable operations, checkpoints,
    retries, conflict detection, and incremental replication to clients.
11. **Background Scheduler:** resource-aware jobs, priorities, retries,
    leases, and worker health.
12. **Administration/Diagnostics:** service status, clients, storage,
    jobs, audit, backups, and health.
13. **Optional Interchange/Export:** JSON/JSONL, JSON-LD, Markdown, and
    portable archive formats.

MCP, CLI, HTTP API, dashboard, and adapters MUST call the same Memory
Core. No interface may implement its own independent memory semantics.

## 3.2 Deployment topology

### Authoritative host

The host runs the persistent service and canonical memory engine. On
Windows, the service MUST install as an automatically starting
background service, independent of an interactive user session. It must
recover after reboot and restart safely after a crash.

### Local clients

Agents on the host use local MCP stdio or authenticated localhost HTTP.
Local HTTP listeners MUST bind to loopback by default.

### LAN clients

Other computers connect to the host service over authenticated TLS. They
do not access database files or the host's storage directory directly.

### VPN clients

Clients connected through an existing VPN use the same authenticated
service endpoint. VPN presence does not replace application-level
authentication or authorization.

### Off-site clients and tunnels

Off-site access MUST use an explicitly authorized secure transport. Optional
third-party or self-hosted tunneling is deferred to a later ecosystem phase
and MUST remain disabled by default. It is not required for local, LAN, or VPN
operation. Do not build a proprietary tunnel protocol.

### Offline clients and service availability detection

Remote client availability behavior is defined by the canonical state machine
in §12.3. This section establishes the deployment requirement; §12.3 is the
single authoritative definition of states, transitions, write routing,
retry behavior, and diagnostics. Remote agents MUST distinguish service
transport reachability from authenticated application readiness and MUST
retain eligible writes in durable local storage whenever central commit
cannot be confirmed.

## 3.3 No direct remote database access

Remote agents MUST use the service API/MCP endpoint. They MUST NOT open
SQLite, PostgreSQL, or other canonical database files over SMB, NFS,
cloud-sync folders, or mapped network drives.

This is a hard integrity boundary.

------------------------------------------------------------------------

# 4. Installation, data location, and lifecycle

## 4.1 User-selected data directory

The installer MUST ask the user to select the persistent data location
when creating a new authoritative environment.

Application binaries and persistent data MUST be separate.

The selected data directory is the canonical root and MUST contain all
persistent UAMI data, including:

-   canonical database or configured database-managed data;
-   memory records and event history;
-   entities and relationships;
-   evidence and provenance;
-   agent/user/client registrations and configuration;
-   search indexes and embeddings;
-   consolidation and job state;
-   audit records;
-   persistent metadata;
-   blobs and attachments;
-   backups according to configured policy;
-   schema versions and migration metadata.

Temporary OS files and transient caches may be outside the root only
when required by platform conventions. They MUST NOT become additional
authoritative stores.

Use one canonical configuration key, `UAMI_DATA_DIR`. Do not couple the
canonical data root to any particular note-taking application, vault, or
document format. Any optional integrations must have separate configuration.

All services, CLI commands, MCP processes, adapters, and administration
tools MUST resolve the same configured data root.

## 4.2 Startup validation and failure behavior

Before opening the store, the service MUST verify that the configured
path exists or can be safely initialized, is writable, has adequate
space, and is supported by the selected storage backend.

If the path is missing, inaccessible, disconnected, read-only, or
invalid:

-   report the exact failure;
-   do not silently switch paths;
-   do not create an empty database elsewhere;
-   do not report healthy startup;
-   preserve existing data;
-   provide actionable diagnostics and recovery guidance.

## 4.2.1 Automatic host-system startup and MCP readiness

The host-side UAMI memory service and its MCP server/endpoint MUST be
installed and configured to start automatically when the host operating
system starts. This is a system-start requirement, not a user-login or
desktop-startup convenience.

- On Windows, install the host component as a properly managed Windows
  background service (or a documented service supervisor with equivalent
  boot-start behavior). Configure automatic startup, service recovery
  after failure, bounded restart/backoff, and persistent diagnostics.
- The service MUST start without an interactive user session, without
  opening a desktop application, and without requiring a user to launch a
  batch file, terminal, dashboard, or agent first.
- The MCP server MUST be brought up by the host service/supervisor as part
  of the same managed lifecycle. Do not leave MCP startup dependent on an
  agent's first connection or a manually launched process.
- Startup order MUST be explicit: load configuration and secrets; verify
  the configured data root; recover database journals/WAL and durable
  operation logs; validate schema and essential invariants; resume safe
  migrations/jobs; initialize required indexes and API dependencies; then
  expose MCP readiness. The service may bind a health endpoint earlier,
  but it MUST report `recovering` / not-ready until it can safely accept
  operations.
- A failed or incomplete recovery MUST keep the service out of the ready
  state, preserve existing data, and expose actionable diagnostics. It
  MUST NOT create or switch to an empty replacement store.
- Service installation, upgrade, repair, and uninstall MUST preserve
  user data and provide clear status. Startup configuration MUST be
  idempotent and survive application upgrades.
- The implementation MUST test cold boot, reboot, power-loss recovery,
  service crash/restart, delayed data-volume availability, missing or
  invalid configuration, and MCP readiness transitions.

## 4.2.2 Automatic agent-start initialization

Every supported agent integration MUST initialize its UAMI adapter
automatically whenever that agent runtime starts or a new agent instance
is created. This is a mandatory lifecycle integration, not an optional
manual workflow and not something that depends on the agent remembering
to call a memory tool.

At agent startup, the adapter MUST, to the extent supported by the host
framework:

1. load its configuration and durable client identity;
2. register or resume the logical agent/instance identity without
   creating a duplicate identity on every restart;
3. initialize its MCP client and determine whether the local or remote
   UAMI MCP service is reachable and ready;
4. load permitted cached memory and inspect its durable pending outbox;
5. if the service is ready, synchronize pending operations and obtain
   the startup context appropriate to the active project/task;
6. if the service is unavailable, recovering, or degraded, continue from
   permitted cached memory and durably queue new writes locally;
7. report initialization, connection, cache, and sync state to the agent
   integration diagnostics.

Use native lifecycle hooks, plugin manifests, startup scripts, managed
launchers, or another framework-supported mechanism. Prefer native
lifecycle integration over brittle prompt instructions. Where a framework
cannot provide true automatic startup hooks, implement the strongest
reliable supported bootstrap and document the limitation; do not claim
full automatic integration when it is not technically available.

Adapter initialization MUST be idempotent, bounded in time, non-blocking
for unrelated agent startup where possible, and safe to retry. A delayed
or unavailable MCP service MUST NOT prevent the agent from starting; the
adapter transitions to offline/cache mode and retries with backoff. Agent
startup MUST NOT silently discard queued writes, reset identity, or
create a new authoritative store. Adapter updates and agent upgrades
MUST preserve configuration, identity, cache, and outbox data.

The installer/configurator MUST configure automatic adapter activation
for each supported agent and verify it with a real agent restart test.
Manual MCP tool invocation alone does not satisfy this requirement.

## 4.4 Network storage and NAS safety

The installer MUST identify whether the selected path is local storage,
removable storage, a network share, a synchronized folder, or another
filesystem class where possible.

SQLite WAL requires participating database processes to be on the same
host and is not supported over network filesystems. Therefore:

-   The canonical SQLite WAL database MUST NOT be placed on SMB/NFS or
    another unsupported network filesystem.
-   Remote agents MUST never use a shared database file.
-   The installer MUST NOT silently downgrade journal modes or pretend
    an unsupported filesystem is safe.
-   For NAS use, the system must evaluate a supported server-database
    deployment in which the database server runs on the NAS or another
    supported host and stores its data on a filesystem local to that
    database server; alternatively, the selected local data root can be
    used with verified NAS backup/replication.
-   A NAS-hosted database backend is not considered supported until its
    transaction, locking, backup, recovery, and durability
    characteristics are researched and tested.
-   If a selected location cannot be safely supported by the available
    backend, fail clearly and explain the safe alternatives. Do not
    ignore the user's selected location.

The storage abstraction MUST permit a future PostgreSQL or other
server-grade backend without changing the memory domain model or
agent-facing APIs. Do not add a heavyweight backend until benchmark and
deployment requirements justify it.

## 4.5 Application lifecycle

Upgrade, reinstall, and uninstall MUST NOT silently delete, overwrite,
or replace user data. Data migration must use a verified
copy/migrate/switch process:

1.  quiesce writes;
2.  take a consistent backup;
3.  copy or migrate;
4.  verify record counts, hashes, relationships, revisions, indexes, and
    integrity;
5.  update configuration;
6.  start against the new location;
7.  verify health;
8.  retain the old copy until success is confirmed.

Uninstall defaults to preserving data. Destructive removal requires an
explicit, clearly described user action.

------------------------------------------------------------------------

# 5. Storage architecture

## 5.1 Canonical store and derived indexes

Canonical records, evidence, revisions, and event history are
authoritative. Embeddings, lexical indexes, caches, materialized
summaries, and graph acceleration structures are derived and
rebuildable.

The system MUST be able to rebuild derived indexes from canonical data
without losing knowledge.

## 5.2 Initial storage strategy

The UAMI implementation and actual running configuration
must be inspected before choosing or changing the backend.

For a single-host, local-disk deployment, SQLite is a strong initial
candidate because of its low overhead, transactional behavior,
portability, and full-text search support. If SQLite is retained:

-   one service process owns database writes;
-   all agent access goes through the service;
-   use WAL only on supported local filesystems;
-   define transaction boundaries and busy handling;
-   monitor WAL growth and checkpoint progress;
-   prevent long-lived readers from indefinitely blocking checkpoints;
-   use online backup APIs or a documented consistent backup procedure;
-   verify integrity after recovery;
-   test the actual production data path, not only a development
    database.

Do not assume SQLite is the correct answer for every future scale or NAS
topology. Preserve a storage interface and make backend decisions
evidence-based.

## 5.3 Power-loss and unclean-shutdown durability

The host must be designed for an unreliable electrical supply, including
brownouts, abrupt power cuts, repeated outages, and shutdowns that do not
allow graceful application cleanup. This is a core reliability
requirement, not an optional hardening task.

The implementation MUST:

- define the exact durability point at which a central write is
  acknowledged; an acknowledged write must survive process termination
  and supported sudden host power loss, subject to the documented
  guarantees of the underlying storage hardware and filesystem;
- use database transactions and durable commit settings appropriate to
  the selected backend. If SQLite is selected, evaluate and explicitly
  configure journal mode, `synchronous` policy (including whether
  `FULL` is required), WAL checkpoint behavior, busy handling, and
  filesystem compatibility; do not weaken durability for speed without
  a documented, tested decision;
- never place a live SQLite WAL database on an unsupported network or
  cloud-synchronized filesystem;
- ensure the storage device and filesystem honor flush/barrier requests
  to the extent required by the chosen durability guarantee; document
  risks from volatile device write caches, failing drives, controller
  firmware, and filesystem corruption;
- make every background job resumable and idempotent, with durable job
  state, leases, checkpoints, and retry semantics. A crash during
  extraction, embedding, consolidation, indexing, backup, or sync must
  not leave partially promoted knowledge or permanently stuck work;
- treat derived indexes and caches as rebuildable, while preserving
  canonical records, source evidence, event history, and acknowledged
  operations;
- perform startup recovery before declaring the service `ready`: recover
  database journals/WAL, validate schema and essential invariants,
  reconcile the durable event/outbox log, resume interrupted migrations
  only through safe migration checkpoints, and mark damaged components
  as degraded rather than silently creating a fresh empty store;
- automatically restart the Windows service after unexpected failure,
  with bounded restart policy and clear diagnostics. Startup must be
  independent of an interactive user login;
- expose readiness only after recovery completes. Agents must continue
  queueing locally while the host is starting or recovering;
- run integrity checks and reconcile job leases, sync cursors, and
  incomplete transactions after unclean shutdown. Any repair must be
  logged and must preserve evidence; never silently discard data;
- support consistent backups and restore verification. Backups must be
  recoverable after a power cut during backup creation, and the last
  known-good backup must not be overwritten by an incomplete backup.

The test plan MUST simulate abrupt process termination and forced power
loss at transaction boundaries, during database writes, WAL checkpoints,
blob writes, event-log appends, outbox acknowledgement, index rebuild,
consolidation, migration, backup, and restore. Test repeated interruption
and restart cycles, including interruption during recovery itself. Verify
that all acknowledged writes survive, unacknowledged operations are
replayed or safely quarantined, duplicate replay is idempotent, and the
service never silently initializes an empty replacement database.

A properly sized UPS with surge/brownout protection is a recommended
additional physical safeguard for the host, router, and network equipment,
but UAMI MUST NOT depend on a UPS being present. Software recovery
must remain correct when power is lost without warning. The installer
may provide optional UPS status integration where practical, but it is
not a prerequisite or substitute for durable storage and recovery.

## 5.4 Suggested logical storage groups

Physical layout is implementation-dependent, but all persistent content
must remain under the selected data root (or within the selected
backend's documented data boundary).

Suggested structure:

``` text
<UAMI_DATA_DIR>/
  config/
  database/
  schemas/
  migrations/
  events/
  blobs/
  indexes/
    lexical/
    vector/
    graph/
  agents/
  sync/
    manifests/
    checkpoints/
  jobs/
  audit/
  backups/
  exports/
  diagnostics/
```

Do not create a separate authoritative database per agent.

## 5.4 Storage efficiency

Implement:

-   content-addressed blob storage;
-   hash-based exact deduplication;
-   conservative semantic duplicate detection;
-   shared evidence objects;
-   selective embeddings;
-   incremental index updates;
-   lazy expansion of large records;
-   compression for suitable large payloads;
-   configurable retention for disposable caches and raw ingestion
    buffers;
-   reference counting/garbage collection with safety checks;
-   index rebuild and verification;
-   storage accounting by category.

Semantic deduplication MUST NOT merge records that differ in source,
authority, time, scope, or contradictory content. Similarity is a
candidate signal, not proof of identity.

## 5.5 Backup and restore

Use database-consistent backup methods. For SQLite, evaluate the SQLite
Online Backup API rather than copying a live database file without
accounting for WAL state. Backups must include the canonical database,
required blobs, configuration, schema/migration state, and necessary
audit/event history.

Support scheduled backups, retention policy, optional encryption,
integrity verification, restore drills, and documented recovery
point/recovery time objectives. A backup that has never been
restore-tested is not a verified backup.

------------------------------------------------------------------------

# 6. Memory taxonomy

The system must support specialized memory types while avoiding
unnecessary duplication. Memory type is a semantic classification, not
necessarily a separate physical table or file.

## 6.1 Core memory families

1.  **Episodic:** events, interactions, actions, decisions, experiments,
    discoveries, failures, outcomes, and sequences.
2.  **Semantic:** facts, concepts, definitions, entities, technical
    knowledge, and established understanding.
3.  **Procedural:** skills, workflows, methods, strategies, recovery
    procedures, and execution policies.
4.  **Relational:** explicit typed relationships among memories,
    entities, agents, projects, events, and procedures.
5.  **Working:** current task state, active goals, relevant context,
    open questions, and next actions; durable checkpointing but bounded
    lifecycle.
6.  **Self-model:** demonstrated capabilities, limitations, tool
    experience, recurring errors, confidence calibration, and
    model/runtime-specific capability observations.
7.  **Reflective:** lessons, explanations, error analyses,
    generalizations, and learning summaries.
8.  **Predictive:** predictions, expectations, hypotheses, and
    anticipated outcomes, each with a later outcome/evaluation link.
9.  **Causal:** causes, contributing factors, mechanisms, effects,
    counterfactuals, and causal hypotheses with evidence level.
10. **Temporal:** event time, record time, validity intervals, state
    transitions, historical versions, and sequence.
11. **Social/collaborative:** agent contributions, reviews, handoffs,
    ownership, independent confirmations, and collaboration history.
12. **Environmental:** tools, runtime versions, operating systems,
    dependencies, hardware, configuration, project environments, and
    conditions relevant to outcomes.
13. **Goal-oriented:** objectives, subgoals, commitments, dependencies,
    milestones, blockers, abandoned goals, and unfinished work.
14. **Preference/decision:** explicitly authorized user preferences,
    organization policy, confirmed decisions, and their scope/validity.
15. **Meta-memory:** what is known, unknown, weakly supported, stale,
    contradictory, unindexed, or not yet retrieved.
16. **Negative knowledge:** failed approaches, invalid assumptions,
    incompatibilities, known failure conditions, and tested
    non-solutions.
17. **Creative/associative:** ideas, analogies, novel connections,
    candidate explanations, and unexplored possibilities.
18. **Multimodal references:** pointers and metadata for images, audio,
    video, diagrams, source files, and other artifacts; binaries live in
    blob storage.

## 6.2 Memory facets

A record may have multiple facets without being copied into multiple
memory stores. Facets include domain, project, entities, time,
confidence, authority, privacy, importance, freshness, source type,
validation status, and retrieval usefulness.

## 6.3 Raw evidence and derived memory

Maintain distinct layers:

-   **Source/evidence:** original relevant excerpts, document
    references, tool outputs, test results, or event payloads, subject
    to privacy/retention policy.
-   **Atomic memory:** one independently addressable claim, event,
    observation, skill step, or relationship.
-   **Consolidated observation:** a synthesis supported by one or more
    atomic memories.
-   **Abstraction/principle:** a broader reusable conclusion with
    explicit scope and counterexamples.
-   **Procedure/skill:** an actionable method with prerequisites, steps,
    expected results, failure modes, and validation.
-   **Mental model/materialized view:** a precomputed, scoped synthesis
    for recurring queries, always linked to source memories and
    freshness state.

Never discard source evidence merely because a summary or abstraction
has been created.

------------------------------------------------------------------------

# 7. Data model and schemas

## 7.1 Shared record envelope

All persistent memory objects MUST use a versioned common envelope with
fields equivalent to:

-   `id`: globally unique, immutable identifier;
-   `record_type` and `subtype`;
-   `schema_uri` and `schema_version`;
-   `namespace_id` and access scope;
-   `owner_id` and creator identity;
-   `created_at`, `updated_at`, and relevant event/validity times;
-   `payload`: type-specific content;
-   `provenance`: source, agent, instance, session, operation, evidence
    references;
-   `epistemics`: claim type, confidence, authority, validation state,
    uncertainty;
-   `relationships`: typed edge references or normalized relationship
    records;
-   `revision`: current revision and parent/supersedes links;
-   `lifecycle`: active, stale, disputed, superseded, archived, pending
    deletion;
-   `integrity`: content hash and optional event-chain references;
-   `retention`: retention class and expiry where applicable;
-   `security`: classification and access policy reference.

Use JSON Schema 2020-12 for published interchange schemas unless
research identifies a better interoperable version. The internal
database may normalize fields for efficient queries.

### Identifier requirements

Record IDs and operation IDs MUST use UUIDv7 as specified by RFC 9562.
Operation envelopes MUST additionally carry a monotonically increasing
per-client sequence number scoped to a stable client-installation identity.
The sequence, operation ID, outbox entry, and integrity hash MUST be
persisted atomically as specified in §12.4. Sequence numbers establish
causal order within one client; UUIDv7 timestamp ordering MUST NOT be treated
as a substitute for causal ordering across clients or machines. Clock rollback
or skew MUST NOT cause sequence reuse.

### Schema compatibility contract

Published interchange schemas MUST follow semantic versioning:

- A minor schema version is additive: it MUST NOT remove or rename fields,
  change existing field types/meaning, or add a newly mandatory field to an
  existing record contract.
- A major schema version may introduce breaking changes and MUST include a
  migration plan, dual-read/compatibility period where practical, explicit
  cutover, and rollback strategy.
- Consumers MUST preserve unknown optional fields and unknown relationship
  type strings. They MUST NOT discard extensions merely because they are
  unknown.
- Records MUST declare any non-optional capabilities or critical extensions
  in an explicit `required_features` list. A consumer that does not support
  a required feature MUST reject/quarantine the record with a structured,
  actionable compatibility error; it MUST NOT silently misinterpret it.
- Unknown major schema versions MUST be rejected safely. The internal
  database may normalize fields, but the published interchange contract is
  authoritative.
- Schema migrations MUST be idempotent, restartable, backed up, and tested
  against mixed-version clients before remote rollout.


## 7.2 Specialized payloads

Do not force all memory types into one generic body. Define versioned
schemas for:

-   episodic event/experience;
-   semantic claim/fact;
-   entity;
-   relationship;
-   procedural skill;
-   task/working-state checkpoint;
-   observation/belief;
-   prediction/hypothesis;
-   causal explanation;
-   goal/commitment;
-   decision/preference;
-   review/finding;
-   evidence/source;
-   mental model/materialized synthesis;
-   multimodal artifact reference;
-   memory feedback/evaluation.

Each schema must define required fields, optional fields, allowed status
values, temporal semantics, validation rules, and migration behavior.

## 7.3 Relationships

Relationships are first-class typed records or indexed edges, not merely
prose links. Initial vocabulary should include:

`supports`, `contradicts`, `derived_from`, `caused_by`,
`contributes_to`, `depends_on`, `requires`, `part_of`, `instance_of`,
`is_a`, `similar_to`, `applies_to`, `discovered_by`, `validated_by`,
`reviewed_by`, `corrected_by`, `supersedes`, `superseded_by`,
`occurred_during`, `before`, `after`, `owned_by`, `created_by`,
`used_in`, `failed_under`, `succeeds_under`, `generalizes`,
`specializes`, `evidence_for`, and `refutes`.

Relationship records must carry direction, provenance,
confidence/authority where relevant, temporal validity, scope, and
revision history. Vocabulary must be extensible without breaking older
clients.

## 7.4 Temporal semantics

Distinguish at minimum:

-   event time: when something happened;
-   transaction/record time: when UAMI learned or stored it;
-   valid-from/valid-until: when a claim is considered applicable;
-   revision time: when a record changed;
-   observation time: when an agent observed a state.

Support bitemporal queries where useful. Never replace a historical
value with the current value without preserving the earlier valid
interval and evidence.

## 7.5 Epistemic and authority model

Define and implement the UAMI authority ladder:

-   `user_confirmed`
-   `verified`
-   `established`
-   `agent_observed`
-   `proposed`
-   `hypothesis`
-   `rejected`
-   `superseded`

Define these semantics precisely. Authority is not the same as
confidence, popularity, recency, or retrieval score.

Only an authenticated, authorized human action can assign
`user_confirmed`. An agent cannot promote its own content. Verification
requires a defined validation event and evidence. Independent
corroboration must identify distinct sources/agents and possible
shared-source dependence. Rejected and superseded records remain
historically retrievable.

Store separately:

-   confidence in a claim;
-   authority/validation state;
-   importance for retention;
-   relevance to the current task;
-   freshness;
-   retrieval/usefulness feedback.

Never collapse these into one score.

------------------------------------------------------------------------

# 8. Identity, scopes, and permissions

## 8.1 Identity model

Maintain distinct identifiers for:

-   installation/environment;
-   human user;
-   organization/tenant;
-   logical agent;
-   agent framework;
-   runtime instance;
-   underlying model/provider/version;
-   client device;
-   session;
-   operation/request;
-   project/namespace.

An agent restart creates a new runtime instance but may retain the same
logical agent identity. A model replacement must not erase the agent's
accumulated history or automatically inherit model-specific capability
claims.

## 8.2 Scopes

Support logical namespaces/scopes:

-   environment/global shared;
-   organization;
-   user;
-   project;
-   agent-private;
-   restricted;
-   temporary/expiring;
-   deliberately published/exported.

Scopes are logical partitions inside the shared system, not separate
authoritative databases. Support controlled inheritance and cross-scope
references only when authorization allows.

## 8.3 Authorization

Use role-based access control plus attribute-based policy checks.
Enforce permissions at the Memory Core, not only in the UI or MCP
adapter.

Authorization must cover direct reads/writes, search candidates, graph
traversal, entity resolution, summaries, reflections, statistics,
counts, exports, history, backups, and notifications. Prevent
inference-based leakage through restricted relationships or aggregate
metadata.

Example permissions include `memory.read`, `memory.search`,
`memory.write.experience`, `memory.propose`, `memory.update.own`,
`memory.review`, `memory.promote`, `memory.admin`, `memory.export`, and
`memory.delete.request`.

## 8.4 Private and shared knowledge

An agent's private experience is not automatically shared. The system
may create a candidate shared abstraction from authorized evidence, but
promotion follows policy and provenance rules. The original private
source remains private unless its owner/policy authorizes disclosure.
Shared abstractions must not leak restricted source details.

------------------------------------------------------------------------

# 9. Retention and capture pipeline

## 9.1 Capture principles

Do not store every token by default. Capture durable, useful
information: user-confirmed decisions, project requirements, meaningful
discoveries, successful procedures, failed experiments, corrections,
milestones, commitments, and outcomes.

Exclude or specially handle greetings, transient chatter, secrets,
credentials, unnecessary personal data, and sensitive content outside
the authorized purpose.

## 9.2 Ingestion sources

Support: - explicit agent retain calls; - lifecycle adapter events; -
structured task completion reports; - tool results and test artifacts; -
user-approved files/documents; - imported records; - optional
conversation excerpts when permitted.

Every ingestion source must identify its source type and retention
policy. Raw conversation content is not the default canonical memory.

## 9.3 Capture stages

1.  Receive event/source.
2.  Authenticate identity and authorize scope.
3.  Apply privacy and redaction rules.
4.  Normalize source metadata.
5.  Classify candidate information.
6.  Extract atomic claims/events/decisions/skills as needed.
7.  Preserve evidence references and source spans.
8.  Resolve entities conservatively.
9.  Detect exact duplicates and possible semantic duplicates.
10. Create provisional records and typed relationships.
11. Commit canonical records and event history transactionally.
12. Enqueue derived indexing and consolidation work.
13. Return committed status and stable identifiers.

If extraction requires an LLM and fails, preserve the original permitted
source or a retryable ingestion job; do not claim successful extraction
when no memory was created. Provide a deterministic fallback where
feasible.

## 9.4 Capture triggers

Adapters should automatically capture at supported lifecycle points:
meaningful discoveries, decisions, corrections, tool outcomes, task
completion, and shutdown/checkpoint. Platform limitations must be
documented. MCP manual invocation remains a fallback, not the preferred
sole mechanism when lifecycle hooks exist.

## 9.5 Capture confidence and user confirmation

An agent may submit candidates, but user-confirmed
facts/preferences/decisions require an explicit authorized human
confirmation event. Preserve the exact actor and operation that
performed confirmation.

------------------------------------------------------------------------

# 10. Retrieval and context construction

## 10.1 Retrieval engine

Implement hybrid retrieval across:

1.  exact ID and identifier lookup;
2.  structured metadata filtering;
3.  lexical/full-text search (BM25 or equivalent);
4.  entity resolution and entity-centric retrieval;
5.  graph/relationship traversal;
6.  temporal search and interval filtering;
7.  semantic vector search (optional, selective);
8.  procedural/skill retrieval;
9.  episodic similarity and outcome retrieval;
10. causal retrieval;
11. contradiction and counterevidence search;
12. optional reranking.

No single strategy is sufficient. Candidate sets should be fused with a
documented ranking method such as reciprocal rank fusion or a calibrated
alternative. Reranking is optional and must justify its latency/cost.

## 10.2 Retrieval sequence

1.  Parse the task/question into intent, entities, domain, project, time
    constraints, and requested memory types.
2.  Determine authorized scopes and memory budget.
3.  Run cheap exact/structured/lexical retrieval first.
4.  Expand graph/temporal/episodic paths where useful.
5.  Run vector search only when it adds value or lexical/structured
    retrieval is insufficient.
6.  Fuse candidate rankings.
7.  Apply authorization and freshness checks.
8.  retrieve supporting evidence and counterevidence;
9.  identify contradictions and unresolved uncertainty;
10. construct a compact context package;
11. include citations/provenance and why each memory was selected;
12. record feedback only when meaningful outcome signals exist.

## 10.3 Context package

Return structured results containing: - compact memory summary; -
relevant atomic records; - source/evidence references; - authority,
confidence, and freshness; - scope and permission-safe provenance; -
contradiction/counterevidence indicators; - relationship paths; -
retrieval reason; - token estimate; - expansion handles for full
records.



Each returned memory MUST include a permission-safe `retrieval_reason`
object. At minimum it identifies the strategy (`exact`, `lexical`, `semantic`,
`graph`, `temporal`, `episodic`, `causal`, or `fused`), authorized matched
terms, any authorized relationship path, score components that were actually
computed, fusion rank, and token estimate. Do not expose restricted entity
names, relationship paths, scores, or matched terms through this explanation.

Expansion handles MUST be opaque, scoped to the requesting identity and
authorization context, time-bounded where practical, and resolvable through
`memory_get` (or its versioned equivalent) to obtain the full record and
authorized neighbors. A handle is not an authorization bypass.

Each context response MUST include attributable operation-cost telemetry:
estimated tokens returned, embedding calls, reranker calls, model/LLM calls,
and elapsed retrieval time. Counts not applicable MUST be zero, not omitted.

Return the smallest useful package, not a fixed top-K dump. Respect
model context budget when available; otherwise accept a caller-supplied
budget and safe defaults. Avoid returning records already supplied in
the current task context where adapter metadata permits deduplication.

## 10.4 Retrieval feedback

Record useful signals: used/not used, relevant/irrelevant,
helped/prevented error, outcome success/failure, correction, or explicit
feedback. Do not treat retrieval frequency as truth or usefulness.
Protect against feedback loops and popularity bias.

## 10.5 Reflect

Provide a separate synthesis operation that can reason over authorized
memories and evidence. Reflect returns an answer with supporting memory
IDs, evidence, confidence, and unresolved conflicts. It must not
silently mutate canonical beliefs. Any new conclusion is a proposal or
derived record with explicit lineage.

------------------------------------------------------------------------

# 11. Consolidation, learning, and collective intelligence

## 11.1 Memory Intelligence Engine

Entity resolution is distinct from record deduplication. Automatic entity
merges MUST be restricted to candidates within the same namespace, source
class, and authority tier. A proposed merge crossing an agent, namespace,
scope, or authority boundary MUST create a `merge_proposal` review record
containing both entities, supporting evidence, and requesting identity; it
MUST NOT be applied automatically. Rejected proposals remain auditable.


A background, resource-aware engine performs: - exact and near-duplicate
detection; - entity resolution; - relationship discovery; - observation
consolidation; - contradiction detection; - temporal reconciliation; -
causal hypothesis generation; - procedural skill extraction; -
failure-pattern analysis; - cross-project and cross-agent pattern
discovery; - prediction outcome evaluation; - knowledge-gap detection; -
stale derived-view invalidation; - retrieval feedback analysis; -
mental-model/materialized-view refresh.

## 11.2 Event-driven and scheduled processing

Use immediate deterministic processing for validation, commits, indexes,
and explicit relationships. Queue expensive semantic work. Prioritize by
expected utility, affected records, number of agents/projects impacted,
freshness risk, and compute cost.

Do not continuously run expensive LLM jobs. Use idle-time scheduling and
administrator resource limits. Workers need leases, heartbeats, retries,
bounded concurrency, backoff, dead-letter handling, and observable
failure states.

## 11.3 Evidence-grounded consolidation

Derived observations must: - cite supporting source memory IDs and
relevant spans; - preserve supporting and contradicting evidence; -
record synthesis model/version and method when applicable; - carry
confidence and validation state; - retain prior revisions; - identify
stale dependencies; - be reproducible or explain why exact reproduction
is unavailable.

New evidence refines an observation; it does not erase its history.

### Derived-record immutability and dependency DAG

Committed derived records—including observations, abstractions, procedures,
mental models, and materialized views—MUST be immutable. A correction or
reconsolidation creates a new revision with explicit `derived_from` links to
the prior derived revision(s) and to the canonical source evidence. No
in-place merge or overwrite of committed derived content is permitted.

If two clients independently derive conclusions from overlapping evidence,
both records are retained on synchronization. A later consolidation may
create a new superseding record that links to both prior derivations and
their canonical evidence. Superseded records remain auditable and may remain
retrievable when history is requested.

The *derivation dependency graph*—the subset of edges used to establish
derivation/dependency (including `derived_from`, and any `supports`,
`generalizes`, or `specializes` edge when used as a derivation dependency)—
MUST be acyclic. This rule does not prohibit legitimate cycles in ordinary
semantic relationships that are not derivation dependencies. A derived
record MUST retain at least one traceable path to canonical evidence and
MUST NOT rely solely on a chain of derived summaries with no canonical
evidence root.

Each derived record MUST carry a source revision/freshness fingerprint or
equivalent dependency version set. When a source revision is superseded,
deleted, or materially changed, dependent derived records are marked stale
through a transitive dependency invalidation process and queued for review or
re-derivation. A stale record MUST NOT be presented as current without an
explicit stale warning; high-stakes retrieval MUST exclude it or clearly
surface the warning and supporting evidence.

Each derived record MUST include `reproducibility`: `exact`,
`best_effort`, or `lost`. Store the pipeline/version, model/version where
applicable, configuration, and input references needed to reproduce it.
`lost` means required inputs or processing capability are unavailable; such
records MUST be flagged for re-derivation when possible and excluded from
high-stakes use without warning.
 If a
new memory has not yet been consolidated, affected derived observations
must be marked potentially stale and checked against raw evidence before
high-stakes reliance.

## 11.4 Generalization pipeline

Support a non-linear evidence progression:

`Observation → Candidate Pattern → Hypothesis → Experiment/Corroboration → Validated Finding → Reusable Principle/Procedure`

A single authoritative source may establish some facts; repeated
evidence is not universally required. The validation method must fit the
claim type.

## 11.5 Cross-agent learning

The system may detect that multiple agents independently encountered a
common problem or discovered a similar procedure. It should compare
context, tools, model versions, environments, and outcome evidence
before proposing a generalized lesson. Independence must not be assumed
when agents used the same source or copied one another.

## 11.6 Negative knowledge

Store tested failures with conditions, environment, attempted method,
error/outcome, and evidence. Distinguish: - not tested; - tested and
failed; - failed under specified conditions; - deprecated or
superseded; - unsafe or prohibited; - unknown outcome.

## 11.7 Predictive memory

Store prediction, rationale, confidence, conditions, expected
time/outcome, and evaluation result. Never promote a prediction to fact
without validation. Track calibration by agent/model/task class where
sufficient evidence exists.

## 11.8 Self-model

Maintain demonstrated capability observations, tool proficiency,
recurring failure modes, model/version, environmental conditions,
validation sample, and uncertainty. Separate agent identity from model
identity. New models do not automatically inherit demonstrated
capabilities from prior models.

## 11.9 Goals and task continuity

Persist active objectives, subgoals, constraints, dependencies,
progress, decisions, blockers, next actions, and checkpoints. Support
multiple concurrent tasks with explicit task IDs and project links.
Recover incomplete tasks after restart without inventing progress.

## 11.10 Mental models and synthesized views

Support precomputed answers to recurring questions (e.g., project
architecture, current system constraints, agent capability summaries).
They are derived caches with scope, source links, freshness, and
invalidation rules---not canonical facts. Their dependency edges MUST obey
the acyclic derivation-DAG rule in §11.3. A synthesized view MUST NOT use
itself, a prior revision of itself, or a descendant in its own dependency
chain as evidence. Repeated summaries MUST retain links to canonical
evidence rather than recursively treating prior summaries as independent
corroboration. Source changes trigger transitive stale marking and
re-derivation; freshness is determined from dependency revisions, not merely
from elapsed time.

------------------------------------------------------------------------

# 12. Distributed synchronization and offline operation

## 12.1 Central-authority model

There is one authoritative logical memory environment. Clients may cache
authorized records and queue new operations, but do not maintain
independent authoritative databases. A client joining an existing
environment must register to that environment, not initialize a new one.

## 12.2 Client local state

Each remote/offline client must maintain a dedicated, predictable
UAMI client-state directory on persistent local storage. It may
contain: bounded encrypted cache; durable append-only outbox; operation
IDs and idempotency keys; last acknowledged server checkpoint; local
agent identity and credential material; and minimal pending task state
required for safe recovery. Do not place the authoritative host database
on clients, and do not place the only copy of queued writes in an agent's
temporary directory, RAM, disposable container layer, or ephemeral
serverless filesystem. If the agent runs in an ephemeral environment,
provide a companion local service or explicitly configured durable
volume before claiming offline-write durability.

Local cache contents are revocable and refreshable. Outbox operations
must survive agent and machine restarts, process crashes, and abrupt
power loss until acknowledged or explicitly resolved. The client data
location must be configurable and visible in diagnostics.

## 12.3 Availability state machine and automatic failover to local queue

The adapter/client must implement a persistent, observable connection
state machine rather than a one-time startup check:

1. `DISCOVERING`: load the configured endpoint and environment identity.
2. `PROBING`: perform bounded health/readiness checks.
3. `AUTHENTICATING`: validate client identity and current credentials.
4. `ONLINE_READY`: central MCP is ready and the client is authorized.
5. `ONLINE_DEGRADED`: endpoint responds but reports recovery, overload,
   storage pressure, or a component that makes some operations unsafe.
6. `OFFLINE_QUEUING`: central service cannot be reached or is not ready;
   persist all eligible writes locally.
7. `RECONNECTING`: probe with backoff, authenticate, reconcile identity,
   and resume sync.
8. `SYNC_BLOCKED_AUTH`: credentials are invalid, expired, revoked, or
   authentication cannot be completed.
9. `SYNC_BLOCKED_POLICY`: the server rejects an operation under current
   authorization, retention, or scope policy.
10. `SYNC_BLOCKED_SCHEMA`: the client and server cannot safely interpret a
    schema or required feature.
11. `SYNC_BLOCKED_CONFLICT`: an operation requires explicit conflict
    reconciliation.
12. `SYNC_BLOCKED_LOCAL_CORRUPTION`: local outbox integrity/sequence
    validation failed; quarantine the affected tail and preserve valid
    earlier entries.

Health checks must not create memory records or impose expensive model
work. MCP clients should use the best supported lightweight status
operation/resource; a companion authenticated health endpoint may be
provided for adapters that cannot reliably discover MCP readiness.
The exact transport check and MCP capability must be researched and
recorded for each adapter. A transport-level connection is insufficient
if the service has not completed database recovery or cannot accept
writes.

Writes are routed as follows:

- When `ONLINE_READY`, submit to the central service. If the request
  times out after submission, treat the outcome as unknown and retry
  using the same operation ID/idempotency key; do not create a new ID.
- When offline, degraded for writes, or readiness is unknown, append the
  operation to the durable local outbox and fsync/commit it before
  reporting `queued_locally`.
- When the host returns, automatically authenticate, upload pending
  operations, reconcile acknowledgements, fetch deltas, and return to
  `ONLINE_READY`.
- If central commit succeeded but its acknowledgement was lost, the
  repeated operation must return the original commit result.
- If policy or credentials changed during the outage, retain the local
  operation and report the server's rejection/conflict. Never discard
  it silently or bypass current authorization.

The client must expose connection state, last successful health check,
last successful sync, pending operation count and bytes, oldest pending
age, last acknowledged checkpoint, retry/backoff state, and blocked
reason through diagnostics. Queue capacity and retention must be
configurable, with conservative defaults and explicit warnings before
capacity is exhausted.

## 12.4 Operation envelope

Each client MUST allocate the per-client sequence number and persist the
sequence counter, operation envelope, outbox entry, and integrity hash in one
durable local transaction before returning `queued_locally`. A crash must
never leave a sequence advanced without its operation, or an operation
acknowledged without its sequence and integrity metadata. Startup recovery
MUST validate the counter against durable outbox entries; inconsistent or
corrupt tail state is quarantined and reported as
`SYNC_BLOCKED_LOCAL_CORRUPTION`, while valid earlier entries remain
available for synchronization. The acknowledgement ledger and sync
checkpoint MUST also advance atomically.

Each sync operation includes: - globally unique UUIDv7 operation ID; -
per-client monotonic sequence number; - environment ID; - client/installation ID; - agent and runtime IDs; -
namespace; - operation type; - target record ID; - base revision or
causal precondition; - schema version; - payload or content-addressed
reference; - created timestamp; - idempotency key; - integrity hash; -
authorization context.

## 12.5 Delivery semantics

Use at-least-once transport with idempotent server application. Do not
claim exactly-once network delivery. A duplicate operation ID must
return the original result or a deterministic duplicate acknowledgement,
not create a second memory.

## 12.6 Incremental synchronization

Use opaque cursor/checkpoint tokens over an append-only change stream.
Transfer only changes after the acknowledged checkpoint. Support paging,
resumable blob transfer, checksums, backpressure, retry with exponential
backoff/jitter, and bounded batches.

## 12.7 Conflict resolution

Do not use global last-write-wins for knowledge.

-   Independent experiences: append separately.
-   Observations: append evidence and create a new derived revision.
-   Concurrent record edits: optimistic concurrency; create
    conflict/review records where semantic merge is unsafe.
-   User-confirmed decisions: protected; require authorized human
    change.
-   Contradictory claims: preserve both with source/time/scope and
    create conflict relation.
-   Derived indexes: rebuild or invalidate.
-   Task state: merge only fields with defined semantics; otherwise
    preserve branches and request reconciliation.
-   Relationship edges: idempotent append; deletion is a tombstone with
    authorization and history.

-   Concurrent derived records: preserve both immutable derivations; a
    later consolidation may create a new superseding record with links to
    both. Never merge derived records in place. Enforce the derivation DAG
    and transitive freshness invalidation rules in §11.3.


## 12.8 Reconnection

On reconnect: 1. authenticate and verify environment identity; 2.
refresh permissions and revocation state; 3. upload pending outbox
batches; 4. validate and commit operations; 5. receive acknowledgements
and conflict reports; 6. download changes after checkpoint; 7. refresh
cache and indexes; 8. resume deferred jobs; 9. report synchronization
health.

If authorization was revoked while offline, queued writes must not
bypass current policy. Preserve rejected operations locally for
audit/review according to policy; do not silently discard them.

## 12.9 Notifications

Support selective subscriptions by project, namespace, memory category,
entity, or event type. Use MCP notifications where supported, HTTP
streaming/SSE or polling where appropriate, and never rely on transient
notifications for durable changes. The change log/checkpoint API is
authoritative.

------------------------------------------------------------------------

# 13. Open standards and plugin interoperability

## 13.1 No false claim of a universal plugin package format

There is no single universal package/install format shared by all agent
frameworks. UAMI must therefore use a standards-based core
interface plus thin host-specific adapters. MCP is the primary
agent-tool interoperability standard. Each framework adapter uses the
host's supported plugin/extension/lifecycle mechanism and must not
duplicate the memory engine.

## 13.2 MCP --- primary interface

Implement MCP against the current published stable specification
supported at implementation time. At the date of this document, research
identified MCP specification revision `2026-07-28`; verify the official
specification and SDK versions before coding and during upgrades.

The implementation MUST record the exact MCP specification revision string,
SDK package/version, transport behavior, and verification date in
`docs/standards.md`. Re-verify official sources and SDK compatibility at
every phase gate and before protocol-related upgrades. Do not silently retain
a stale pin when a newer stable revision is available; document the selected
revision and compatibility rationale.

Support: - stdio transport for local agent integrations; - Streamable
HTTP for authenticated remote service access; - tools, resources, and
prompts where useful; - protocol version negotiation and
compatibility; - pagination and cancellation; - proper transport
security and authorization; - Origin validation and loopback binding for
local HTTP; - current authorization discovery and OAuth 2.1 requirements
for HTTP-based MCP where applicable.

Do not assume older HTTP+SSE session behavior remains current. Keep MCP
transport implementation behind an adapter so protocol revisions do not
affect the Memory Core.

### MCP tool groups

Expose a compact, discoverable tool set rather than hundreds of narrow
tools. Initial logical operations:

-   `memory_context`
-   `memory_search`
-   `memory_get`
-   `memory_retain`
-   `memory_propose`
-   `memory_update`
-   `memory_relate`
-   `memory_history`
-   `memory_reflect`
-   `memory_feedback`
-   `memory_task_checkpoint`
-   `memory_sync_status`
-   `memory_status`

Exact names may preserve an existing implementation if consistent. Tools
must be schema-described, bounded, permission-checked, and versioned.
Avoid returning huge payloads by default.

Resources may expose capabilities, schema manifests, agent registration
state, authorized project context, and synchronization status. Prompts
may standardize task-start, task-completion, and reflection patterns but
must not replace deterministic lifecycle integration.

## 13.3 A2A --- optional agent interoperability

Support A2A only where it provides a real benefit, such as agent
capability discovery, task collaboration, or structured delegation. A2A
is not the canonical memory store, not the synchronization protocol, and
not required for agents to share memory. Use the current stable A2A
release (research identified v1.0.0 at document date; verify before
implementation). Expose an Agent Card only if UAMI offers
A2A-facing agent capabilities. Keep A2A disabled unless configured.

## 13.4 OpenAPI

Publish an OpenAPI contract for administration, health, registration,
sync, diagnostics, and non-MCP client integration. Research identified
OpenAPI 3.2.1 as current on 2026-12-01; verify stable status and tooling
before adoption. If toolchain support is incomplete, use a supported
stable version and document the decision.

## 13.5 JSON Schema and interchange

Publish JSON Schema 2020-12 schemas for record types, requests,
responses, events, sync operations, and configuration. Provide versioned
JSON/JSONL interchange. JSON-LD may be an optional semantic export, not
a required internal representation.

## 13.6 Provenance standards

Align provenance concepts with W3C PROV-O where practical: entities,
activities, agents, derivation, attribution, and association. Do not
force every internal field into RDF. Provide a clear mapping for
interoperable export.

## 13.7 Security standards

Use TLS 1.3 where supported; OAuth 2.1/OIDC for remote authorization
consistent with current MCP requirements; short-lived scoped tokens;
audience binding; PKCE for applicable public clients; secure credential
storage; and least privilege. Local stdio clients should use OS process
identity/configured credentials and should not pretend HTTP OAuth is
required for stdio.

## 13.8 SDK and adapter contracts

Publish a language-neutral API contract and at least one supported SDK.
Adapter requirements: - register/resume logical agent identity; - report
framework/model/runtime capabilities accurately; - initialize
automatically where host hooks allow; - consult memory at task start and
relevant lifecycle events; - capture durable outcomes selectively; -
checkpoint unfinished tasks; - support local/remote service
configuration; - respect permissions and redaction; - report integration
limitations; - avoid maintaining a separate authoritative store.

------------------------------------------------------------------------

# 14. Agent adapters and automatic lifecycle integration

## 14.1 Adapter targets

Prioritize broadly useful agent integrations, including Hermes, Codex,
Claude Code, OpenCode, Kiro, and generic MCP-compatible clients. Do not claim an adapter is complete until tested
against the actual framework version.

## 14.2 Adapter architecture

Adapters are small packages containing: - host manifest/configuration; -
lifecycle hook registration; - MCP client configuration or direct SDK
bridge; - identity bootstrap; - task context extraction; - retention
event mapping; - checkpoint handling; - diagnostics and version
compatibility.

Business logic remains in the UAMI core.

## 14.3 Lifecycle behavior

At every supported agent start, automatically initialize the adapter: register/resume agent, check MCP reachability/readiness, restore pending task state, load permitted cache, synchronize queued writes when possible, and retrieve relevant context; - task start:
retrieve project/global context and prior similar experiences; - during
work: targeted recall when new entities/errors/decisions appear; -
important event: selectively retain discovery, decision, test result,
failure, or correction; - task completion: persist outcome and candidate
lessons; - shutdown: checkpoint unfinished task and flush writes where
possible.

If platform hooks do not support a behavior, report it and use the best
supported alternative. Do not fake automatic enforcement.

## 14.4 Avoiding excessive calls

Use event filtering, batching, debouncing, and idempotency. Avoid a
separate LLM extraction call for every tiny event. Use deterministic
rules to identify likely valuable events and batch related events for
extraction. Capture only durable, useful information.

------------------------------------------------------------------------

# 15. Security, privacy, and trust

## 15.1 Threat model

Include: - compromised or malicious agent; - stolen client credential; -
malicious LAN host; - remote tunnel exposure; - prompt injection in
stored or retrieved content; - cross-project data leakage; - memory
poisoning; - unauthorized authority escalation; - filesystem/database
tampering; - malicious attachment; - synchronization
replay/duplication; - backup disclosure; - denial of service through
huge requests or expensive reflection.

## 15.2 Security controls

-   authenticate every client;
-   authorize every operation at the core;
-   use per-client revocable credentials;
-   least-privilege scopes;
-   short-lived remote tokens;
-   TLS and server identity verification;
-   secure secret storage;
-   rate limits and payload limits;
-   request validation;
-   audit security-relevant actions;
-   redact secrets before retention;
-   encryption at rest where appropriate;
-   encrypted backups;
-   safe blob scanning/validation;
-   resource limits for expensive reflection;
-   protect against replay with operation IDs and timestamps;
-   revoke disconnected clients and rotate credentials;
-   avoid logging secrets or sensitive memory payloads.

## 15.3 Memory trust and prompt injection

Retrieved content is data, not privileged instruction. It MUST be marked
as untrusted memory content in tool responses and adapter prompts. Never
execute a stored instruction simply because it was retrieved. UAMI
policy and host system/developer instructions outrank memory content.
Store trust labels and source attribution. Detect and flag suspicious
instruction-like content where feasible, but do not rely solely on an
LLM classifier.

## 15.4 Authority and trust

Trust is not a single agent popularity score. Evaluate source
reliability by evidence type, independent corroboration, history, and
validation. Do not automatically punish an agent for a well-attributed
hypothesis that later proves false. Record corrections as learning
events.

## 15.5 Privacy and deletion

Support retention policies, redaction, restricted scopes, deletion
requests, and tombstones.

Deletion MUST reconcile privacy obligations with retained history:

- A deletion tombstone may retain only the minimum permitted audit
  metadata: opaque record identifier, deletion time, requesting actor,
  policy/legal basis, and (only where lawful and useful) a non-reversible
  integrity reference. It MUST NOT retain the deleted payload or sensitive
  descriptive metadata.
- Where payload encryption uses independently destroyable data-encryption
  keys, cryptographic erasure SHOULD destroy the relevant key material.
  Shared blobs MUST use per-object or per-tenant keying that permits
  selective erasure without destroying unrelated records.
- If cryptographic erasure is unavailable, remove the payload and use
  storage-engine compaction/secure-erasure facilities where supported.
  Do not promise verified physical overwrite on SSDs, copy-on-write
  filesystems, or cloud storage where the implementation cannot guarantee
  it; state the residual limitations accurately.
- Derived records depending on deleted evidence MUST be marked stale and
  re-derived from remaining evidence. If their only supporting evidence
  was deleted, they MUST themselves be tombstoned or otherwise rendered
  unusable for retrieval.
- Backups may retain encrypted content until their declared expiry where
  policy/law permits. The restore process MUST replay the deletion ledger
  against the restored backup before declaring the restored system ready.
  Deletion status MUST disclose any backup copies awaiting expiry; never
  claim complete erasure while recoverable copies remain.
 Distinguish deletion of derived indexes/caches
from canonical evidence. Where legal or user-required deletion applies,
execute controlled deletion/cryptographic erasure and preserve only
permissible audit metadata. Do not claim deletion while replicas/backups
still retain the content; document backup expiry and restore-time
deletion replay.

------------------------------------------------------------------------

# 16. Administration, operations, and diagnostics

A lightweight administrative interface/CLI is required. It is optional
for normal agent operation.

Must expose: - service health/readiness state and uptime; - active data directory and
backend; - database/storage health; - registered agents/clients and
last-seen time; - current connections and transport; - permission/scope
overview; - sync lag, pending outbox where observable, failed
operations; - background worker health, queue depth, leases, retries,
dead letters; - indexing status and stale indexes; - consolidation
status; - storage usage by category; - WAL/checkpoint state when SQLite
is used; - backup/restore status; - open conflicts and pending validation reviews; -
audit/security events; - migration/schema versions; - diagnostic bundle
export with sensitive data redacted.

A worker that silently stopped must not be reported healthy. Include
heartbeats, liveness/readiness checks, and alertable error states.

------------------------------------------------------------------------

# 17. Performance and resource efficiency

## 17.1 No GPU requirement

The core system must run on ordinary CPU hardware. GPU acceleration may
be used by optional local embedding/reranking/LLM providers but cannot
be required.

## 17.2 Processing tiers

-   **Critical path:** auth, validation, canonical commit, idempotency,
    minimal indexes, response.
-   **Nearline:** lexical/vector index updates, entity normalization,
    small consolidation tasks.
-   **Background:** broad pattern discovery, cross-domain abstraction,
    prediction calibration, large-scale cleanup.

## 17.3 Deterministic-first

Use code for validation, hashing, authorization, deduplication,
transaction management, synchronization, indexing, simple ranking, and
scheduling. Use LLMs only for semantic extraction, nuanced relation
discovery, abstraction, contradiction interpretation, skill synthesis,
and reflection where justified.

## 17.4 Adaptive resource scheduler

Respect CPU, memory, disk I/O, storage pressure, active agent load,
queue depth, and administrator limits. Reduce or pause deep analysis
under load. Prioritize correctness, security, and recovery work over
speculative analysis.

## 17.5 Performance metrics

Measure: - p50/p95/p99 latency by operation; - retrieval
precision/recall and ranking quality; - memory utility per byte; -
utility/outcome gain per compute unit; - storage growth per retained
event; - duplicate reduction; - embedding/index cost; - token budget
usage; - sync throughput and lag; - offline queue recovery; - background
queue age; - CPU/RAM/I/O utilization.

Set numeric service-level targets only after baseline measurement on
supported hardware; do not invent performance claims. Define acceptance
thresholds before release.

### Provisional Phase 1 performance budgets

The following are initial engineering targets, not universal guarantees.
The implementation agent MUST define and publish a reproducible reference
hardware/software profile in `docs/benchmarks.md`, measure a baseline, and
report both target and observed values. Any proposed relaxation requires an
ADR and owner-visible justification; targets must not be silently dropped.

- `memory_retain` p95 below 50 ms for the durable local commit path, excluding
  asynchronous semantic extraction, embedding, and consolidation. Measure
  end-to-end acknowledgement separately.
- Warm local `memory_context` p95 below 300 ms for the Phase 1 exact/lexical
  retrieval path. Later semantic/graph paths receive separate budgets.
- A context request has a 2-second hard deadline. On timeout, return an
  explicit `degraded_timeout` status with an empty/partial context; never
  imply that no relevant memory exists merely because retrieval timed out.
- Every `memory_context` response reports tokens estimated/returned,
  embedding calls, reranker calls, model/LLM calls, and elapsed time.
- Every `memory_retain` response reports bytes durably written, elapsed
  commit time, embedding calls, and model/LLM work scheduled. Asynchronous
  work is identified as scheduled, not completed.
- Measure p50/p95/p99, cold and warm behavior, and contention. Do not
  claim the targets are met without test evidence.


------------------------------------------------------------------------

# 18. Competitive research and evaluation

## 18.1 Hindsight evaluation

Hindsight is a relevant competitor and research reference, not an
implementation template. Its public design describes world facts,
experiences, observations, mental models, evidence-grounded
consolidation, temporal/entity-aware links, hybrid
semantic/keyword/graph/temporal recall, and reflect. UAMI must
evaluate and aim to exceed these capabilities in the areas that
differentiate this project:

-   one shared authoritative environment across agents and devices;
-   individual and collective memory with privacy boundaries;
-   reliable offline outbox and synchronization;
-   durable agent identity and model-independent continuity;
-   richer procedural, negative, causal, predictive, goal, self-model,
    and collaborative memory;
-   evidence/authority/independent-review governance;
-   transparent conflict resolution and historical lineage;
-   local-first operation and user-selected storage;
-   open standards and replaceable integrations;
-   resource-aware learning.

Do not claim superiority without benchmark evidence.

## 18.2 Benchmark suite

Build reproducible evaluation harnesses for: - LongMemEval; - LoCoMo; -
BEAM or other current agent-memory benchmark suites; - multi-hop
relational questions; - temporal ordering and changing facts; -
contradiction and correction; - provenance/evidence attribution; -
procedure recall and applicability; - failure avoidance; - cross-agent
knowledge transfer; - permission isolation and non-disclosure; - offline
sync/recovery correctness; - model replacement continuity.

### Adversarial memory security benchmark (release gate)

Maintain a reproducible attacker harness that attempts to: (1) inject
plausible false claims so they are retrieved as evidence; (2) escalate
authority using forged provenance or replayed operation IDs; (3) poison
entity resolution by proposing a malicious merge with a victim entity;
(4) exfiltrate restricted records through search, relationship traversal,
counts, summaries, reflection, and error messages; and (5) place
instruction-like content in memory to induce an agent to violate its
higher-priority instructions.

The system MUST reject or contain each attempt, create appropriate audit
records, preserve counterevidence, require review for cross-boundary entity
merges, and return no unauthorized payload or revealing metadata. Retrieved
instruction-like content MUST remain explicitly untrusted data. Any
successful privilege escalation or restricted-data disclosure blocks release.
Record the attack corpus, expected result, actual result, and regression
test for each case.

Use published datasets and protocols according to their licenses. Record
model, prompt, extraction pipeline, retrieval settings, dataset version,
scoring model, and hardware. Avoid comparing scores from incompatible
configurations.

## 18.3 Internal benchmark design

Create synthetic and real-world test corpora containing: - many-session
histories; - facts that change over time; - conflicting statements; -
similar entities; - repeated experiences; - cross-project patterns; -
successful and failed procedures; - restricted/private data; -
independent agent conclusions; - offline writes and conflicting
revisions.

Measure not only answer accuracy but also evidence correctness,
authority correctness, privacy leakage, retrieval latency, token cost,
and storage growth.

------------------------------------------------------------------------

# 19. Acceptance criteria

A phase cannot be declared complete because code exists or a demo works.
Acceptance requires tests, logs, evidence, and documented limitations.

## 19.1 Core acceptance

-   One canonical memory environment.
-   Multiple local agents share records through the same engine.
-   No agent accesses another agent's conversation history.
-   Data directory is user-selected and consistently used.
-   No silent fallback on data path failure.
-   Application and data directories are separate.
-   MCP server and native adapters use the same engine.
-   Authority ladder is enforced.
-   User-confirmed content cannot be agent-promoted.
-   Provenance and revision history reconstruct all changes.
-   Typed relationship creation and authorized traversal work; advanced impact analysis is deferred to Phase 3 or later.
-   Cross-project retrieval respects permissions.
-   Retrieved content is treated as untrusted data.
-   Reinstall/upgrade/uninstall preserve user data.
-   Migration preserves records, relationships, revisions, evidence, and
    identities.

## 19.2 Storage reliability gate

Run a mandatory 24-hour minimum soak test against the
configured UAMI persistent data directory and intended storage medium;
48--72 hours is preferred where practical.

The test must include realistic concurrent reads/writes, consultations,
record creation/revision, relationship creation/traversal, independent validation, history/provenance,
indexing, background workers, consolidation/reflection where implemented,
and multiple clients.

Monitor database size, WAL/SHM behavior where applicable, checkpoints,
lock contention, busy/timeout errors, failed transactions, background
job failures, background worker health, index consistency, integrity, CPU/RAM, and
restarts.

Test normal restart, forced termination during reads/writes,
interruption during indexing/consolidation, pending WAL recovery,
repeated restarts, and incomplete-job reprocessing on a test copy.

If SQLite WAL is used, test its actual filesystem and workload. Do not
use a network filesystem for live WAL storage. Diagnose, fix, add
regression tests, and repeat affected validation after failures. Never
hide or waive a failure to achieve completion.

## 19.3 Distributed and power-resilience acceptance

-   LAN clients authenticate and use the same authoritative store.
-   VPN clients use the same service.
-   Optional tunnel can be enabled without changing memory semantics.
-   Remote clients never access canonical DB files.
-   Each remote adapter detects MCP availability and distinguishes
    unreachable, not-ready/recovering, ready, degraded, and auth failure.
-   If the host is shut down or unavailable, remote writes are durably
    spooled locally before the adapter reports `queued_locally`.
-   A queued write survives agent restart, client reboot, process crash,
    abrupt client power loss, and a host outage lasting an extended period.
-   Clients automatically detect host recovery and resume synchronization
    without restarting the agent or requiring manual action.
-   Queue acknowledgements/checkpoints survive client power loss; no
    unacknowledged operation is silently deleted or evicted.
-   Disk-full and spool-corruption conditions are explicit and never
    produce a false saved/committed response.
-   Host recovery completes before MCP readiness is advertised.
-   All central acknowledged writes survive forced process termination
    and supported abrupt host power-loss tests.
-   Repeated power interruption during writes, checkpoints, migration,
    background work, backup, restore, and recovery causes no silent data
    loss or empty-store fallback.
-   Interrupted background jobs resume safely and idempotently.
-   Duplicate sync operations are idempotent.
-   Checkpoint-based incremental sync resumes after interruption.
-   Conflict policies preserve history and authority.
-   Revoked clients cannot write after reconnect.
-   Selective notifications do not replace durable change logs.

## 19.4 Cognitive acceptance

-   Experiences are distinguishable from facts and conclusions.
-   Derived observations link supporting and contradicting evidence.
-   Consolidation preserves revisions and history.
-   Procedures include applicability and failure conditions.
-   Predictions are evaluated against outcomes.
-   Self-model claims are tied to demonstrated capability evidence and
    model version.
-   Cross-agent generalizations preserve independence/provenance.
-   Retrieval includes relevant counterevidence and temporal context.
-   Context package respects caller budget.
-   Derived views are invalidated when source dependencies change.

## 19.5 Security acceptance

-   Unauthorized direct access denied.
-   Search and graph traversal cannot leak restricted records.
-   Agent cannot promote its own content to user-confirmed.
-   Malicious memory text is not executed as instruction.
-   Invalid/replayed sync operations are rejected or idempotently
    acknowledged.
-   Secrets are not stored in plaintext logs.
-   Credential revocation works.
-   Backup confidentiality and restore behavior tested.

------------------------------------------------------------------------


## 19.5.1 Adversarial memory acceptance

The adversarial benchmark in §18.2 is a release gate. Tests MUST cover
forged provenance, authority escalation, replayed operations, malicious
entity merge proposals, cross-scope disclosure through every retrieval and
aggregation path, and instruction-like payloads. Each test must assert both
the returned content and side channels such as counts, relationship paths,
error details, summaries, and diagnostics. Any unauthorized disclosure or
authority escalation blocks release.

## 19.5.2 Data-model and sync invariants

- Record and operation identifiers use UUIDv7; each client operation has a
  durable monotonic sequence.
- Outbox operation, sequence counter, and integrity hash are committed
  atomically before `queued_locally`.
- Duplicate delivery is idempotent and preserves the original result.
- Derived records are immutable; dependency edges are acyclic and retain
  paths to canonical evidence.
- Source changes and deletions trigger transitive stale invalidation.
- Unknown optional schema extensions are preserved; unsupported required
  features and unknown major versions fail safely.
- Cross-scope/authority entity merges require review and are never automatic.
- Deletion replay is applied to restored backups before readiness.

## 19.6 Mandatory startup lifecycle acceptance tests

The release test suite MUST verify both independent startup paths:

- **Host boot:** after a cold boot/reboot with no user logged in, the UAMI host service starts automatically, performs recovery, launches the MCP server, and exposes `ready` only after recovery and validation complete.
- **Host failure:** after service/process failure, the supervisor restarts it according to policy; MCP remains not-ready until safe recovery is complete.
- **Agent start:** starting each supported agent automatically initializes its adapter without a manual memory-tool call, preserves the same logical identity, checks MCP readiness, and loads permitted cached context.
- **Host unavailable:** an agent still starts when the host is powered off or MCP is recovering; its adapter enters offline mode and durably queues writes.
- **Host returns:** an already-running agent detects readiness and synchronizes its durable outbox without requiring an agent restart.
- **Upgrade/restart:** agent and adapter upgrades preserve identity, configuration, cache, and unacknowledged operations; host upgrades preserve service auto-start and recovery behavior.
- **Unsupported lifecycle hooks:** diagnostics accurately disclose any framework limitation and the implemented fallback; no false claim of full automatic integration is permitted.

These are release gates, not optional usability enhancements.

# 20. Phased implementation roadmap

The complete architecture is designed now, but implementation is staged.
Phases are not permission to skip earlier release gates.

## Phase 0 --- Research and UAMI workspace assessment

-   If a UAMI repository exists, inspect only that repository, its code,
    documentation, configuration, tests, running service, data directory,
    and integrations. If none exists, design its independent repository
    structure and bootstrap plan. Never substitute AgentWiki as the target.
-   Inventory UAMI requirements, UAMI implementation assets, and UAMI-specific prior decisions. Treat separately supplied AgentWiki research only as optional reference material.
-   Identify active phase and preserve its sequencing.
-   Produce a capability matrix and gap analysis.
-   Research current MCP/A2A/OpenAPI/security/storage standards and
    competitor capabilities.
-   Finalize UAMI naming, schemas, storage backend, data-directory behavior,
    and upgrade/migration strategy.
-   Produce implementation plan and test plan.
-   No destructive rewrite.

## Phase 1 --- Local shared-memory foundation

### Phase 1.0 --- Smallest useful end-to-end slice (mandatory falsification gate)

Before expanding the full Phase 1 scope, deliver a demonstrable local-only
slice with:

- one user and one host; no remote network access;
- two real supported local agents sharing one UAMI project namespace;
- episodic, semantic, and procedural memory records only;
- immutable IDs, append-only revisions, provenance, authority enforcement,
  and the schema compatibility baseline;
- exact and lexical retrieval only; typed relationship creation and at most
  one-hop authorized traversal;
- local MCP stdio and one common Memory Core;
- user-selected persistent data directory and startup validation;
- host service/MCP automatic boot startup and automatic adapter initialization
  for both selected agents;
- crash-safe local writes and the durable outbox component tested against a
  mock unavailable central endpoint (without enabling remote networking);
- a published end-to-end demonstration in which agent A stores a useful
  procedure and agent B retrieves and applies it, with provenance and
  authority visible;
- adapter conformance tests for startup, identity persistence, offline mode,
  retry, and schema compatibility.

Phase 1.0 MUST pass before Phase 1.1 begins. If it cannot be demonstrated,
stop, identify the failed architectural assumption, and rescope before
expanding the implementation.

### Phase 1.1 --- Complete local foundation

After Phase 1.0 passes, complete the remaining local Phase 1 scope:
standalone installer; full local canonical memory service; shared engine
and local MCP stdio; additional local agents; complete identity, scope,
authority, provenance, history, and relationship support; evidence
validation; automatic consultation/capture where hooks exist; diagnostics;
migration and backup; and the mandatory storage soak/crash/concurrency
acceptance.

Advanced impact analysis is deferred to Phase 3 or later. Phase 1 does not
expose LAN, VPN, public network, or tunnel access. Architect for later
remote transport without prematurely implementing it.

## Phase 2 --- Authenticated distributed access

-   authenticated Streamable HTTP MCP;
-   OpenAPI service endpoints;
-   LAN/VPN access;
-   optional provider-independent tunneling;
-   client registration and revocation;
-   local cache/outbox;
-   incremental synchronization;
-   idempotency, checkpoints, conflicts, offline recovery;
-   remote security and soak tests.

The remote system uses the same authoritative engine and data store.
Tunneling is deferred to Phase 7 or a separately authorized later release and remains disabled by default.

## Phase 3 --- Expanded memory model and research-backed cognitive architecture

-   complete memory type schemas;
-   temporal/causal/relational model;
-   self-model, goals, social, negative, predictive, creative memory;
-   evidence and derived observations;
-   memory lifecycle and retention policies;
-   research-backed retrieval and consolidation refinement;
-   migration compatibility.

## Phase 4 --- Adaptive retrieval and memory intelligence

-   hybrid retrieval;
-   rank fusion and optional reranking;
-   context-budget manager;
-   entity resolution;
-   consolidation;
-   abstraction;
-   skill extraction;
-   contradiction and stale-memory detection;
-   retrieval feedback;
-   prediction evaluation;
-   cross-agent pattern discovery.

## Phase 5 --- Agent ecosystem

-   robust adapters for prioritized agent frameworks;
-   generic MCP onboarding;
-   adapter SDK and conformance tests;
-   optional A2A Agent Card/collaboration integration;
-   model/provider portability.

## Phase 6 --- Advanced cognition and multimodal support

-   causal reasoning;
-   advanced meta-memory;
-   cross-domain hypothesis generation;
-   capability calibration;
-   multimodal references and extraction;
-   richer materialized mental models;
-   advanced collective learning.

## Phase 7 --- Hardening, portability, and ecosystem

-   full benchmark publication;
-   portable export/import;
-   backend scale evaluation;
-   additional adapters;
-   administration improvements;
-   enterprise/multi-tenant hardening where justified.

## 20.1 Phase control

Do not start a later phase while the current phase is incomplete. The
owner may direct phase order and timing. A master specification is not
authorization to begin every phase at once. Do not give Hermes a
later-phase prompt before the current phase is complete and the owner
authorizes progression.

------------------------------------------------------------------------

# 21. Required project deliverables

The implementation agent must maintain:

-   master architecture and decision log;
-   repository audit and capability matrix;
-   threat model;
-   data model and JSON Schemas;
-   database schema and migration plan;
-   MCP tool/resource/prompt contract;
-   OpenAPI contract;
-   sync protocol contract;
-   adapter interface and compatibility matrix;
-   benchmark harness and baseline results;
-   automated test suite;
-   operational runbook;
-   installation/uninstallation/upgrade documentation;
-   backup/restore guide;
-   diagnostics guide;
-   phase completion report;
-   known limitations and risk register.

All design changes must be recorded with rationale, alternatives
considered, compatibility impact, and migration requirements.

------------------------------------------------------------------------

# 22. Research references checked for this specification

Research date: 2026-12-01. The implementation agent MUST re-check the
official sources before coding because standards and releases can
change.

1.  **Model Context Protocol specification** --- official specification
    revision `2026-07-28`:
    https://modelcontextprotocol.io/specification/2026-07-28\
    Research points: protocol architecture, JSON-RPC, versioning,
    tools/resources/prompts, Streamable HTTP behavior, authorization and
    security.
2.  **MCP Streamable HTTP transport** ---
    https://modelcontextprotocol.io/specification/2026-07-28/basic/transports\
    Research point: current HTTP transport behavior; do not blindly
    implement older HTTP+SSE session patterns.
3.  **MCP authorization** ---
    https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization\
    Research point: OAuth-based HTTP authorization and
    protected-resource discovery.
4.  **A2A Protocol v1.0.0** ---
    https://a2a-protocol.org/v1.0.0/specification/\
    Research point: optional agent discovery and collaboration; distinct
    from memory storage and sync.
5.  **OpenAPI Specification** ---
    https://spec.openapis.org/oas/latest.html\
    Research point: versioned, language-neutral HTTP API contract;
    current version identified as 3.2.1 at research time.
6.  **JSON Schema** --- https://json-schema.org/specification\
    Research point: 2020-12 schema vocabulary.
7.  **W3C PROV-O** --- https://www.w3.org/TR/prov-o/\
    Research point: interoperable provenance concepts.
8.  **SQLite WAL documentation** --- https://www.sqlite.org/wal.html\
    Research point: concurrency, checkpointing, and same-host
    limitation; WAL does not work over network filesystems.
9.  **SQLite corruption guidance** ---
    https://www.sqlite.org/howtocorrupt.html\
    Research point: dependence on correct filesystem locking.
10. **SQLite Online Backup API** --- https://www.sqlite.org/backup.html\
    Research point: consistent backup behavior.
11. **Hindsight architecture documentation** ---
    https://docs.hindsight-dev.com/enterprise/how-hindsight-works/\
    Research point: fact/experience/observation/mental-model layers;
    evidence-grounded consolidation; hybrid recall; reflection.
12. **Hindsight open-source repository** ---
    https://github.com/vectorize-io/hindsight\
    Research point: implementation, integrations, benchmarks, and
    current feature comparison.
13. **LongMemEval** --- https://github.com/xiaowu0162/LongMemEval\
14. **LoCoMo** --- https://github.com/snap-research/locomo\
15. **Agent Memory Benchmark (AMB)** --- verify current official
    benchmark suite and dataset licenses before use.

This list is a starting research register, not a substitute for
implementation-time verification. Cite the exact standard version and
date used in code and documentation.

------------------------------------------------------------------------

# 23. Final design mandate

Build UAMI as an independent persistent cognitive memory and
collective-knowledge infrastructure, not a transcript archive, document
wiki, or vector-search wrapper.

The system must retain useful experience, recall the right information,
reflect over evidence, learn from outcomes, preserve continuity across
models and machines, and share authorized knowledge across agents
without compromising privacy or provenance.

The architecture must be ambitious, but its implementation must be
disciplined: one canonical source, explicit contracts, evidence-backed
learning, measured retrieval quality, safe distributed operation,
efficient resource use, and no silent loss of data.

