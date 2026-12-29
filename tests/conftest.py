import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

# Stub homeassistant and voluptuous so api.py can be imported without a full HA install
for mod in [
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.device_tracker",
    "homeassistant.components.frontend",
    "homeassistant.components.http",
    "homeassistant.components.panel_custom",
    "homeassistant.config_entries",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.config_validation",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.dispatcher",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.selector",
    "homeassistant.helpers.storage",
    "homeassistant.util",
    "homeassistant.util.dt",
    "voluptuous",
]:
    sys.modules.setdefault(mod, MagicMock())

# data_entry_flow needs a real FlowResultType enum value for __init__.py
_def_module = types.ModuleType("homeassistant.data_entry_flow")
class _FlowResultType:
    CREATE_ENTRY = "create_entry"
    ABORT        = "abort"
    FORM         = "form"
_def_module.FlowResultType = _FlowResultType
sys.modules["homeassistant.data_entry_flow"] = _def_module

# homeassistant.exceptions needs real exception classes so pytest.raises works.
# ServiceValidationError keeps its translation kwargs as attributes, as in real HA.
_exc_module = types.ModuleType("homeassistant.exceptions")
class ServiceValidationError(Exception):
    def __init__(self, *args, translation_domain=None, translation_key=None, translation_placeholders=None):
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders
class HomeAssistantError(Exception):
    pass
_exc_module.ServiceValidationError = ServiceValidationError
_exc_module.HomeAssistantError = HomeAssistantError
sys.modules["homeassistant.exceptions"] = _exc_module

# DataUpdateCoordinator must be a real class (not a MagicMock instance) so that
# PostenTrackingCoordinator inherits from it correctly and becomes a real type.
class _StubDataUpdateCoordinator:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass=None, logger=None, *, name="", update_interval=None, config_entry=None):
        pass

    def async_update_listeners(self):
        pass


_stub_udc_module = types.ModuleType("homeassistant.helpers.update_coordinator")
_stub_udc_module.DataUpdateCoordinator = _StubDataUpdateCoordinator
_stub_udc_module.UpdateFailed = Exception
sys.modules["homeassistant.helpers.update_coordinator"] = _stub_udc_module

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))
