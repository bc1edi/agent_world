import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const BRIDGE_TIMEOUT_MS = 1500;
const MAX_CACHED_CALLS = 200;
const MAX_CACHED_MODELS = 50;

interface SafeToolArgs {
  filePath?: string;
  file_path?: string;
  path?: string;
  notebook_path?: string;
  command?: string;
  subagent_type?: string;
}

const callArgsCache = new Map<string, SafeToolArgs>();
const sessionModelCache = new Map<string, string>();

function resolveBridgePath(): string | null {
  const fromEnv = process.env.AGENT_WORLD_OPENCODE_BRIDGE;
  if (fromEnv && existsSync(fromEnv)) return fromEnv;

  const repoDir = process.env.AGENT_WORLD_REPO;
  if (repoDir) {
    const repoBridge = join(repoDir, "adapters", "opencode", "bridge.py");
    if (existsSync(repoBridge)) return repoBridge;
  }

  try {
    const here = dirname(fileURLToPath(import.meta.url));
    const localBridge = resolve(here, "bridge.py");
    if (existsSync(localBridge)) return localBridge;
  } catch {
    // Ignore resolution failures.
  }

  return null;
}

function pickSafeArgs(rawArgs: unknown): SafeToolArgs {
  if (!rawArgs || typeof rawArgs !== "object") return {};
  const args = rawArgs as Record<string, unknown>;
  const safe: SafeToolArgs = {};
  for (const key of ["filePath", "file_path", "path", "notebook_path", "command", "subagent_type"] as const) {
    const value = args[key];
    if (typeof value === "string" && value.trim()) {
      safe[key] = value;
    }
  }
  return safe;
}

function rememberCallArgs(callID: string | undefined, args: SafeToolArgs): void {
  if (!callID) return;
  if (callArgsCache.size >= MAX_CACHED_CALLS) {
    const oldest = callArgsCache.keys().next().value;
    if (oldest !== undefined) callArgsCache.delete(oldest);
  }
  callArgsCache.set(callID, args);
}

function rememberModel(sessionID: string | undefined, model: string): void {
  if (!sessionID || !model) return;
  if (sessionModelCache.size >= MAX_CACHED_MODELS) {
    const oldest = sessionModelCache.keys().next().value;
    if (oldest !== undefined) sessionModelCache.delete(oldest);
  }
  sessionModelCache.set(sessionID, model);
}

function extractModelFromRecord(record: unknown): string {
  if (!record || typeof record !== "object") return "";
  const rec = record as Record<string, unknown>;
  if (typeof rec.model === "string" && rec.model) return rec.model;
  if (rec.model && typeof rec.model === "object") {
    const m = rec.model as Record<string, unknown>;
    const provider = typeof m.providerID === "string" ? m.providerID : "";
    const modelID = typeof m.modelID === "string" ? m.modelID : "";
    if (modelID) return provider ? `${provider}/${modelID}` : modelID;
  }
  const provider = typeof rec.providerID === "string" ? rec.providerID : "";
  const modelID = typeof rec.modelID === "string" ? rec.modelID : "";
  if (modelID) return provider ? `${provider}/${modelID}` : modelID;
  return "";
}

function dispatchToBridge(payload: Record<string, unknown>): void {
  try {
    const bridgePath = resolveBridgePath();
    if (!bridgePath) return;

    const pythonBin = process.env.AGENT_WORLD_PYTHON || "python3";
    const child = spawn(pythonBin, [bridgePath], {
      stdio: ["pipe", "ignore", "ignore"],
      detached: true,
    });

    const timer = setTimeout(() => {
      try {
        child.kill();
      } catch {
        // Ignore kill failures.
      }
    }, BRIDGE_TIMEOUT_MS);
    if (typeof timer.unref === "function") timer.unref();

    child.on("error", () => {
      clearTimeout(timer);
    });
    child.on("exit", () => {
      clearTimeout(timer);
    });

    if (child.stdin) {
      child.stdin.on("error", () => {});
      child.stdin.end(JSON.stringify(payload));
    }
    child.unref();
  } catch {
    // Never throw back into OpenCode.
  }
}

export const AgentWorldPlugin = async (ctx: { directory?: string; worktree?: string } = {}) => {
  const defaultCwd = ctx?.worktree || ctx?.directory || process.cwd();

  return {
    "tool.execute.before": async (
      input: { tool?: string; sessionID?: string; callID?: string },
      output: { args?: unknown }
    ) => {
      try {
        const sessionID = input?.sessionID || "default";
        const safeArgs = pickSafeArgs(output?.args);
        rememberCallArgs(input?.callID, safeArgs);

        dispatchToBridge({
          hook: "tool.execute.before",
          sessionID,
          callID: input?.callID || "",
          cwd: defaultCwd,
          tool: input?.tool || "",
          args: safeArgs,
          model: sessionModelCache.get(sessionID) || "",
        });
      } catch {
        // Never disturb OpenCode.
      }
    },

    "tool.execute.after": async (
      input: { tool?: string; sessionID?: string; callID?: string; args?: unknown },
      output: { metadata?: { exit?: number; exitCode?: number; error?: unknown } }
    ) => {
      try {
        const sessionID = input?.sessionID || "default";
        const cached = input?.callID ? callArgsCache.get(input.callID) : undefined;
        if (input?.callID) callArgsCache.delete(input.callID);
        const safeArgs = Object.keys(pickSafeArgs(input?.args)).length > 0
          ? pickSafeArgs(input?.args)
          : (cached || {});

        const meta = output?.metadata;
        const exitCode = typeof meta?.exitCode === "number"
          ? meta.exitCode
          : (typeof meta?.exit === "number" ? meta.exit : undefined);

        dispatchToBridge({
          hook: "tool.execute.after",
          sessionID,
          callID: input?.callID || "",
          cwd: defaultCwd,
          tool: input?.tool || "",
          args: safeArgs,
          exit_code: exitCode,
          error: Boolean(meta?.error),
          model: sessionModelCache.get(sessionID) || "",
        });
      } catch {
        // Never disturb OpenCode.
      }
    },

    event: async ({ event }: { event?: { type?: string; properties?: Record<string, unknown> } }) => {
      try {
        const type = event?.type;
        if (!type) return;
        const props = (event?.properties && typeof event.properties === "object")
          ? event.properties
          : {};

        const info = (props.info && typeof props.info === "object")
          ? (props.info as Record<string, unknown>)
          : undefined;
        const sessionID = String(
          props.sessionID || info?.sessionID || info?.id || "default"
        );
        const detectedModel = extractModelFromRecord(props) || extractModelFromRecord(info);
        if (detectedModel) rememberModel(sessionID, detectedModel);

        if (
          type !== "session.created" &&
          type !== "session.idle" &&
          type !== "session.error" &&
          type !== "session.deleted" &&
          type !== "permission.asked" &&
          type !== "permission.updated" &&
          type !== "permission.replied"
        ) {
          return;
        }

        const cwd = typeof info?.directory === "string"
          ? info.directory
          : (typeof props.directory === "string" ? props.directory : defaultCwd);

        dispatchToBridge({
          hook: type,
          sessionID,
          cwd,
          model: sessionModelCache.get(sessionID) || detectedModel || "",
        });
      } catch {
        // Never disturb OpenCode.
      }
    },
  };
};

export default AgentWorldPlugin;
