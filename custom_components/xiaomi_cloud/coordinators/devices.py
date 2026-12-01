"""Owned device polling and explicit commands, with no pending command state."""

import asyncio
import logging
from datetime import timedelta

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from ..api.exceptions import ResponseError, XiaomiCloudError
from ..api.models import DeviceState
from ..api.parsers import entity_data, lost_command_params, noise_command_params
from ..const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class XiaomiCloudDataUpdateCoordinator(DataUpdateCoordinator[dict[str, DeviceState]]):
    """Own device health is independent of shared members and todos."""

    def __init__(self, hass, client, options, entry_id, *, config_entry=None):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=options.scan_interval),
            config_entry=config_entry,
        )
        self.client = client
        self.options = options
        self.entry_id = entry_id
        self._device_info = []
        self.lost_content = {}
        self.lost_phone = options.lost_phone
        self.lost_notify = options.lost_notify

    @property
    def username(self):
        return self.client.auth.username

    @property
    def coordinate_type(self):
        return self.options.coordinate_type

    async def _async_update_data(self):
        try:
            self._device_info = await self.client.device_list()
            devices = {}
            for device in self._device_info:
                try:
                    for attempt in range(3):
                        status = await self.client.device_status(device)
                        if not status.get("isLocating") or attempt == 2:
                            break
                        await asyncio.sleep(3)
                    info = entity_data(status, self.coordinate_type)
                    if info:
                        devices[info["imei"]] = info
                except XiaomiCloudError, KeyError, TypeError, ValueError:
                    _LOGGER.warning("Xiaomi passive device status failed")
            if not devices and self._device_info:
                if self.data:
                    return self.data
                raise UpdateFailed("Failed to update Xiaomi Cloud location")
            return devices
        except XiaomiCloudError as err:
            raise UpdateFailed(str(err)) from err

    def _find_device(self, identifier):
        return next(
            (
                device
                for device in self._device_info
                if device.get("fid") == identifier
                or any(
                    item.get("did") == identifier
                    for item in device.get("componentList", [])
                )
            ),
            None,
        )

    async def async_command(self, service, *, imei=None, **parameters):
        """Keep each invocation's parameters local and never replay active writes."""
        if service == "clipboard":
            try:
                await self.client.clipboard(parameters["text"])
            except XiaomiCloudError as err:
                raise HomeAssistantError(str(err)) from err
            return
        try:
            # 先被动校验会话；主动操作不因鉴权、网络或超时自动重发。
            self._device_info = await self.client.device_list()
            device = self._find_device(imei)
            if device is None:
                raise ResponseError("Unknown Xiaomi device")
            if service == "find":
                if not any(
                    item.get("online") and 32 in item.get("supportCmds", [])
                    for item in device.get("componentList", [])
                ):
                    raise ResponseError("Device does not support online locate")
                await self.client.device_status(device, 2)
            elif service in ("noise", "lost"):
                data = (
                    noise_command_params(device, imei)
                    if service == "noise"
                    else lost_command_params(
                        device,
                        imei,
                        phone=parameters.get("phone"),
                        content=parameters.get("content"),
                        notify=parameters.get("onlinenotify"),
                    )
                )
                if not data:
                    raise ResponseError("Device does not support command")
                await self.client.command(data)
            else:
                raise ResponseError("Unknown Xiaomi command")
            await asyncio.sleep(15 if service == "find" else 5)
        except XiaomiCloudError as err:
            raise HomeAssistantError(str(err)) from err
        finally:
            # 失败后只被动恢复；周期轮询从不保存或执行命令。
            await self.async_refresh()

    async def send_clipboard_text(self, text):
        try:
            await self.client.clipboard(text)
            return True
        except XiaomiCloudError:
            _LOGGER.warning("Xiaomi clipboard write failed")
            return False
