"""Owned-device attribute sensors."""

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription

from .entity import XiaomiOwnedEntity, async_setup_owned_entities

SENSORS = (
    SensorEntityDescription(
        key="address", translation_key="address", icon="mdi:map-marker"
    ),
    SensorEntityDescription(
        key="charging", translation_key="charging", icon="mdi:battery-charging"
    ),
    SensorEntityDescription(
        key="status", translation_key="device_status", icon="mdi:cellphone"
    ),
    SensorEntityDescription(
        key="lost_mode", translation_key="lost_mode", icon="mdi:cellphone-lock"
    ),
    SensorEntityDescription(
        key="offline_find", translation_key="offline_find", icon="mdi:cellphone-off"
    ),
    SensorEntityDescription(
        key="wipe", translation_key="wipe", icon="mdi:delete-alert"
    ),
    SensorEntityDescription(
        key="share_location", translation_key="share_location", icon="mdi:share-variant"
    ),
    SensorEntityDescription(
        key="support_sms", translation_key="support_sms", icon="mdi:message-text"
    ),
)


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_setup_owned_entities(
        config_entry,
        async_add_entities,
        lambda imei, info: [
            XiaomiDeviceSensor(
                config_entry.runtime_data.devices, imei, info, description
            )
            for description in SENSORS
        ],
    )


class XiaomiDeviceSensor(XiaomiOwnedEntity, SensorEntity):
    def __init__(self, coordinator, imei, info, description):
        super().__init__(coordinator, imei, info, description.translation_key)
        self.entity_description = description
        self._data_key = description.key

    def _format(self, value):
        if self._data_key == "charging":
            return "charging" if value else "not_charging"
        if value is True:
            return "on"
        if value is False:
            return "off"
        if value == "enable":
            return "enabled"
        if value == "disable":
            return "disabled"
        return value

    @property
    def native_value(self):
        """Return the sensor state."""
        value = self._device().get(self._data_key)
        if self._data_key == "address" and not value:
            return None
        return self._format(value)

    @property
    def extra_state_attributes(self):
        """Return extra attributes for the address sensor."""
        if self._data_key != "address":
            return {}
        data = self._device()
        return {
            "address_component": data.get("address_component", ""),
            "source_type": data.get("source_type", ""),
            "accuracy": data.get("device_accuracy"),
            "coordinate_type": data.get("coordinate_type"),
            "last_update": data.get("device_location_update_time"),
        }
