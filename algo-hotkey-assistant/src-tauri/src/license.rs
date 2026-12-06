use reqwest::Client;
use serde::{Deserialize, Serialize};

use crate::config::AppConfig;

const PRODUCT_ID: &str = "algo-assistant";

pub fn server_url() -> &'static str {
    option_env!("LICENSE_SERVER_URL").unwrap_or("https://license.example.com")
}

#[derive(Serialize)]
struct ActivateRequest<'a> {
    product: &'static str,
    code: &'a str,
    device_id: &'a str,
}

#[derive(Serialize)]
struct VerifyRequest<'a> {
    product: &'static str,
    license_token: &'a str,
    device_id: &'a str,
}

#[derive(Deserialize)]
struct ApiResponse {
    valid: bool,
    license_token: Option<String>,
    access_token: Option<String>,
    #[serde(default)]
    requests_used: usize,
    #[serde(default)]
    request_limit: usize,
    message: String,
}

#[derive(Deserialize)]
struct ApiError {
    detail: Option<String>,
}

#[derive(Serialize)]
struct ApiAccessActivateRequest<'a> {
    product: &'static str,
    code: &'a str,
    device_id: &'a str,
    license_token: &'a str,
}

#[derive(Deserialize)]
struct ApiAccessResponse {
    valid: bool,
    access_token: Option<String>,
    requests_used: usize,
    request_limit: usize,
    message: String,
}

async fn response_error(response: reqwest::Response) -> String {
    let status = response.status();
    response
        .json::<ApiError>()
        .await
        .ok()
        .and_then(|body| body.detail)
        .unwrap_or_else(|| format!("许可证服务器拒绝请求（{}）", status.as_u16()))
}

pub async fn activate(
    client: &Client,
    code: &str,
    device_id: &str,
) -> Result<(String, String, String), String> {
    let response = client
        .post(format!("{}/api/v1/activate", server_url()))
        .timeout(std::time::Duration::from_secs(10))
        .json(&ActivateRequest {
            product: PRODUCT_ID,
            code: code.trim(),
            device_id,
        })
        .send()
        .await
        .map_err(|_| "无法连接许可证服务器，请检查网络后重试".to_string())?;
    if !response.status().is_success() {
        return Err(response_error(response).await);
    }
    let body = response
        .json::<ApiResponse>()
        .await
        .map_err(|_| "许可证服务器返回了无法识别的数据".to_string())?;
    if !body.valid {
        return Err(body.message);
    }
    let license_token = body
        .license_token
        .ok_or_else(|| "服务器未签发许可证".to_string())?;
    let access_token = body
        .access_token
        .ok_or_else(|| "服务器未签发 AI 使用权限".to_string())?;
    let remaining = body.request_limit.saturating_sub(body.requests_used);
    Ok((
        license_token,
        access_token,
        format!("{}，剩余 {} 次", body.message, remaining),
    ))
}

pub async fn verify(client: &Client, cfg: &AppConfig) -> Result<Option<String>, String> {
    if cfg.license_token.trim().is_empty() {
        return Err("尚未激活".to_string());
    }
    let response = client
        .post(format!("{}/api/v1/verify", server_url()))
        .timeout(std::time::Duration::from_secs(10))
        .json(&VerifyRequest {
            product: PRODUCT_ID,
            license_token: &cfg.license_token,
            device_id: &cfg.license_device_id,
        })
        .send()
        .await
        .map_err(|_| "无法连接许可证服务器，请检查网络后重试".to_string())?;
    if !response.status().is_success() {
        return Err(response_error(response).await);
    }
    let body = response
        .json::<ApiResponse>()
        .await
        .map_err(|_| "许可证服务器返回了无法识别的数据".to_string())?;
    if body.valid { Ok(body.access_token) } else { Err(body.message) }
}

pub async fn activate_api_access(
    client: &Client,
    code: &str,
    cfg: &AppConfig,
) -> Result<(String, String), String> {
    let response = client
        .post(format!("{}/api/v1/api-access/activate", server_url()))
        .timeout(std::time::Duration::from_secs(10))
        .json(&ApiAccessActivateRequest {
            product: PRODUCT_ID,
            code: code.trim(),
            device_id: &cfg.license_device_id,
            license_token: &cfg.license_token,
        })
        .send()
        .await
        .map_err(|_| "无法连接许可证服务器，请检查网络后重试".to_string())?;
    if !response.status().is_success() {
        return Err(response_error(response).await);
    }
    let body = response
        .json::<ApiAccessResponse>()
        .await
        .map_err(|_| "许可证服务器返回了无法识别的数据".to_string())?;
    if !body.valid {
        return Err(body.message);
    }
    let token = body
        .access_token
        .ok_or_else(|| "服务器未签发平台 API 访问令牌".to_string())?;
    let remaining = body.request_limit.saturating_sub(body.requests_used);
    Ok((token, format!("{}，剩余 {} 次", body.message, remaining)))
}
