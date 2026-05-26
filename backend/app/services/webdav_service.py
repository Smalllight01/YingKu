import base64
import asyncio
from datetime import datetime, timedelta
import httpx
from urllib.parse import unquote, urlparse, urlunparse
from app.config import settings
from app.models.settings import WebDAVConfig


def encrypt_password(password: str) -> str:
    return base64.b64encode(password.encode("utf-8")).decode("utf-8")


def decrypt_password(encrypted: str) -> str:
    return base64.b64decode(encrypted.encode("utf-8")).decode("utf-8")


_ALIST_TOKEN_CACHE: dict[tuple[str, str], tuple[str, datetime]] = {}


async def _get_alist_token(base: str, username: str, password: str | None) -> str | None:
    key = (base, username)
    cached = _ALIST_TOKEN_CACHE.get(key)
    if cached and cached[1] > datetime.utcnow():
        return cached[0]

    async with httpx.AsyncClient(verify=settings.WEBDAV_VERIFY_SSL, timeout=15.0) as client:
        login_resp = await client.post(
            f"{base}/api/auth/login",
            json={"username": username, "password": password}
        )
    if login_resp.status_code != 200:
        return None
    login_data = login_resp.json()
    if login_data.get("code") != 200:
        return None
    token = login_data["data"]["token"]
    _ALIST_TOKEN_CACHE[key] = (token, datetime.utcnow() + timedelta(minutes=30))
    return token


def _parse_propfind_response(xml_text: str, self_path: str = "") -> list[dict]:
    from xml.etree import ElementTree as ET
    root = ET.fromstring(xml_text)
    ns = {"d": "DAV:"}
    files = []
    for response in root.findall("d:response", ns):
        href = response.find("d:href", ns)
        propstat = response.find("d:propstat/d:prop", ns)
        if href is None or href.text is None:
            continue
        raw_path = unquote(href.text)
        if not raw_path:
            continue
        is_dir = False
        size = 0
        if propstat is not None:
            res_type = propstat.find("d:resourcetype/d:collection", ns)
            is_dir = res_type is not None
            content_len = propstat.find("d:getcontentlength", ns)
            if content_len is not None and content_len.text:
                size = int(content_len.text)
        sp = self_path.rstrip("/")
        rp = raw_path.rstrip("/")
        if not sp or rp == sp:
            continue
        name = rp.rsplit("/", 1)[-1] if rp else raw_path
        if not name:
            continue
        files.append({"name": name, "path": raw_path, "is_dir": is_dir, "size": size})
    return files


def _make_webdav_client(username: str | None, password: str | None, timeout: float = 30.0) -> httpx.AsyncClient:
    from httpx import BasicAuth
    auth = BasicAuth(username, password) if username and password else None
    return httpx.AsyncClient(auth=auth, timeout=timeout, verify=settings.WEBDAV_VERIFY_SSL)


def _resolve_url(config_url: str, remote_path: str = "", path_prefix: str = "") -> str:
    if not remote_path or remote_path == "/":
        if path_prefix:
            return config_url.rstrip("/") + path_prefix
        return config_url.rstrip("/")
    parsed = urlparse(config_url)
    return urlunparse((parsed.scheme, parsed.netloc, remote_path, "", "", ""))


async def test_connection(url: str, username: str = None, password: str = None) -> tuple[bool, str]:
    try:
        async with _make_webdav_client(username, password, 15.0) as client:
            resp = await client.request(
                "PROPFIND", url,
                headers={"Depth": "1"}
            )
            if resp.status_code < 400:
                return True, f"连接成功 (HTTP {resp.status_code})"
            elif resp.status_code == 401:
                return False, "认证失败：用户名或密码错误"
            elif resp.status_code == 403:
                return False, "权限不足：禁止访问"
            elif resp.status_code == 404:
                return False, "路径不存在：请确认 URL 以 /dav/ 结尾"
            elif resp.status_code == 405:
                return False, "服务器不支持 PROPFIND 方法，可能不是 WebDAV 服务"
            else:
                return False, f"服务器返回 HTTP {resp.status_code}"
    except httpx.ConnectError:
        return False, "无法连接到服务器：请检查域名和端口是否正确"
    except httpx.ConnectTimeout:
        return False, "连接超时：请检查网络或防火墙设置"
    except httpx.ReadTimeout:
        return False, "读取超时：服务器响应过慢"
    except httpx.SSLError:
        return False, "SSL 证书错误：尝试使用 http:// 代替 https:// 或检查证书"
    except Exception as e:
        return False, f"连接异常：{str(e)}"


async def list_files_via_credentials(url: str, username: str | None, password: str | None) -> list[dict]:
    try:
        async with _make_webdav_client(username, password) as client:
            resp = await client.request(
                "PROPFIND", url,
                headers={"Depth": "1"}
            )
            if resp.status_code == 207:
                parsed = urlparse(url)
                self_path = parsed.path or "/"
                return _parse_propfind_response(resp.text, self_path)
    except Exception:
        pass
    return []


def _get_self_path(config_url: str, remote_path: str, path_prefix: str = "") -> str:
    if not remote_path or remote_path == "/":
        if path_prefix:
            return path_prefix
        parsed = urlparse(config_url)
        return parsed.path or "/"
    return remote_path


async def get_alist_raw_url(config: WebDAVConfig, remote_path: str) -> str | None:
    """
    调用 alist /api/fs/get 获取带 sign 的直接下载链接。
    失败时返回 None，调用方应回退到代理流模式。
    """
    password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
    username = config.username or "admin"
    parsed = urlparse(config.url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    dav_prefix = parsed.path.rstrip("/") or "/dav"

    clean_path = remote_path
    if clean_path.startswith(dav_prefix):
        clean_path = clean_path[len(dav_prefix):]
    if not clean_path.startswith("/"):
        clean_path = "/" + clean_path

    try:
        token = await _get_alist_token(base, username, password)
        if not token:
            return None
        async with httpx.AsyncClient(verify=settings.WEBDAV_VERIFY_SSL, timeout=15.0) as client:
            get_resp = await client.post(
                f"{base}/api/fs/get",
                json={"path": clean_path, "password": ""},
                headers={"Authorization": token}
            )
            if get_resp.status_code == 200:
                data = get_resp.json()
                if data.get("code") == 200 and data.get("data", {}).get("raw_url"):
                    return data["data"]["raw_url"]
    except Exception:
        pass
    return None


async def list_files(config: WebDAVConfig, remote_path: str = "/") -> list[dict]:
    entries, _error = await list_files_with_error(config, remote_path)
    return entries


async def list_files_with_error(config: WebDAVConfig, remote_path: str = "/") -> tuple[list[dict], str | None]:
    password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
    prefix = config.path_prefix or ""
    full_url = _resolve_url(config.url, remote_path, prefix)
    self_path = _get_self_path(config.url, remote_path, prefix)
    last_error: str | None = None
    retries = max(0, settings.WEBDAV_LIST_RETRIES)
    for attempt in range(retries + 1):
        try:
            async with _make_webdav_client(config.username, password, settings.WEBDAV_LIST_TIMEOUT_SECONDS) as client:
                resp = await client.request(
                    "PROPFIND", full_url,
                    headers={"Depth": "1"}
                )
            if resp.status_code == 207:
                return _parse_propfind_response(resp.text, self_path), None
            last_error = f"HTTP {resp.status_code}"
        except httpx.TimeoutException as exc:
            last_error = f"timeout: {type(exc).__name__}"
        except httpx.HTTPError as exc:
            last_error = f"http error: {type(exc).__name__}"
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt < retries:
            await asyncio.sleep(0.5 * (attempt + 1))
    return [], last_error


async def browse_directory(config: WebDAVConfig, remote_path: str = "/") -> dict:
    password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
    prefix = config.path_prefix or ""
    full_url = _resolve_url(config.url, remote_path, prefix)
    self_path = _get_self_path(config.url, remote_path, prefix)
    try:
        async with _make_webdav_client(config.username, password) as client:
            resp = await client.request(
                "PROPFIND", full_url,
                headers={"Depth": "1"}
            )
            if resp.status_code == 207:
                entries = _parse_propfind_response(resp.text, self_path)
                dirs = [e for e in entries if e["is_dir"]]
                current = remote_path.strip("/") or "/"
                parent = "/" + "/".join(current.strip("/").split("/")[:-1]) if current != "/" else None
                return {
                    "current_path": current,
                    "parent_path": parent,
                    "entries": entries,
                    "directories": dirs,
                }
    except Exception:
        pass
    return {"current_path": remote_path, "parent_path": None, "entries": [], "directories": []}
