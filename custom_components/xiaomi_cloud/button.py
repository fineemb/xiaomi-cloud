"""Explicit device commands with entity descriptions."""

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.exceptions import HomeAssistantError

from .entity import (
    XiaomiOwnedEntity,
    XiaomiSharedEntity,
    async_setup_owned_entities,
    async_setup_shared_entities,
)

BUTTONS = (
    ButtonEntityDescription(
        key="find",
        translation_key="locate",
        icon="mdi:cellphone-marker",
        device_class=ButtonDeviceClass.IDENTIFY,
    ),
    ButtonEntityDescription(
        key="noise", translation_key="noise", icon="mdi:volume-high"
    ),
    ButtonEntityDescription(
        key="lost", translation_key="lost", icon="mdi:cellphone-lock"
    ),
)


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_setup_shared_entities(
        hass, config_entry, async_add_entities, XiaomiSharedLocateButton
    )
    async_setup_owned_entities(
        config_entry,
        async_add_entities,
        lambda imei, info: [
            XiaomiCommandButton(
                config_entry.runtime_data.devices, imei, info, description
            )
            for description in BUTTONS
        ],
    )


class XiaomiCommandButton(XiaomiOwnedEntity, ButtonEntity):
    def __init__(self, coordinator, imei, info, description):
        super().__init__(coordinator, imei, info, description.translation_key)
        self.entity_description = description

    async def async_press(self):
        parameters = {}
        if self.entity_description.key == "lost":
            parameters = {
                "content": self.coordinator.lost_content.get(self._imei, ""),
                "phone": self.coordinator.lost_phone,
                "onlinenotify": self.coordinator.lost_notify,
            }
            if not parameters["content"] or not parameters["phone"]:
                raise HomeAssistantError(
                    "Set the lost message and phone number before enabling lost mode"
                )
        await self.coordinator.async_command(
            self.entity_description.key, imei=self._imei, **parameters
        )


class XiaomiSharedLocateButton(XiaomiSharedEntity, ButtonEntity):
    _shared_entity_type = "locate"
    _shared_domain = "button"
    _attr_translation_key = "shared_locate"
    _attr_icon = "mdi:account-search"

    def __init__(self, coordinator, member_id):
        super().__init__(coordinator, member_id, "locate")

    async def async_press(self):
        await self.coordinator.async_locate(self.member_id)
