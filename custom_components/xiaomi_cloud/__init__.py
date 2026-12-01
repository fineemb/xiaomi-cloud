"""Home Assistant lifecycle for Xiaomi Cloud."""

import logging

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api.auth import CredentialManager
from .api.client import XiaomiCloudClient
from .api.models import Credentials
from .const import DOMAIN
from .coordinators.devices import XiaomiCloudDataUpdateCoordinator
from .coordinators.shared import XiaomiSharedMemberCoordinator
from .coordinators.todos import XiaomiTodoCoordinator
from .runtime import RuntimeOptions, XiaomiConfigEntry, XiaomiRuntimeData
from .services import async_register_services, async_remove_services

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [
    Platform.DEVICE_TRACKER,
    Platform.BUTTON,
    Platform.TEXT,
    Platform.SENSOR,
    Platform.TODO,
]


async def async_setup(hass, config):
    return True


async def async_setup_entry(hass, config_entry: XiaomiConfigEntry) -> bool:
    def update_credentials(service_token, user_id, cookies=None):
        data = {**config_entry.data, "serviceToken": service_token, "userId": user_id}
        if cookies is not None:
            data["cookies"] = cookies
        hass.config_entries.async_update_entry(config_entry, data=data)

    auth = CredentialManager(
        Credentials(
            config_entry.data.get("serviceToken"),
            config_entry.data.get("userId"),
            config_entry.data.get("cookies", ""),
        ),
        config_entry.data.get(CONF_USERNAME, ""),
        config_entry.data.get(CONF_PASSWORD, ""),
        update_credentials,
    )
    client = XiaomiCloudClient(async_get_clientsession(hass), auth)
    options = RuntimeOptions.from_entry(config_entry)
    devices = XiaomiCloudDataUpdateCoordinator(
        hass, client, options, config_entry.entry_id, config_entry=config_entry
    )
    shared = XiaomiSharedMemberCoordinator(hass, devices, config_entry=config_entry)
    todos = XiaomiTodoCoordinator(
        hass, client, config_entry.entry_id, config_entry=config_entry
    )
    runtime = XiaomiRuntimeData(client, devices, shared, todos, options)
    forwarded = False
    try:
        await devices.async_refresh()
        await shared.async_refresh()
        if not devices.last_update_success and not shared.last_update_success:
            raise ConfigEntryNotReady("Xiaomi account is unavailable")
        config_entry.runtime_data = runtime
        # 账号设备先注册，平台创建子设备时可解析到实际父设备 ID。
        dr.async_get(hass).async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={(DOMAIN, f"account_{config_entry.entry_id}")},
            name=auth.username or "Xiaomi Cloud",
            manufacturer="Xiaomi",
            model="Xiaomi Cloud",
        )
        runtime.cleanups.append(config_entry.add_update_listener(update_listener))
        config_entry.async_on_unload(runtime.cleanup)
        forwarded = True
        await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)
    except BaseException:
        if forwarded:
            await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS)
        await runtime.async_shutdown()
        config_entry.runtime_data = None
        raise
    async_register_services(hass)
    return True


async def async_unload_entry(hass, config_entry: XiaomiConfigEntry):
    if not await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS):
        return False
    await config_entry.runtime_data.async_shutdown()
    config_entry.runtime_data = None
    async_remove_services(hass)
    return True


async def update_listener(hass, config_entry):
    runtime = config_entry.runtime_data
    if runtime is None:
        return
    if RuntimeOptions.from_entry(config_entry) != runtime.options:
        await hass.config_entries.async_reload(config_entry.entry_id)
        return
    # 凭据持久化不触发重载，避免正在恢复的请求被自身登录更新取消。
    credentials = Credentials(
        config_entry.data.get("serviceToken"),
        config_entry.data.get("userId"),
        config_entry.data.get("cookies", ""),
    )
    if credentials != runtime.client.auth.credentials:
        runtime.client.auth.set_credentials(
            credentials.service_token, credentials.user_id, credentials.cookies
        )
