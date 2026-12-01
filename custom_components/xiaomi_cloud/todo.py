"""Todo entities; all network and session logic lives in the API client."""

import copy
import datetime
import time

from homeassistant.components.todo import TodoItem, TodoListEntity
from homeassistant.components.todo.const import TodoItemStatus, TodoListEntityFeature
from homeassistant.exceptions import HomeAssistantError

from .api.exceptions import XiaomiCloudError
from .entity import XiaomiAccountEntity


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_add_entities(
        [XiaomiCloudTodoListEntity(config_entry.runtime_data.todos, config_entry)]
    )


class XiaomiCloudTodoListEntity(XiaomiAccountEntity, TodoListEntity):
    _attr_translation_key = "todos"
    _attr_icon = "mdi:clipboard-list-outline"
    _attr_entity_registry_enabled_default = False
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, f"todo_{entry.entry_id}")

    @property
    def _raw_records(self):
        return self.coordinator.data or {}

    @property
    def todo_items(self):
        return self._parse_records(list(self._raw_records.values()))

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        await self.coordinator.async_refresh()

    async def _refresh_after_write(self):
        await self.coordinator.async_refresh()

    async def async_create_todo_item(self, item):
        content = (item.summary or "").strip()
        if not content:
            raise HomeAssistantError("A to-do summary is required")
        now = int(time.time() * 1000)
        try:
            await self.coordinator.client.create_todo(
                {
                    "content": content,
                    "colorId": 0,
                    "folderId": "0",
                    "createDate": now,
                    "modifyDate": now,
                }
            )
        except XiaomiCloudError as err:
            raise HomeAssistantError(str(err)) from err
        await self._refresh_after_write()

    async def async_delete_todo_items(self, uids):
        for uid in uids:
            record = self._raw_records.get(uid)
            if record is None:
                raise HomeAssistantError("Unknown Xiaomi Cloud to-do item")
            try:
                await self.coordinator.client.delete_todo(uid, record.get("eTag") or "")
            except XiaomiCloudError as err:
                raise HomeAssistantError(str(err)) from err
        await self._refresh_after_write()

    def _parse_records(self, records):
        """Convert Xiaomi records to Home Assistant TodoItems."""
        items = []

        for record in records:
            if record.get("status") == "deleted":
                continue
            entity = (record.get("contentJson") or {}).get("entity") or {}
            uid = str(record.get("id") or entity.get("syncId") or "")
            summary = entity.get("plainText") or entity.get("content") or ""
            if not uid or not summary:
                continue
            finished = entity.get("isFinish") == 1
            due_ms = entity.get("remindTime") or 0
            done_ms = entity.get("markFinishTime") or 0

            items.append(
                TodoItem(
                    uid=uid,
                    summary=str(summary),
                    status=(
                        TodoItemStatus.COMPLETED
                        if finished
                        else TodoItemStatus.NEEDS_ACTION
                    ),
                    due=(
                        datetime.datetime.fromtimestamp(due_ms / 1000)
                        if due_ms
                        else None
                    ),
                    completed=(
                        datetime.datetime.fromtimestamp(done_ms / 1000)
                        if done_ms
                        else None
                    ),
                )
            )
        return items

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Update an item in the to-do list."""
        uid = item.uid
        record = self._raw_records.get(uid)
        if record is None:
            await self.coordinator.async_refresh()
            record = self._raw_records.get(uid)
        if record is None:
            raise HomeAssistantError(f"Unknown Xiaomi Cloud to-do item: {uid}")

        record = copy.deepcopy(record)
        content_json = record.get("contentJson") or {}
        entity = content_json.get("entity") or {}
        now_ms = int(time.time() * 1000)

        # Only replace the content when the summary actually changed,
        # so rich checkbox content is preserved on status toggles.
        content = entity.get("content") or entity.get("plainText") or ""
        if item.summary and item.summary != (entity.get("plainText") or ""):
            content = item.summary
            entity["plainText"] = item.summary
        if not content:
            raise HomeAssistantError(
                "Cannot update a Xiaomi Cloud to-do item with empty content"
            )
        entity["content"] = content

        entity["isFinish"] = 1 if item.status == TodoItemStatus.COMPLETED else 0
        entity["markFinishTime"] = (
            now_ms if item.status == TodoItemStatus.COMPLETED else 0
        )
        entity["lastModifiedTime"] = now_ms

        # The update API expects the entity fields flattened into
        # contentJson (no nested "entity" key), unlike the list response.
        record["contentJson"] = {
            **entity,
            "assets": content_json.get("assets", []),
        }

        previous_etag = record.get("eTag") or ""
        try:
            await self.coordinator.client.update_todo(uid, record, previous_etag)
        except XiaomiCloudError as err:
            raise HomeAssistantError(str(err)) from err
        await self._refresh_after_write()
