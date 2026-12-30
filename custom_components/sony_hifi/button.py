"""Explicit, non-retained commands for the selected Bluetooth device."""
from homeassistant.components.button import ButtonEntity
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import CONF_BASE_TOPIC
from .device_monitor import device_info

ACTIONS = {"disconnect": "mdi:bluetooth-off", "prepare_remove": "mdi:account-remove-outline",
           "confirm_remove": "mdi:check-bold", "cancel_remove": "mdi:close"}

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([BluetoothAction(entry, entry.runtime_data, action) for action in ACTIONS])
    monitor = entry.runtime_data.ir
    added = set()

    @callback
    def add_verified_buttons():
        if monitor.data is None:
            return
        new = [action for action in monitor.data.actions if action not in added]
        added.update(new)
        if new:
            async_add_entities([IRAction(entry, monitor, action) for action in new])

    entry.async_on_unload(monitor.coordinator.async_add_listener(add_verified_buttons))
    add_verified_buttons()

class BluetoothAction(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, monitor, action):
        super().__init__(monitor.coordinator)
        self.monitor = monitor
        self.action = action
        self._attr_translation_key = f"bluetooth_{action}"
        self._attr_unique_id = f"{entry.data[CONF_BASE_TOPIC]}_bluetooth_{action}"
        self._attr_icon = ACTIONS[action]
        self._attr_device_info = device_info(entry)

    @property
    def available(self):
        return super().available and bool(self.monitor.eligible(self.action))

    async def async_press(self):
        await self.monitor.command(self.action)

IR_ICONS = {
    "power_toggle": "mdi:power", "volume_up": "mdi:volume-plus", "volume_down": "mdi:volume-minus",
    "mute": "mdi:volume-mute", "function": "mdi:swap-horizontal", "md": "mdi:audio-input-rca",
    "cd": "mdi:disc", "tape": "mdi:cassette", "tuner": "mdi:radio",
    "play": "mdi:play", "pause": "mdi:pause", "stop": "mdi:stop",
    "next": "mdi:skip-next", "previous": "mdi:skip-previous",
}

class IRAction(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, monitor, action):
        super().__init__(monitor.coordinator)
        self.monitor = monitor
        self.action = action
        self._attr_translation_key = f"ir_{action}"
        self._attr_unique_id = f"{entry.data[CONF_BASE_TOPIC]}_ir_{action}"
        self._attr_device_info = device_info(entry)
        self._attr_icon = IR_ICONS[action]

    @property
    def available(self):
        return super().available and self.monitor.eligible(self.action)

    async def async_press(self):
        await self.monitor.command(self.action)
