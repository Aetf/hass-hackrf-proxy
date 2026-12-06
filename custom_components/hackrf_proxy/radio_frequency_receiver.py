"""Radio frequency receiver for HackRF Proxy: what the daemon hears.

Its own module so that the platform can import it only on Home Assistant
releases that have receiver entities (2026.11 on).
"""

from __future__ import annotations

from typing import Any, override

from hackrf_proxy_client import ProxyClient
from homeassistant.components.radio_frequency import (
    RadioFrequencyReceivedSignal,
    RadioFrequencyReceiverEntity,
)
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import HackrfProxyConfigEntry
from .const import DOMAIN, FREQUENCY_RANGE, SIGNAL_RX_FRAME


class HackrfProxyReceiver(RadioFrequencyReceiverEntity):
    """A hackrf-proxyd daemon, as a receiver."""

    _attr_has_entity_name = True

    def __init__(self, entry: HackrfProxyConfigEntry) -> None:
        """Initialize the entity."""
        self._client: ProxyClient = entry.runtime_data
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_receiver"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    @override
    def supported_frequency_ranges(self) -> list[tuple[int, int]]:
        """Return the radio's tuning range, as the transmitter does.

        Which frequencies the daemon listens on is the daemon's configuration;
        the entity reports what the hardware can be tuned to.
        """
        return [FREQUENCY_RANGE]

    @property
    @override
    def available(self) -> bool:
        """Whether the daemon is reachable and its radio is working."""
        return self._client.available

    @override
    async def async_added_to_hass(self) -> None:
        """Hand on every frame the daemon reports, and follow its availability."""
        await super().async_added_to_hass()

        @callback
        def availability_changed(_available: bool) -> None:
            self.async_write_ha_state()

        @callback
        def on_frame(frame: dict[str, Any]) -> None:
            self._handle_received_signal(
                RadioFrequencyReceivedSignal(
                    timings=list(frame.get("timings", [])),
                    frequency=frame.get("frequency"),
                )
            )

        self.async_on_remove(self._client.add_availability_listener(availability_changed))
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_RX_FRAME.format(self._entry_id), on_frame)
        )
