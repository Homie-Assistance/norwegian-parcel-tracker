from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CaiNiaoTrackingClient, CaiNiaoTrackingError,
    HelthjemTrackingClient, HelthjemTrackingError,
    PostenNotFoundError, PostenTrackingClient, PostenTrackingError,
)
from .const import (
    CONF_ADD_ANYWAY,
    CARRIER_CAINIAO,
    CARRIER_HELTHJEM,
    CARRIER_POSTEN,
    CONF_AUTO_DELETE_DELIVERED_HOURS,
    CONF_CALENDAR_ENTITY,
    CONF_CARRIER,
    CONF_CAR_ENABLED, CONF_CAR_H, CONF_CAR_L, CONF_CAR_W,
    CONF_CARRY_ENABLED, CONF_CARRY_H, CONF_CARRY_L, CONF_CARRY_W,
    CONF_CREATE_CALENDAR_EVENT,
    CONF_DEFAULT_CALENDAR_ENTITY,
    CONF_DEFAULT_CREATE_CALENDAR_EVENT,
    CONF_DEFAULT_NOTIFY_ALL_EVENTS,
    CONF_DEFAULT_NOTIFY_DELIVERED,
    CONF_DEFAULT_NOTIFY_TARGET,
    CONF_DEFAULT_STALE_CRITICAL_HOURS,
    CONF_DEFAULT_STALE_WARNING_HOURS,
    CONF_DISPLAY_NAME,
    CONF_EMAIL_AUTO_ADD,
    CONF_EMAIL_CHECK_PASSWORD_BREACH,
    CONF_EMAIL_DAYS_BACK,
    CONF_EMAIL_FOLDER,
    CONF_EMAIL_PASSWORD,
    CONF_EMAIL_POLL_INTERVAL_MINUTES,
    CONF_EMAIL_PORT,
    CONF_EMAIL_SENDER_ALLOWLIST,
    CONF_EMAIL_SERVER,
    CONF_EMAIL_USERNAME,
    CONF_ENTRY_TYPE,
    CONF_LANGUAGE,
    CONF_MAILBOX_ENABLED, CONF_MAILBOX_H, CONF_MAILBOX_L, CONF_MAILBOX_W,
    CONF_NOTIFY_ALL_EVENTS,
    CONF_NOTIFY_DELIVERED,
    CONF_NOTIFY_TARGET,
    CONF_STALE_CRITICAL_HOURS,
    CONF_STALE_WARNING_HOURS,
    CONF_TRACKING_NUMBER,
    DEFAULT_AUTO_DELETE_DELIVERED_HOURS,
    DEFAULT_CAR_H, DEFAULT_CAR_L, DEFAULT_CAR_W,
    DEFAULT_CARRY_H, DEFAULT_CARRY_L, DEFAULT_CARRY_W,
    DEFAULT_EMAIL_AUTO_ADD,
    DEFAULT_EMAIL_CHECK_PASSWORD_BREACH,
    DEFAULT_EMAIL_DAYS_BACK,
    DEFAULT_EMAIL_FOLDER,
    DEFAULT_EMAIL_POLL_INTERVAL_MINUTES,
    DEFAULT_EMAIL_PORT,
    DEFAULT_EMAIL_SENDER_ALLOWLIST,
    DEFAULT_MAILBOX_H, DEFAULT_MAILBOX_L, DEFAULT_MAILBOX_W,
    DOMAIN,
    ENTRY_TYPE_EMAIL_WATCHER,
    ENTRY_TYPE_GLOBAL,
    ENTRY_TYPE_PARCEL,
    GLOBAL_ENTRY_UNIQUE_ID,
    LANGUAGE_ENGLISH,
    LANGUAGE_NORWEGIAN,
)

_LOGGER = logging.getLogger(__name__)


def _optional_with_default(key: str, default: Any, validator: Any) -> tuple[Any, Any]:
    if default is None:
        return vol.Optional(key), validator
    return vol.Optional(key, default=default), validator


def _number_cm(max_val: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=max_val, step=1,
            unit_of_measurement="cm",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _number_hours(max_val: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=max_val, step=1,
            unit_of_measurement="h",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _notify_service_selector(hass) -> selector.SelectSelector:
    services = hass.services.async_services().get("notify", {})
    options = [
        selector.SelectOptionDict(value=f"notify.{svc}", label=f"notify.{svc}")
        for svc in sorted(services)
    ]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            mode=selector.SelectSelectorMode.DROPDOWN,
            custom_value=True,
        )
    )


def _build_global_schema(hass, opts: dict) -> vol.Schema:
    lang_selector = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=LANGUAGE_NORWEGIAN, label="Norsk (Bokmål)"),
                selector.SelectOptionDict(value=LANGUAGE_ENGLISH, label="English"),
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )
    entity_sel = selector.EntitySelector(
        selector.EntitySelectorConfig(domain="calendar", multiple=False)
    )
    notify_sel = _notify_service_selector(hass)

    schema_items: dict[Any, Any] = {
        vol.Optional(CONF_LANGUAGE, default=opts.get(CONF_LANGUAGE, LANGUAGE_NORWEGIAN)): lang_selector,
        # Mailbox
        vol.Optional(CONF_MAILBOX_ENABLED, default=bool(opts.get(CONF_MAILBOX_ENABLED, False))): bool,
        vol.Optional(CONF_MAILBOX_L, default=float(opts.get(CONF_MAILBOX_L, DEFAULT_MAILBOX_L))): _number_cm(100),
        vol.Optional(CONF_MAILBOX_W, default=float(opts.get(CONF_MAILBOX_W, DEFAULT_MAILBOX_W))): _number_cm(100),
        vol.Optional(CONF_MAILBOX_H, default=float(opts.get(CONF_MAILBOX_H, DEFAULT_MAILBOX_H))): _number_cm(100),
        # Car boot
        vol.Optional(CONF_CAR_ENABLED, default=bool(opts.get(CONF_CAR_ENABLED, False))): bool,
        vol.Optional(CONF_CAR_L, default=float(opts.get(CONF_CAR_L, DEFAULT_CAR_L))): _number_cm(300),
        vol.Optional(CONF_CAR_W, default=float(opts.get(CONF_CAR_W, DEFAULT_CAR_W))): _number_cm(300),
        vol.Optional(CONF_CAR_H, default=float(opts.get(CONF_CAR_H, DEFAULT_CAR_H))): _number_cm(300),
        # Carry by hand
        vol.Optional(CONF_CARRY_ENABLED, default=bool(opts.get(CONF_CARRY_ENABLED, False))): bool,
        vol.Optional(CONF_CARRY_L, default=float(opts.get(CONF_CARRY_L, DEFAULT_CARRY_L))): _number_cm(150),
        vol.Optional(CONF_CARRY_W, default=float(opts.get(CONF_CARRY_W, DEFAULT_CARRY_W))): _number_cm(150),
        vol.Optional(CONF_CARRY_H, default=float(opts.get(CONF_CARRY_H, DEFAULT_CARRY_H))): _number_cm(150),
        # Default notification/calendar settings
        vol.Optional(CONF_DEFAULT_NOTIFY_ALL_EVENTS, default=bool(opts.get(CONF_DEFAULT_NOTIFY_ALL_EVENTS, False))): bool,
        vol.Optional(CONF_DEFAULT_NOTIFY_DELIVERED, default=bool(opts.get(CONF_DEFAULT_NOTIFY_DELIVERED, True))): bool,
        vol.Optional(CONF_DEFAULT_CREATE_CALENDAR_EVENT, default=bool(opts.get(CONF_DEFAULT_CREATE_CALENDAR_EVENT, False))): bool,
        vol.Optional(CONF_DEFAULT_STALE_WARNING_HOURS, default=float(opts.get(CONF_DEFAULT_STALE_WARNING_HOURS, 24))): _number_hours(240),
        vol.Optional(CONF_DEFAULT_STALE_CRITICAL_HOURS, default=float(opts.get(CONF_DEFAULT_STALE_CRITICAL_HOURS, 72))): _number_hours(720),
        vol.Optional(CONF_AUTO_DELETE_DELIVERED_HOURS, default=int(opts.get(CONF_AUTO_DELETE_DELIVERED_HOURS, DEFAULT_AUTO_DELETE_DELIVERED_HOURS))): _number_hours(8760),
    }

    notify_key, notify_val = _optional_with_default(
        CONF_DEFAULT_NOTIFY_TARGET, opts.get(CONF_DEFAULT_NOTIFY_TARGET) or None, notify_sel
    )
    schema_items[notify_key] = notify_val

    cal_key, cal_val = _optional_with_default(
        CONF_DEFAULT_CALENDAR_ENTITY, opts.get(CONF_DEFAULT_CALENDAR_ENTITY) or None, entity_sel
    )
    schema_items[cal_key] = cal_val

    return vol.Schema(schema_items)


def _normalise_email_opts(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_EMAIL_SERVER: str(user_input[CONF_EMAIL_SERVER]).strip(),
        CONF_EMAIL_PORT: int(user_input.get(CONF_EMAIL_PORT, DEFAULT_EMAIL_PORT)),
        CONF_EMAIL_USERNAME: str(user_input[CONF_EMAIL_USERNAME]).strip(),
        CONF_EMAIL_PASSWORD: str(user_input[CONF_EMAIL_PASSWORD]),
        CONF_EMAIL_FOLDER: str(user_input.get(CONF_EMAIL_FOLDER, DEFAULT_EMAIL_FOLDER)).strip() or DEFAULT_EMAIL_FOLDER,
        CONF_EMAIL_POLL_INTERVAL_MINUTES: int(user_input.get(CONF_EMAIL_POLL_INTERVAL_MINUTES, DEFAULT_EMAIL_POLL_INTERVAL_MINUTES)),
        CONF_EMAIL_DAYS_BACK: int(user_input.get(CONF_EMAIL_DAYS_BACK, DEFAULT_EMAIL_DAYS_BACK)),
        CONF_EMAIL_AUTO_ADD: bool(user_input.get(CONF_EMAIL_AUTO_ADD, DEFAULT_EMAIL_AUTO_ADD)),
        CONF_EMAIL_SENDER_ALLOWLIST: str(user_input.get(CONF_EMAIL_SENDER_ALLOWLIST, DEFAULT_EMAIL_SENDER_ALLOWLIST)).strip(),
        CONF_EMAIL_CHECK_PASSWORD_BREACH: bool(user_input.get(CONF_EMAIL_CHECK_PASSWORD_BREACH, DEFAULT_EMAIL_CHECK_PASSWORD_BREACH)),
    }


def _build_email_schema(opts: dict[str, Any]) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_EMAIL_SERVER, default=opts.get(CONF_EMAIL_SERVER, "")): str,
        vol.Optional(CONF_EMAIL_PORT, default=int(opts.get(CONF_EMAIL_PORT, DEFAULT_EMAIL_PORT))): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=65535, step=1, mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Required(CONF_EMAIL_USERNAME, default=opts.get(CONF_EMAIL_USERNAME, "")): str,
        vol.Required(CONF_EMAIL_PASSWORD, default=opts.get(CONF_EMAIL_PASSWORD, "")): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
        vol.Optional(CONF_EMAIL_FOLDER, default=opts.get(CONF_EMAIL_FOLDER, DEFAULT_EMAIL_FOLDER)): str,
        vol.Optional(CONF_EMAIL_POLL_INTERVAL_MINUTES, default=int(opts.get(CONF_EMAIL_POLL_INTERVAL_MINUTES, DEFAULT_EMAIL_POLL_INTERVAL_MINUTES))): _number_hours(1440),
        vol.Optional(CONF_EMAIL_DAYS_BACK, default=int(opts.get(CONF_EMAIL_DAYS_BACK, DEFAULT_EMAIL_DAYS_BACK))): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=365, step=1, unit_of_measurement="days", mode=selector.NumberSelectorMode.BOX)
        ),
        vol.Optional(CONF_EMAIL_AUTO_ADD, default=bool(opts.get(CONF_EMAIL_AUTO_ADD, DEFAULT_EMAIL_AUTO_ADD))): bool,
        vol.Optional(CONF_EMAIL_SENDER_ALLOWLIST, default=str(opts.get(CONF_EMAIL_SENDER_ALLOWLIST, DEFAULT_EMAIL_SENDER_ALLOWLIST))): str,
        vol.Optional(CONF_EMAIL_CHECK_PASSWORD_BREACH, default=bool(opts.get(CONF_EMAIL_CHECK_PASSWORD_BREACH, DEFAULT_EMAIL_CHECK_PASSWORD_BREACH))): bool,
    })


async def _async_validate_imap(hass: Any, user_input: dict[str, Any]) -> dict[str, str]:
    import imaplib as _imaplib
    server = str(user_input.get(CONF_EMAIL_SERVER, "")).strip()
    port = int(user_input.get(CONF_EMAIL_PORT, DEFAULT_EMAIL_PORT))
    username = str(user_input.get(CONF_EMAIL_USERNAME, "")).strip()
    password = str(user_input.get(CONF_EMAIL_PASSWORD, ""))
    folder = str(user_input.get(CONF_EMAIL_FOLDER, DEFAULT_EMAIL_FOLDER)).strip() or DEFAULT_EMAIL_FOLDER

    if not server:
        return {"base": "email_server_required"}
    if not username:
        return {"base": "email_username_required"}

    def _try_connect() -> str | None:
        try:
            conn = _imaplib.IMAP4_SSL(server, port)
            conn.login(username, password)
            status, _ = conn.select(folder, readonly=True)
            conn.logout()
            if status != "OK":
                return "email_folder_not_found"
            return None
        except _imaplib.IMAP4.error:
            return "invalid_auth"
        except OSError:
            return "cannot_connect"

    error_key = await hass.async_add_executor_job(_try_connect)
    return {"base": error_key} if error_key else {}


def _guess_carrier_from_format(tracking_number: str) -> str | None:
    """Return the carrier name for tracking-number formats that can be identified unambiguously.

    Deliberately conservative: the international postal format (RR123456789NO) is shared
    by UPU members including PostNord, so it returns None rather than a confident but wrong
    carrier name.  Only Bring's proprietary JD/JVNO letter prefixes and Cainiao's LP/LX/RX/AP
    prefixes are truly unambiguous.
    """
    tn = re.sub(r"\s", "", tracking_number).upper()
    if re.match(r"^(JD\d|JVNO\d|JV\d)", tn):
        return "posten"
    # AliExpress / Cainiao: AP (no suffix) or LP/LX/RX with mandatory CN suffix.
    # AP numbers are Global Cainiao Shipping with no country suffix.
    # LP/LX/RX require CN because RX…NO etc. are UPU S10 postal numbers, not Cainiao.
    if re.match(r"^AP\d{9,18}$", tn):
        return "cainiao"
    if re.match(r"^(LP|LX|RX)\d{9,18}CN$", tn):
        return "cainiao"
    return None



class NorwegianParcelTrackerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 4

    def __init__(self) -> None:
        super().__init__()
        self._global_setup_done = False

    def _has_global_entry(self) -> bool:
        return any(
            e.unique_id == GLOBAL_ENTRY_UNIQUE_ID
            for e in self.hass.config_entries.async_entries(DOMAIN)
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        # Programmatic call from add_parcel service passes tracking data directly
        if user_input and CONF_TRACKING_NUMBER in user_input:
            return await self._async_validate_parcel(user_input)
        # First-time setup: show global settings before the parcel form
        if not self._global_setup_done and not self._has_global_entry():
            return await self.async_step_global()
        # Once global entry exists, offer a choice between parcel and email watcher
        return self.async_show_menu(
            step_id="user",
            menu_options={"add_parcel": "Add parcel", "email_watcher": "Set up email watcher"},
        )

    async def async_step_add_parcel(self, user_input: dict[str, Any] | None = None):
        return await self._async_show_parcel_form()

    async def async_step_global(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            self._global_setup_done = True
            self.hass.async_create_task(
                self.hass.config_entries.flow.async_init(
                    DOMAIN,
                    context={"source": "create_global"},
                    data=user_input,
                )
            )
            return await self._async_show_parcel_form()

        # Auto-detect a sensible default language from the HA system language
        default_lang = (
            LANGUAGE_ENGLISH
            if (self.hass.config.language or "nb")[:2].lower() == "en"
            else LANGUAGE_NORWEGIAN
        )
        schema = _build_global_schema(self.hass, {CONF_LANGUAGE: default_lang})
        return self.async_show_form(step_id="global", data_schema=schema)

    async def async_step_create_global(self, user_input: dict[str, Any] | None = None):
        await self.async_set_unique_id(GLOBAL_ENTRY_UNIQUE_ID)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Norwegian Parcel Tracker — Settings",
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_GLOBAL},
            options=user_input or {},
        )

    async def _async_show_parcel_form(self, errors: dict | None = None, placeholders: dict | None = None):
        schema = vol.Schema({
            vol.Required(CONF_TRACKING_NUMBER): str,
            vol.Optional(CONF_DISPLAY_NAME): str,
        })
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors or {},
            description_placeholders=placeholders or None,
        )

    async def _async_validate_parcel(self, user_input: dict[str, Any]):
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        tracking_number = str(user_input[CONF_TRACKING_NUMBER]).strip()
        await self.async_set_unique_id(tracking_number.upper())
        self._abort_if_unique_id_configured()

        session = async_get_clientsession(self.hass)
        parcel = None
        carrier = CARRIER_POSTEN

        try:
            parcel = await HelthjemTrackingClient(session).async_get_tracking(tracking_number)
            carrier = CARRIER_HELTHJEM
        except HelthjemTrackingError:
            pass
        except Exception:
            pass

        carrier_hint = _guess_carrier_from_format(tracking_number)

        if parcel is None and carrier_hint == "cainiao":
            try:
                parcel = await CaiNiaoTrackingClient(session).async_get_tracking(tracking_number)
                carrier = CARRIER_CAINIAO
            except CaiNiaoTrackingError:
                errors["base"] = "cainiao_cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error validating Cainiao tracking number")
                errors["base"] = "unknown"

        if parcel is None and not errors:
            try:
                language = "en" if (self.hass.config.language or "")[:2].lower() == "en" else None
                parcel = await PostenTrackingClient(session).async_get_tracking(tracking_number, language)
                carrier = CARRIER_POSTEN
            except PostenNotFoundError as err:
                # Posten answered and has no such shipment: pass its own message on.
                errors["base"] = "posten_not_found"
                placeholders["carrier_message"] = str(err)
            except PostenTrackingError:
                if carrier_hint == "helthjem":
                    errors["base"] = "helthjem_cannot_connect"
                elif carrier_hint == "posten":
                    errors["base"] = "cannot_connect"
                else:
                    errors["base"] = "unsupported_tracking_number"
            except Exception:
                _LOGGER.exception("Unexpected error validating tracking number")
                errors["base"] = "unknown"

        # The user chose to track a number Posten does not know yet (for example a
        # parcel still abroad). The coordinator lists it as awaiting until Posten has it.
        add_unknown = (
            parcel is None
            and errors.get("base") == "posten_not_found"
            and bool(user_input.get(CONF_ADD_ANYWAY))
        )
        if add_unknown:
            carrier = CARRIER_POSTEN

        if parcel is not None or add_unknown:
            display_name = str(user_input.get(CONF_DISPLAY_NAME) or "").strip()
            if carrier == CARRIER_CAINIAO:
                carrier_label = "AliExpress"
            elif carrier == CARRIER_HELTHJEM:
                carrier_label = "Helthjem"
            else:
                carrier_label = "Posten"
            sender_name = parcel.sender_name if parcel is not None else None
            title = display_name or sender_name or f"{carrier_label} {tracking_number}"
            return self.async_create_entry(
                title=title,
                data={
                    CONF_TRACKING_NUMBER: tracking_number,
                    CONF_DISPLAY_NAME: display_name,
                    CONF_ENTRY_TYPE: ENTRY_TYPE_PARCEL,
                    CONF_CARRIER: carrier,
                },
            )

        return await self._async_show_parcel_form(errors, placeholders)

    async def async_step_integration_discovery(self, discovery_info: dict[str, Any]):
        """Handle a tracking number queued for approval by the email watcher."""
        tracking_number = str(discovery_info.get("tracking_number", "")).upper()
        if not tracking_number:
            return self.async_abort(reason="no_tracking_number")
        await self.async_set_unique_id(tracking_number)
        self._abort_if_unique_id_configured()
        self.context["tracking_number"] = tracking_number
        return await self.async_step_confirm_discovery()

    async def async_step_confirm_discovery(self, user_input: dict[str, Any] | None = None):
        """Confirm or ignore a tracking number found by the email watcher."""
        tracking_number = self.context.get("tracking_number", "")
        if user_input is not None:
            return await self._async_validate_parcel({CONF_TRACKING_NUMBER: tracking_number})
        return self.async_show_form(
            step_id="confirm_discovery",
            description_placeholders={"tracking_number": tracking_number},
            data_schema=vol.Schema({}),
        )

    async def async_step_email_watcher(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await _async_validate_imap(self.hass, user_input)
            if not errors:
                username = str(user_input[CONF_EMAIL_USERNAME]).strip()
                server = str(user_input[CONF_EMAIL_SERVER]).strip()
                await self.async_set_unique_id(f"email_{username}@{server}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Email watcher — {username}",
                    data={CONF_ENTRY_TYPE: ENTRY_TYPE_EMAIL_WATCHER},
                    options=_normalise_email_opts(user_input),
                )

        return self.async_show_form(
            step_id="email_watcher",
            data_schema=_build_email_schema({}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        if config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_GLOBAL:
            return NorwegianParcelTrackerGlobalOptionsFlow(config_entry)
        if config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_EMAIL_WATCHER:
            return NorwegianParcelTrackerEmailWatcherOptionsFlow(config_entry)
        return NorwegianParcelTrackerOptionsFlow(config_entry)


class NorwegianParcelTrackerGlobalOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        return await self.async_step_global_settings(user_input)

    async def async_step_global_settings(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        opts = dict(self._config_entry.options)
        schema = _build_global_schema(self.hass, opts)
        return self.async_show_form(step_id="global_settings", data_schema=schema)


class NorwegianParcelTrackerOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    def _get_global_options(self) -> dict:
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.unique_id == GLOBAL_ENTRY_UNIQUE_ID:
                return dict(entry.options or {})
        return {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = dict(self._config_entry.options)
        g = self._get_global_options()

        # Pre-fill with per-parcel saved values, falling back to global defaults
        eff_notify = opts.get(CONF_NOTIFY_TARGET) or g.get(CONF_DEFAULT_NOTIFY_TARGET)
        eff_calendar = opts.get(CONF_CALENDAR_ENTITY) or g.get(CONF_DEFAULT_CALENDAR_ENTITY)
        eff_notify_all = opts.get(CONF_NOTIFY_ALL_EVENTS, g.get(CONF_DEFAULT_NOTIFY_ALL_EVENTS, False))
        eff_notify_del = opts.get(CONF_NOTIFY_DELIVERED, g.get(CONF_DEFAULT_NOTIFY_DELIVERED, True))
        eff_create_cal = opts.get(CONF_CREATE_CALENDAR_EVENT, g.get(CONF_DEFAULT_CREATE_CALENDAR_EVENT, False))
        eff_warn = opts.get(CONF_STALE_WARNING_HOURS, g.get(CONF_DEFAULT_STALE_WARNING_HOURS, 24))
        eff_crit = opts.get(CONF_STALE_CRITICAL_HOURS, g.get(CONF_DEFAULT_STALE_CRITICAL_HOURS, 72))

        schema_items: dict[Any, Any] = {}

        notify_key, notify_val = _optional_with_default(
            CONF_NOTIFY_TARGET, eff_notify or None, _notify_service_selector(self.hass)
        )
        schema_items[notify_key] = notify_val

        cal_key, cal_val = _optional_with_default(
            CONF_CALENDAR_ENTITY, eff_calendar or None,
            selector.EntitySelector(selector.EntitySelectorConfig(domain="calendar", multiple=False)),
        )
        schema_items[cal_key] = cal_val

        schema_items[vol.Optional(CONF_NOTIFY_ALL_EVENTS, default=bool(eff_notify_all))] = bool
        schema_items[vol.Optional(CONF_NOTIFY_DELIVERED, default=bool(eff_notify_del))] = bool
        schema_items[vol.Optional(CONF_CREATE_CALENDAR_EVENT, default=bool(eff_create_cal))] = bool
        schema_items[vol.Optional(CONF_STALE_WARNING_HOURS, default=float(eff_warn))] = _number_hours(240)
        schema_items[vol.Optional(CONF_STALE_CRITICAL_HOURS, default=float(eff_crit))] = _number_hours(720)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_items),
            description_placeholders={
                "restart_note": (
                    "After changing notification or calendar settings, reload the "
                    "integration or restart Home Assistant if existing entities do "
                    "not update immediately."
                )
            },
        )


class NorwegianParcelTrackerEmailWatcherOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        return await self.async_step_email_settings(user_input)

    async def async_step_email_settings(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = await _async_validate_imap(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="", data=_normalise_email_opts(user_input))

        opts = dict(self._config_entry.options)
        return self.async_show_form(
            step_id="email_settings",
            data_schema=_build_email_schema(opts),
            errors=errors,
        )
