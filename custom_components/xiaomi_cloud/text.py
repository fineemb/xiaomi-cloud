"""Account clipboard and per-device lost message text entities."""

from homeassistant.components.text import TextEntity, TextMode

from .const import CONF_LOST_CONTENT
from .entity import XiaomiAccountEntity, XiaomiOwnedEntity, async_setup_owned_entities


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinator = config_entry.runtime_data.devices
    async_add_entities([XiaomiClipboardText(coordinator, config_entry)])
    async_setup_owned_entities(
        config_entry,
        async_add_entities,
        lambda imei, info: [
            XiaomiLostMessageText(
                coordinator,
                imei,
                info,
                initial_value=config_entry.options.get(CONF_LOST_CONTENT, ""),
            )
        ],
    )


class XiaomiClipboardText(XiaomiAccountEntity, TextEntity):
    _attr_translation_key = "clipboard"
    _attr_icon = "mdi:clipboard-text-outline"
    _attr_native_min = 0
    _attr_native_max = 500
    _attr_mode = TextMode.TEXT
    _attr_native_value = ""

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, f"account_{entry.entry_id}_clipboard")

    async def async_set_value(self, value):
        if not value or await self.coordinator.send_clipboard_text(value):
            self._attr_native_value = ""
        else:
            self._attr_native_value = value
        self.async_write_ha_state()


class XiaomiLostMessageText(XiaomiOwnedEntity, TextEntity):
    _attr_translation_key = "lost_message"
    _attr_icon = "mdi:message-text-lock"
    _attr_native_min = 0
    _attr_native_max = 500
    _attr_mode = TextMode.TEXT

    def __init__(self, coordinator, imei, info, *, initial_value=""):
        super().__init__(coordinator, imei, info, "lost_message")
        self._attr_native_value = initial_value
        coordinator.lost_content[imei] = initial_value

    async def async_set_value(self, value):
        self._attr_native_value = value or ""
        self.coordinator.lost_content[self._imei] = self._attr_native_value
        self.async_write_ha_state()
