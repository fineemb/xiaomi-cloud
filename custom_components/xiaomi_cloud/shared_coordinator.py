"""Independent shared-member polling using the account's current session."""

import asyncio
import logging

import aiohttp
import async_timeout
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    SharedMemberError,
    shared_entity_data,
    shared_list_params,
    shared_member_id,
    shared_response,
    shared_status_params,
)
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_ERRORS = (aiohttp.ClientError, TimeoutError, ValueError, TypeError, KeyError)


class XiaomiSharedMemberCoordinator(DataUpdateCoordinator):
    """Keep failures and member identity separate from owned devices."""

    def __init__(self, hass, account):
        self.account = account
        self.entry_id = account.entry_id
        self._lock = asyncio.Lock()
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_shared",
            update_interval=account.update_interval,
        )

    async def _request(self, path, params, *, listing=False, retry_auth=True):
        session = async_get_clientsession(self.hass)
        # Rebuild headers on every attempt: credentials may have just refreshed.
        async with (
            async_timeout.timeout(15),
            session.get(
                f"https://i.mi.com/find/v2/share/member/{path}",
                headers={
                    **self.account._find_headers(),
                    "Cookie": self.account.cookie_header(),
                },
                params=params,
            ) as response,
        ):
            status = response.status
            if status == 200:
                payload = await response.json(content_type=None)
            else:
                payload = None
        # Do not retry active commands, including ambiguous failures.
        code = payload.get("code") if isinstance(payload, dict) else None
        if (
            retry_auth
            and (status in (401, 403) or code in (401, 403))
            and await self.account._async_refresh_credentials()
        ):
            return await self._request(path, params, listing=listing, retry_auth=False)
        if status != 200:
            raise SharedMemberError(f"Shared-member HTTP {status}")
        return shared_response(payload, listing=listing)

    async def _list_members(self, revoked):
        token, seen, members = 0, set(), {}
        while True:
            if str(token) in seen:
                raise SharedMemberError("Repeated shared-member cursor")
            seen.add(str(token))
            page = await self._request(
                "status/list",
                shared_list_params(token, self.account._timestamp()),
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
            shared_status_params(member_id, mode, self.account._timestamp()),
            retry_auth=mode == 0,
        )
        if shared_member_id(member) != member_id:
            raise SharedMemberError("Shared-member identity mismatch")
        return shared_entity_data(member, self.account._coordinate_type)

    async def _async_update_data(self):
        async with self._lock:
            revoked = {}
            try:
                members = await self._list_members(revoked)
            except _ERRORS as err:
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
                info = shared_entity_data(member, self.account._coordinate_type)
                if info["authorized"]:
                    try:
                        info = await self._status(member_id)
                    except _ERRORS as err:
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

    async def async_locate(self, member_id):
        """Send exactly one active request, followed only by passive refresh."""
        async with self._lock:
            current = (self.data or {}).get(member_id, {})
            if (
                not self.last_update_success
                or not current.get("authorized")
                or not current.get("available")
            ):
                raise HomeAssistantError("Shared member is unavailable")
            try:
                info = await self._status(member_id, 2)
            except _ERRORS as err:
                info = (
                    self._cleared(member_id, current.get("name"))
                    if isinstance(err, SharedMemberError) and err.code == 86042
                    else {**current, "available": False}
                )
                self.async_set_updated_data({**self.data, member_id: info})
                raise HomeAssistantError("Failed to locate shared member") from err
            self.async_set_updated_data({**self.data, member_id: info})
        await self.async_request_refresh()
