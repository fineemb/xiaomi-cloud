"""Shared-member identity, availability and dynamic discovery."""

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SHARED_COORDINATOR


@callback
def async_setup_shared_entities(hass, entry, async_add_entities, entity_class):
    """Discover members throughout the config entry lifetime, once per platform."""
    coordinator = hass.data[DOMAIN][entry.entry_id][SHARED_COORDINATOR]
    known = set()
    # Recreate registered entities as unavailable even if absent at startup, so
    # HA cannot keep a restored location after the member withdrew permission.
    prefix = f"{entry.entry_id}_shared_"
    suffix = f"_{entity_class._shared_entity_type}"
    registry = er.async_get(hass)
    registered = set()
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            item.domain != entity_class._shared_domain
            or not item.unique_id.startswith(prefix)
            or not item.unique_id.endswith(suffix)
        ):
            continue
        # 迁移旧的位置实体翻译标识，避免前端继续添加“共享位置”后缀。
        if (
            entity_class._shared_entity_type == "location"
            and item.translation_key == "shared_location"
        ):
            registry.async_update_entity(item.entity_id, translation_key=None)
        registered.add(item.unique_id[len(prefix) : -len(suffix)])

    @callback
    def discover():
        entities = []
        data = coordinator.data or {}
        for member_id in registered | set(data):
            if member_id not in known and (
                member_id in registered or data[member_id].get("authorized")
            ):
                known.add(member_id)
                entities.append(entity_class(coordinator, member_id))
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(coordinator.async_add_listener(discover))
    discover()


class XiaomiSharedEntity(CoordinatorEntity):
    """Never restore historical shared coordinates from Home Assistant storage."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, member_id, entity_type):
        super().__init__(coordinator)
        self.member_id = member_id
        self._identity = f"{coordinator.entry_id}_shared_{member_id}"
        self._attr_unique_id = f"{self._identity}_{entity_type}"

    def _member(self):
        return (self.coordinator.data or {}).get(self.member_id, {})

    @property
    def available(self):
        return super().available and self._member().get("available", False)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._identity)},
            "via_device": (DOMAIN, f"account_{self.coordinator.entry_id}"),
            "name": self._member().get("name") or "Xiaomi shared member",
            "manufacturer": "Xiaomi",
        }
