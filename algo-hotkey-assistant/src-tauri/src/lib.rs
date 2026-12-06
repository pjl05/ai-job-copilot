mod config;
mod deepseek;
mod license;

use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    Arc,
};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, LogicalSize, Manager, PhysicalPosition, Position, Runtime, Size, WebviewUrl,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_clipboard_manager::ClipboardExt;
use tokio::sync::Mutex;

use config::{ChannelConfig, PromptKind};

#[derive(Default)]
struct InFlightState(AtomicBool);

#[derive(Default)]
struct LicenseState(AtomicBool);

#[derive(Default)]
struct OverlayGeneration(AtomicU64);

struct InFlightGuard<'a>(&'a AtomicBool);

impl Drop for InFlightGuard<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}

#[derive(Default)]
struct AnswerQueue {
    chunks: Vec<String>,
    next_index: usize,
}

#[derive(Default)]
struct AnswerQueues {
    algo: AnswerQueue,
    qa: AnswerQueue,
}

impl AnswerQueues {
    fn get_mut(&mut self, kind: PromptKind) -> &mut AnswerQueue {
        match kind {
            PromptKind::Algo => &mut self.algo,
            PromptKind::Qa => &mut self.qa,
            PromptKind::Choice => unreachable!("选择题不使用分段答案队列"),
        }
    }
}

fn delivery_settings(cfg: &config::AppConfig, kind: PromptKind) -> (bool, usize, &str) {
    match kind {
        PromptKind::Algo => (
            cfg.algo.segmented,
            cfg.algo.chunk_size,
            &cfg.algo.next_chunk_hotkey,
        ),
        PromptKind::Qa => (
            cfg.qa_segmented,
            cfg.qa_chunk_size,
            &cfg.qa_next_chunk_hotkey,
        ),
        PromptKind::Choice => unreachable!("选择题不使用剪贴板交付"),
    }
}

fn split_by_chars(answer: &str, chunk_size: usize) -> Vec<String> {
    let chunk_size = chunk_size.clamp(10, 5000);
    let chars: Vec<char> = answer.chars().collect();
    chars
        .chunks(chunk_size)
        .map(|chunk| chunk.iter().collect())
        .collect()
}

fn is_hex_color(value: &str) -> bool {
    value.len() == 7
        && value.starts_with('#')
        && value[1..].chars().all(|character| character.is_ascii_hexdigit())
}

async fn copy_next_chunk<R: Runtime>(app: &AppHandle<R>, kind: PromptKind) {
    let queues = app.state::<Arc<Mutex<AnswerQueues>>>();
    let mut queues_guard = queues.lock().await;
    let queue = queues_guard.get_mut(kind);
    if queue.chunks.is_empty() {
        notify(
            app,
            &format!("暂无{}分段答案", channel_label(kind)),
            "请先使用对应的题目快捷键生成答案",
        );
        return;
    }
    if queue.next_index >= queue.chunks.len() {
        notify(app, "答案已复制完毕", "所有答案分段都已复制");
        return;
    }
    let current = queue.next_index + 1;
    let total = queue.chunks.len();
    let chunk = queue.chunks[queue.next_index].clone();
    if let Err(error) = app.clipboard().write_text(chunk) {
        notify(app, "写入剪贴板失败", &error.to_string());
        return;
    }
    queue.next_index += 1;
    drop(queues_guard);

    notify(
        app,
        &format!("已复制第 {}/{} 段", current, total),
        if current == total {
            "完整答案已全部复制"
        } else {
            "粘贴后再次按下一段快捷键"
        },
    );
}

/// 通道展示用的中文标签
fn channel_label(kind: PromptKind) -> &'static str {
    match kind {
        PromptKind::Algo => "算法题",
        PromptKind::Qa => "通用题",
        PromptKind::Choice => "选择题",
    }
}

fn choice_group_to_digits(group: &str) -> Result<String, String> {
    let normalized = group.trim().to_ascii_uppercase();
    if normalized.is_empty() || !normalized.chars().all(|letter| letter.is_ascii_uppercase()) {
        return Err(format!("AI 返回了无效选项: {group:?}"));
    }
    let mut selected: Vec<char> = normalized.chars().collect();
    selected.sort_unstable();
    selected.dedup();
    if selected.is_empty() {
        return Err("AI 返回了空选项".to_string());
    }

    let mut digits = String::new();
    for letter in selected {
        let index = (letter as u8 - b'A' + 1) as u32;
        digits.push_str(&index.to_string());
    }
    Ok(digits)
}

/// 优先解析选择题专用 prompt 要求的 JSON 数组。数组中的每一项是一道题，
/// 题间用空格显示；单题内的多个选项仍直接拼接。
/// 例如 `["B","AC","D"]` -> `2 13 4`。
fn normalize_choice_answer(answer: &str) -> Result<String, String> {
    let trimmed = answer.trim();
    let json_text = trimmed
        .strip_prefix("```json")
        .or_else(|| trimmed.strip_prefix("```JSON"))
        .unwrap_or(trimmed)
        .strip_suffix("```")
        .unwrap_or(trimmed)
        .trim();

    if let Ok(groups) = serde_json::from_str::<Vec<String>>(json_text) {
        if groups.is_empty() {
            return Err("AI 返回的选择题答案数组为空".to_string());
        }
        return groups
            .iter()
            .map(|group| choice_group_to_digits(group))
            .collect::<Result<Vec<_>, _>>()
            .map(|answers| answers.join(" "));
    }

    // 兼容旧模型偶尔返回的 `A`、`AC` 或“答案：A、C”等格式，
    // 这些非 JSON 格式统一按一道多选题处理。
    let mut legacy_letters = String::new();
    for token in trimmed
        .split(|character: char| !character.is_ascii_alphabetic())
        .filter(|token| !token.is_empty())
    {
        let upper = token.to_ascii_uppercase();
        if upper.len() <= 4 && upper.chars().all(|letter| letter.is_ascii_uppercase()) {
            legacy_letters.push_str(&upper);
        }
    }
    if legacy_letters.is_empty() {
        return Err("AI 未返回可识别的选择题选项数组".to_string());
    }
    choice_group_to_digits(&legacy_letters)
}

fn choice_overlay_size(display: &config::ChoiceDisplayConfig, answer: &str) -> (f64, f64) {
    let font_size = f64::from(display.font_size.clamp(6, 72));
    let character_count = answer.chars().count().clamp(1, 50) as f64;
    (
        (font_size * character_count * 0.75 + 12.0)
            .max(54.0)
            .min(800.0),
        (font_size + 12.0).max(22.0),
    )
}

fn position_choice_overlay<R: Runtime>(
    app: &AppHandle<R>,
    display: &config::ChoiceDisplayConfig,
    answer: &str,
) {
    const EDGE_GAP: f64 = 4.0;

    let Some(window) = app.get_webview_window("choice-answer") else {
        eprintln!("[选择题] 未找到答案浮层窗口 choice-answer");
        return;
    };
    let Ok(Some(monitor)) = app.primary_monitor() else {
        eprintln!("[选择题] 无法获取主显示器，浮层将保留在原位置");
        return;
    };
    let scale = monitor.scale_factor();
    let work_area = monitor.work_area();
    let (width, height) = choice_overlay_size(display, answer);
    if let Err(error) = window.set_size(Size::Logical(LogicalSize::new(width, height))) {
        eprintln!("[选择题] 调整浮层尺寸失败: {error}");
    }
    let x = work_area.position.x
        + work_area.size.width as i32
        - ((width + EDGE_GAP) * scale).round() as i32
        + (f64::from(display.offset_x.clamp(-1000, 1000)) * scale).round() as i32;
    let y = work_area.position.y
        + work_area.size.height as i32
        - ((height + EDGE_GAP) * scale).round() as i32
        + (f64::from(display.offset_y.clamp(-1000, 1000)) * scale).round() as i32;
    match window.set_position(Position::Physical(PhysicalPosition::new(x, y))) {
        Ok(()) => eprintln!(
            "[选择题] 浮层定位完成: x={x}, y={y}, size={width:.0}x{height:.0}, offset=({}, {}), scale={scale:.2}, work_area={}x{}",
            display.offset_x,
            display.offset_y,
            work_area.size.width,
            work_area.size.height
        ),
        Err(error) => eprintln!("[选择题] 浮层定位失败: {error}"),
    }
}

fn create_choice_overlay<R: Runtime>(
    app: &AppHandle<R>,
    display: &config::ChoiceDisplayConfig,
) -> Result<(), tauri::Error> {
    let (width, height) = choice_overlay_size(display, "13");
    let builder = WebviewWindowBuilder::new(
        app,
        "choice-answer",
        WebviewUrl::App("choice.html".into()),
    )
    .title("选择题答案")
    .inner_size(width, height)
    .resizable(false)
    .decorations(false)
    .shadow(false)
    .always_on_top(true)
    .skip_taskbar(true)
    .focusable(false)
    .focused(false)
    .visible(false);
    #[cfg(not(target_os = "macos"))]
    let builder = builder.transparent(true);
    let window = builder.build()?;
    match window.set_ignore_cursor_events(true) {
        Ok(()) => eprintln!("[选择题] 答案浮层创建成功，已启用鼠标穿透"),
        Err(error) => eprintln!("[选择题] 浮层已创建，但启用鼠标穿透失败: {error}"),
    }
    position_choice_overlay(app, display, "13");
    Ok(())
}

async fn flash_choice_answer<R: Runtime>(
    app: &AppHandle<R>,
    answer: &str,
    display: &config::ChoiceDisplayConfig,
) {
    let generation = app
        .state::<OverlayGeneration>()
        .0
        .fetch_add(1, Ordering::AcqRel)
        + 1;
    let Some(window) = app.get_webview_window("choice-answer") else {
        eprintln!("[选择题] 显示失败: 未找到答案浮层窗口");
        return;
    };
    position_choice_overlay(app, display, answer);
    let payload = serde_json::json!({
        "answer": answer,
        "fontSize": display.font_size.clamp(6, 72),
        "color": display.color.as_str(),
        "opacity": display.opacity.clamp(0.05, 1.0),
        "durationMs": display.duration_ms.clamp(250, 30_000),
    });
    let answer_json = match serde_json::to_string(&payload) {
        Ok(json) => json,
        Err(error) => {
            eprintln!("[选择题] 序列化浮层答案失败: {error}");
            return;
        }
    };
    let script = format!(
        "if (typeof window.renderChoice === 'function') {{ window.renderChoice({answer_json}); }} else {{ document.body.textContent = {answer_json}; }}"
    );
    if let Err(error) = window.eval(&script) {
        eprintln!("[选择题] 执行浮层渲染脚本失败: {error}");
        return;
    }
    eprintln!(
        "[选择题] 已直接执行浮层渲染: answer={answer}, font={}px, color={}, opacity={:.2}, duration={}ms",
        display.font_size,
        display.color,
        display.opacity,
        display.duration_ms
    );
    if let Err(error) = window.show() {
        eprintln!("[选择题] 显示浮层失败: {error}");
        return;
    }
    let duration_ms = display.duration_ms.clamp(250, 30_000);
    eprintln!("[选择题] 浮层已显示，将在 {duration_ms}ms 后隐藏");
    tokio::time::sleep(std::time::Duration::from_millis(duration_ms)).await;
    if app.state::<OverlayGeneration>().0.load(Ordering::Acquire) != generation {
        eprintln!("[选择题] 已有更新的浮层内容，跳过本次隐藏");
        return;
    }
    match window.hide() {
        Ok(()) => eprintln!("[选择题] 浮层已隐藏"),
        Err(error) => eprintln!("[选择题] 隐藏浮层失败: {error}"),
    }
}

struct AiRequestTarget<'a> {
    api_key: &'a str,
    base_url: &'a str,
    full_url: bool,
    model: &'a str,
    proxy_identity: Option<(&'static str, &'a str)>,
}

fn resolve_ai_target<'a>(
    cfg: &'a config::AppConfig,
    channel: &'a ChannelConfig,
    platform_base_url: &'a str,
) -> AiRequestTarget<'a> {
    if cfg.api_mode == "platform" {
        AiRequestTarget {
            api_key: &cfg.platform_api_token,
            base_url: platform_base_url,
            full_url: false,
            model: &channel.model,
            proxy_identity: Some(("algo-assistant", cfg.license_device_id.as_str())),
        }
    } else {
        let custom_model = cfg.custom_model.trim();
        let model = if custom_model.is_empty() {
            channel.model.as_str()
        } else {
            custom_model
        };
        AiRequestTarget {
            api_key: &cfg.deepseek_api_key,
            base_url: cfg.base_url.trim(),
            full_url: cfg.custom_full_url,
            model,
            proxy_identity: None,
        }
    }
}

/// 选择题独立通道：读题、求选项、转数字、右下角闪现；不覆盖剪贴板。
async fn handle_choice<R: Runtime>(app: &AppHandle<R>, channel: ChannelConfig) {
    eprintln!("[选择题] 处理流程已启动");
    let cfg = {
        let arc = app.state::<Arc<Mutex<config::AppConfig>>>();
        arc.lock().await.clone()
    };
    let platform_mode = cfg.api_mode == "platform";
    if platform_mode && !app.state::<LicenseState>().0.load(Ordering::Acquire) {
        eprintln!("[选择题] 已中止: 平台模式许可证尚未通过校验");
        show_setup_window(app);
        return;
    }
    if !config::has_api_key(&cfg) {
        eprintln!("[选择题] 已中止: AI 模型配置尚未完成");
        show_setup_window(app);
        return;
    }
    let question = match app.clipboard().read_text() {
        Ok(text) if !text.trim().is_empty() => {
            eprintln!("[选择题] 已读取剪贴板题目: {} 个字符", text.chars().count());
            text
        }
        Ok(_) => {
            eprintln!("[选择题] 已中止: 剪贴板为空");
            return;
        }
        Err(error) => {
            eprintln!("[选择题] 已中止: 读取剪贴板失败: {error}");
            return;
        }
    };

    let in_flight = app.state::<InFlightState>();
    let flag = &in_flight.0;
    if flag.swap(true, Ordering::AcqRel) {
        eprintln!("[选择题] 已中止: 当前已有题目正在处理中");
        return;
    }
    let _in_flight_guard = InFlightGuard(flag);

    let platform_base_url = format!("{}/api/v1/llm", license::server_url());
    let target = resolve_ai_target(&cfg, &channel, &platform_base_url);

    eprintln!(
        "[选择题] 正在请求模型: model={}, mode={}",
        target.model,
        if platform_mode { "platform" } else { "personal" }
    );
    match deepseek::solve(
        app.state::<reqwest::Client>().inner(),
        target.api_key,
        target.base_url,
        target.full_url,
        target.model,
        PromptKind::Choice,
        "",
        &question,
        target.proxy_identity,
    )
    .await
    {
        Ok(answer) => {
            eprintln!("[选择题] 模型原始答案: {:?}", answer);
            match normalize_choice_answer(&answer) {
                Ok(digits) => {
                    eprintln!("[选择题] 数字映射结果: {digits}");
                    flash_choice_answer(app, &digits, &cfg.choice_display).await;
                }
                Err(error) => eprintln!("[选择题] 答案格式错误: {error}"),
            }
        }
        Err(error) => eprintln!("[选择题] 模型请求失败: {error}"),
    }
}

/// 处理快捷键:读剪贴板 → 调 AI → 写回剪贴板
async fn handle_refine<R: Runtime>(app: &AppHandle<R>, channel: ChannelConfig) {
    let cfg = {
        let arc = app.state::<Arc<Mutex<config::AppConfig>>>();
        arc.lock().await.clone()
    };
    let platform_mode = cfg.api_mode == "platform";
    if platform_mode && !app.state::<LicenseState>().0.load(Ordering::Acquire) {
        show_setup_window(app);
        notify(app, "尚未激活", "平台模式需要有效激活码，或切换到自定义模型模式");
        return;
    }

    if !config::has_api_key(&cfg) {
        show_setup_window(app);
        notify(app, "尚未完成配置", "请先配置自定义 AI 模型或激活平台模式");
        return;
    }

    let question = match app.clipboard().read_text() {
        Ok(t) => t,
        Err(e) => {
            notify(app, "读取剪贴板失败", &e.to_string());
            return;
        }
    };

    if question.trim().is_empty() {
        notify(app, "剪贴板为空", "请先复制题目内容再按快捷键");
        return;
    }

    let in_flight = app.state::<InFlightState>();
    let flag = &in_flight.0;
    if flag.swap(true, Ordering::AcqRel) {
        notify(
            app,
            "已有题目正在处理中",
            "请等待当前请求完成，避免答案相互覆盖",
        );
        return;
    }
    let _in_flight_guard = InFlightGuard(flag);

    // 算法题通道需要带上用户配置的语言;其他通道用空字符串(对应 prompt 模板不引用它)
    let algo_language = if channel.prompt_kind == PromptKind::Algo {
        cfg.algo.language.clone()
    } else {
        String::new()
    };

    let label = channel_label(channel.prompt_kind);
    notify(app, &format!("正在解答({})", label), "请稍候...");

    let queues = app.state::<Arc<Mutex<AnswerQueues>>>();
    let mut queues_guard = queues.lock().await;
    let queue = queues_guard.get_mut(channel.prompt_kind);
    queue.chunks.clear();
    queue.next_index = 0;
    drop(queues_guard);

    let platform_base_url = format!("{}/api/v1/llm", license::server_url());
    let target = resolve_ai_target(&cfg, &channel, &platform_base_url);

    let result = deepseek::solve(
        app.state::<reqwest::Client>().inner(),
        target.api_key,
        target.base_url,
        target.full_url,
        target.model,
        channel.prompt_kind,
        &algo_language,
        &question,
        target.proxy_identity,
    )
    .await;

    match result {
        Ok(answer) => {
            let (segmented, chunk_size, next_chunk_hotkey) =
                delivery_settings(&cfg, channel.prompt_kind);
            if segmented {
                let chunks = split_by_chars(&answer, chunk_size);
                let total = chunks.len();
                let Some(first) = chunks.first().cloned() else {
                    notify(app, &format!("{}解答失败", label), "AI 返回为空");
                    return;
                };
                if let Err(e) = app.clipboard().write_text(first) {
                    notify(app, "写入剪贴板失败", &e.to_string());
                    return;
                }
                {
                    let queues = app.state::<Arc<Mutex<AnswerQueues>>>();
                    let mut queues_guard = queues.lock().await;
                    let queue = queues_guard.get_mut(channel.prompt_kind);
                    queue.chunks = chunks;
                    queue.next_index = 1;
                }
                let body = if total > 1 {
                    format!(
                        "第 1/{} 段 · 每段最多 {} 字符 · {} 复制下一段",
                        total, chunk_size, next_chunk_hotkey
                    )
                } else {
                    "完整答案共 1 段".to_string()
                };
                notify(app, &format!("{}答案第 1 段已就绪", label), &body);
                return;
            }

            if let Err(e) = app.clipboard().write_text(answer) {
                notify(app, "写入剪贴板失败", &e.to_string());
                return;
            }
            let lang_hint = if channel.prompt_kind == PromptKind::Algo && !algo_language.is_empty() {
                format!(" · {}", algo_language)
            } else {
                String::new()
            };
            notify(
                app,
                &format!("{} 答案已就绪", label),
                &format!("模型 {}{} · Ctrl+V 粘贴", target.model, lang_hint),
            );
        }
        Err(e) => {
            notify(app, &format!("{} 解答失败", label), &e);
        }
    }
}

/// 不发送操作系统通知，但把状态写入控制台，便于开发环境排查。
fn notify<R: Runtime>(_app: &AppHandle<R>, title: &str, body: &str) {
    eprintln!("[AlgoAssistant] {title}: {body}");
}

fn show_setup_window<R: Runtime>(app: &AppHandle<R>) {
    if let Some(win) = app.get_webview_window("setup") {
        let _ = win.show();
        let _ = win.set_focus();
        return;
    }
    // 窗口未创建过,动态创建
    let _ = WebviewWindowBuilder::new(
        app,
        "setup",
        WebviewUrl::App("setup.html".into()),
    )
    .title("AlgoAssistant - 配置")
    .inner_size(520.0, 820.0)
    .resizable(false)
    .center()
    .build();
}

fn hide_setup_window<R: Runtime>(app: &AppHandle<R>) {
    if let Some(win) = app.get_webview_window("setup") {
        let _ = win.hide();
    }
}

/// 把 "CommandOrControl+Q" / "Ctrl+Shift+A" 等字符串解析为 Shortcut
fn parse_hotkey(hotkey: &str) -> Result<tauri_plugin_global_shortcut::Shortcut, String> {
    use tauri_plugin_global_shortcut::{Code, Modifiers};

    let parts: Vec<&str> = hotkey.split('+').collect();
    if parts.len() < 2 {
        return Err(format!("快捷键格式错误: {}", hotkey));
    }

    let mut modifiers = Modifiers::empty();
    let mut key_code_str = "";
    for p in &parts {
        match p.trim().to_uppercase().as_str() {
            "COMMANDORCONTROL" => {
                #[cfg(target_os = "macos")]
                {
                    modifiers |= Modifiers::META;
                }
                #[cfg(not(target_os = "macos"))]
                {
                    modifiers |= Modifiers::CONTROL;
                }
            }
            "COMMAND" | "CMD" => modifiers |= Modifiers::META,
            "CTRL" | "CONTROL" => {
                modifiers |= Modifiers::CONTROL;
            }
            "SHIFT" => modifiers |= Modifiers::SHIFT,
            "ALT" => modifiers |= Modifiers::ALT,
            "META" | "SUPER" | "WIN" => modifiers |= Modifiers::META,
            _ if key_code_str.is_empty() => key_code_str = p.trim(),
            _ => return Err(format!("快捷键只能包含一个主按键: {}", hotkey)),
        }
    }

    let code = match key_code_str.to_uppercase().as_str() {
        "Q" => Code::KeyQ, "W" => Code::KeyW, "E" => Code::KeyE, "R" => Code::KeyR,
        "T" => Code::KeyT, "Y" => Code::KeyY, "U" => Code::KeyU, "I" => Code::KeyI,
        "O" => Code::KeyO, "P" => Code::KeyP, "A" => Code::KeyA, "S" => Code::KeyS,
        "D" => Code::KeyD, "F" => Code::KeyF, "G" => Code::KeyG, "H" => Code::KeyH,
        "J" => Code::KeyJ, "K" => Code::KeyK, "L" => Code::KeyL, "Z" => Code::KeyZ,
        "X" => Code::KeyX, "C" => Code::KeyC, "V" => Code::KeyV, "B" => Code::KeyB,
        "N" => Code::KeyN, "M" => Code::KeyM,
        "0" => Code::Digit0, "1" => Code::Digit1, "2" => Code::Digit2,
        "3" => Code::Digit3, "4" => Code::Digit4, "5" => Code::Digit5,
        "6" => Code::Digit6, "7" => Code::Digit7, "8" => Code::Digit8,
        "9" => Code::Digit9,
        "F1" => Code::F1, "F2" => Code::F2, "F3" => Code::F3, "F4" => Code::F4,
        "F5" => Code::F5, "F6" => Code::F6, "F7" => Code::F7, "F8" => Code::F8,
        "F9" => Code::F9, "F10" => Code::F10, "F11" => Code::F11, "F12" => Code::F12,
        _ => return Err(format!("不支持的按键: {}", key_code_str)),
    };

    Ok(tauri_plugin_global_shortcut::Shortcut::new(Some(modifiers), code))
}

/// 注册单条通道的快捷键
fn register_channel_hotkey<R: Runtime>(
    app: &AppHandle<R>,
    channel: ChannelConfig,
) -> Result<(), String> {
    use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

    let shortcut = parse_hotkey(&channel.hotkey)?;
    let app_handle = app.clone();
    let channel_clone = channel.clone();

    app.global_shortcut()
        .on_shortcut(shortcut, move |_app, _shortcut, event| {
            if event.state == ShortcutState::Pressed {
                let app_handle = app_handle.clone();
                let channel = channel_clone.clone();
                eprintln!(
                    "[快捷键] 已触发 {} ({})",
                    channel_label(channel.prompt_kind),
                    channel.hotkey
                );
                tauri::async_runtime::spawn(async move {
                    if channel.prompt_kind == PromptKind::Choice {
                        handle_choice(&app_handle, channel).await;
                    } else {
                        handle_refine(&app_handle, channel).await;
                    }
                });
            }
        })
        .map_err(|e| format!("绑定回调失败: {}", e))?;

    app.global_shortcut()
        .register(shortcut)
        .map_err(|_e| format!("注册快捷键 {} 失败", channel.hotkey))?;

    Ok(())
}

fn register_next_chunk_hotkey<R: Runtime>(
    app: &AppHandle<R>,
    hotkey: &str,
    kind: PromptKind,
) -> Result<(), String> {
    use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

    let shortcut = parse_hotkey(hotkey)?;
    let app_handle = app.clone();
    app.global_shortcut()
        .on_shortcut(shortcut, move |_app, _shortcut, event| {
            if event.state == ShortcutState::Pressed {
                let app_handle = app_handle.clone();
                tauri::async_runtime::spawn(async move {
                    copy_next_chunk(&app_handle, kind).await;
                });
            }
        })
        .map_err(|e| format!("绑定下一段快捷键失败: {}", e))?;

    app.global_shortcut()
        .register(shortcut)
        .map_err(|_| format!("注册下一段快捷键 {} 失败", hotkey))?;
    Ok(())
}

#[tauri::command]
async fn save_api_key(api_key: String, app_handle: AppHandle) -> Result<(), String> {
    let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
    let new_key = api_key.trim().to_string();
    {
        let mut guard = arc.lock().await;
        guard.deepseek_api_key = new_key;
        config::save(&guard)?;
    }
    hide_setup_window(&app_handle);
    notify(&app_handle, "配置已保存", "后台运行中，快捷键已启用");
    Ok(())
}

/// 保存完整设置:AI 模式/模型配置 + 算法题语言 + 输出方式 + 选择题浮层
/// - api_key: 留空则不修改现有 Key
/// - base_url: 留空则不修改；非空须为 http:// 或 https:// 地址
/// - custom_model: 留空则不修改；非空则更新并 trim
/// - algo_language: 留空则使用当前值;非空则更新并 trim
#[tauri::command]
async fn save_settings(
    api_key: Option<String>,
    api_mode: Option<String>,
    base_url: Option<String>,
    custom_model: Option<String>,
    custom_full_url: Option<bool>,
    custom_display_name: Option<String>,
    algo_language: Option<String>,
    algo_segmented: Option<bool>,
    algo_chunk_size: Option<usize>,
    qa_segmented: Option<bool>,
    qa_chunk_size: Option<usize>,
    choice_font_size: Option<u16>,
    choice_color: Option<String>,
    choice_opacity: Option<f64>,
    choice_duration_ms: Option<u64>,
    choice_offset_x: Option<i32>,
    choice_offset_y: Option<i32>,
    app_handle: AppHandle,
) -> Result<(), String> {
    let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
    {
        let mut guard = arc.lock().await;
        if let Some(k) = api_key {
            let k = k.trim().to_string();
            if !k.is_empty() {
                guard.deepseek_api_key = k;
            }
        }
        if let Some(mode) = api_mode {
            if mode == "personal" || mode == "platform" {
                guard.api_mode = mode;
            } else {
                return Err("不支持的 AI 调用模式".to_string());
            }
        }
        if let Some(full_url) = custom_full_url {
            guard.custom_full_url = full_url;
        }
        if let Some(url) = base_url {
            let url = if guard.custom_full_url {
                url.trim().to_string()
            } else {
                url.trim().trim_end_matches('/').to_string()
            };
            if !url.is_empty() {
                if !config::is_valid_http_url(&url) {
                    return Err("请求地址必须以 http:// 或 https:// 开头".to_string());
                }
                guard.base_url = url;
            }
        }
        if let Some(model) = custom_model {
            let model = model.trim().to_string();
            if !model.is_empty() {
                guard.custom_model = model;
            }
        }
        if let Some(display_name) = custom_display_name {
            let display_name = display_name.trim().to_string();
            if display_name.chars().count() > 64 {
                return Err("模型展示名称最多 64 个字符".to_string());
            }
            guard.custom_display_name = display_name;
        }
        if let Some(lang) = algo_language {
            let lang = lang.trim().to_string();
            if !lang.is_empty() {
                guard.algo.language = lang;
            }
        }
        if let Some(size) = algo_chunk_size {
            guard.algo.chunk_size = size.clamp(10, 5000);
        }
        if let Some(segmented) = algo_segmented {
            guard.algo.segmented = segmented;
        }
        if let Some(segmented) = qa_segmented {
            guard.qa_segmented = segmented;
        }
        if let Some(size) = qa_chunk_size {
            guard.qa_chunk_size = size.clamp(10, 5000);
        }
        if let Some(size) = choice_font_size {
            guard.choice_display.font_size = size.clamp(6, 72);
        }
        if let Some(color) = choice_color {
            let color = color.trim().to_string();
            if !is_hex_color(&color) {
                return Err("选择题字体颜色必须是 #RRGGBB 格式".to_string());
            }
            guard.choice_display.color = color;
        }
        if let Some(opacity) = choice_opacity {
            if !opacity.is_finite() {
                return Err("选择题透明度无效".to_string());
            }
            guard.choice_display.opacity = opacity.clamp(0.05, 1.0);
        }
        if let Some(duration_ms) = choice_duration_ms {
            guard.choice_display.duration_ms = duration_ms.clamp(250, 30_000);
        }
        if let Some(offset_x) = choice_offset_x {
            guard.choice_display.offset_x = offset_x.clamp(-1000, 1000);
        }
        if let Some(offset_y) = choice_offset_y {
            guard.choice_display.offset_y = offset_y.clamp(-1000, 1000);
        }
        config::save(&guard)?;
    }
    notify(
        &app_handle,
        "配置已保存",
        "后台运行中，快捷键已启用",
    );
    Ok(())
}

/// 不调用模型，使用示例答案即时预览选择题浮层设置。
#[tauri::command]
fn preview_choice_overlay(
    choice_font_size: u16,
    choice_color: String,
    choice_opacity: f64,
    choice_duration_ms: u64,
    choice_offset_x: i32,
    choice_offset_y: i32,
    app_handle: AppHandle,
) -> Result<(), String> {
    let color = choice_color.trim().to_string();
    if !is_hex_color(&color) {
        return Err("选择题字体颜色必须是 #RRGGBB 格式".to_string());
    }
    if !choice_opacity.is_finite() {
        return Err("选择题透明度无效".to_string());
    }

    let display = config::ChoiceDisplayConfig {
        font_size: choice_font_size.clamp(6, 72),
        color,
        opacity: choice_opacity.clamp(0.05, 1.0),
        duration_ms: choice_duration_ms.clamp(250, 30_000),
        offset_x: choice_offset_x.clamp(-1000, 1000),
        offset_y: choice_offset_y.clamp(-1000, 1000),
    };
    tauri::async_runtime::spawn(async move {
        eprintln!("[选择题] 正在显示设置实时预览");
        flash_choice_answer(&app_handle, "13", &display).await;
    });
    Ok(())
}

/// 读取当前配置(setup 窗口初始化时调用)
#[tauri::command]
async fn get_settings(app_handle: AppHandle) -> Result<serde_json::Value, String> {
    let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
    let guard = arc.lock().await;
    let license_active = app_handle.state::<LicenseState>().0.load(Ordering::Acquire);
    Ok(serde_json::json!({
        "has_api_key": config::has_api_key(&guard),
        "has_personal_api_key": !guard.deepseek_api_key.trim().is_empty(),
        "api_mode": guard.api_mode,
        "platform_api_active": !guard.platform_api_token.trim().is_empty(),
        "platform_only_mode": config::PLATFORM_ONLY_MODE,
        "base_url": guard.base_url,
        "custom_model": guard.custom_model,
        "custom_full_url": guard.custom_full_url,
        "custom_display_name": guard.custom_display_name,
        "algo_language": guard.algo.language,
        "algo_segmented": guard.algo.segmented,
        "algo_chunk_size": guard.algo.chunk_size,
        "algo_next_chunk_hotkey": guard.algo.next_chunk_hotkey,
        "algo_hotkey": guard.algo.channel.hotkey,
        "qa_hotkey": guard.qa.hotkey,
        "choice_hotkey": guard.choice.hotkey,
        "choice_font_size": guard.choice_display.font_size,
        "choice_color": guard.choice_display.color,
        "choice_opacity": guard.choice_display.opacity,
        "choice_duration_ms": guard.choice_display.duration_ms,
        "choice_offset_x": guard.choice_display.offset_x,
        "choice_offset_y": guard.choice_display.offset_y,
        "qa_segmented": guard.qa_segmented,
        "qa_chunk_size": guard.qa_chunk_size,
        "qa_next_chunk_hotkey": guard.qa_next_chunk_hotkey,
        "license_active": license_active,
        "license_pending": !guard.license_token.trim().is_empty() && !license_active,
        "license_server": license::server_url(),
    }))
}

#[tauri::command]
async fn activate_license(
    code: String,
    app_handle: AppHandle,
) -> Result<serde_json::Value, String> {
    if code.trim().is_empty() {
        return Err("请输入兑换码".to_string());
    }
    let device_id = {
        let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
        let guard = arc.lock().await;
        guard.license_device_id.clone()
    };
    let (license_token, access_token, _message) = license::activate(
        app_handle.state::<reqwest::Client>().inner(),
        &code,
        &device_id,
    )
    .await?;
    {
        let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
        let mut guard = arc.lock().await;
        guard.license_token = license_token;
        guard.platform_api_token = access_token;
        guard.api_mode = "platform".to_string();
        config::save(&guard)?;
    }
    app_handle.state::<LicenseState>().0.store(true, Ordering::Release);
    Ok(serde_json::json!({
        "valid": true,
        "api_access_active": true,
        "message": "激活成功",
    }))
}

#[tauri::command]
async fn activate_api_access(
    code: String,
    app_handle: AppHandle,
) -> Result<serde_json::Value, String> {
    if code.trim().is_empty() {
        return Err("请输入平台 API 使用码".to_string());
    }
    let cfg = {
        let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
        let guard = arc.lock().await;
        guard.clone()
    };
    let (token, message) = license::activate_api_access(
        app_handle.state::<reqwest::Client>().inner(),
        &code,
        &cfg,
    )
    .await?;
    {
        let arc = app_handle.state::<Arc<Mutex<config::AppConfig>>>();
        let mut guard = arc.lock().await;
        guard.platform_api_token = token;
        guard.api_mode = "platform".to_string();
        config::save(&guard)?;
    }
    Ok(serde_json::json!({"valid": true, "message": message}))
}

fn create_tray<R: Runtime>(
    app: &AppHandle<R>,
    cfg: &config::AppConfig,
) -> Result<(), Box<dyn std::error::Error>> {
    let setup_item = MenuItem::with_id(app, "setup", "设置与模型配置", true, None::<&str>)?;
    let about_item = MenuItem::with_id(app, "about", "关于", true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;

    let menu = Menu::with_items(app, &[&setup_item, &about_item, &quit_item])?;
    let shortcut_summary = format!(
        "{} 算法题 / {} 通用题 / {} 选择题 / {} 算法下一段 / {} 通用下一段",
        cfg.algo.channel.hotkey,
        cfg.qa.hotkey,
        cfg.choice.hotkey,
        cfg.algo.next_chunk_hotkey,
        cfg.qa_next_chunk_hotkey
    );

    let _tray = TrayIconBuilder::new()
        .icon(app.default_window_icon().unwrap().clone())
        .tooltip(format!("AlgoAssistant\n{}", shortcut_summary))
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(move |app, event| match event.id.as_ref() {
            "setup" => show_setup_window(app),
            "about" => notify(
                app,
                "AlgoAssistant v1.0.0",
                &format!("{}\n支持自定义 OpenAI 兼容模型与平台模式", shortcut_summary),
            ),
            "quit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                let app = tray.app_handle();
                if let Some(window) = app.get_webview_window("setup") {
                    if window.is_visible().unwrap_or(false) {
                        let _ = window.hide();
                    } else {
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                } else {
                    show_setup_window(app);
                }
            }
        })
        .build(app)?;

    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut cfg = config::load();
    if config::ensure_license_device_id(&mut cfg) {
        if let Err(error) = config::save(&cfg) {
            eprintln!("保存设备标识失败: {}", error);
        }
    }
    let http_client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(60))
        .build()
        .expect("failed to create HTTP client");

    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .plugin(tauri_plugin_clipboard_manager::init())
        .manage(Arc::new(Mutex::new(cfg.clone())))
        .manage(Arc::new(Mutex::new(AnswerQueues::default())))
        .manage(InFlightState::default())
        .manage(LicenseState::default())
        .manage(OverlayGeneration::default())
        .manage(http_client)
        .invoke_handler(tauri::generate_handler![
            save_api_key,
            save_settings,
            preview_choice_overlay,
            get_settings,
            activate_license,
            activate_api_access
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .setup(move |app| {
            let app_handle = app.handle().clone();
            create_tray(&app_handle, &cfg)?;
            create_choice_overlay(&app_handle, &cfg.choice_display)?;

            // 仅在平台模式或本地已保存许可证令牌时执行在线校验；自定义模型模式无需激活码即可启动。
            if cfg.license_token.trim().is_empty() {
                if cfg.api_mode == "platform" {
                    show_setup_window(&app_handle);
                }
            } else {
                let verify_app = app_handle.clone();
                let verify_cfg = cfg.clone();
                tauri::async_runtime::spawn(async move {
                    let result = license::verify(
                        verify_app.state::<reqwest::Client>().inner(),
                        &verify_cfg,
                    ).await;
                    match result {
                        Ok(access_token) => {
                            if let Some(token) = access_token {
                                let arc = verify_app.state::<Arc<Mutex<config::AppConfig>>>();
                                let mut guard = arc.lock().await;
                                guard.platform_api_token = token;
                                if let Err(error) = config::save(&guard) {
                                    eprintln!("保存 AI 使用权限失败: {}", error);
                                }
                            }
                            verify_app.state::<LicenseState>().0.store(true, Ordering::Release);
                        }
                        Err(message) => {
                            notify(&verify_app, "许可证校验失败", &message);
                            let arc = verify_app.state::<Arc<Mutex<config::AppConfig>>>();
                            let current_mode = arc.lock().await.api_mode.clone();
                            if current_mode == "platform" {
                                show_setup_window(&verify_app);
                            }
                        }
                    }
                });
            }

            // 依次注册三条通道的快捷键(algo / qa / choice)
            let channels = [
                cfg.algo.channel.clone(),
                cfg.qa.clone(),
                cfg.choice.clone(),
            ];
            for ch in channels.iter() {
                let label = match ch.prompt_kind {
                    PromptKind::Algo => "算法题",
                    PromptKind::Qa => "通用题",
                    PromptKind::Choice => "选择题",
                };
                match register_channel_hotkey(&app_handle, ch.clone()) {
                    Ok(()) => eprintln!(
                        "已注册快捷键 [{}] {} -> {}",
                        label, ch.hotkey, ch.model
                    ),
                    Err(e) => eprintln!("注册快捷键 [{}] 失败: {}", label, e),
                }
            }

            match register_next_chunk_hotkey(
                &app_handle,
                &cfg.algo.next_chunk_hotkey,
                PromptKind::Algo,
            ) {
                Ok(()) => eprintln!(
                    "已注册下一段快捷键 {}",
                    cfg.algo.next_chunk_hotkey
                ),
                Err(e) => eprintln!("注册下一段快捷键失败: {}", e),
            }
            match register_next_chunk_hotkey(
                &app_handle,
                &cfg.qa_next_chunk_hotkey,
                PromptKind::Qa,
            ) {
                Ok(()) => eprintln!("已注册通用题下一段快捷键 {}", cfg.qa_next_chunk_hotkey),
                Err(e) => eprintln!("注册通用题下一段快捷键失败: {}", e),
            }

            if (cfg.api_mode == "platform" && cfg.license_token.trim().is_empty())
                || !config::has_api_key(&cfg)
            {
                show_setup_window(&app_handle);
            }

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running AlgoAssistant");
}

#[cfg(test)]
mod tests {
    use super::{normalize_choice_answer, split_by_chars};

    #[test]
    fn splits_utf8_by_characters_and_preserves_the_answer() {
        let answer = "语言: Java\n完整代码🙂abc".repeat(20);
        let chunks = split_by_chars(&answer, 50);
        assert!(chunks.iter().all(|chunk| chunk.chars().count() <= 50));
        assert_eq!(chunks.concat(), answer);
    }

    #[test]
    fn maps_single_and_multiple_choice_letters_to_digits() {
        assert_eq!(normalize_choice_answer(r#"["A"]"#).unwrap(), "1");
        assert_eq!(
            normalize_choice_answer(r#"["B","B","C","B","D"]"#).unwrap(),
            "2 2 3 2 4"
        );
        assert_eq!(normalize_choice_answer(r#"["A","BD"]"#).unwrap(), "1 24");
        assert_eq!(normalize_choice_answer("A").unwrap(), "1");
        assert_eq!(normalize_choice_answer("BD").unwrap(), "24");
        assert_eq!(normalize_choice_answer("答案：C、A").unwrap(), "13");
        assert!(normalize_choice_answer("无法判断").is_err());
    }
}
