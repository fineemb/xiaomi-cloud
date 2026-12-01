"""Config flow for Xiaomi Cloud."""

import logging
from collections import OrderedDict

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api.auth import (
    CredentialManager,
    browser_find_device_credentials,
    config_entry_data,
    parse_cookie_header,
)
from .api.client import XiaomiCloudClient
from .api.exceptions import XiaomiCloudError
from .api.models import Credentials
from .const import (
    CONF_COORDINATE_TYPE,
    CONF_COORDINATE_TYPE_BAIDU,
    CONF_COORDINATE_TYPE_GOOGLE,
    CONF_COORDINATE_TYPE_ORIGINAL,
    CONF_LOST_NOTIFY,
    CONF_LOST_PHONE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class XiaomiCloudlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Xiaomi Cloud."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return XiaomiCloudOptionsFlow()

    def __init__(self):
        """Initialize."""
        self._errors = {}
        self._user = None
        self._password = ""

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        self._errors = {}
        if user_input is None:
            return self._show_config_form()

        if user_input.get("manual_input"):
            self._user = str(user_input.get(CONF_USERNAME, "")).strip()
            self._password = str(user_input.get(CONF_PASSWORD, ""))
            return await self.async_step_manual()

        username = str(user_input.get(CONF_USERNAME, "")).strip()
        password = str(user_input.get(CONF_PASSWORD, ""))
        if not username or not password:
            self._errors["base"] = "login_url_failed"
            return self._show_config_form(user_input)

        existing = await self._check_existing(username)
        if existing:
            return self.async_abort(reason="already_configured")

        self._user = username
        self._password = password

        session = async_create_clientsession(
            self.hass,
            auto_cleanup=False,
            cookie_jar=aiohttp.CookieJar(unsafe=True),
            timeout=aiohttp.ClientTimeout(total=15),
        )
        try:
            credentials = await browser_find_device_credentials(
                session, username, password
            )
            if credentials is None:
                _LOGGER.warning("Xiaomi browser password login failed")
                self._errors["base"] = "login_verification_required"
                return self._show_config_form(user_input)
            service_token, user_id, cookie_header = credentials

            if not await self._validate_credentials(
                session, service_token, user_id, cookie_header
            ):
                _LOGGER.warning("get_device info Failed")
                self._errors["base"] = "get_device_failed"
                return self._show_config_form(user_input)

            return self.async_create_entry(
                title=username,
                data=config_entry_data(
                    username, password, service_token, user_id, cookie_header
                ),
            )
        except (
            aiohttp.ClientError,
            TimeoutError,
            XiaomiCloudError,
            ValueError,
            KeyError,
        ) as err:
            _LOGGER.warning("Xiaomi login failed (%s)", type(err).__name__)
            self._errors["base"] = "login_url_failed"
            return self._show_config_form(user_input)
        finally:
            await session.close()

    async def async_step_manual(self, user_input=None):
        """Handle manual serviceToken / userId input."""
        self._errors = {}
        if user_input is None:
            return self._show_manual_form()

        cookie_header = str(user_input.get("cookies", "")).strip()
        service_token = str(user_input.get("serviceToken", "")).strip()
        user_id = str(user_input.get("userId", "")).strip()

        if cookie_header:
            extracted = parse_cookie_header(cookie_header)
            service_token = extracted.get("serviceToken") or service_token
            user_id = extracted.get("userId") or user_id

        if not service_token or not user_id:
            self._errors["base"] = "manual_cookie_invalid"
            return self._show_manual_form()

        if not cookie_header:
            cookie_header = f"userId={user_id};serviceToken={service_token}"

        session = async_create_clientsession(
            self.hass, auto_cleanup=False, timeout=aiohttp.ClientTimeout(total=15)
        )
        try:
            device_info = await self._validate_credentials(
                session, service_token, user_id, cookie_header
            )
        finally:
            await session.close()

        if not device_info:
            _LOGGER.warning("Manual Xiaomi credentials are invalid")
            self._errors["base"] = "manual_cookie_invalid"
            return self._show_manual_form()

        return self.async_create_entry(
            title=self._user or user_id,
            data={
                CONF_USERNAME: self._user or user_id,
                CONF_PASSWORD: self._password or "",
                "serviceToken": service_token,
                "userId": user_id,
                "cookies": cookie_header,
                "manual": True,
            },
        )

    async def _validate_credentials(
        self, session, service_token, user_id, cookie_header=""
    ):
        client = XiaomiCloudClient(
            session,
            CredentialManager(Credentials(service_token, user_id, cookie_header)),
        )
        try:
            return await client.validate_account()
        except XiaomiCloudError:
            return False

    def _show_config_form(self, user_input=None):
        username = str((user_input or {}).get(CONF_USERNAME, "")).strip()
        data_schema = OrderedDict()
        data_schema[vol.Required(CONF_USERNAME, default=username)] = str
        data_schema[vol.Optional(CONF_PASSWORD)] = str
        data_schema[vol.Optional("manual_input", default=False)] = bool
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(data_schema),
            errors=self._errors,
        )

    def _show_manual_form(self):
        data_schema = vol.Schema(
            {
                vol.Optional("serviceToken", default=""): str,
                vol.Optional("userId", default=""): str,
                vol.Optional("cookies", default=""): str,
            }
        )
        return self.async_show_form(
            step_id="manual",
            data_schema=data_schema,
            errors=self._errors,
        )

    async def async_step_import(self, user_input):
        """Import a config entry."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        return self.async_create_entry(title="configuration.yaml", data={})

    async def _check_existing(self, username):
        for entry in self._async_current_entries():
            if username == entry.data.get(CONF_USERNAME):
                return True
        return False


class XiaomiCloudOptionsFlow(config_entries.OptionsFlow):
    """Handle options."""

    async def async_step_init(self, user_input=None):
        """Manage the options."""
        return await self.async_step_user()

    async def async_step_user(self, user_input=None):
        """Handle the options step."""
        if user_input is None:
            return self._show_options_form()

        interval = user_input.get(
            CONF_SCAN_INTERVAL, self.config_entry.options.get(CONF_SCAN_INTERVAL, 60)
        )
        if type(interval) is not int or interval <= 0:
            return self._show_options_form(errors={"base": "invalid_scan_interval"})

        cookies = str(user_input.get("cookies", "")).strip()
        if cookies:
            parsed = parse_cookie_header(cookies)
            user_id = parsed.get("userId") or self.config_entry.data.get("userId")
            service_token = parsed.get("serviceToken") or self.config_entry.data.get(
                "serviceToken"
            )
            if not user_id or not service_token:
                return self._show_options_form(errors={"base": "manual_cookie_invalid"})

            session = async_create_clientsession(
                self.hass, auto_cleanup=False, timeout=aiohttp.ClientTimeout(total=15)
            )
            try:
                client = XiaomiCloudClient(
                    session,
                    CredentialManager(Credentials(service_token, user_id, cookies)),
                )
                try:
                    await client.validate_account()
                except XiaomiCloudError:
                    return self._show_options_form(
                        errors={"base": "manual_cookie_invalid"}
                    )
            finally:
                await session.close()

            # Persist the session into the entry data so the coordinator
            # picks it up after the reload triggered by the options change.
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={
                    **self.config_entry.data,
                    "cookies": cookies,
                    "serviceToken": service_token,
                    "userId": user_id,
                },
            )
            _LOGGER.info("Xiaomi Cloud cookies updated")

        options_data = {
            **self.config_entry.options,
            **{key: value for key, value in user_input.items() if key != "cookies"},
        }
        options_data.pop("cookies", None)
        return self.async_create_entry(title="", data=options_data)

    def _show_options_form(self, errors=None):
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self.config_entry.options.get(CONF_SCAN_INTERVAL, 60),
                    ): vol.All(int, vol.Range(min=1)),
                    vol.Optional(
                        CONF_COORDINATE_TYPE,
                        default=self.config_entry.options.get(
                            CONF_COORDINATE_TYPE, CONF_COORDINATE_TYPE_ORIGINAL
                        ),
                    ): vol.In(
                        [
                            CONF_COORDINATE_TYPE_BAIDU,
                            CONF_COORDINATE_TYPE_GOOGLE,
                            CONF_COORDINATE_TYPE_ORIGINAL,
                        ]
                    ),
                    vol.Optional(
                        CONF_LOST_PHONE,
                        default=self.config_entry.options.get(CONF_LOST_PHONE, ""),
                    ): str,
                    vol.Optional(
                        CONF_LOST_NOTIFY,
                        default=self.config_entry.options.get(CONF_LOST_NOTIFY, True),
                    ): bool,
                    vol.Optional("cookies", default=""): str,
                }
            ),
            errors=errors or {},
        )
