import { callPlatformChat, hasLicenseServerConfigured } from "@/lib/license-server";

export type LlmMode = "custom" | "server" | "license";

export type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

export type LlmChatPayload = {
  messages: ChatMessage[];
  temperature?: number;
  max_tokens?: number;
  requireJson?: boolean;
  fullUrl?: boolean;
};

export type LlmChatResult = {
  response: Response;
  mode: LlmMode;
  model: string;
};

class LlmConfigError extends Error {
  status: number;
  constructor(message: string, status = 400) {
    super(message);
    this.status = status;
  }
}

export function hasServerLlmConfigured(): boolean {
  return Boolean(process.env.OPENAI_API_KEY?.trim() || process.env.CUSTOM_LLM_API_KEY?.trim());
}

export function normalizeChatCompletionsUrl(rawUrl: string, fullUrl = false): string {
  const value = rawUrl.trim();
  if (!value) {
    throw new LlmConfigError("请填写自定义接口地址（Base URL）。", 400);
  }
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new LlmConfigError("Base URL 格式无效，请输入完整的 http:// 或 https:// 地址。", 400);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new LlmConfigError("Base URL 仅支持 http:// 或 https:// 协议。", 400);
  }
  if (parsed.username || parsed.password) {
    throw new LlmConfigError("Base URL 不能包含用户名或密码。", 400);
  }
  if (fullUrl) {
    return value;
  }
  const normalized = parsed.toString().replace(/\/+$/, "");
  if (normalized.endsWith("/chat/completions")) {
    return normalized;
  }
  return `${normalized}/chat/completions`;
}

export function extractUpstreamErrorMessage(detail: string, fallback: string): string {
  try {
    const parsed = JSON.parse(detail) as {
      detail?: unknown;
      message?: unknown;
      error?: unknown;
    };
    if (typeof parsed.detail === "string" && parsed.detail.trim()) return parsed.detail.trim();
    if (typeof parsed.message === "string" && parsed.message.trim()) return parsed.message.trim();
    if (typeof parsed.error === "string" && parsed.error.trim()) return parsed.error.trim();
    if (parsed.error && typeof parsed.error === "object") {
      const nested = parsed.error as { message?: unknown };
      if (typeof nested.message === "string" && nested.message.trim()) return nested.message.trim();
    }
  } catch {
    const trimmed = detail.trim();
    if (trimmed && trimmed.length <= 240 && !trimmed.startsWith("<")) return trimmed;
  }
  return fallback;
}

export function formatUpstreamError(
  status: number,
  detail: string,
  mode: LlmMode,
  fallback: string,
): string {
  const upstreamMessage = extractUpstreamErrorMessage(detail, "");
  if (mode === "license") {
    return upstreamMessage || fallback;
  }
  if (status === 401 || status === 403) {
    return upstreamMessage
      ? `API Key 无效或无访问权限（${status}）：${upstreamMessage}`
      : `API Key 无效或无访问权限（${status}），请检查自定义模型配置。`;
  }
  if (status === 404) {
    return upstreamMessage
      ? `接口地址或模型不存在（404）：${upstreamMessage}`
      : "接口地址或模型不存在（404），请检查 Base URL 与 Model 名称。";
  }
  if (status === 429) {
    return upstreamMessage
      ? `请求过于频繁或账户额度不足（429）：${upstreamMessage}`
      : "请求过于频繁或账户额度不足（429），请检查 API 额度后重试。";
  }
  return upstreamMessage || fallback;
}

export function parseLlmJsonContent(content: string): unknown {
  let cleaned = content.trim();
  cleaned = cleaned.replace(/<think>[\s\S]*?<\/think>/gi, "").trim();

  const fencedMatch = cleaned.match(/```(?:json)?\s*([\s\S]*?)\s*```/i);
  if (fencedMatch?.[1]) {
    cleaned = fencedMatch[1].trim();
  } else {
    cleaned = cleaned.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/i, "").trim();
  }

  try {
    return JSON.parse(cleaned);
  } catch {
    const start = cleaned.indexOf("{");
    const end = cleaned.lastIndexOf("}");
    if (start !== -1 && end > start) {
      return JSON.parse(cleaned.slice(start, end + 1));
    }
    throw new Error("Invalid JSON content from LLM");
  }
}

export function extractChoiceContent(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const choices = (payload as { choices?: Array<{ message?: { content?: unknown } }> }).choices;
  const rawContent = choices?.[0]?.message?.content;
  if (typeof rawContent === "string") return rawContent;
  if (Array.isArray(rawContent)) {
    return rawContent
      .map((part) => (part && typeof part === "object" && "text" in part ? String((part as { text?: unknown }).text || "") : ""))
      .join("");
  }
  return "";
}

type OpenAICompatConfig = {
  baseUrl: string;
  apiKey: string;
  model: string;
};

function resolveCustomHeaders(request: Request, fullUrlOverride?: boolean): OpenAICompatConfig {
  const baseUrl = request.headers.get("x-llm-base-url")?.trim() || "";
  const apiKey = request.headers.get("x-llm-api-key")?.trim() || "";
  const model = request.headers.get("x-llm-model")?.trim() || "";
  const headerFullUrl = request.headers.get("x-llm-full-url")?.trim().toLowerCase() === "true";
  const fullUrl = typeof fullUrlOverride === "boolean" ? fullUrlOverride : headerFullUrl;
  if (!baseUrl) {
    throw new LlmConfigError("请填写自定义接口地址（Base URL）。", 400);
  }
  if (!apiKey) {
    throw new LlmConfigError("请填写自定义接口密钥（API Key）。", 400);
  }
  if (!model) {
    throw new LlmConfigError("请填写自定义模型名称（Model）。", 400);
  }
  return { baseUrl: normalizeChatCompletionsUrl(baseUrl, fullUrl), apiKey, model };
}

function resolveServerEnvConfig(): OpenAICompatConfig {
  const apiKey = (process.env.OPENAI_API_KEY || process.env.CUSTOM_LLM_API_KEY || "").trim();
  if (!apiKey) {
    throw new LlmConfigError("服务端尚未配置 OPENAI_API_KEY，请在设置中配置自定义模型或激活码。", 401);
  }
  const rawBaseUrl = (
    process.env.OPENAI_BASE_URL ||
    process.env.CUSTOM_LLM_BASE_URL ||
    "https://api.deepseek.com/v1"
  ).trim();
  const model = (
    process.env.OPENAI_MODEL ||
    process.env.CUSTOM_LLM_MODEL ||
    "deepseek-chat"
  ).trim();
  return {
    baseUrl: normalizeChatCompletionsUrl(rawBaseUrl),
    apiKey,
    model,
  };
}

export async function callCustomOrServerChat(
  request: Request,
  payload: LlmChatPayload,
  signal?: AbortSignal,
  forceTarget?: "custom" | "server",
): Promise<LlmChatResult> {
  const hasCustomHeaders = Boolean(
    request.headers.get("x-llm-base-url")?.trim() ||
    request.headers.get("x-llm-model")?.trim() ||
    request.headers.get("x-llm-api-key")?.trim(),
  );

  const useCustom = forceTarget === "custom" || (forceTarget !== "server" && hasCustomHeaders);
  const mode: LlmMode = useCustom ? "custom" : "server";

  let config: OpenAICompatConfig;
  try {
    config = useCustom ? resolveCustomHeaders(request, payload.fullUrl) : resolveServerEnvConfig();
  } catch (error) {
    if (error instanceof LlmConfigError) {
      return {
        response: Response.json({ error: error.message }, { status: error.status }),
        mode,
        model: "",
      };
    }
    throw error;
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
    Authorization: `Bearer ${config.apiKey}`,
  };

  const baseBody = {
    model: config.model,
    temperature: payload.temperature ?? 0.2,
    max_tokens: payload.max_tokens ?? 1000,
    messages: payload.messages,
  };
  const initialBody = payload.requireJson
    ? { ...baseBody, response_format: { type: "json_object" } }
    : baseBody;

  try {
    let response = await fetch(config.baseUrl, {
      method: "POST",
      headers,
      body: JSON.stringify(initialBody),
      cache: "no-store",
      signal,
    });

    if (response.status === 400 && payload.requireJson && !signal?.aborted) {
      await response.text().catch(() => "");
      response = await fetch(config.baseUrl, {
        method: "POST",
        headers,
        body: JSON.stringify(baseBody),
        cache: "no-store",
        signal,
      });
    }

    return { response, mode, model: config.model };
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    return {
      response: Response.json(
        { error: "无法连接到 AI 服务，请检查 Base URL 是否正确以及对应服务是否已启动。" },
        { status: 502 },
      ),
      mode,
      model: config.model,
    };
  }
}

export async function callLlmChat(
  request: Request,
  payload: LlmChatPayload,
  signal?: AbortSignal,
): Promise<LlmChatResult> {
  const modeHeader = request.headers.get("x-llm-mode")?.trim().toLowerCase();
  const hasCustomHeaders = Boolean(
    request.headers.get("x-llm-base-url")?.trim() ||
    request.headers.get("x-llm-model")?.trim() ||
    request.headers.get("x-llm-api-key")?.trim(),
  );

  if (modeHeader && modeHeader !== "custom" && modeHeader !== "server" && modeHeader !== "license") {
    return {
      response: Response.json({ error: "不支持的 AI 请求模式。" }, { status: 400 }),
      mode: "custom",
      model: "",
    };
  }

  if (modeHeader === "custom" || (!modeHeader && hasCustomHeaders)) {
    return callCustomOrServerChat(request, payload, signal, "custom");
  }

  if (modeHeader === "server" || (!modeHeader && hasServerLlmConfigured())) {
    return callCustomOrServerChat(request, payload, signal, "server");
  }

  const hasPlatformHeaders = Boolean(
    request.headers.get("x-api-access-token")?.trim() &&
    request.headers.get("x-device-id")?.trim(),
  );
  if (modeHeader === "license" || (!modeHeader && hasPlatformHeaders && hasLicenseServerConfigured())) {
    const platformBody = {
      model: "deepseek-flash",
      temperature: payload.temperature ?? 0.2,
      max_tokens: payload.max_tokens ?? 1000,
      thinking: { type: "disabled" },
      reasoning_effort: "none",
      ...(payload.requireJson ? { response_format: { type: "json_object" } } : {}),
      messages: payload.messages,
    };
    const response = await callPlatformChat(request, platformBody, signal);
    return { response, mode: "license", model: "deepseek-flash" };
  }

  return {
    response: Response.json(
      { error: "AI 服务尚未配置，请在「AI 设置」中配置自定义模型或输入 CMAP 激活码。" },
      { status: 401 },
    ),
    mode: "custom",
    model: "",
  };
}
