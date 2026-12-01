"""Xiaomi device trackers without historical shared-location restoration."""

from homeassistant.components.device_tracker import SourceType, TrackerEntity

from .entity import (
    XiaomiOwnedEntity,
    XiaomiSharedEntity,
    async_setup_owned_entities,
    async_setup_shared_entities,
)


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_setup_shared_entities(
        hass, config_entry, async_add_entities, XiaomiSharedTracker
    )
    async_setup_owned_entities(
        config_entry,
        async_add_entities,
        lambda imei, info: [
            XiaomiDeviceEntity(hass, config_entry.runtime_data.devices, imei, info)
        ],
    )


class XiaomiDeviceEntity(XiaomiOwnedEntity, TrackerEntity):
    _attr_translation_key = "location"
    _attr_icon = "mdi:cellphone-android"

    def __init__(self, hass, coordinator, imei, info):
        super().__init__(coordinator, imei, info)

    @property
    def extra_state_attributes(self):
        """Return device specific attributes."""
        data = self._device()
        attributes = {
            "last_update": data.get("device_location_update_time"),
            "coordinate_type": data.get("coordinate_type"),
            "device_phone": data.get("device_phone"),
            "imei": self._imei,
        }
        # 保留原状态属性，避免使用 HA 2026.11 已弃用的 battery_level 覆盖点。
        if data.get("device_power") is not None:
            attributes["battery_level"] = data["device_power"]
        return attributes

    @property
    def latitude(self):
        """Return latitude value of the device."""
        return self._device().get("device_lat")

    @property
    def longitude(self):
        """Return longitude value of the device."""
        return self._device().get("device_lon")

    @property
    def location_accuracy(self):
        """Return the gps accuracy of the device."""
        return self._device().get("device_accuracy")

    @property
    def source_type(self):
        """Return the source type, eg gps or router, of the device."""
        return SourceType.GPS


class XiaomiSharedTracker(XiaomiSharedEntity, TrackerEntity):
    """A location shared by a member, with no restored private coordinates."""

    _shared_entity_type = "location"
    _shared_domain = "device_tracker"
    # 位置是成员设备的主要实体，直接使用设备名称（含用户改名）。
    _attr_name = None
    _attr_translation_key = None
    _attr_icon = "mdi:account-marker"

    def __init__(self, coordinator, member_id):
        super().__init__(coordinator, member_id, "location")

    @property
    def available(self):
        return (
            super().available
            and self.latitude is not None
            and self.longitude is not None
        )

    @property
    def latitude(self):
        return self._member().get("device_lat")

    @property
    def longitude(self):
        return self._member().get("device_lon")

    @property
    def location_accuracy(self):
        return self._member().get("device_accuracy")

    @property
    def source_type(self):
        return SourceType.GPS

    @property
    def extra_state_attributes(self):
        data = self._member()
        return {
            "last_update": data.get("device_location_update_time"),
            "coordinate_type": data.get("coordinate_type"),
            "member_id": self.member_id,
        }
