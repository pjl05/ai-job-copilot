import { hasLicenseServerConfigured } from "@/lib/license-server";
import { hasServerLlmConfigured } from "@/lib/llm-client";

export const dynamic = "force-dynamic";

export async function GET() {
  const key = process.env.AMAP_JS_KEY || "";
  const securityCode = process.env.AMAP_SECURITY_CODE || "";
  return Response.json({
    key,
    securityCode,
    configured: Boolean(key && securityCode),
    hasLicenseServer: hasLicenseServerConfigured(),
    hasServerLlm: hasServerLlmConfigured(),
  });
}
