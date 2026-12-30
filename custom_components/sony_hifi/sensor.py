"""Local-push diagnostic entities for the Raspberry Pi."""
import logging
from time import time

from homeassistant.components import mqtt
from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory, PERCENTAGE, UnitOfTemperature, UnitOfTime, SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .const import CONF_BASE_TOPIC, CONTROLLER_DEVICE_ID, DEFAULT_BASE_TOPIC, DEVICE_NAME, DOMAIN
from .diagnostics_state import MAX_AGE, SERVICES, parse_snapshot

SENSORS = (
    SensorEntityDescription(
        key="temperature", translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="uptime", translation_key="uptime",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        icon="mdi:timer-outline",
    ),
    SensorEntityDescription(
        key="wifi_signal", translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="memory_percent", translation_key="memory_percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:memory",
    ),
    SensorEntityDescription(
        key="disk_percent", translation_key="disk_percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:harddisk",
    ),
    SensorEntityDescription(
        key="active_services", translation_key="active_services", icon="mdi:server",
    ),
)


class DiagnosticsMonitor:
    """One MQTT subscription pair and expiry timer shared by all sensors."""

    def __init__(self, hass, entry, base):
        self.hass = hass
        self.topic = f"{base}/diagnostics"
        self.coordinator = DataUpdateCoordinator(
            hass, logging.getLogger(__name__), config_entry=entry, name=f"{base} diagnostics"
        )
        self.online = False
        self.connected = mqtt.is_connected(hass)
        self.snapshot = None
        self.cancel_expiry = None

    @callback
    def refresh(self):
        self.coordinator.async_set_updated_data(self.snapshot if self.online and self.connected else None)

    @callback
    def cancel_timer(self):
        if self.cancel_expiry is not None:
            self.cancel_expiry()
            self.cancel_expiry = None

    @callback
    def expire(self, _now):
        self.cancel_expiry = None
        self.snapshot = None
        self.refresh()

    @callback
    def state_message(self, message):
        now = time()
        snapshot = parse_snapshot(message.payload, now)
        if snapshot is None or not self.connected:
            return
        if self.snapshot is not None and snapshot.timestamp < self.snapshot.timestamp:
            return
        self.cancel_timer()
        self.snapshot = snapshot
        delay = MAX_AGE - max(0, now - snapshot.timestamp)
        self.cancel_expiry = async_call_later(self.hass, delay, self.expire)
        self.refresh()

    @callback
    def availability_message(self, message):
        self.online = self.connected and message.payload == "online"
        if not self.online:
            self.cancel_timer()
            self.snapshot = None
        self.refresh()

    @callback
    def connection_changed(self, connected):
        self.connected = connected
        if not connected:
            self.online = False
            self.cancel_timer()
            self.snapshot = None
        self.refresh()

    async def subscribe(self, entry):
        entry.async_on_unload(self.cancel_timer)
        entry.async_on_unload(mqtt.async_subscribe_connection_status(self.hass, self.connection_changed))
        entry.async_on_unload(await mqtt.async_subscribe(
            self.hass, f"{self.topic}/availability", self.availability_message, qos=1,
        ))
        entry.async_on_unload(await mqtt.async_subscribe(
            self.hass, f"{self.topic}/state", self.state_message, qos=1,
        ))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback):
    base = entry.data[CONF_BASE_TOPIC]
    monitor = DiagnosticsMonitor(hass, entry, base)
    await monitor.subscribe(entry)
    async_add_entities([DiagnosticsSensor(entry, monitor.coordinator, description) for description in SENSORS]
                       + [BluetoothDeviceSensor(entry, entry.runtime_data, description) for description in DEVICE_SENSORS])


class DiagnosticsSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry, coordinator, description):
        super().__init__(coordinator)
        self.entity_description = description
        base = entry.data[CONF_BASE_TOPIC]
        self._attr_unique_id = f"{base}_diagnostic_{description.key}"
        identifiers = {(DOMAIN, base)}
        if base == DEFAULT_BASE_TOPIC:
            identifiers.add(("mqtt", CONTROLLER_DEVICE_ID))
        self._attr_device_info = DeviceInfo(
            identifiers=identifiers,
            name=DEVICE_NAME if base == DEFAULT_BASE_TOPIC else entry.title,
            manufacturer="Sony", model="CMT-GP7",
        )

    @property
    def available(self):
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self):
        snapshot = self.coordinator.data
        if snapshot is None:
            return None
        key = self.entity_description.key
        return snapshot.active_services if key == "active_services" else snapshot.values[key]

    @property
    def extra_state_attributes(self):
        snapshot = self.coordinator.data
        if self.entity_description.key == "active_services" and snapshot is not None:
            return {"total_services": len(SERVICES), **snapshot.services}
        return None


DEVICE_SENSORS = (
    SensorEntityDescription(key="bluetooth_connected_names", translation_key="bluetooth_connected_names",
                            icon="mdi:bluetooth-connect"),
    SensorEntityDescription(key="bluetooth_paired_count", translation_key="bluetooth_paired_count",
                            icon="mdi:devices"),
    SensorEntityDescription(key="bluetooth_pairing_remaining", translation_key="bluetooth_pairing_remaining",
                            device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.SECONDS,
                            icon="mdi:timer-outline"),
)


class BluetoothDeviceSensor(DiagnosticsSensor):
    def __init__(self, entry, monitor, description):
        super().__init__(entry, monitor.coordinator, description)
        self.monitor = monitor
        self._attr_unique_id = f"{entry.data[CONF_BASE_TOPIC]}_{description.key}"

    @property
    def native_value(self):
        snapshot = self.monitor.data
        if snapshot is None:
            return None
        key = self.entity_description.key
        if key == "bluetooth_pairing_remaining":
            return snapshot.pairing_remaining
        if key == "bluetooth_paired_count":
            return sum(d["paired"] for d in snapshot.devices)
        return ", ".join(d["name"] for d in snapshot.devices if d["connected"])[:255] or "—"

    @property
    def extra_state_attributes(self):
        snapshot = self.monitor.data
        if snapshot is None:
            return None
        key = self.entity_description.key
        if key == "bluetooth_pairing_remaining":
            return {"pairing_enabled": snapshot.pairing}
        if key == "bluetooth_paired_count":
            pending = snapshot.pending if self.monitor.eligible("confirm_remove") else None
            return {"devices": [d for d in snapshot.devices if d["paired"] or d["trusted"]],
                    "pending_removal": next((d["name"] for d in snapshot.devices
                                             if pending and d["id"] == pending["device_id"]), None),
                    "confirmation_seconds": pending["remaining"] if pending else 0}
        return {"devices": [d["name"] for d in snapshot.devices if d["connected"]],
                "count": sum(d["connected"] for d in snapshot.devices)}
