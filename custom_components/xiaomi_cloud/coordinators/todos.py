"""Independent sixty-second todo polling."""

import logging
from datetime import timedelta

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from ..api.exceptions import XiaomiCloudError

_LOGGER = logging.getLogger(__name__)


class XiaomiTodoCoordinator(DataUpdateCoordinator):
    """Subscribe only while the default-disabled todo entity is enabled."""

    def __init__(self, hass, client, entry_id, *, config_entry=None):
        super().__init__(
            hass,
            _LOGGER,
            name="xiaomi_cloud_todos",
            update_interval=timedelta(seconds=60),
            config_entry=config_entry,
        )
        self.client = client
        self.entry_id = entry_id

    async def _async_update_data(self):
        try:
            return await self.client.todos()
        except XiaomiCloudError as err:
            raise UpdateFailed(str(err)) from err
