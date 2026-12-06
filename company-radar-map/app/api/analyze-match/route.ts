import { z } from "zod";
import { callLlmChat, extractChoiceContent, formatUpstreamError, parseLlmJsonContent } from "@/lib/llm-client";

export const runtime = "edge";

const companySchema = z.object({
  id: z.string().max(120),
  name: z.string().min(1).max(160),
  address: z.string().max(300).default(""),
  type: z.string().max(180).default("公司企业"),
  tel: z.string().max(100).optional(),
});

const profileSchema = z.object({
  major: z.string().min(1).max(160),
  targetDirection: z.string().min(1).max(300),
  resume: z.string().max(12000).default(""),
});

const companyAnalysisSchema = z.object({
  summary: z.string().max(3000),
  industry: z.string().max(300),
  suitableMajors: z.array(z.string()).max(8),
  suitableRoles: z.array(z.string()).max(8),
  highlights: z.array(z.string()).max(5),
  note: z.string().max(2000),
});

const requestSchema = z.object({
  company: companySchema,
  profile: profileSchema,
  companyAnalysis: companyAnalysisSchema,
});

const resultSchema = z.object({
  score: z.number().int().min(0).max(100),
  level: z.enum(["高度匹配", "较为匹配", "一般匹配", "匹配较低"]),
  summary: z.string(),
  strengths: z.array(z.string()).max(6),
  gaps: z.array(z.string()).max(6),
  recommendedRoles: z.array(z.string()).max(6),
  actions: z.array(z.string()).max(6),
  note: z.string(),
});

export async function POST(request: Request) {
  let input: z.infer<typeof requestSchema>;
  try {
    input = requestSchema.parse(await request.json());
  } catch {
    return Response.json({ error: "个人资料或公司信息不完整。" }, { status: 400 });
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const { response, mode } = await callLlmChat(
      request,
      {
        temperature: 0.2,
        max_tokens: 1500,
        requireJson: true,
        messages: [
          {
            role: "system",
            content:
              "你是一名谨慎的求职匹配顾问。根据候选人主动提供的资料与公司分析，评估匹配度，不得虚构候选人经历或公司的确定事实。给出可执行、具体且不过度承诺的建议。只输出JSON，字段必须为 score, level, summary, strengths, gaps, recommendedRoles, actions, note。score为0到100整数；level只能是高度匹配、较为匹配、一般匹配、匹配较低。",
          },
          {
            role: "user",
            content: `公司：${input.company.name}\n公司分析：${JSON.stringify(input.companyAnalysis)}\n\n候选人专业：${input.profile.major}\n期望方向：${input.profile.targetDirection}\n个人简历：${input.profile.resume || "未提供"}\n\n请评估候选人与该公司的匹配度，并给出优势、差距、推荐岗位和下一步行动。`,
          },
        ],
      },
      controller.signal,
    );

    if (!response.ok) {
      const detail = await response.text();
      console.error("LLM match request failed", mode, response.status, detail.slice(0, 300));
      const message = formatUpstreamError(
        response.status,
        detail,
        mode,
        "AI 服务暂时无法完成匹配分析，请稍后再试。",
      );
      return Response.json({ error: message }, { status: response.status });
    }

    const payload = await response.json();
    const content = extractChoiceContent(payload);
    if (!content) throw new Error("empty response");
    return Response.json(resultSchema.parse(parseLlmJsonContent(content)), {
      headers: { "Cache-Control": "private, max-age=3600" },
    });
  } catch (error) {
    console.error("Candidate match error", error);
    return Response.json(
      {
        error:
          error instanceof DOMException && error.name === "AbortError"
            ? "匹配分析请求超时，请重试。"
            : "匹配分析结果格式异常，请重试或更换模型。",
      },
      { status: 502 },
    );
  } finally {
    clearTimeout(timeout);
  }
}
