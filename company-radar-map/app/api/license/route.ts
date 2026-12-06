import { z } from "zod";
import { forwardLicenseRequest, PRODUCT_ID } from "@/lib/license-server";

export const runtime = "edge";

const requestSchema = z.object({
  action: z.enum(["activate", "verify", "api-activate", "api-status"]),
  deviceId: z.string().min(16).max(128),
  code: z.string().min(8).max(80).optional(),
  licenseToken: z.string().min(32).max(256).optional(),
  accessToken: z.string().min(32).max(256).optional(),
});

export async function POST(request: Request) {
  let input: z.infer<typeof requestSchema>;
  try { input = requestSchema.parse(await request.json()); }
  catch { return Response.json({ detail: "激活信息不完整" }, { status: 400 }); }

  if (input.action === "activate" && input.code) {
    return forwardLicenseRequest("/api/v1/activate", {
      product: PRODUCT_ID, code: input.code, device_id: input.deviceId,
    });
  }
  if (input.action === "verify" && input.licenseToken) {
    return forwardLicenseRequest("/api/v1/verify", {
      product: PRODUCT_ID, license_token: input.licenseToken, device_id: input.deviceId,
    });
  }
  if (input.action === "api-activate" && input.code && input.licenseToken) {
    return forwardLicenseRequest("/api/v1/api-access/activate", {
      product: PRODUCT_ID, code: input.code, device_id: input.deviceId, license_token: input.licenseToken,
    });
  }
  if (input.action === "api-status" && input.accessToken) {
    return forwardLicenseRequest("/api/v1/api-access/status", {
      product: PRODUCT_ID, device_id: input.deviceId, access_token: input.accessToken,
    });
  }
  return Response.json({ detail: "当前步骤缺少必要信息" }, { status: 400 });
}
