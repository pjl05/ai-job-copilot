"""Online one-time-code activation for the packaged desktop client."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass

from config import config


PRODUCT_ID = 'face-helper'
DEFAULT_SERVER_URL = 'https://license.example.com'


@dataclass(frozen=True)
class LicenseResult:
    ok: bool
    message: str


def server_url() -> str:
    """The env override is for development; set the default before release builds."""
    return os.environ.get('LICENSE_SERVER_URL', DEFAULT_SERVER_URL).rstrip('/')


def ensure_device_id() -> str:
    device_id = str(config.license.get('device_id', '')).strip()
    if not device_id:
        device_id = str(uuid.uuid4())
        config.license['device_id'] = device_id
        config.save()
    return device_id


def _post(path: str, payload: dict) -> tuple[dict | None, str]:
    body = json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(
        server_url() + path,
        data=body,
        headers={
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            # 避免中间代理返回未正确标记的压缩数据。
            'Accept-Encoding': 'identity',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode('utf-8')), ''
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode('utf-8')).get('detail', '')
        except Exception:
            detail = ''
        return None, detail or f'服务器拒绝请求（{exc.code}）'
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, '无法连接许可证服务器，请检查网络后重试'
    except (ValueError, json.JSONDecodeError):
        return None, '许可证服务器返回了无法识别的数据'


def verify_saved_license() -> LicenseResult:
    token = str(config.license.get('token', '')).strip()
    if not token:
        return LicenseResult(False, '请输入管理员提供的一次性兑换码')
    data, error = _post('/api/v1/verify', {
        'product': PRODUCT_ID,
        'license_token': token,
        'device_id': ensure_device_id(),
    })
    if not data:
        return LicenseResult(False, error)
    if data.get('access_token'):
        config.license['api_access_token'] = data['access_token']
        config.save()
    return LicenseResult(bool(data.get('valid')), data.get('message', '许可证无效'))


def activate(code: str) -> LicenseResult:
    code = code.strip()
    if not code:
        return LicenseResult(False, '请输入兑换码')
    data, error = _post('/api/v1/activate', {
        'product': PRODUCT_ID,
        'code': code,
        'device_id': ensure_device_id(),
    })
    if not data or not data.get('license_token') or not data.get('access_token'):
        return LicenseResult(False, error or '激活失败')
    config.license['token'] = data['license_token']
    config.license['api_access_token'] = data['access_token']
    config._data['api_mode'] = 'platform'
    config.save()
    remaining = int(data.get('request_limit', 0)) - int(data.get('requests_used', 0))
    return LicenseResult(
        True,
        f"{data.get('message', '激活成功')}，剩余 {remaining} 次",
    )


def activate_api_access(code: str) -> LicenseResult:
    code = code.strip()
    if not code:
        return LicenseResult(False, '请输入平台 API 使用码')
    license_token = str(config.license.get('token', '')).strip()
    if not license_token:
        return LicenseResult(False, '请先激活产品许可证')
    data, error = _post('/api/v1/api-access/activate', {
        'product': PRODUCT_ID,
        'code': code,
        'device_id': ensure_device_id(),
        'license_token': license_token,
    })
    if not data or not data.get('access_token'):
        return LicenseResult(False, error or '平台 API 使用权限激活失败')
    config.license['api_access_token'] = data['access_token']
    config.save()
    remaining = int(data.get('request_limit', 0)) - int(data.get('requests_used', 0))
    return LicenseResult(True, f"{data.get('message', '激活成功')}，剩余 {remaining} 次")


def verify_api_access() -> LicenseResult:
    access_token = str(config.license.get('api_access_token', '')).strip()
    if not access_token:
        return LicenseResult(False, '尚未激活平台 API 使用权限')
    data, error = _post('/api/v1/api-access/status', {
        'product': PRODUCT_ID,
        'device_id': ensure_device_id(),
        'access_token': access_token,
    })
    if not data:
        return LicenseResult(False, error)
    remaining = int(data.get('request_limit', 0)) - int(data.get('requests_used', 0))
    return LicenseResult(bool(data.get('valid')), f"平台 API 可用，剩余 {remaining} 次")
