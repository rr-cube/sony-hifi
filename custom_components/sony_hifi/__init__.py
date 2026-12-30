"""Sony HiFi integration using Home Assistant's existing MQTT client."""

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import CONF_BASE_TOPIC
from .device_monitor import DeviceMonitor
from .ir_monitor import IRMonitor

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SENSOR, Platform.SELECT, Platform.BUTTON]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the media player and diagnostics when MQTT is ready."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("Configure the MQTT integration first")
    entry.runtime_data = DeviceMonitor(hass, entry, entry.data[CONF_BASE_TOPIC])
    await entry.runtime_data.subscribe(entry)
    entry.runtime_data.ir = IRMonitor(hass, entry, entry.data[CONF_BASE_TOPIC])
    await entry.runtime_data.ir.subscribe(entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the media player, diagnostics, and MQTT subscriptions."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
