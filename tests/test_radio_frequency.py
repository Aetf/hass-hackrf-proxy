"""The radio's entities: what the daemon hears reaches receiver subscribers."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from awesomeversion import AwesomeVersion
from homeassistant.components.radio_frequency import (
    RadioFrequencyReceivedSignal,
    async_subscribe_receiver,
)
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hackrf_proxy.const import DOMAIN, SIGNAL_RX_FRAME

FREQUENCY = 315_000_000
TIMINGS = [1350, -450, 450, -6000]
FRAME: dict[str, Any] = {"frequency": FREQUENCY, "timings": TIMINGS}


class FakeClient:
    """The slice of ProxyClient the platform touches."""

    def __init__(
        self, _session: object, _host: str, _port: int, *, on_rx_frame: Callable[..., None]
    ) -> None:
        self.on_rx_frame = on_rx_frame
        self.available = True
        self.device = "HackRF One r9"
        self.daemon_version = "0.2.0"
        self._listeners: list[Callable[[bool], None]] = []

    async def async_start(self) -> None:
        return

    async def async_stop(self) -> None:
        return

    async def async_wait_connected(self, _timeout: float) -> None:
        return

    def add_availability_listener(self, listener: Callable[[bool], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def set_available(self, available: bool) -> None:
        self.available = available
        for listener in list(self._listeners):
            listener(available)


@pytest.fixture
def clients() -> Iterator[list[FakeClient]]:
    """Every client the integration makes, with only the radio platform set up."""
    made: list[FakeClient] = []

    def make(*args: Any, **kwargs: Any) -> FakeClient:
        made.append(FakeClient(*args, **kwargs))
        return made[-1]

    with (
        patch("custom_components.hackrf_proxy.ProxyClient", side_effect=make),
        patch("custom_components.hackrf_proxy.PLATFORMS", [Platform.RADIO_FREQUENCY]),
    ):
        yield made


async def set_up(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "radio.local", CONF_PORT: 8765})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def receiver_of(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "radio_frequency", DOMAIN, f"{entry.entry_id}_receiver"
    )
    assert entity_id is not None
    return entity_id


async def test_frames_the_daemon_hears_reach_receiver_subscribers(
    hass: HomeAssistant, clients: list[FakeClient]
) -> None:
    entry = await set_up(hass)
    heard: list[RadioFrequencyReceivedSignal] = []
    unsubscribe = async_subscribe_receiver(hass, receiver_of(hass, entry), heard.append)

    clients[0].on_rx_frame(FRAME)
    unsubscribe()

    assert heard == [RadioFrequencyReceivedSignal(timings=TIMINGS, frequency=FREQUENCY)]


async def test_frames_still_go_out_on_the_signal(
    hass: HomeAssistant, clients: list[FakeClient]
) -> None:
    """legacy: consumers that predate receiver entities subscribe to the signal."""
    entry = await set_up(hass)
    heard: list[dict[str, Any]] = []

    # A plain function would be run in the executor, after the assertion.
    @callback
    def on_frame(frame: dict[str, Any]) -> None:
        heard.append(frame)

    async_dispatcher_connect(hass, SIGNAL_RX_FRAME.format(entry.entry_id), on_frame)

    clients[0].on_rx_frame(FRAME)

    assert heard == [FRAME]


async def test_the_receiver_follows_the_radio(
    hass: HomeAssistant, clients: list[FakeClient]
) -> None:
    entry = await set_up(hass)
    entity_id = receiver_of(hass, entry)

    clients[0].set_available(False)
    state = hass.states.get(entity_id)
    assert state is not None and state.state == STATE_UNAVAILABLE

    clients[0].set_available(True)
    state = hass.states.get(entity_id)
    assert state is not None and state.state != STATE_UNAVAILABLE


async def test_releases_without_receiver_entities_get_the_transmitter_alone(
    hass: HomeAssistant, clients: list[FakeClient]
) -> None:
    with patch(
        "custom_components.hackrf_proxy.radio_frequency._HAS_RECEIVER_ENTITIES", False
    ):
        entry = await set_up(hass)

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert [e.unique_id for e in entities] == [entry.entry_id]


def test_the_receiver_is_unconditional_once_the_minimum_reaches_2026_11() -> None:
    """Tripwire: from a 2026.11 minimum every supported release has receiver
    entities; import the receiver at the top of the platform and add it always.
    """
    hacs = json.loads((Path(__file__).parents[1] / "hacs.json").read_text())
    if AwesomeVersion(hacs["homeassistant"]) >= AwesomeVersion("2026.11.0"):
        pytest.fail("the minimum Home Assistant has receiver entities: drop the legacy check")
