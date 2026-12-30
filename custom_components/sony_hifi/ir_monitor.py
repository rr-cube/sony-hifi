"""MQTT local-push monitor: verified IR commands only, no assumed device state."""
import json
import logging
import secrets
from time import time
from homeassistant.components import mqtt
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from .ir_state import MAX_AGE, parse_snapshot

class IRMonitor:
    def __init__(self, hass, entry, base):
        self.hass = hass
        self.topic = f"{base}/ir"
        self.coordinator = DataUpdateCoordinator(hass, logging.getLogger(__name__),
                                                 config_entry=entry, name=f"{base} IR")
        self.connected = mqtt.is_connected(hass)
        self.online = False
        self.snapshot = None
        self.cancel_expiry = None

    @property
    def data(self):
        return self.snapshot if self.online and self.connected else None

    @callback
    def refresh(self):
        self.coordinator.async_set_updated_data(self.data)

    @callback
    def clear(self):
        if self.cancel_expiry is not None:
            self.cancel_expiry()
            self.cancel_expiry = None
        self.snapshot = None
        self.refresh()

    @callback
    def expire(self, _now):
        self.clear()

    @callback
    def state_message(self, message):
        now = time()
        snapshot = parse_snapshot(message.payload, now)
        if not self.connected or snapshot is None or (self.snapshot and snapshot.timestamp < self.snapshot.timestamp):
            return
        if self.cancel_expiry is not None:
            self.cancel_expiry()
        self.snapshot = snapshot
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
        for suffix, handler in (("availability", self.availability_message), ("state", self.state_message)):
            entry.async_on_unload(await mqtt.async_subscribe(self.hass, f"{self.topic}/{suffix}", handler, qos=1))

    def eligible(self, action):
        return self.data is not None and time() - self.data.timestamp < MAX_AGE and action in self.data.actions

    async def command(self, action):
        if not self.eligible(action):
            raise HomeAssistantError("IR command is not verified or the IR bridge is offline")
        payload = {"action":action, "session":self.data.session, "request_id":secrets.token_hex(12),
                   "issued_at":time()}
        await mqtt.async_publish(self.hass, f"{self.topic}/set", json.dumps(payload), qos=0, retain=False)
