"""Configurable REST client for asynchronous AI video generation APIs."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from app.services.generation_control import raise_if_cancelled


@dataclass
class VideoAPIConfig:
    create_url: str
    api_key: str
    model: str
    provider: str = "generic"
    secret_key: str = ""
    status_url_template: str = ""
    request_template: str = (
        '{"model":"{model}","prompt":"{prompt}","negative_prompt":"{negative_prompt}",'
        '"duration":"{duration}","aspect_ratio":"{aspect_ratio}"}'
    )
    poll_interval: float = 5.0
    timeout: int = 900
    authorization_header: str = "Authorization"
    authorization_prefix: str = "Bearer "
    extra_headers_json: str = "{}"
    task_id_paths: str = "id,task_id,request_id,data.id"
    status_paths: str = "status,state,data.status"
    result_url_paths: str = "url,video_url,output.url,data.url,data.0.url,output.0.url"
    result_base64_paths: str = "b64_json,data.0.b64_json"


@dataclass
class VideoGenerationResult:
    output_path: Path
    task_id: str = ""
    raw_response: Optional[dict[str, Any]] = None


class VideoAPIClient:
    def __init__(
        self,
        config: VideoAPIConfig,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.config = config
        if self.config.provider == "jimeng":
            access_key, secret_key = _normalize_jimeng_credentials(
                self.config.api_key,
                self.config.secret_key,
            )
            self.config.api_key = access_key
            self.config.secret_key = secret_key
        self._opener = opener
        self._sleep = sleep

    def generate(
        self,
        *,
        prompt: str,
        negative_prompt: str,
        duration: int,
        aspect_ratio: str,
        output_path: Path,
        cancel_event: Optional[threading.Event] = None,
        progress: Optional[Callable[[str], None]] = None,
    ) -> VideoGenerationResult:
        self._validate()
        if self.config.provider == "jimeng":
            return self._generate_jimeng(
                prompt=prompt,
                negative_prompt=negative_prompt,
                duration=duration,
                aspect_ratio=aspect_ratio,
                output_path=output_path,
                cancel_event=cancel_event,
                progress=progress,
            )
        raise_if_cancelled(cancel_event)
        body = self._build_request_body(
            prompt=prompt,
            negative_prompt=negative_prompt,
            duration=duration,
            aspect_ratio=aspect_ratio,
        )
        if progress:
            progress("正在向视频生成API提交镜头任务……")
        response_data, content_type, binary = self._request(
            self.config.create_url,
            method="POST",
            body=body,
        )
        if binary is not None and content_type.startswith("video/"):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(binary)
            return VideoGenerationResult(output_path=output_path)

        if not isinstance(response_data, dict):
            raise RuntimeError("视频API没有返回JSON任务信息或视频文件。")
        task_id = str(self._first_path(response_data, self.config.task_id_paths) or "")
        if self._save_result(response_data, output_path):
            return VideoGenerationResult(output_path=output_path, task_id=task_id, raw_response=response_data)
        if not task_id:
            raise RuntimeError(
                "视频API响应中没有找到视频地址或任务ID。请检查返回字段路径配置。"
            )
        if not self.config.status_url_template:
            raise RuntimeError("视频API返回了异步任务ID，但未配置状态查询地址模板。")

        deadline = time.monotonic() + self.config.timeout
        while time.monotonic() < deadline:
            raise_if_cancelled(cancel_event)
            if progress:
                progress(f"视频任务 {task_id} 正在生成，等待API完成……")
            self._sleep(max(0.2, self.config.poll_interval))
            status_url = self.config.status_url_template.format(task_id=task_id)
            status_data, _content_type, _binary = self._request(status_url, method="GET")
            if not isinstance(status_data, dict):
                continue
            if self._save_result(status_data, output_path):
                return VideoGenerationResult(
                    output_path=output_path,
                    task_id=task_id,
                    raw_response=status_data,
                )
            status = str(self._first_path(status_data, self.config.status_paths) or "").lower()
            if status in {"failed", "error", "cancelled", "canceled", "rejected"}:
                detail = self._first_path(status_data, "error,message,data.error")
                raise RuntimeError(f"视频生成任务失败：{detail or status}")
        raise RuntimeError(f"视频生成超时：等待超过 {self.config.timeout} 秒。")

    def _validate(self) -> None:
        if not self.config.create_url.startswith(("http://", "https://")):
            raise RuntimeError("请填写有效的视频API创建地址。")
        if not self.config.api_key:
            if self.config.provider == "jimeng":
                raise RuntimeError("请填写即梦AI的 AccessKeyId。")
            raise RuntimeError("请填写视频生成API Key。")
        if self.config.provider == "jimeng" and not self.config.secret_key:
            raise RuntimeError("请填写即梦AI的 SecretAccessKey。")
        if self.config.provider == "jimeng":
            if not self.config.api_key.startswith("AK"):
                raise RuntimeError(
                    "即梦AI的 AccessKeyId 格式不正确。请从火山引擎控制台的"
                    "“访问控制 > 密钥管理”直接复制新建的 AccessKeyId。"
                )
            if len(self.config.secret_key) < 20:
                raise RuntimeError(
                    "即梦AI的 SecretAccessKey 过短或复制不完整，请重新复制。"
                )
        try:
            headers = json.loads(self.config.extra_headers_json or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"视频API附加请求头不是合法JSON：{exc}") from exc
        if not isinstance(headers, dict):
            raise RuntimeError("视频API附加请求头必须是JSON对象。")

    def _generate_jimeng(
        self,
        *,
        prompt: str,
        negative_prompt: str,
        duration: int,
        aspect_ratio: str,
        output_path: Path,
        cancel_event: Optional[threading.Event],
        progress: Optional[Callable[[str], None]],
    ) -> VideoGenerationResult:
        raise_if_cancelled(cancel_event)
        model = self.config.model.strip() or "jimeng_ti2v_v30_pro"
        frames = 121 if duration <= 5 else 241
        requested_seconds = 5 if frames == 121 else 10
        combined_prompt = prompt.strip()
        if negative_prompt.strip():
            combined_prompt += f"\n避免出现：{negative_prompt.strip()}"
        combined_prompt = combined_prompt[:800]
        body = {
            "req_key": model,
            "prompt": combined_prompt,
            "seed": -1,
            "frames": frames,
            "aspect_ratio": aspect_ratio,
        }
        if progress:
            progress(f"正在向即梦AI提交{requested_seconds}秒视频任务……")
        submit_data = self._jimeng_request("CVSync2AsyncSubmitTask", body)
        self._raise_for_jimeng_error(submit_data, "提交视频任务")
        task_id = str(self._first_path(submit_data, "data.task_id") or "")
        if not task_id:
            raise RuntimeError("即梦AI提交成功但没有返回任务ID。")

        deadline = time.monotonic() + self.config.timeout
        while time.monotonic() < deadline:
            raise_if_cancelled(cancel_event)
            if progress:
                progress(f"即梦AI任务 {task_id} 正在生成……")
            self._sleep(max(0.2, self.config.poll_interval))
            result_data = self._jimeng_request(
                "CVSync2AsyncGetResult",
                {"req_key": model, "task_id": task_id},
            )
            self._raise_for_jimeng_error(result_data, "查询视频任务")
            status = str(self._first_path(result_data, "data.status") or "").lower()
            video_url = self._first_path(result_data, "data.video_url")
            if isinstance(video_url, str) and video_url.startswith(("http://", "https://")):
                self._download_public_video(video_url, output_path)
                return VideoGenerationResult(
                    output_path=output_path,
                    task_id=task_id,
                    raw_response=result_data,
                )
            if status == "done":
                raise RuntimeError("即梦AI任务已结束，但没有返回视频地址。")
            if status in {"not_found", "expired", "failed", "error"}:
                raise RuntimeError(f"即梦AI视频任务失败：{status}")
        raise RuntimeError(f"即梦AI视频生成超时：等待超过 {self.config.timeout} 秒。")

    def _jimeng_request(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        endpoint = self.config.create_url.rstrip("/") or "https://visual.volcengineapi.com"
        parsed = urllib.parse.urlsplit(endpoint)
        query = urllib.parse.urlencode(
            sorted({"Action": action, "Version": "2022-08-31"}.items()),
            quote_via=urllib.parse.quote,
            safe="-_.~",
        )
        url = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path or "/", query, "")
        )
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = _volcengine_sign_headers(
            method="POST",
            url=url,
            body=data,
            access_key=self.config.api_key,
            secret_key=self.config.secret_key,
            region="cn-north-1",
            service="cv",
        )
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with self._opener(request, timeout=min(self.config.timeout, 120)) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise _friendly_jimeng_http_error(exc.code, detail) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接即梦AI：{exc.reason}") from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("即梦AI响应不是合法JSON。") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("即梦AI响应结构无效。")
        return payload

    def _raise_for_jimeng_error(self, data: dict[str, Any], action_name: str) -> None:
        code = data.get("code")
        if str(code) == "10000":
            return
        message = str(data.get("message") or "未知错误")
        request_id = str(data.get("request_id") or "")
        request_hint = f"，request_id={request_id}" if request_id else ""
        raise RuntimeError(f"即梦AI{action_name}失败：{message}（code={code}{request_hint}）")

    def _download_public_video(self, url: str, output_path: Path) -> None:
        request = urllib.request.Request(url, headers={"Accept": "video/*"})
        try:
            with self._opener(request, timeout=min(self.config.timeout, 300)) as response:
                content = response.read()
        except Exception as exc:
            raise RuntimeError(f"下载即梦AI生成视频失败：{exc}") from exc
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(content)

    def _build_request_body(
        self,
        *,
        prompt: str,
        negative_prompt: str,
        duration: int,
        aspect_ratio: str,
    ) -> dict[str, Any]:
        try:
            template = json.loads(self.config.request_template)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"视频API请求模板不是合法JSON：{exc}") from exc
        values = {
            "model": self.config.model,
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
        }
        formatted = self._format_template(template, values)
        if not isinstance(formatted, dict):
            raise RuntimeError("视频API请求模板顶层必须是JSON对象。")
        return formatted

    def _format_template(self, value: Any, values: dict[str, Any]) -> Any:
        if isinstance(value, dict):
            return {key: self._format_template(item, values) for key, item in value.items()}
        if isinstance(value, list):
            return [self._format_template(item, values) for item in value]
        if isinstance(value, str):
            if value in ("{duration}", "{model}", "{prompt}", "{negative_prompt}", "{aspect_ratio}"):
                return values[value[1:-1]]
            result = value
            for key, replacement in values.items():
                result = result.replace("{" + key + "}", str(replacement))
            return result
        return value

    def _request(
        self,
        url: str,
        *,
        method: str,
        body: Optional[dict[str, Any]] = None,
    ) -> tuple[Optional[dict[str, Any]], str, Optional[bytes]]:
        headers = {"Accept": "application/json, video/*"}
        if self.config.authorization_header:
            headers[self.config.authorization_header] = (
                self.config.authorization_prefix + self.config.api_key
            )
        extra_headers = json.loads(self.config.extra_headers_json or "{}")
        headers.update({str(key): str(value) for key, value in extra_headers.items()})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener(request, timeout=min(self.config.timeout, 120)) as response:
                raw = response.read()
                content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"视频API请求失败（HTTP {exc.code}）：{detail[:800]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接视频API：{exc.reason}") from exc
        if content_type.startswith("video/"):
            return None, content_type, raw
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("视频API响应不是合法JSON或视频文件。") from exc
        return payload if isinstance(payload, dict) else None, content_type, None

    def _save_result(self, data: dict[str, Any], output_path: Path) -> bool:
        encoded = self._first_path(data, self.config.result_base64_paths)
        if isinstance(encoded, str) and encoded:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(base64.b64decode(encoded))
            return True
        url = self._first_path(data, self.config.result_url_paths)
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return False
        headers = {"Accept": "video/*"}
        if self.config.authorization_header:
            headers[self.config.authorization_header] = (
                self.config.authorization_prefix + self.config.api_key
            )
        extra_headers = json.loads(self.config.extra_headers_json or "{}")
        headers.update({str(key): str(value) for key, value in extra_headers.items()})
        request = urllib.request.Request(url, headers=headers)
        try:
            with self._opener(request, timeout=min(self.config.timeout, 300)) as response:
                content = response.read()
        except Exception as exc:
            raise RuntimeError(f"下载生成视频失败：{exc}") from exc
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(content)
        return True

    def _first_path(self, data: dict[str, Any], paths: str) -> Any:
        for path in (item.strip() for item in paths.split(",")):
            if not path:
                continue
            value: Any = data
            for part in path.split("."):
                if isinstance(value, list):
                    try:
                        value = value[int(part)]
                    except (ValueError, IndexError):
                        value = None
                        break
                elif isinstance(value, dict):
                    value = value.get(part)
                else:
                    value = None
                    break
            if value not in (None, ""):
                return value
        return None


def _normalize_jimeng_credentials(access_key: str, secret_key: str) -> tuple[str, str]:
    combined = f"{access_key}\n{secret_key}".replace("：", ":")
    access_match = re.search(r"AccessKeyId\s*:\s*([^\s,;]+)", combined, re.IGNORECASE)
    secret_match = re.search(
        r"SecretAccessKey\s*:\s*([^\s,;]+)",
        combined,
        re.IGNORECASE,
    )
    normalized_access = access_match.group(1) if access_match else access_key
    normalized_secret = secret_match.group(1) if secret_match else secret_key
    normalized_access = re.sub(
        r"^\s*(?:AccessKeyId|AccessKey|AK)\s*:\s*",
        "",
        normalized_access.replace("：", ":"),
        flags=re.IGNORECASE,
    )
    normalized_secret = re.sub(
        r"^\s*(?:SecretAccessKey|SecretKey|SK)\s*:\s*",
        "",
        normalized_secret.replace("：", ":"),
        flags=re.IGNORECASE,
    )
    strip_chars = " \t\r\n\"'`"
    normalized_access = re.sub(r"\s+", "", normalized_access.strip(strip_chars))
    normalized_secret = re.sub(r"\s+", "", normalized_secret.strip(strip_chars))
    return normalized_access, normalized_secret


def _friendly_jimeng_http_error(status_code: int, detail: str) -> RuntimeError:
    business_code: Any = None
    message = detail.strip()
    request_id = ""
    try:
        payload = json.loads(detail)
        if isinstance(payload, dict):
            business_code = payload.get("code")
            message = str(payload.get("message") or message)
            request_id = str(payload.get("request_id") or "")
    except json.JSONDecodeError:
        pass
    if status_code in {401, 403} or str(business_code) == "50400":
        request_hint = f"\n请求ID：{request_id}" if request_id else ""
        return RuntimeError(
            "即梦AI拒绝访问（HTTP "
            f"{status_code}，code={business_code or '未知'}）。\n"
            "请依次检查：\n"
            "1. 不要继续使用已在聊天或截图中公开的旧密钥，请在火山引擎访问控制中禁用旧密钥并新建AK/SK；\n"
            "2. AccessKeyId和SecretAccessKey必须来自同一组密钥，不能使用Base64解码后的值；\n"
            "3. 模型req_key必须与实际开通版本一致，例如只开通3.0 720P时不能调用3.0 Pro；\n"
            "4. 当前火山引擎账号已开通对应即梦AI视频生成服务并有可用额度；\n"
            "5. 若使用IAM子用户，请由主账号授予即梦AI/视觉智能相关API调用权限。"
            f"{request_hint}"
        )
    return RuntimeError(
        f"即梦AI请求失败（HTTP {status_code}）：{message[:800]}"
    )


def _volcengine_sign_headers(
    *,
    method: str,
    url: str,
    body: bytes,
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
    now: Optional[datetime] = None,
) -> dict[str, str]:
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    x_date = moment.strftime("%Y%m%dT%H%M%SZ")
    short_date = moment.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    parsed = urllib.parse.urlsplit(url)
    host = parsed.netloc
    canonical_uri = urllib.parse.quote(parsed.path or "/", safe="/-_.~")
    query_items = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    canonical_query = urllib.parse.urlencode(
        sorted(query_items),
        doseq=True,
        quote_via=urllib.parse.quote,
        safe="-_.~",
    )
    signed_headers = "content-type;host;x-content-sha256;x-date"
    canonical_headers = (
        "content-type:application/json\n"
        f"host:{host}\n"
        f"x-content-sha256:{payload_hash}\n"
        f"x-date:{x_date}\n"
    )
    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    credential_scope = f"{short_date}/{region}/{service}/request"
    string_to_sign = "\n".join(
        [
            "HMAC-SHA256",
            x_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    date_key = hmac.new(secret_key.encode("utf-8"), short_date.encode("utf-8"), hashlib.sha256).digest()
    region_key = hmac.new(date_key, region.encode("utf-8"), hashlib.sha256).digest()
    service_key = hmac.new(region_key, service.encode("utf-8"), hashlib.sha256).digest()
    signing_key = hmac.new(service_key, b"request", hashlib.sha256).digest()
    signature = hmac.new(
        signing_key,
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    authorization = (
        f"HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Accept": "application/json",
        "Authorization": authorization,
        "Content-Type": "application/json",
        "Host": host,
        "X-Content-Sha256": payload_hash,
        "X-Date": x_date,
    }
