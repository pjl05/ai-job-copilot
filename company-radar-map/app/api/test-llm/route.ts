import { callLlmChat, extractChoiceContent, formatUpstreamError } from "@/lib/llm-client";

export const runtime = "edge";

export async function POST(request: Request) {
  let fullUrl: boolean | undefined;
  try {
    const rawBody = await request.text();
    if (rawBody.trim()) {
      const body = JSON.parse(rawBody) as { fullUrl?: unknown };
      if (typeof body?.fullUrl === "boolean") {
        fullUrl = body.fullUrl;
      }
    }
  } catch {
    // 忽略空请求体或非 JSON 请求体，回退读取 X-LLM-Full-URL 请求头
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  const startedAt = Date.now();
  try {
    const { response, mode, model } = await callLlmChat(
      request,
      {
        temperature: 0,
        max_tokens: 16,
        requireJson: false,
        fullUrl,
        messages: [{ role: "user", content: "请只回复 OK" }],
      },
      controller.signal,
    );

    if (!response.ok) {
      const detail = await response.text();
      const message = formatUpstreamError(
        response.status,
        detail,
        mode,
        "连接测试失败，请检查配置后重试。",
      );
      return Response.json({ ok: false, error: message }, { status: response.status });
    }

    const payload = await response.json();
    const reply = extractChoiceContent(payload).trim();
    if (!reply) {
      return Response.json(
        { ok: false, error: "接口返回内容为空，请确认所选模型支持对话补全接口。" },
        { status: 502 },
      );
    }

    return Response.json({
      ok: true,
      mode,
      model,
      latencyMs: Date.now() - startedAt,
      reply: reply.slice(0, 80),
    });
  } catch (error) {
    return Response.json(
      {
        ok: false,
        error:
          error instanceof DOMException && error.name === "AbortError"
            ? "连接测试超时（15 秒），请检查网络或服务状态。"
            : "测试响应解析失败，请确认接口符合 OpenAI 协议。",
      },
      { status: 502 },
    );
  } finally {
    clearTimeout(timeout);
  }
}
