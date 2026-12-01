"""Browser login and serialized account credentials; no Home Assistant imports."""

import asyncio
import hashlib
import json
import secrets
import time
from urllib.parse import parse_qs, urlparse

import aiohttp

from .exceptions import AuthenticationError, NetworkError
from .models import Credentials

BROWSER_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"


def browser_login_data(
    password_url: str, username: str, password: str
) -> dict[str, str]:
    """Build password auth data from Xiaomi's dynamic browser context."""
    query = parse_qs(urlparse(password_url).query, keep_blank_values=True)
    return {
        "bizDeviceType": query.get("bizDeviceType", [""])[0],
        "needTheme": query.get("needTheme", ["false"])[0],
        "theme": query.get("theme", [""])[0],
        "showActiveX": query.get("showActiveX", ["false"])[0],
        "serviceParam": query["serviceParam"][0],
        "callback": query["callback"][0],
        "qs": query["qs"][0],
        "sid": query.get("sid", ["i.mi.com"])[0],
        "_sign": query["_sign"][0],
        "user": username,
        "hash": hashlib.md5(password.encode()).hexdigest().upper(),
        "_json": "true",
    }


def verification_context(notification_url: str) -> str:
    """Extract the signed identity context from a notification URL."""
    return parse_qs(urlparse(notification_url).query)["context"][0]


def config_entry_data(
    username: str,
    password: str,
    service_token: str,
    user_id: str,
    cookie_header: str = "",
) -> dict[str, str]:
    """Build config entry data after successful browser authorization."""
    return {
        CONF_USERNAME: username,
        CONF_PASSWORD: password,
        "serviceToken": service_token,
        "userId": user_id,
        "cookies": cookie_header,
    }


def browser_cookie_header(
    cookie_header: str,
    service_token: str | None,
    user_id: str | None,
    csrf_token: str,
) -> str:
    """Normalize a cookie header into a browser-like i.mi.com session."""
    base = cookie_header or ""
    if not base and service_token and user_id:
        base = f"userId={user_id};serviceToken={service_token}"

    cookies = {}
    for part in base.split(";"):
        if "=" in part:
            key, _, value = part.strip().partition("=")
            cookies[key] = value

    if user_id:
        cookies["userId"] = user_id
    if service_token:
        cookies["serviceToken"] = service_token

    # Browser sessions normally carry these extra cookies; the note/todo
    # API appears to expect them.
    cookies.setdefault("uLocale", "zh_CN")
    cookies.setdefault("iplocale", "zh_CN")
    cookies.setdefault("i.mi.com_isvalid_servicetoken", "true")
    cookies.setdefault("i.mi.com_istrudev", "true")
    cookies.setdefault("csrfToken", csrf_token)

    return "; ".join(f"{key}={value}" for key, value in cookies.items())


def parse_cookie_header(cookie_header: str) -> dict[str, str]:
    """Parse a Cookie header into a key/value map."""
    cookies = {}
    for part in (cookie_header or "").split(";"):
        if "=" in part:
            key, _, value = part.strip().partition("=")
            cookies[key.strip()] = value.strip()
    return cookies


async def browser_find_device_credentials(
    session: aiohttp.ClientSession, username: str, password: str
) -> tuple[str, str, str] | None:
    """Authenticate in Xiaomi's browser context and return Find Device cookies."""
    try:
        headers = {"User-Agent": BROWSER_USER_AGENT}
        async with session.get(
            "https://i.mi.com/api/user/login",
            params={
                "ts": int(time.time() * 1000),
                "followUp": "https://i.mi.com/",
                "_locale": "zh_CN",
            },
            headers=headers,
        ) as response:
            if response.status != 200:
                return None
            login_info = await response.json(content_type=None)

        login_url = (login_info.get("data") or {}).get("loginUrl")
        if not login_url:
            return None

        async with session.get(login_url, headers=headers) as response:
            await response.read()
            password_url = str(response.url)

        async with session.post(
            "https://account.xiaomi.com/pass/serviceLoginAuth2",
            headers={
                **headers,
                "Origin": "https://account.xiaomi.com",
                "Referer": password_url,
                "Accept": "application/json, text/plain, */*",
            },
            data=browser_login_data(password_url, username, password),
        ) as response:
            if response.status != 200:
                return None
            text = await response.text()
        auth = json.loads(text.removeprefix("&&&START&&&"))
        if auth.get("code") != 0:
            return None

        notification_url = auth.get("notificationUrl")
        if not notification_url:
            return None
        async with session.get(notification_url, headers=headers) as response:
            if response.status != 200:
                return None
            await response.read()

        async with session.get(
            "https://account.xiaomi.com/identity/list",
            params={
                "sid": "i.mi.com",
                "supportedMask": "0",
                "_locale": "zh_CN",
                "context": verification_context(notification_url),
            },
            headers={
                **headers,
                "Referer": notification_url,
                "Accept": "application/json, text/plain, */*",
            },
        ) as response:
            if response.status != 200:
                return None
            text = await response.text()
        identity = json.loads(text.removeprefix("&&&START&&&"))
        find_device_url = identity.get("findDeviceUrl")
        if not find_device_url:
            return None

        async with session.get(
            find_device_url, headers=headers, allow_redirects=True
        ) as response:
            if response.status != 200:
                return None
            await response.read()

        # Visit the note page so the server sets any note-related cookies.
        async with session.get("https://i.mi.com/note/h5", headers=headers) as response:
            await response.read()

        cookies = {cookie.key: cookie.value for cookie in session.cookie_jar}
        service_token = cookies.get("serviceToken")
        user_id = cookies.get("userId")
        if not service_token or not user_id:
            return None

        # Collect every cookie that is valid for the i.mi.com domain so that
        # the note/todo APIs receive the same session as a browser would.
        parts = []
        for cookie in session.cookie_jar:
            domain = cookie.get("domain")
            if domain and not (
                domain.endswith("i.mi.com") or domain.endswith(".mi.com")
            ):
                continue
            parts.append(f"{cookie.key}={cookie.value}")
        cookie_header = "; ".join(parts)
        # Make sure the two essential cookies are always present.
        if user_id and "userId=" not in cookie_header:
            cookie_header = f"userId={user_id}; " + cookie_header
        if service_token and "serviceToken=" not in cookie_header:
            cookie_header += f"; serviceToken={service_token}"
        return service_token, user_id, cookie_header
    except aiohttp.ClientError, KeyError, TypeError, ValueError, json.JSONDecodeError:
        return None


class CredentialManager:
    """One lock and generation per account, shared by all API consumers."""

    def __init__(self, credentials, username="", password="", on_update=None):
        self.credentials = credentials
        self.username, self.password = username, password
        self.on_update = on_update
        self.generation = 0
        self._lock = asyncio.Lock()
        self.csrf_token = secrets.token_hex(12)

    def set_credentials(self, service_token, user_id, cookies=None):
        self.credentials = Credentials(service_token, user_id, cookies or "")
        self.generation += 1
        if self.on_update:
            self.on_update(service_token, user_id, cookies)

    def cookie_header(self):
        value = self.credentials
        return browser_cookie_header(
            value.cookies, value.service_token, value.user_id, self.csrf_token
        )

    async def refresh(self, rejected_generation):
        async with self._lock:
            if self.generation != rejected_generation:
                return
            if not self.username or not self.password:
                raise AuthenticationError("Authentication requires updated credentials")
            # 临时登录会话拥有自己的 CookieJar，退出时完整关闭。
            try:
                async with aiohttp.ClientSession(
                    cookie_jar=aiohttp.CookieJar(unsafe=True),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as session:
                    async with asyncio.timeout(15):
                        credentials = await browser_find_device_credentials(
                            session, self.username, self.password
                        )
            except (aiohttp.ClientError, TimeoutError) as err:
                raise NetworkError(
                    "Xiaomi credential refresh transport failed"
                ) from err
            if credentials is None:
                raise AuthenticationError("Authentication rejected")
            self.set_credentials(*credentials)
