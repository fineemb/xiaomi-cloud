"""Independent shared-member polling using the account's current session."""

import asyncio
import logging

import aiohttp
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from ..api.exceptions import SharedMemberError, XiaomiCloudError
from ..api.models import SharedState
from ..api.parsers import (
    shared_entity_data,
    shared_list_params,
    shared_member_id,
    shared_status_params,
)
from ..const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_ERRORS = (
    aiohttp.ClientError,
    TimeoutError,
    ValueError,
    TypeError,
    KeyError,
    XiaomiCloudError,
)


class XiaomiSharedMemberCoordinator(DataUpdateCoordinator[dict[str, SharedState]]):
    """Keep failures and member identity separate from owned devices."""

    def __init__(self, hass, account, *, config_entry=None):
        self.account = account
        self.entry_id = account.entry_id
        self._lock = asyncio.Lock()
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_shared",
            update_interval=account.update_interval,
            config_entry=config_entry,
        )

    async def _request(self, path, params, *, listing=False, retry_auth=True):
        return await self.account.client.shared_request(
            path, params, listing=listing, retry_auth=retry_auth
        )

    async def _list_members(self, revoked):
        token, seen, members = 0, set(), {}
        while True:
            if str(token) in seen:
                raise SharedMemberError("Repeated shared-member cursor")
            seen.add(str(token))
            page = await self._request(
                "status/list",
                shared_list_params(token, self.account.client.timestamp()),
                listing=True,
            )
            for member in page["userList"]:
                member_id = shared_member_id(member)
                members[member_id] = member
                permission = member.get("sharePermission")
                if (
                    isinstance(permission, dict)
                    and permission.get("statusFromOther") == "off"
                ):
                    revoked[member_id] = self._cleared(
                        member_id, member["userInfo"].get("nickname")
                    )
            if not page["hasMore"]:
                return members
            token = page["nextToken"]
            if token == "":
                raise SharedMemberError("Empty shared-member cursor")

    def _cleared(self, member_id, name=None):
        return {
            "member_id": member_id,
            "name": name or "Xiaomi shared member",
            "authorized": False,
            "available": False,
            "revoked": True,
        }

    async def _status(self, member_id, mode=0):
        member = await self._request(
            "status",
            shared_status_params(member_id, mode, self.account.client.timestamp()),
            retry_auth=mode == 0,
        )
        if shared_member_id(member) != member_id:
            raise SharedMemberError("Shared-member identity mismatch")
        return shared_entity_data(member, self.account.coordinate_type)

    async def _async_update_data(self):
        async with self._lock:
            revoked = {}
            try:
                members = await self._list_members(revoked)
            except _ERRORS as err:
                _LOGGER.warning(
                    "Shared-member list update failed: %s", self._error_reason(err)
                )
                # An incomplete list cannot prove removal, but explicit withdrawal
                # on an earlier page still requires clearing that member's data.
                if revoked:
                    self.data = {**(self.data or {}), **revoked}
                    if not self.last_update_success:
                        # HA suppresses notifications on consecutive failed polls.
                        self.async_update_listeners()
                # Raising preserves other last data; all shared entities become unavailable.
                raise UpdateFailed(
                    "Failed to fetch complete shared-member list"
                ) from err
            previous = self.data or {}
            data = {
                key: self._cleared(key, value.get("name"))
                for key, value in previous.items()
                if key not in members
            }
            for member_id, member in members.items():
                info = shared_entity_data(member, self.account.coordinate_type)
                if info["authorized"]:
                    try:
                        info = await self._status(member_id)
                    except _ERRORS as err:
                        _LOGGER.warning(
                            "Shared-member passive status failed: %s",
                            self._error_reason(err),
                        )
                        if isinstance(err, SharedMemberError) and err.code == 86042:
                            info = self._cleared(member_id, info["name"])
                        else:
                            # Last location and timestamp survive a transient member failure.
                            info = {
                                **previous.get(member_id, info),
                                "name": info["name"],
                                "available": False,
                            }
                data[member_id] = info
            return data

    @staticmethod
    def _error_reason(err):
        """Report controlled contract errors without cookies or location payloads."""
        if isinstance(err, SharedMemberError):
            reason = str(err)
            if isinstance(err.code, int):
                reason += f" (code={err.code})"
            return reason
        if isinstance(err, TimeoutError):
            return "request timed out"
        return type(err).__name__

    async def async_locate(self, member_id):
        """Validate the session passively; send at most one active request."""
        failure = None
        stage = "passive preflight"
        async with self._lock:
            current = (self.data or {}).get(member_id, {})
            if not current.get("authorized"):
                raise HomeAssistantError("Shared member is unavailable")
            try:
                # 先被动验证会话并刷新过期凭据，避免重发主动定位指令。
                current = await self._status(member_id)
                if not current.get("authorized"):
                    self.data = {**(self.data or {}), member_id: current}
                    self.async_update_listeners()
                    raise HomeAssistantError(
                        "Shared member has not enabled location sharing"
                    )
                stage = "active locate"
                info = await self._status(member_id, 2)
            except _ERRORS as err:
                failure = err
                _LOGGER.warning(
                    "Shared-member %s failed: %s", stage, self._error_reason(err)
                )
                info = (
                    self._cleared(member_id, current.get("name"))
                    if isinstance(err, SharedMemberError) and err.code == 86042
                    else {**current, "available": False}
                )
            # 单成员结果不改变整个名单的健康状态，避免误恢复其他成员。
            self.data = {**(self.data or {}), member_id: info}
            self.async_update_listeners()
        # 即使主动请求失败或超时，也立即被动刷新，恢复状态但绝不重发模式 2。
        # 直接刷新，避免按钮连按时被去抖器延后到下一轮定时更新。
        await self.async_refresh()
        if failure is not None:
            raise HomeAssistantError(
                f"Shared-member {stage} failed: {self._error_reason(failure)}"
            ) from failure
