"""Tests for turning parcel events into geocoding queries, and for the geocoder cache."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.norwegian_parcel_tracker.api import ParcelEvent
from custom_components.norwegian_parcel_tracker.const import CARRIER_CAINIAO, CARRIER_POSTEN
from custom_components.norwegian_parcel_tracker.coordinator import PostenTrackingCoordinator
from custom_components.norwegian_parcel_tracker.geocoder import NominatimGeocoder


def _coord(carrier):
    coord = object.__new__(PostenTrackingCoordinator)
    coord._carrier = carrier
    return coord


def test_posten_event_with_postal_code_is_searched_in_norway():
    ev = ParcelEvent(description="x", location="7160 BJUGN", raw={"postalCode": "7160", "city": "BJUGN"})
    assert _coord(CARRIER_POSTEN)._geocode_query(ev) == ("7160", "BJUGN", "NO")


def test_posten_event_with_only_a_location_uses_its_last_word_in_norway():
    ev = ParcelEvent(description="x", location="Posten terminal OSLO", raw={})
    assert _coord(CARRIER_POSTEN)._geocode_query(ev) == ("", "OSLO", "NO")


def test_cainiao_place_is_searched_whole_and_worldwide():
    ev = ParcelEvent(description="[Shatian Town] Departed", location="Shatian Town", raw={})
    assert _coord(CARRIER_CAINIAO)._geocode_query(ev) == ("", "Shatian Town", None)


def test_event_without_any_place_has_no_query():
    ev = ParcelEvent(description="Import customs clearance started", location=None, raw={})
    assert _coord(CARRIER_CAINIAO)._geocode_query(ev) is None


def test_explicit_country_code_wins():
    ev = ParcelEvent(description="x", location=None, raw={"city": "Malmö", "countryCode": "SE"})
    assert _coord(CARRIER_POSTEN)._geocode_query(ev) == ("", "Malmö", "SE")


def _geocoder():
    g = object.__new__(NominatimGeocoder)
    g._store = MagicMock()
    g._store.async_delay_save = MagicMock()
    g._cache = {}
    g._loaded = True
    g._hass = MagicMock()
    return g


@pytest.mark.asyncio
async def test_failed_lookup_is_retried_not_cached():
    """A network error or HTTP error must not blank that place forever."""
    g = _geocoder()
    g._fetch = AsyncMock(side_effect=[(False, None), (True, (59.9, 10.9))])
    assert await g.geocode(None, "LØRENSKOG", None) is None
    assert await g.geocode(None, "LØRENSKOG", None) == (59.9, 10.9)
    assert g._fetch.await_count == 2


@pytest.mark.asyncio
async def test_answered_lookups_are_cached():
    g = _geocoder()
    g._fetch = AsyncMock(side_effect=[(True, (59.9, 10.9)), (True, None)])
    assert await g.geocode(None, "LØRENSKOG", None) == (59.9, 10.9)
    assert await g.geocode(None, "LØRENSKOG", None) == (59.9, 10.9)
    assert await g.geocode(None, "Nowhereville", None) is None
    assert await g.geocode(None, "Nowhereville", None) is None
    assert g._fetch.await_count == 2


@pytest.mark.asyncio
async def test_stored_empty_results_are_dropped_on_load():
    """Older versions stored failures as 'not found'; give those places another try."""
    g = _geocoder()
    g._loaded = False
    g._store.async_load = AsyncMock(return_value={"cache": {"||a": None, "no|7160|bjugn": [63.7, 9.8]}})
    await g.async_load()
    assert g._cache == {"no|7160|bjugn": (63.7, 9.8)}
