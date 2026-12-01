"""HTTP endpoints with bounded reads, released responses and explicit retry rules."""

import asyncio
import json
import logging
import time

import aiohttp

from .auth import BROWSER_USER_AGENT
from .exceptions import (
    AuthenticationError,
    NetworkError,
    ResponseError,
    SharedMemberError,
)
from .parsers import device_status_params, shared_response, todo_records

_LOGGER = logging.getLogger(__name__)
RECORDS_URL = "https://i.mi.com/todo/v1/user/records"
NOTE_URL = "https://i.mi.com/note/note"


class XiaomiCloudClient:
    """Borrow the host's session; only CredentialManager owns login sessions."""

    def __init__(self, session, credentials):
        self.session = session
        self.auth = credentials

    @staticmethod
    def timestamp():
        return int(time.time() * 1000)

    async def request(
        self,
        method,
        url,
        *,
        params=None,
        data_factory=None,
        retry_auth=True,
        shared=False,
        listing=False,
        clipboard=False,
    ):
        for attempt in range(2):
            generation = self.auth.generation
            headers = {
                "Cookie": self.auth.cookie_header(),
                "User-Agent": BROWSER_USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN",
                "Referer": "https://i.mi.com/note/h5"
                if "/note/" in url or "/todo/" in url
                else "https://i.mi.com/find",
            }
            data = data_factory(self.auth.credentials) if data_factory else None
            try:
                # 超时覆盖连接、响应读取与解析；上下文退出始终释放响应。
                async with asyncio.timeout(15):
                    request = self.session.get if method == "GET" else self.session.post
                    kwargs = {"headers": headers}
                    if params is not None:
                        kwargs["params"] = params
                    if data is not None:
                        kwargs["data"] = data
                    async with request(url, **kwargs) as response:
                        status = response.status
                        payload = (
                            await response.json(content_type=None)
                            if status == 200
                            else None
                        )
            except (aiohttp.ClientError, TimeoutError) as err:
                raise NetworkError("Xiaomi request transport failed") from err
            except (ValueError, TypeError) as err:
                raise ResponseError("Invalid Xiaomi response") from err
            code = payload.get("code") if isinstance(payload, dict) else None
            if status in (401, 403) or code in (401, 403):
                _LOGGER.warning(
                    "Xiaomi authentication rejected (HTTP %s, code %s)",
                    status,
                    code if isinstance(code, int) else None,
                )
                if retry_auth and attempt == 0:
                    await self.auth.refresh(generation)
                    continue
                raise AuthenticationError(
                    f"Xiaomi HTTP {status}: authentication rejected", code or status
                )
            error_class = SharedMemberError if shared else ResponseError
            if status != 200:
                raise error_class(f"Xiaomi HTTP {status}", status)
            if shared:
                return shared_response(payload, listing=listing)
            if not isinstance(payload, dict):
                raise ResponseError("Invalid Xiaomi envelope")
            if clipboard:
                accepted = (
                    (type(code) is int and code == 0)
                    if "code" in payload
                    else payload.get("result") == "ok"
                )
                if not accepted:
                    raise ResponseError(
                        "Xiaomi clipboard rejected",
                        code if isinstance(code, int) else None,
                    )
            elif payload.get("result") != "ok":
                raise ResponseError(
                    "Xiaomi request rejected", code if isinstance(code, int) else None
                )
            # 写入接口只约定成功包络，data 可为空；保留原确认语义。
            if method == "POST":
                return payload
            result = payload.get("data", {})
            if not isinstance(result, dict):
                raise ResponseError("Missing Xiaomi response data")
            return result
        raise AuthenticationError("Authentication rejected")

    async def device_list(self):
        data = await self.request(
            "GET",
            "https://i.mi.com/find/v3/device/status/list",
            params={"ts": self.timestamp()},
        )
        devices = data.get("deviceList")
        if not isinstance(devices, list) or any(
            not isinstance(item, dict) for item in devices
        ):
            raise ResponseError("Invalid device list")
        return devices

    async def device_status(self, device, mode=0):
        return await self.request(
            "GET",
            "https://i.mi.com/find/v3/device/status",
            params=device_status_params(device, mode, self.timestamp()),
            retry_auth=mode == 0,
        )

    async def command(self, params):
        return await self.request(
            "POST",
            "https://i.mi.com/find/v2/device/command/send",
            data_factory=lambda creds: {**params, "serviceToken": creds.service_token},
            retry_auth=False,
        )

    async def shared_request(self, path, params, *, listing=False, retry_auth=True):
        try:
            return await self.request(
                "GET",
                f"https://i.mi.com/find/v2/share/member/{path}",
                params=params,
                shared=True,
                listing=listing,
                retry_auth=retry_auth,
            )
        except AuthenticationError as err:
            raise SharedMemberError(str(err), err.code) from err

    async def clipboard(self, text):
        await self.request(
            "POST",
            "https://i.mi.com/clipboard/lite/text",
            data_factory=lambda creds: {
                "text": text,
                "serviceToken": creds.service_token,
            },
            clipboard=True,
        )

    async def todos(self):
        data = await self.request(
            "GET", RECORDS_URL, params={"ts": self.timestamp(), "limit": 200}
        )
        try:
            return todo_records(data["records"])
        except (KeyError, ValueError, TypeError) as err:
            raise ResponseError("Invalid todo response") from err

    async def create_todo(self, entry):
        await self.request(
            "POST",
            NOTE_URL,
            data_factory=lambda creds: {
                "entry": json.dumps(entry, ensure_ascii=False),
                "serviceToken": creds.service_token,
            },
        )

    async def update_todo(self, uid, record, previous_etag):
        await self.request(
            "POST",
            f"{RECORDS_URL}/{uid}/update",
            data_factory=lambda creds: {
                "previousETag": previous_etag,
                "record": json.dumps(record, ensure_ascii=False),
                "serviceToken": creds.service_token,
            },
        )

    async def delete_todo(self, uid, previous_etag):
        await self.request(
            "POST",
            f"{RECORDS_URL}/{uid}/delete",
            data_factory=lambda creds: {
                "prevETag": previous_etag,
                "serviceToken": creds.service_token,
            },
        )

    async def validate_account(self):
        """A successful empty device list is valid; shared-only accounts also work."""
        try:
            await self.device_list()
        except AuthenticationError, ResponseError:
            await self.shared_request(
                "status/list", {"ts": self.timestamp(), "token": 0}, listing=True
            )
        return True
