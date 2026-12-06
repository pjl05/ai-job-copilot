use serde::{Deserialize, Serialize};
use std::path::PathBuf;

/// 是否仅开放平台 API。false 表示同时开放自定义 OpenAI 兼容模型与平台激活码双模式。
pub const PLATFORM_ONLY_MODE: bool = false;

/// 单个快捷键通道的配置:一个快捷键 → 一个模型 → 一段 prompt
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelConfig {
    /// 触发快捷键,例如 "CommandOrControl+Q"
    pub hotkey: String,
    /// 平台代理模式或渠道默认使用的模型名，例如 "deepseek-flash"。
    pub model: String,
    /// prompt 模式:algo(算法题)/ qa(通用题)/ choice(单选/多选题)
    #[serde(default = "default_prompt_kind")]
    pub prompt_kind: PromptKind,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum PromptKind {
    /// 算法题:代码 + 复杂度
    Algo,
    /// 通用题:问答/选择/填空
    Qa,
    /// 选择题:只返回选项字母，交由本地映射为数字并短暂展示
    Choice,
}

fn default_prompt_kind() -> PromptKind {
    PromptKind::Algo
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AlgoConfig {
    #[serde(flatten)]
    pub channel: ChannelConfig,
    /// 算法题默认输出语言,如 "Java" / "Python" / "C++" / "Go" 等
    #[serde(default = "default_algo_language")]
    pub language: String,
    /// 是否将完整答案拆分后逐段复制。
    #[serde(default = "default_algo_segmented")]
    pub segmented: bool,
    /// 完整答案按字符数拆分后逐段复制。
    #[serde(default = "default_chunk_size")]
    pub chunk_size: usize,
    /// 复制下一段答案的全局快捷键。
    #[serde(default = "default_next_chunk_hotkey")]
    pub next_chunk_hotkey: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChoiceDisplayConfig {
    /// 字体大小（逻辑像素）。
    #[serde(default = "default_choice_font_size")]
    pub font_size: u16,
    /// CSS 十六进制字体颜色。
    #[serde(default = "default_choice_color")]
    pub color: String,
    /// 0.05～1.0。
    #[serde(default = "default_choice_opacity")]
    pub opacity: f64,
    /// 显示时长，单位毫秒。
    #[serde(default = "default_choice_duration_ms")]
    pub duration_ms: u64,
    /// 相对右下角的水平偏移；负数向左，正数向右。
    #[serde(default)]
    pub offset_x: i32,
    /// 相对右下角的垂直偏移；负数向上，正数向下。
    #[serde(default = "default_choice_offset_y")]
    pub offset_y: i32,
}

fn default_choice_font_size() -> u16 {
    9
}

fn default_choice_color() -> String {
    "#000000".to_string()
}

fn default_choice_opacity() -> f64 {
    0.58
}

fn default_choice_duration_ms() -> u64 {
    2_000
}

fn default_choice_offset_y() -> i32 {
    2
}

impl Default for ChoiceDisplayConfig {
    fn default() -> Self {
        Self {
            font_size: default_choice_font_size(),
            color: default_choice_color(),
            opacity: default_choice_opacity(),
            duration_ms: default_choice_duration_ms(),
            offset_x: 0,
            offset_y: default_choice_offset_y(),
        }
    }
}

fn default_algo_language() -> String {
    "Java".to_string()
}

fn default_algo_segmented() -> bool {
    true
}

fn default_chunk_size() -> usize {
    500
}

fn default_next_chunk_hotkey() -> String {
    "CommandOrControl+E".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppConfig {
    #[serde(default, alias = "custom_api_key")]
    pub deepseek_api_key: String,
    #[serde(default = "default_base_url")]
    pub base_url: String,
    #[serde(default = "default_custom_model")]
    pub custom_model: String,
    #[serde(default)]
    pub custom_full_url: bool,
    #[serde(default)]
    pub custom_display_name: String,
    #[serde(default = "default_api_mode")]
    pub api_mode: String,
    #[serde(default)]
    pub platform_api_token: String,

    /// 服务端签发的一机一产品许可证；旧配置会自动补默认值。
    #[serde(default)]
    pub license_token: String,
    #[serde(default)]
    pub license_device_id: String,

    /// 算法题通道:默认 Ctrl+Q + deepseek-flash + Java
    #[serde(default = "default_algo_config")]
    pub algo: AlgoConfig,

    /// 通用题通道:默认 Ctrl+W + deepseek-flash
    #[serde(default = "default_qa_channel")]
    pub qa: ChannelConfig,

    /// 选择题通道:默认 Ctrl+R + deepseek-flash
    #[serde(default = "default_choice_channel")]
    pub choice: ChannelConfig,

    /// 选择题答案浮层外观和位置。
    #[serde(default)]
    pub choice_display: ChoiceDisplayConfig,

    /// 通用题是否逐段复制；默认保持原有的一次复制行为。
    #[serde(default)]
    pub qa_segmented: bool,
    #[serde(default = "default_chunk_size")]
    pub qa_chunk_size: usize,
    #[serde(default = "default_qa_next_chunk_hotkey")]
    pub qa_next_chunk_hotkey: String,
}

fn default_qa_next_chunk_hotkey() -> String {
    "CommandOrControl+Shift+E".to_string()
}

fn default_base_url() -> String {
    "https://api.deepseek.com/v1".to_string()
}

fn default_custom_model() -> String {
    "deepseek-chat".to_string()
}

fn default_api_mode() -> String {
    "personal".to_string()
}

fn default_algo_config() -> AlgoConfig {
    AlgoConfig {
        channel: default_algo_channel(),
        language: default_algo_language(),
        segmented: default_algo_segmented(),
        chunk_size: default_chunk_size(),
        next_chunk_hotkey: default_next_chunk_hotkey(),
    }
}

fn default_algo_channel() -> ChannelConfig {
    ChannelConfig {
        hotkey: "CommandOrControl+Q".to_string(),
        model: "deepseek-flash".to_string(),
        prompt_kind: PromptKind::Algo,
    }
}

fn default_qa_channel() -> ChannelConfig {
    ChannelConfig {
        hotkey: "CommandOrControl+W".to_string(),
        model: "deepseek-flash".to_string(),
        prompt_kind: PromptKind::Qa,
    }
}

fn default_choice_channel() -> ChannelConfig {
    ChannelConfig {
        hotkey: "CommandOrControl+R".to_string(),
        model: "deepseek-flash".to_string(),
        prompt_kind: PromptKind::Choice,
    }
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            deepseek_api_key: String::new(),
            base_url: default_base_url(),
            custom_model: default_custom_model(),
            custom_full_url: false,
            custom_display_name: String::new(),
            api_mode: default_api_mode(),
            platform_api_token: String::new(),
            license_token: String::new(),
            license_device_id: String::new(),
            algo: default_algo_config(),
            qa: default_qa_channel(),
            choice: default_choice_channel(),
            choice_display: ChoiceDisplayConfig::default(),
            qa_segmented: false,
            qa_chunk_size: default_chunk_size(),
            qa_next_chunk_hotkey: default_qa_next_chunk_hotkey(),
        }
    }
}

impl AppConfig {
    /// 遍历所有通道
    #[allow(dead_code)]
    pub fn channels(&self) -> Vec<&ChannelConfig> {
        vec![&self.algo.channel, &self.qa, &self.choice]
    }
}

fn config_path() -> PathBuf {
    if let Ok(path) = std::env::var("ALGO_ASSISTANT_CONFIG") {
        if !path.trim().is_empty() {
            return PathBuf::from(path);
        }
    }

    dirs::config_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("AlgoAssistant")
        .join("config.json")
}

/// 读取本地配置。
/// 优先级: 1) 环境变量 DEEPSEEK_API_KEY 2) 本地 config.json 3) 默认值
pub fn load() -> AppConfig {
    let path = config_path();
    let mut cfg = if path.exists() {
        let data = std::fs::read_to_string(&path).unwrap_or_default();
        serde_json::from_str(&data).unwrap_or_default()
    } else {
        AppConfig::default()
    };

    // DeepSeek 已退役 deepseek-chat；旧配置在内存中自动迁移到 Flash。
    migrate_legacy_models(&mut cfg);

    if let Ok(env_key) = std::env::var("DEEPSEEK_API_KEY") {
        if !env_key.trim().is_empty() {
            cfg.deepseek_api_key = env_key.trim().to_string();
        }
    }

    cfg
}

fn migrate_legacy_models(cfg: &mut AppConfig) {
    if cfg.algo.channel.model == "deepseek-chat" {
        cfg.algo.channel.model = "deepseek-flash".to_string();
    }
    if cfg.qa.model == "deepseek-chat" {
        cfg.qa.model = "deepseek-flash".to_string();
    }
    if cfg.choice.model == "deepseek-chat" {
        cfg.choice.model = "deepseek-flash".to_string();
    }
}

pub fn save(cfg: &AppConfig) -> Result<(), String> {
    let path = config_path();
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let json = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    std::fs::write(&path, json).map_err(|e| e.to_string())
}

fn extract_url_host(url: &str) -> Option<String> {
    let trimmed = url.trim();
    let after_scheme = trimmed
        .strip_prefix("http://")
        .or_else(|| trimmed.strip_prefix("https://"))?;
    let authority = after_scheme.split(['/', '?', '#']).next()?;
    if authority.is_empty() || authority.contains(char::is_whitespace) {
        return None;
    }
    let host_port = authority.rsplit('@').next().unwrap_or(authority);
    let host = if let Some(rest) = host_port.strip_prefix('[') {
        rest.split(']').next().unwrap_or("")
    } else {
        host_port.split(':').next().unwrap_or("")
    };
    if host.is_empty() {
        None
    } else {
        Some(host.to_ascii_lowercase())
    }
}

/// 校验地址是否为合法的 http/https URL。
pub fn is_valid_http_url(value: &str) -> bool {
    extract_url_host(value).is_some()
}

/// 当前模式所需的 AI 配置是否完整
pub fn has_api_key(cfg: &AppConfig) -> bool {
    if cfg.api_mode == "platform" {
        !cfg.platform_api_token.trim().is_empty()
    } else {
        !cfg.base_url.trim().is_empty()
            && is_valid_http_url(&cfg.base_url)
            && !cfg.custom_model.trim().is_empty()
            && !cfg.deepseek_api_key.trim().is_empty()
    }
}

pub fn ensure_license_device_id(cfg: &mut AppConfig) -> bool {
    if !cfg.license_device_id.trim().is_empty() {
        return false;
    }
    cfg.license_device_id = uuid::Uuid::new_v4().to_string();
    true
}

#[cfg(test)]
mod tests {
    use super::{has_api_key, is_valid_http_url, migrate_legacy_models, AppConfig};

    #[test]
    fn old_config_receives_delivery_defaults() {
        let json = r#"{
            "deepseek_api_key": "key",
            "base_url": "https://example.com/v1",
            "algo": {
                "hotkey": "CommandOrControl+Q",
                "model": "deepseek-chat",
                "prompt_kind": "algo",
                "language": "Java"
            },
            "qa": {
                "hotkey": "CommandOrControl+W",
                "model": "deepseek-chat",
                "prompt_kind": "qa"
            }
        }"#;

        let mut config: AppConfig = serde_json::from_str(json).expect("old config should load");
        migrate_legacy_models(&mut config);
        assert!(config.algo.segmented);
        assert!(!config.qa_segmented);
        assert_eq!(config.algo.chunk_size, 500);
        assert_eq!(config.qa_chunk_size, 500);
        assert_eq!(config.custom_model, "deepseek-chat");
        assert!(!config.custom_full_url);
        assert_eq!(config.custom_display_name, "");
        assert_eq!(config.algo.channel.model, "deepseek-flash");
        assert_eq!(config.qa.model, "deepseek-flash");
        assert_eq!(config.choice.hotkey, "CommandOrControl+R");
        assert_eq!(config.choice.prompt_kind, super::PromptKind::Choice);
        assert_eq!(config.choice_display.font_size, 9);
        assert_eq!(config.choice_display.duration_ms, 2_000);
    }

    #[test]
    fn supports_custom_api_key_alias_and_requires_cloud_config_fields() {
        let json = r#"{
            "custom_api_key": "sk-alias",
            "base_url": "https://api.openai.com/v1",
            "custom_model": "gpt-4o-mini",
            "api_mode": "personal"
        }"#;
        let mut config: AppConfig = serde_json::from_str(json).expect("config should deserialize");
        assert_eq!(config.deepseek_api_key, "sk-alias");
        assert!(has_api_key(&config));

        config.base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1".to_string();
        config.custom_model = "qwen-plus".to_string();
        assert!(is_valid_http_url(&config.base_url));
        assert!(has_api_key(&config));

        config.base_url = "https://api.moonshot.cn/v1".to_string();
        config.custom_model = "moonshot-v1-8k".to_string();
        assert!(has_api_key(&config));

        config.deepseek_api_key.clear();
        assert!(!has_api_key(&config));

        config.deepseek_api_key = "sk-cloud".to_string();
        config.custom_model.clear();
        assert!(!has_api_key(&config));

        config.custom_model = "deepseek-chat".to_string();
        config.base_url = "ftp://example.com".to_string();
        assert!(!is_valid_http_url(&config.base_url));
        assert!(!has_api_key(&config));
    }

    #[test]
    fn deserializes_custom_full_url_and_display_name_with_defaults() {
        let legacy: AppConfig = serde_json::from_str("{}").expect("empty json should use defaults");
        assert!(!legacy.custom_full_url);
        assert!(legacy.custom_display_name.is_empty());

        let custom_json = r#"{
            "deepseek_api_key": "sk-custom",
            "base_url": "https://gateway.example.com/openai/deployments/gpt4/chat/completions?api-version=2024-02-01",
            "custom_model": "gpt-4o",
            "custom_full_url": true,
            "custom_display_name": "企业网关 GPT-4o",
            "api_mode": "personal"
        }"#;
        let custom: AppConfig =
            serde_json::from_str(custom_json).expect("custom fields should deserialize");
        assert!(custom.custom_full_url);
        assert_eq!(custom.custom_display_name, "企业网关 GPT-4o");
        assert!(has_api_key(&custom));
    }
}
