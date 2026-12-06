export const PRODUCT_ID = "company-map";

export function hasLicenseServerConfigured(): boolean {
  return Boolean(process.env.LICENSE_SERVER_URL?.trim());
}

function licenseServerUrl(): string {
  const value = process.env.LICENSE_SERVER_URL?.trim().replace(/\/+$/, "");
  if (!value) throw new Error("许可证服务器尚未配置");
  return value;
}

export async function forwardLicenseRequest(path: string, payload: unknown) {
  if (!hasLicenseServerConfigured()) {
    return Response.json({ detail: "当前部署未启用统一许可证服务器" }, { status: 400 });
  }
  try {
    const upstream = await fetch(`${licenseServerUrl()}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    });
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: { "Content-Type": upstream.headers.get("content-type") || "application/json" },
    });
  } catch {
    return Response.json({ detail: "无法连接许可证服务器，请稍后重试" }, { status: 502 });
  }
}

export async function callPlatformChat(request: Request, body: unknown, signal?: AbortSignal) {
  if (!hasLicenseServerConfigured()) {
    return Response.json({ error: "当前部署未启用统一许可证服务器" }, { status: 400 });
  }
  const accessToken = request.headers.get("x-api-access-token")?.trim();
  const deviceId = request.headers.get("x-device-id")?.trim();
  if (!accessToken || !deviceId) {
    return Response.json({ error: "平台 API 尚未激活" }, { status: 401 });
  }
  try {
    return await fetch(`${licenseServerUrl()}/api/v1/llm/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${accessToken}`,
        "X-Product": PRODUCT_ID,
        "X-Device-ID": deviceId,
      },
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    return Response.json({ error: "无法连接平台 AI 服务" }, { status: 502 });
  }
}
