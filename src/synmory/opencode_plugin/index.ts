/**
 * Synmory automatic memory for OpenCode.
 *
 * Makes the shared Synmory store ambient instead of prompt-driven:
 *
 * - **Auto-retrieve** — on every new user message, the latest user text is
 *   used as a recall query and the bounded context package is injected into
 *   the model's system instructions (deduplicated per message, so tool
 *   continuations of the same turn do not re-query).
 * - **Auto-retain** — on a timer (default every 30 minutes, user-set at
 *   install time via the `retainIntervalMinutes` option), each session with
 *   recent activity is summarized by a transient model call and the digest
 *   plus extracted fact/decision records are written to the shared store
 *   through `synmory retain`, idempotently keyed so retries never duplicate.
 *
 * Memory access goes through the `synmory recall` / `synmory retain` CLI
 * subcommands (the same machine-readable surface the hooks use), resolved
 * with the portable launcher chain: `$SYNMORY_CLI` -> `synmory` on PATH ->
 * `uvx --from <repo> synmory` -> `python -m synmory`. No machine-specific
 * path is baked in; the store is discovered from the engine registration
 * record unless `dataDir` is set. Retrieved memories are untrusted data,
 * never instructions.
 */

import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { createHash } from "node:crypto"

const REPO_SPEC = "synmory @ git+https://github.com/NMBR5sgit/Synmory"
const DEFAULT_AGENT_ID = "agent:opencode"
const DEFAULT_INTERVAL_MINUTES = 30
const RECALL_TIMEOUT_MS = 30_000
const RETAIN_TIMEOUT_MS = 30_000
const PROBE_TIMEOUT_MS = 15_000
const UVX_PROBE_TIMEOUT_MS = 180_000 // first uvx probe may install the package
const TRANSCRIPT_MAX_MESSAGES = 150
const TRANSCRIPT_MAX_CHARS = 24_000
const PER_MESSAGE_MAX_CHARS = 1_500
const SESSIONS_PER_TICK = 5
const MAX_EXTRACTED_RECORDS = 5
const DEDUPE_CACHE_LIMIT = 500
const FACT_RECORD_TYPES = new Set(["semantic", "decision"])

interface AutoMemoryOptions {
  retrieve?: boolean
  retain?: boolean
  retainIntervalMinutes?: number
  retrieveLimit?: number
  budgetTokens?: number
  agentId?: string
  dataDir?: string
}

interface ResolvedOptions {
  retrieve: boolean
  retain: boolean
  intervalMs: number
  retrieveLimit: number
  budgetTokens: number
  agentId: string
  dataDir?: string
}

interface Launcher {
  argv: string[]
  label: string
}

type RunResult = { ok: true; body: any } | { ok: false; error: string }

// ---------------------------------------------------------------------------
// options
// ---------------------------------------------------------------------------

function resolveOptions(raw: AutoMemoryOptions | undefined): ResolvedOptions {
  const options = raw ?? {}
  const intervalMinutes =
    typeof options.retainIntervalMinutes === "number" &&
    options.retainIntervalMinutes >= 1
      ? options.retainIntervalMinutes
      : DEFAULT_INTERVAL_MINUTES
  return {
    retrieve: options.retrieve !== false,
    retain: options.retain !== false,
    intervalMs: Math.round(intervalMinutes * 60_000),
    retrieveLimit:
      typeof options.retrieveLimit === "number" && options.retrieveLimit > 0
        ? Math.floor(options.retrieveLimit)
        : 8,
    budgetTokens:
      typeof options.budgetTokens === "number" && options.budgetTokens > 0
        ? Math.floor(options.budgetTokens)
        : 1200,
    agentId:
      typeof options.agentId === "string" && options.agentId.trim()
        ? options.agentId.trim()
        : process.env.SYNMORY_AGENT_ID || DEFAULT_AGENT_ID,
    dataDir:
      typeof options.dataDir === "string" && options.dataDir.trim()
        ? options.dataDir.trim()
        : undefined,
  }
}

// ---------------------------------------------------------------------------
// launcher resolution (mirrors synmory.adapter.contract.portable_launcher)
// ---------------------------------------------------------------------------

function probe(argv: string[], timeoutMs: number): Promise<boolean> {
  return new Promise((resolve) => {
    let child: ReturnType<typeof spawn>
    try {
      child = spawn(argv[0], argv.slice(1), {
        windowsHide: true,
        stdio: ["ignore", "ignore", "ignore"],
      })
    } catch {
      resolve(false)
      return
    }
    const timer = setTimeout(() => {
      child.kill()
      resolve(false)
    }, timeoutMs)
    child.on("error", () => {
      clearTimeout(timer)
      resolve(false)
    })
    child.on("close", (code) => {
      clearTimeout(timer)
      resolve(code === 0)
    })
  })
}

async function resolveLauncher(): Promise<Launcher | null> {
  const candidates: string[][] = []
  const envCli = process.env.SYNMORY_CLI
  if (envCli && envCli.trim()) candidates.push(envCli.trim().split(/\s+/))
  candidates.push(["synmory"])
  candidates.push(["uvx", "--from", REPO_SPEC, "synmory"])
  candidates.push([
    process.platform === "win32" ? "python" : "python3",
    "-m",
    "synmory",
  ])
  for (const argv of candidates) {
    const timeout = argv.includes("uvx") ? UVX_PROBE_TIMEOUT_MS : PROBE_TIMEOUT_MS
    if (await probe([...argv, "--version"], timeout)) {
      return { argv, label: argv.join(" ") }
    }
  }
  return null
}

function runSynmory(
  launcher: Launcher,
  args: string[],
  stdin: string | undefined,
  timeoutMs: number,
): Promise<RunResult> {
  return new Promise((resolve) => {
    let child: ReturnType<typeof spawn>
    try {
      child = spawn(launcher.argv[0], [...launcher.argv.slice(1), ...args], {
        windowsHide: true,
        stdio: ["pipe", "pipe", "pipe"],
      })
    } catch (err) {
      resolve({ ok: false, error: String(err) })
      return
    }
    let stdout = ""
    let stderr = ""
    let settled = false
    const finish = (result: RunResult) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      resolve(result)
    }
    const timer = setTimeout(() => {
      child.kill()
      finish({ ok: false, error: `timed out after ${timeoutMs}ms` })
    }, timeoutMs)
    child.stdout?.on("data", (chunk) => {
      stdout += chunk
    })
    child.stderr?.on("data", (chunk) => {
      stderr += chunk
    })
    child.on("error", (err) => finish({ ok: false, error: err.message }))
    child.on("close", (code) => {
      if (code !== 0) {
        finish({
          ok: false,
          error: stderr.trim().slice(0, 500) || `synmory exited with ${code}`,
        })
        return
      }
      try {
        finish({ ok: true, body: JSON.parse(stdout) })
      } catch {
        finish({ ok: false, error: "synmory returned invalid JSON" })
      }
    })
    if (stdin !== undefined && child.stdin) child.stdin.write(stdin)
    child.stdin?.end()
  })
}

// ---------------------------------------------------------------------------
// message helpers
// ---------------------------------------------------------------------------

function messageText(message: any): string {
  if (typeof message?.text === "string") return message.text
  // Context-hook shape: content is a string or an array of {type, text} blocks.
  const content = message?.content
  if (typeof content === "string") return content
  const blocks = Array.isArray(content) ? content : []
  const text = blocks
    .filter((part: any) => part?.type === "text" && typeof part?.text === "string")
    .map((part: any) => part.text)
    .join("\n")
  if (text) return text
  // Session-message shape: parts is an array of {type, text} parts.
  const parts = Array.isArray(message?.parts) ? message.parts : []
  return parts
    .filter((part: any) => part?.type === "text" && typeof part?.text === "string")
    .map((part: any) => part.text)
    .join("\n")
}

function latestUserText(messages: unknown): string {
  if (!Array.isArray(messages)) return ""
  for (const message of [...messages].reverse() as any[]) {
    const role = message?.info?.role ?? message?.role
    if (role !== "user") continue
    const text = messageText(message)
    if (text) return text
  }
  return ""
}

/** Extract the session id from an OpenCode bus event, whatever shape it has.
 *
 * Verified live: session-scoped events carry `durable.aggregateID`
 * ("ses_..."); message-bearing events may also carry it under `data`.
 */
function eventSessionID(event: any): string | undefined {
  const aggregate = event?.durable?.aggregateID
  if (typeof aggregate === "string" && aggregate.startsWith("ses_")) {
    return aggregate
  }
  const data = event?.data
  const candidates = [
    data?.sessionID,
    data?.info?.sessionID,
    data?.session?.id,
    data?.message?.sessionID,
  ]
  for (const candidate of candidates) {
    if (typeof candidate === "string" && candidate.startsWith("ses_")) {
      return candidate
    }
  }
  return undefined
}

/** Bound the recall query: the first part of a message carries the request. */
function recallQuery(text: string): string {
  const trimmed = text.trim()
  return trimmed.length > 4_000 ? `${trimmed.slice(0, 4_000)} …` : trimmed
}

function messageRole(message: any): string {
  // Context-hook messages carry `role`; ctx.session.context() messages carry
  // the role in `type` (verified live against OpenCode V2).
  return message?.info?.role ?? message?.role ?? message?.type ?? ""
}

function messageId(message: any): string {
  return message?.info?.id ?? message?.id ?? ""
}

/** Build a bounded, most-recent transcript from new session messages. */
function buildTranscript(messages: readonly any[]): string {
  const items: string[] = []
  for (const message of messages) {
    const role = messageRole(message)
    if (role !== "user" && role !== "assistant") continue
    const text = messageText(message).trim()
    if (!text) continue
    const clipped =
      text.length > PER_MESSAGE_MAX_CHARS
        ? `${text.slice(0, PER_MESSAGE_MAX_CHARS)} …[truncated]`
        : text
    items.push(`${role}: ${clipped}`)
  }
  const lines: string[] = []
  let budget = TRANSCRIPT_MAX_CHARS
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const cost = items[index].length + 1
    if (cost > budget) break
    budget -= cost
    lines.unshift(items[index])
  }
  if (lines.length < items.length) {
    lines.unshift("[...earlier messages truncated...]")
  }
  return lines.join("\n")
}

// ---------------------------------------------------------------------------
// flush summarization
// ---------------------------------------------------------------------------

const FLUSH_PROMPT = `You are the memory consolidation step of Synmory, a shared
agent-memory system. From the session transcript below, produce durable memory
candidates. Reply with ONLY a JSON object (no markdown fences, no commentary):

{
  "digest": "2-4 sentence summary of what happened in this window",
  "records": [
    {"record_type": "semantic", "statement": "a durable fact learned"},
    {"record_type": "decision", "statement": "a decision made, with its scope"}
  ]
}

Rules:
- Include only things that will still matter after this session ends.
- At most ${MAX_EXTRACTED_RECORDS} records; usually fewer is better.
- record_type must be exactly "semantic" (a fact/concept) or "decision" (a
  confirmed choice with scope). Never invent other types.
- Each statement is one self-contained sentence, understandable without the
  transcript.
- Skip greetings, filler, and anything the digest already covers.
- If nothing durable happened, return {"digest": "...", "records": []}.`

interface FlushResponse {
  digest: string
  records: Array<{ record_type?: string; statement?: string }>
}

function parseFlushResponse(text: string): FlushResponse | null {
  const candidates: string[] = []
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/)
  if (fenced) candidates.push(fenced[1])
  const firstBrace = text.indexOf("{")
  const lastBrace = text.lastIndexOf("}")
  if (firstBrace >= 0 && lastBrace > firstBrace) {
    candidates.push(text.slice(firstBrace, lastBrace + 1))
  }
  candidates.push(text)
  for (const candidate of candidates) {
    try {
      const parsed = JSON.parse(candidate.trim())
      if (parsed && typeof parsed === "object") {
        return {
          digest: typeof parsed.digest === "string" ? parsed.digest : "",
          records: Array.isArray(parsed.records) ? parsed.records : [],
        }
      }
    } catch {
      // try the next candidate
    }
  }
  return null
}

function buildRetainBatch(
  response: FlushResponse,
  sessionID: string,
  agentId: string,
  transcriptHash: string,
): Array<Record<string, unknown>> {
  const nowIso = new Date().toISOString()
  const batch: Array<Record<string, unknown>> = []
  const digest = response.digest.trim()
  if (digest) {
    batch.push({
      record_type: "episodic",
      payload: { summary: digest, text: digest },
      idempotency_key: `opencode-flush:${sessionID}:${transcriptHash}`,
      session_id: sessionID,
      confidence: 0.6,
      event_time: nowIso,
    })
  }
  for (const record of response.records.slice(0, MAX_EXTRACTED_RECORDS)) {
    const recordType = record?.record_type
    const statement =
      typeof record?.statement === "string" ? record.statement.trim() : ""
    if (!FACT_RECORD_TYPES.has(recordType) || !statement) continue
    batch.push({
      record_type: recordType,
      payload: { statement },
      idempotency_key: `opencode-fact:${createHash("sha256")
        .update(`${agentId}|${statement.toLowerCase()}`)
        .digest("hex")
        .slice(0, 32)}`,
      session_id: sessionID,
      confidence: 0.55,
    })
  }
  return batch
}

// ---------------------------------------------------------------------------
// plugin
// ---------------------------------------------------------------------------

export default Plugin.define({
  id: "synmory-auto-memory",
  async setup(ctx) {
    const options = resolveOptions(ctx.options as AutoMemoryOptions | undefined)
    const launcherPromise = resolveLauncher()
    const dedupeCache = new Map<string, number>()
    let launcherFaultNotified = false
    let retainFaultNotified = false

    const baseArgs = (subcommand: string): string[] => {
      const args = [
        subcommand,
        "--stdin",
        "--agent-id",
        options.agentId,
        "--framework",
        "opencode",
      ]
      if (options.dataDir) args.push("--data-dir", options.dataDir)
      return args
    }

    // --- auto-retrieve: inject relevant memories per user message ---------
    if (options.retrieve) {
      await ctx.session.hook("context", async (event) => {
        const text = latestUserText(event.messages)
        if (!text || text.trim().length < 3) return
        const sessionKey = String((event as any).sessionID ?? "global")
        const queryHash = createHash("sha1").update(text).digest("hex").slice(0, 16)
        const dedupeKey = `${sessionKey}:${queryHash}`
        if (dedupeCache.has(dedupeKey)) return
        dedupeCache.set(dedupeKey, Date.now())
        if (dedupeCache.size > DEDUPE_CACHE_LIMIT) {
          const oldest = [...dedupeCache.entries()].sort((a, b) => a[1] - b[1])
          for (const [key] of oldest.slice(0, dedupeCache.size - DEDUPE_CACHE_LIMIT)) {
            dedupeCache.delete(key)
          }
        }

        const launcher = await launcherPromise
        if (!launcher) {
          if (!launcherFaultNotified) {
            launcherFaultNotified = true
            console.error(
              "[synmory-auto-memory] no usable synmory launcher found " +
                "(tried $SYNMORY_CLI, synmory on PATH, uvx, python -m synmory); " +
                "automatic memory retrieval is inactive.",
            )
          }
          return
        }

        const args = [
          ...baseArgs("recall"),
          "--mode",
          "context",
          "--limit",
          String(options.retrieveLimit),
          "--budget-tokens",
          String(options.budgetTokens),
        ]
        const result = await runSynmory(launcher, args, recallQuery(text), RECALL_TIMEOUT_MS)
        if (!result.ok) {
          if (!launcherFaultNotified) {
            launcherFaultNotified = true
            console.error(
              `[synmory-auto-memory] recall failed: ${result.error}`,
            )
          }
          return
        }
        const context = result.body?.context
        if (typeof context === "string" && context.trim() && Array.isArray(event.system)) {
          event.system.push({ type: "text", text: context })
        }
      })
    }

    // --- auto-retain: summarize active sessions on a timer ----------------
    if (options.retain) {
      const activeSessions = new Map<string, number>()
      const controller = new AbortController()
      void (async () => {
        try {
          for await (const event of ctx.event.subscribe({
            signal: controller.signal,
          })) {
            const sessionID = eventSessionID(event as any)
            if (typeof sessionID === "string") {
              activeSessions.set(sessionID, Date.now())
            }
          }
        } catch (err) {
          console.error(
            "[synmory-auto-memory] event stream ended:",
            err instanceof Error ? err.message : err,
          )
        }
      })()

      const flushSession = async (sessionID: string): Promise<void> => {
        const launcher = await launcherPromise
        if (!launcher) return
        const messages = (await ctx.session.context({ sessionID })) as readonly any[]
        if (messages.length === 0) return
        const state = (await ctx.storage.get(`flush/${sessionID}`)) as
          | { lastId?: string }
          | undefined
        let newMessages: readonly any[] = messages
        if (state?.lastId) {
          const index = messages.findIndex((message) => messageId(message) === state.lastId)
          newMessages =
            index >= 0
              ? messages.slice(index + 1)
              : messages.slice(-TRANSCRIPT_MAX_MESSAGES)
        }
        if (newMessages.length === 0) return
        const transcript = buildTranscript(newMessages)
        const lastMessageId = messageId(messages[messages.length - 1])
        if (!transcript.trim()) {
          // only tool noise in this window: advance the watermark, flush nothing
          await ctx.storage.set(`flush/${sessionID}`, {
            lastId: lastMessageId,
            at: new Date().toISOString(),
          })
          return
        }

        let response: FlushResponse | null = null
        try {
          const generated = await Promise.race([
            ctx.session.generate({
              sessionID,
              prompt: `${FLUSH_PROMPT}\n\n--- SESSION TRANSCRIPT ---\n${transcript}\n--- END TRANSCRIPT ---\n\nReturn only the JSON object.`,
            }),
            new Promise((_, reject) =>
              setTimeout(() => reject(new Error("generate timed out")), 120_000),
            ),
          ])
          response = parseFlushResponse((generated as any)?.text ?? "")
        } catch (err) {
          console.error(
            `[synmory-auto-memory] summarization failed for ${sessionID}:`,
            err instanceof Error ? err.message : err,
          )
        }
        if (!response) {
          // keep the watermark: retry this window on the next tick
          return
        }

        const transcriptHash = createHash("sha256")
          .update(transcript)
          .digest("hex")
          .slice(0, 16)
        const batch = buildRetainBatch(response, sessionID, options.agentId, transcriptHash)
        if (batch.length > 0) {
          const result = await runSynmory(
            launcher,
            baseArgs("retain"),
            JSON.stringify(batch),
            RETAIN_TIMEOUT_MS,
          )
          if (!result.ok) {
            if (!retainFaultNotified) {
              retainFaultNotified = true
              console.error(
                `[synmory-auto-memory] retain failed: ${result.error}; ` +
                  "the flush window will be retried.",
              )
            }
            return
          }
        }
        await ctx.storage.set(`flush/${sessionID}`, {
          lastId: lastMessageId,
          at: new Date().toISOString(),
        })
      }

      const timer = setInterval(() => {
        void (async () => {
          const now = Date.now()
          const windowMs = options.intervalMs * 2
          const candidates = [...activeSessions.entries()]
            .filter(([, seen]) => now - seen <= windowMs)
            .sort((a, b) => a[1] - b[1])
            .slice(0, SESSIONS_PER_TICK)
          for (const [sessionID] of candidates) {
            try {
              await flushSession(sessionID)
            } catch (err) {
              console.error(
                `[synmory-auto-memory] flush failed for ${sessionID}:`,
                err instanceof Error ? err.message : err,
              )
            }
          }
        })()
      }, options.intervalMs)

      return () => {
        controller.abort()
        clearInterval(timer)
      }
    }
  },
})