import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const BRIDGE_TIMEOUT_MS = 1500;

interface OpenClawEvent {
  type?: string;
  action?: string;
  sessionKey?: string;
  timestamp?: unknown;
  context?: Record<string, unknown>;
}

function resolveBridgePath(): string | null {
  const fromEnv = process.env.AGENT_WORLD_OPENCLAW_BRIDGE;
  if (fromEnv && existsSync(fromEnv)) return fromEnv;

  const repoDir = process.env.AGENT_WORLD_REPO;
  if (repoDir) {
    const repoBridge = join(repoDir, "adapters", "openclaw", "bridge.py");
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

function extractModel(ctx: Record<string, unknown> | undefined): string {
  if (!ctx) return "";
  if (typeof ctx.model === "string") return ctx.model;
  if (ctx.model && typeof ctx.model === "object") {
    const m = ctx.model as Record<string, unknown>;
    if (typeof m.primary === "string") return m.primary;
    if (typeof m.id === "string") return m.id;
  }
  const cfg = ctx.cfg as Record<string, unknown> | undefined;
  const agents = cfg?.agents as Record<string, unknown> | undefined;
  const defaults = agents?.defaults as Record<string, unknown> | undefined;
  const defaultModel = defaults?.model;
  if (typeof defaultModel === "string") return defaultModel;
  if (defaultModel && typeof defaultModel === "object") {
    const primary = (defaultModel as Record<string, unknown>).primary;
    if (typeof primary === "string") return primary;
  }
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
    // Never disturb OpenClaw.
  }
}

export const handler = async (event: OpenClawEvent): Promise<void> => {
  try {
    if (!event || typeof event !== "object") return;
    const type = typeof event.type === "string" ? event.type : "";
    const action = typeof event.action === "string" ? event.action : "";
    if (!type) return;

    const ctx = (event.context && typeof event.context === "object")
      ? event.context
      : undefined;

    const sessionId = String(
      event.sessionKey || ctx?.sessionKey || ctx?.sessionId || "default"
    );
    const cwd = typeof ctx?.workspaceDir === "string"
      ? ctx.workspaceDir
      : (typeof ctx?.cwd === "string" ? ctx.cwd : process.cwd());

    // Metadata-only payload: never read or forward content, body, text, or prompts.
    dispatchToBridge({
      event: action ? `${type}:${action}` : type,
      type,
      action,
      session_id: sessionId,
      cwd,
      model: extractModel(ctx),
      channel_id: typeof ctx?.channelId === "string" ? ctx.channelId : "",
    });
  } catch {
    // Never throw back into OpenClaw.
  }
};

export default handler;
