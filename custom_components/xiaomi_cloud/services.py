"""Validated service registration and explicit account routing."""

import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

SERVICES = ("noise", "find", "lost", "clipboard")


def loaded_entries(hass):
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if getattr(entry, "runtime_data", None) is not None
    ]


def async_register_services(hass):
    async def handle(call):
        entries = loaded_entries(hass)
        imei = call.data.get("imei")
        if imei:
            entries = [
                entry
                for entry in entries
                if imei in (entry.runtime_data.devices.data or {})
            ]
        elif call.service != "clipboard":
            raise HomeAssistantError("An IMEI is required")
        if len(entries) != 1:
            if call.service == "clipboard" and not imei:
                raise HomeAssistantError(
                    "Select an account using its text entity or specify an IMEI"
                )
            raise HomeAssistantError("No unique Xiaomi account found for this IMEI")
        parameters = dict(call.data)
        await entries[0].runtime_data.devices.async_command(call.service, **parameters)

    for service in SERVICES:
        if hass.services.has_service(DOMAIN, service):
            continue
        schema = {
            vol.Optional("imei")
            if service == "clipboard"
            else vol.Required("imei"): str
        }
        if service == "clipboard":
            schema[vol.Required("text")] = str
        if service == "lost":
            schema.update(
                {
                    vol.Required("content"): str,
                    vol.Required("phone"): str,
                    vol.Required("onlinenotify"): bool,
                }
            )
        hass.services.async_register(DOMAIN, service, handle, schema=vol.Schema(schema))


def async_remove_services(hass):
    if not loaded_entries(hass):
        for service in SERVICES:
            hass.services.async_remove(DOMAIN, service)
