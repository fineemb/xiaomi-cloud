"""Typed config entry runtime state."""

from collections.abc import Callable
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry

from .api.client import XiaomiCloudClient
from .const import (
    CONF_COORDINATE_TYPE,
    CONF_LOST_CONTENT,
    CONF_LOST_NOTIFY,
    CONF_LOST_PHONE,
    DEFAULT_SCAN_INTERVAL,
)
from .coordinators.devices import XiaomiCloudDataUpdateCoordinator
from .coordinators.shared import XiaomiSharedMemberCoordinator
from .coordinators.todos import XiaomiTodoCoordinator


@dataclass(frozen=True)
class RuntimeOptions:
    scan_interval: int = DEFAULT_SCAN_INTERVAL
    coordinate_type: str = "original"
    lost_phone: str = ""
    lost_notify: bool = True
    lost_content_seed: str = ""

    @classmethod
    def from_entry(cls, entry):
        interval = entry.options.get("scan_interval", DEFAULT_SCAN_INTERVAL)
        if type(interval) is not int or interval <= 0:
            interval = DEFAULT_SCAN_INTERVAL
        return cls(
            interval,
            entry.options.get(CONF_COORDINATE_TYPE, "original"),
            entry.options.get(CONF_LOST_PHONE, ""),
            entry.options.get(CONF_LOST_NOTIFY, True),
            entry.options.get(CONF_LOST_CONTENT, ""),
        )


@dataclass
class XiaomiRuntimeData:
    client: XiaomiCloudClient
    devices: XiaomiCloudDataUpdateCoordinator
    shared: XiaomiSharedMemberCoordinator
    todos: XiaomiTodoCoordinator
    options: RuntimeOptions

    cleanups: list[Callable[[], None]] = field(default_factory=list, repr=False)

    def cleanup(self):
        while self.cleanups:
            self.cleanups.pop()()

    async def async_shutdown(self):
        self.cleanup()
        for coordinator in (self.devices, self.shared, self.todos):
            await coordinator.async_shutdown()


XiaomiConfigEntry = ConfigEntry[XiaomiRuntimeData]
