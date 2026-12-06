import { z } from "zod";
import { callLlmChat, extractChoiceContent, formatUpstreamError, parseLlmJsonContent } from "@/lib/llm-client";

export const runtime = "edge";

const requestSchema = z.object({
  id: z.string().max(120),
  name: z.string().min(1).max(160),
  address: z.string().max(300).default(""),
  type: z.string().max(180).default("公司企业"),
  tel: z.string().max(100).optional(),
});

const analysisSchema = z.object({
  summary: z.string(),
  industry: z.string(),
  suitableMajors: z.array(z.string()).max(8),
  suitableRoles: z.array(z.string()).max(8),
  highlights: z.array(z.string()).max(5),
  note: z.string(),
});

export async function POST(request: Request) {
  let company: z.infer<typeof requestSchema>;
  try {
    company = requestSchema.parse(await request.json());
  } catch {
    return Response.json({ error: "公司信息不完整。" }, { status: 400 });
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 25000);
  try {
    const { response, mode } = await callLlmChat(
      request,
      {
        temperature: 0.2,
        max_tokens: 1000,
        requireJson: true,
        messages: [
          {
            role: "system",
            content:
              "你是一名谨慎的中国求职研究顾问。基于公司名称、地点、POI分类和你已有的通用知识，简要分析主营方向以及适合投递的专业和岗位。绝不能把推测写成已核实事实，也不要分析公司规模、企业性质、薪酬待遇、发展潜力或信息可信度。只输出JSON，字段必须为 summary, industry, suitableMajors, suitableRoles, highlights, note；数组元素使用简短中文。",
          },
          {
            role: "user",
            content: `为求职者简要分析这家公司的主营方向、适合专业、可能的岗位方向以及投递前应关注的事项。\n公司：${company.name}\n地址：${company.address}\n高德分类：${company.type}\n电话：${company.tel || "未知"}`,
          },
        ],
      },
      controller.signal,
    );

    if (!response.ok) {
      const detail = await response.text();
      console.error("LLM company request failed", mode, response.status, detail.slice(0, 300));
      const message = formatUpstreamError(
        response.status,
        detail,
        mode,
        "AI 服务暂时无法完成分析，请稍后再试。",
      );
      return Response.json({ error: message }, { status: response.status });
    }

    const payload = await response.json();
    const content = extractChoiceContent(payload);
    if (!content) throw new Error("empty response");
    return Response.json(analysisSchema.parse(parseLlmJsonContent(content)), {
      headers: { "Cache-Control": "private, max-age=3600" },
    });
  } catch (error) {
    console.error("Company analysis error", error);
    return Response.json(
      {
        error:
          error instanceof DOMException && error.name === "AbortError"
            ? "分析请求超时，请重试。"
            : "公司分析结果格式异常，请重试或更换模型。",
      },
      { status: 502 },
    );
  } finally {
    clearTimeout(timeout);
  }
}
