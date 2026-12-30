"""One shared device inventory, selection and command session per config entry."""
import json
import logging
import secrets
from time import time, monotonic

from homeassistant.components import mqtt
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import CONF_BASE_TOPIC, CONTROLLER_DEVICE_ID, DEFAULT_BASE_TOPIC, DEVICE_NAME, DOMAIN
from .device_state import MAX_AGE, parse_snapshot

def device_info(entry):
    base = entry.data[CONF_BASE_TOPIC]
    identifiers = {(DOMAIN, base)}
    if base == DEFAULT_BASE_TOPIC:
        identifiers.add(("mqtt", CONTROLLER_DEVICE_ID))
    return DeviceInfo(identifiers=identifiers, name=DEVICE_NAME if base == DEFAULT_BASE_TOPIC else entry.title,
                      manufacturer="Sony", model="CMT-GP7")

class DeviceMonitor:
    def __init__(self, hass, entry, base):
        self.hass = hass
        self.topic = f"{base}/bluetooth/devices"
        self.coordinator = DataUpdateCoordinator(hass, logging.getLogger(__name__), config_entry=entry,
                                                 name=f"{base} Bluetooth devices")
        self.connected = mqtt.is_connected(hass)
        self.online = False
        self.snapshot = None
        self.selected = None
        self.prepared = None
        self.cancel_expiry = None
        self.cancel_pending = None

    @property
    def data(self):
        return self.snapshot if self.online and self.connected else None

    @callback
    def refresh(self):
        self.coordinator.async_set_updated_data(self.data)

    @callback
    def clear_prepared(self):
        self.prepared = None
        if self.cancel_pending is not None:
            self.cancel_pending()
            self.cancel_pending = None

    @callback
    def clear(self):
        if self.cancel_expiry is not None:
            self.cancel_expiry()
            self.cancel_expiry = None
        self.snapshot = self.selected = None
        self.clear_prepared()
        self.refresh()

    @callback
    def expire(self, _now):
        self.clear()

    @callback
    def expire_pending(self, _now):
        self.clear_prepared()
        self.refresh()

    @callback
    def state_message(self, message):
        now = time()
        snapshot = parse_snapshot(message.payload, now)
        if snapshot is None or not self.connected:
            return
        if self.snapshot and snapshot.timestamp < self.snapshot.timestamp:
            return
        if self.cancel_expiry is not None:
            self.cancel_expiry()
        if self.snapshot and self.snapshot.revision != snapshot.revision:
            self.clear_prepared()
        self.snapshot = snapshot
        if self.selected not in {d["id"] for d in snapshot.devices}:
            self.selected = None
            self.clear_prepared()
        self.cancel_expiry = async_call_later(self.hass, MAX_AGE - max(0, now - snapshot.timestamp), self.expire)
        self.refresh()

    @callback
    def availability_message(self, message):
        self.online = self.connected and message.payload == "online"
        if not self.online:
            self.clear()
        else:
            self.refresh()

    @callback
    def connection_changed(self, connected):
        self.connected = connected
        if not connected:
            self.online = False
            self.clear()
        else:
            self.refresh()

    async def subscribe(self, entry):
        entry.async_on_unload(self.clear)
        entry.async_on_unload(mqtt.async_subscribe_connection_status(self.hass, self.connection_changed))
        for suffix, callback_fn in (("availability", self.availability_message), ("state", self.state_message)):
            entry.async_on_unload(await mqtt.async_subscribe(self.hass, f"{self.topic}/{suffix}", callback_fn, qos=1))

    @callback
    def select(self, label):
        if self.data is None or label not in self.data.labels():
            raise HomeAssistantError("Bluetooth device is no longer available")
        selected = self.data.labels()[label]
        if selected != self.selected:
            self.clear_prepared()
        self.selected = selected
        self.refresh()

    def eligible(self, action):
        snapshot = self.data
        device = next((d for d in snapshot.devices if d["id"] == self.selected), None) if snapshot else None
        if not device:
            return False
        if action == "disconnect":
            return device["connected"]
        if action == "prepare_remove":
            return (device["paired"] or device["trusted"]) and self.prepared is None
        if action not in ("confirm_remove", "cancel_remove") or not self.prepared or not snapshot.pending:
            return False
        device_id, revision, request_id, deadline = self.prepared
        return (device_id == self.selected == snapshot.pending["device_id"] and revision == snapshot.revision
                and request_id == snapshot.pending["request_id"] and monotonic() < deadline
                and time() - snapshot.timestamp < snapshot.pending["remaining"])

    async def command(self, action):
        if not self.eligible(action):
            raise HomeAssistantError("Bluetooth action unavailable; select a device or prepare removal again")
        snapshot = self.data
        request_id = self.prepared[2] if action in ("confirm_remove", "cancel_remove") else secrets.token_hex(12)
        payload = {"command": action, "device_id": self.selected, "revision": snapshot.revision, "request_id": request_id}
        if action == "prepare_remove":
            self.clear_prepared()
            self.prepared = (self.selected, snapshot.revision, request_id, monotonic() + 20)
            self.cancel_pending = async_call_later(self.hass, 20, self.expire_pending)
        try:
            await mqtt.async_publish(self.hass, f"{self.topic}/set", json.dumps(payload), qos=0, retain=False)
        except Exception:
            self.clear_prepared()
            self.refresh()
            raise
        if action != "prepare_remove":
            self.clear_prepared()
        self.refresh()
