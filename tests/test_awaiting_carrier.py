"""Tests for parcels added before the carrier knows the tracking number."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.norwegian_parcel_tracker.api import (
    ParcelData,
    PostenNotFoundError,
    PostenTrackingError,
)
from custom_components.norwegian_parcel_tracker.const import STATUS_AWAITING_CARRIER
from custom_components.norwegian_parcel_tracker.coordinator import PostenTrackingCoordinator

try:
    from homeassistant.helpers.update_coordinator import UpdateFailed
except Exception:  # pragma: no cover
    UpdateFailed = Exception


def _make_coord(previous: ParcelData | None, error: Exception):
    coord = object.__new__(PostenTrackingCoordinator)
    coord.hass = MagicMock()
    coord.hass.config.language = "en"
    coord.hass.config_entries.async_entries.return_value = []
    coord.entry = MagicMock()
    coord.entry.data = {}
    coord.tracking_number = "370722152795666400"
    coord.data = previous
    coord._refreshing = False
    coord.client = MagicMock()
    coord.client.async_get_tracking = AsyncMock(side_effect=error)
    return coord


@pytest.mark.asyncio
async def test_unknown_number_on_first_poll_becomes_awaiting():
    coord = _make_coord(None, PostenNotFoundError("Sorry, we didn't find a shipment"))
    parcel = await coord._async_update_data()
    assert parcel.tracking_number == "370722152795666400"
    assert parcel.current_status == STATUS_AWAITING_CARRIER
    assert parcel.status_description
    assert parcel.events == []
    assert parcel.is_delivered is False


@pytest.mark.asyncio
async def test_awaiting_parcel_stays_awaiting_while_still_unknown():
    waiting = ParcelData(tracking_number="370722152795666400", current_status=STATUS_AWAITING_CARRIER)
    coord = _make_coord(waiting, PostenNotFoundError("not found"))
    parcel = await coord._async_update_data()
    assert parcel.current_status == STATUS_AWAITING_CARRIER


@pytest.mark.asyncio
async def test_known_parcel_that_disappears_keeps_its_data():
    """A parcel with real data must not be replaced by the awaiting placeholder."""
    known = ParcelData(tracking_number="370722152795666400", current_status="IN_TRANSIT")
    coord = _make_coord(known, PostenNotFoundError("not found"))
    with pytest.raises(Exception) as exc:
        await coord._async_update_data()
    assert not isinstance(exc.value, PostenNotFoundError)


@pytest.mark.asyncio
async def test_other_carrier_errors_still_fail_the_update():
    coord = _make_coord(None, PostenTrackingError("Posten returned HTTP 503"))
    with pytest.raises(Exception):
        await coord._async_update_data()
