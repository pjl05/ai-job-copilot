use crate::config::PromptKind;
use serde::{Deserialize, Serialize};

/// 算法题专用 prompt: 只输出最终答案,不要任何解释/前缀/包装
/// `{language}` 会在运行时替换为用户配置的目标语言(默认 Java)
const SYSTEM_PROMPT_ALGO_TEMPLATE: &str = "你是算法题解题助手。用户会给你一道算法题(可能来自 LeetCode、面试、刷题网站等),你需要直接给出最终答案。

【严格要求】
1. 只输出最终答案:可直接运行的代码 + 必要的极简说明
2. 不要输出思考过程、不要输出'让我分析一下'这类废话
3. 不要输出任何 markdown 标题前缀(如两个井号加解答、井号加 Solution)
4. 代码必须用对应语言的标准格式
5. 如果题目没有指定语言,默认用 {language}
6. 如果是 SQL 题,只输出 SQL 语句
7. 如果是数学/逻辑题,直接给答案

【输出格式】
语言: {language}
<空行>
<代码>
<空行>
时间复杂度:O(?)
空间复杂度:O(?)

不要有其他任何前缀文字,直接开始。";

/// 通用题 prompt:问答 / 选择 / 填空 / 简答
const SYSTEM_PROMPT_QA: &str = "你是通用题目解题助手,擅长回答问答题、选择题、填空题、判断题、简答题等。

【严格要求】
1. 直接给出最终答案,不要任何寒暄、不要'让我分析一下'之类的废话
2. 选择题:只输出正确选项的字母和内容(如 \"B. xxx\")
3. 填空题:只输出需要填的内容
4. 问答题/论述题:简洁给出核心答案,必要时附极简要点
5. 不要输出 markdown 标题前缀(如 # 解答、## Answer)
6. 不要输出思考过程

【输出格式】
直接给出答案正文,不要前缀。";

/// 选择题专用 prompt：输出必须足够机械化，便于客户端可靠映射为数字。
const SYSTEM_PROMPT_CHOICE: &str = "你是选择题解题助手。用户可能提供一道选择题，也可能先提供一份资料，再提供多道连续选择题。

【严格要求】
1. 必须逐题判断所有正确选项，不能遗漏资料后的任何一道题
2. 只输出一个 JSON 字符串数组，不要输出代码块、题号、选项内容或任何解释
3. 每道题对应数组中的一个字符串，并严格保持题目顺序
4. 单题单选示例：[\"A\"]
5. 单题多选示例：[\"ACD\"]
6. 五道单选题示例：[\"B\",\"A\",\"C\",\"D\",\"B\"]
7. 每个字符串内按选项顺序输出大写字母，且不要重复字母

你的整个回答必须是合法 JSON 数组。";

fn algo_prompt(language: &str) -> String {
    SYSTEM_PROMPT_ALGO_TEMPLATE.replace("{language}", language)
}

fn system_prompt(kind: PromptKind, algo_language: &str) -> String {
    match kind {
        PromptKind::Algo => algo_prompt(algo_language),
        PromptKind::Qa => SYSTEM_PROMPT_QA.to_string(),
        PromptKind::Choice => SYSTEM_PROMPT_CHOICE.to_string(),
    }
}

#[derive(Serialize)]
struct ChatRequest<'a> {
    model: &'a str,
    messages: Vec<ChatMessage<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    thinking: Option<ThinkingConfig>,
    #[serde(skip_serializing_if = "Option::is_none")]
    reasoning_effort: Option<&'static str>,
    temperature: f32,
    max_tokens: u32,
    stream: bool,
}

#[derive(Serialize)]
struct ThinkingConfig {
    #[serde(rename = "type")]
    mode: &'static str,
}

#[derive(Serialize)]
struct ChatMessage<'a> {
    role: &'a str,
    content: &'a str,
}

#[derive(Deserialize)]
struct ChatResponse {
    choices: Vec<Choice>,
}

#[derive(Deserialize)]
struct Choice {
    message: MessageContent,
    finish_reason: Option<String>,
}

#[derive(Deserialize)]
struct MessageContent {
    content: Option<String>,
    reasoning_content: Option<String>,
}

fn should_disable_thinking(model: &str, is_platform_proxy: bool) -> bool {
    if is_platform_proxy {
        return true;
    }
    let lower = model.to_ascii_lowercase();
    lower.contains("deepseek-flash") || lower.contains("deepseek-reasoner")
}

/// 规范化 OpenAI 兼容接口的 `/chat/completions` 请求地址。
/// - `full_url == true`: 校验 `http://`/`https://` 后直接使用原始完整 URL，不再追加 `/v1` 或 `/chat/completions`。
/// - `full_url == false`: 兼容 `https://api.openai.com`、`https://api.openai.com/v1`、带尾部 `/` 或完整端点。
fn build_chat_completions_url(base_url: &str, full_url: bool) -> Result<String, String> {
    if full_url {
        let trimmed = base_url.trim();
        if !crate::config::is_valid_http_url(trimmed) {
            return Err("请求地址必须以 http:// 或 https:// 开头".to_string());
        }
        return Ok(trimmed.to_string());
    }

    let trimmed = base_url.trim().trim_end_matches('/');
    if !crate::config::is_valid_http_url(trimmed) {
        return Err("请求地址必须以 http:// 或 https:// 开头".to_string());
    }
    if trimmed.ends_with("/chat/completions") {
        return Ok(trimmed.to_string());
    }
    let after_scheme = trimmed
        .split_once("://")
        .map(|(_, rest)| rest)
        .unwrap_or(trimmed);
    if !after_scheme.contains('/') {
        Ok(format!("{trimmed}/v1/chat/completions"))
    } else {
        Ok(format!("{trimmed}/chat/completions"))
    }
}

pub async fn solve(
    client: &reqwest::Client,
    api_key: &str,
    base_url: &str,
    full_url: bool,
    model: &str,
    kind: PromptKind,
    algo_language: &str,
    question: &str,
    proxy_identity: Option<(&str, &str)>,
) -> Result<String, String> {
    let trimmed_key = api_key.trim();
    let is_platform_proxy = proxy_identity.is_some();
    if trimmed_key.is_empty() {
        return Err("未配置 API Key，请先在设置中填写".to_string());
    }
    if question.trim().is_empty() {
        return Err("剪贴板为空".to_string());
    }

    let url = build_chat_completions_url(base_url, full_url)?;
    let prompt = system_prompt(kind, algo_language);
    let (thinking, reasoning_effort) = if should_disable_thinking(model, is_platform_proxy) {
        // 平台代理及特定 DeepSeek 推理/Flash 模型附带非思考开关，通用 OpenAI 兼容接口默认不附带以防 400。
        (Some(ThinkingConfig { mode: "disabled" }), Some("none"))
    } else {
        (None, None)
    };

    let mut request = ChatRequest {
        model,
        messages: vec![
            ChatMessage {
                role: "system",
                content: &prompt,
            },
            ChatMessage {
                role: "user",
                content: question,
            },
        ],
        thinking,
        reasoning_effort,
        temperature: 0.2,
        max_tokens: if kind == PromptKind::Choice { 256 } else { 4096 },
        stream: false,
    };

    for attempt in 0..3 {
        let mut request_builder = client
            .post(&url)
            .header("Authorization", format!("Bearer {}", trimmed_key))
            .header("Content-Type", "application/json");
        if let Some((product, device_id)) = proxy_identity {
            request_builder = request_builder
                .header("X-Product", product)
                .header("X-Device-ID", device_id);
        }
        match request_builder.json(&request).send().await {
            Ok(resp) => {
                let status = resp.status();
                if status.is_success() {
                    let body: ChatResponse = resp
                        .json()
                        .await
                        .map_err(|e| format!("解析响应失败: {}", e))?;
                    if let Some(choice) = body.choices.first() {
                        let content = choice.message.content.as_deref().unwrap_or_default();
                        let answer = strip_think(content);
                        if !answer.trim().is_empty() {
                            return Ok(answer);
                        }

                        // 只记录长度和结束原因，不把题目、答案或推理内容写入日志。
                        eprintln!(
                            "AI 服务返回空答案: attempt={}, max_tokens={}, finish_reason={:?}, content_chars={}, reasoning_chars={}",
                            attempt + 1,
                            request.max_tokens,
                            choice.finish_reason,
                            content.chars().count(),
                            choice
                                .message
                                .reasoning_content
                                .as_deref()
                                .unwrap_or_default()
                                .chars()
                                .count()
                        );
                        if attempt < 2 {
                            // 某些代理可能忽略关闭思考参数。若推理耗尽输出额度，下一次
                            // 将预算翻倍，确保模型仍有空间生成最终 content。
                            request.max_tokens = (request.max_tokens * 2).min(16_384);
                            tokio::time::sleep(std::time::Duration::from_millis(500)).await;
                            continue;
                        }
                        return Err("AI 连续返回空答案，请稍后重试".to_string());
                    }
                    eprintln!(
                        "AI 服务返回空 choices: attempt={}",
                        attempt + 1
                    );
                    if attempt < 2 {
                        request.max_tokens = (request.max_tokens * 2).min(16_384);
                        tokio::time::sleep(std::time::Duration::from_millis(500)).await;
                        continue;
                    }
                    return Err("AI 连续返回空答案，请稍后重试".to_string());
                }
                if status.as_u16() == 401 {
                    return Err("API Key 或访问令牌无效，请检查配置".to_string());
                }
                if status.as_u16() == 429 {
                    if attempt == 2 {
                        return Err("服务器持续繁忙，请稍后重试".to_string());
                    }
                    let wait = std::time::Duration::from_millis(
                        1000 * 2u64.pow(attempt) + 500,
                    );
                    tokio::time::sleep(wait).await;
                    continue;
                }
                let body = resp.text().await.unwrap_or_default();
                return Err(format!("API 错误 ({}): {}", status, body));
            }
            Err(e) => {
                if e.is_timeout() {
                    if attempt == 2 {
                        return Err("请求多次超时，请检查网络后重试".to_string());
                    }
                    let wait = std::time::Duration::from_millis(
                        1000 * 2u64.pow(attempt) + 500,
                    );
                    tokio::time::sleep(wait).await;
                    continue;
                }
                if e.is_connect() {
                    return Err("无法连接 AI 服务，请检查 Base URL 和网络设置".to_string());
                }
                return Err(format!("请求失败: {}", e));
            }
        }
    }

    Err("请求失败，请稍后重试".to_string())
}

/// 防御性去掉模型可能返回的 `<think>...</think>` 思考块。
/// 兼容三种情况:
///   1. 单个 <think>...</think>
///   2. 多个 <think>...</think>
///   3. 未闭合的 <think>...(直接砍掉从开头到结尾的所有内容)
fn strip_think(s: &str) -> String {
    let mut remaining = s.trim();
    let mut output = String::new();

    while let Some(start) = remaining.find("<think>") {
        output.push_str(&remaining[..start]);
        let after_open = &remaining[start + "<think>".len()..];
        let Some(end) = after_open.find("</think>") else {
            return output.trim().to_string();
        };
        remaining = &after_open[end + "</think>".len()..];
    }
    output.push_str(remaining);
    output.trim().to_string()
}

#[cfg(test)]
mod tests {
    use super::{
        build_chat_completions_url, should_disable_thinking, strip_think, ChatRequest,
        ThinkingConfig,
    };

    #[test]
    fn removes_all_think_blocks_without_losing_answer_text() {
        assert_eq!(
            strip_think("before<think>one</think>middle<think>two</think>after"),
            "beforemiddleafter"
        );
    }

    #[test]
    fn drops_an_unclosed_think_tail() {
        assert_eq!(strip_think("answer<think>unfinished"), "answer");
    }

    #[test]
    fn disables_flash_thinking_with_both_compatible_parameters() {
        let request = ChatRequest {
            model: "deepseek-flash",
            messages: Vec::new(),
            thinking: Some(ThinkingConfig { mode: "disabled" }),
            reasoning_effort: Some("none"),
            temperature: 0.2,
            max_tokens: 4096,
            stream: false,
        };
        let json = serde_json::to_value(request).expect("request should serialize");
        assert_eq!(json["thinking"]["type"], "disabled");
        assert_eq!(json["reasoning_effort"], "none");
    }

    #[test]
    fn omits_thinking_parameters_for_generic_openai_compatible_models() {
        let request = ChatRequest {
            model: "gpt-4o-mini",
            messages: Vec::new(),
            thinking: None,
            reasoning_effort: None,
            temperature: 0.2,
            max_tokens: 4096,
            stream: false,
        };
        let json = serde_json::to_value(request).expect("request should serialize");
        assert!(json.get("thinking").is_none());
        assert!(json.get("reasoning_effort").is_none());
        assert!(!should_disable_thinking("gpt-4o-mini", false));
        assert!(!should_disable_thinking("deepseek-chat", false));
        assert!(should_disable_thinking("deepseek-flash", false));
        assert!(should_disable_thinking("deepseek-reasoner", false));
        assert!(should_disable_thinking("gpt-4o-mini", true));
    }

    #[test]
    fn normalizes_base_url_variants() {
        assert_eq!(
            build_chat_completions_url("https://api.openai.com", false).unwrap(),
            "https://api.openai.com/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.openai.com/", false).unwrap(),
            "https://api.openai.com/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.openai.com/v1", false).unwrap(),
            "https://api.openai.com/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.openai.com/v1/", false).unwrap(),
            "https://api.openai.com/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.deepseek.com", false).unwrap(),
            "https://api.deepseek.com/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://dashscope.aliyuncs.com/compatible-mode/v1", false)
                .unwrap(),
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.siliconflow.cn/v1/", false).unwrap(),
            "https://api.siliconflow.cn/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://api.moonshot.cn/v1", false).unwrap(),
            "https://api.moonshot.cn/v1/chat/completions"
        );
        assert_eq!(
            build_chat_completions_url("https://license.example.com/api/v1/llm", false).unwrap(),
            "https://license.example.com/api/v1/llm/chat/completions"
        );
    }

    #[test]
    fn uses_exact_url_when_full_url_is_enabled() {
        assert_eq!(
            build_chat_completions_url("https://api.example.com/custom/endpoint", true).unwrap(),
            "https://api.example.com/custom/endpoint"
        );
        assert_eq!(
            build_chat_completions_url("https://api.example.com", true).unwrap(),
            "https://api.example.com"
        );
        assert_eq!(
            build_chat_completions_url(
                "  https://gateway.example.com/openai/chat?api-version=2024-02-01  ",
                true
            )
            .unwrap(),
            "https://gateway.example.com/openai/chat?api-version=2024-02-01"
        );
        assert_eq!(
            build_chat_completions_url("http://localhost:8080/chat/", true).unwrap(),
            "http://localhost:8080/chat/"
        );
        assert!(build_chat_completions_url("ftp://api.example.com/chat", true).is_err());
        assert!(build_chat_completions_url("not-a-url", true).is_err());
        assert!(build_chat_completions_url("", true).is_err());
    }
}
