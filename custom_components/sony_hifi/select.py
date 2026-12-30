"""Choose the specific Bluetooth device to manage."""
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import CONF_BASE_TOPIC
from .device_monitor import device_info

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([BluetoothDeviceSelect(entry, entry.runtime_data)])

class BluetoothDeviceSelect(CoordinatorEntity, SelectEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "bluetooth_device"
    _attr_icon = "mdi:bluetooth"

    def __init__(self, entry, monitor):
        super().__init__(monitor.coordinator)
        self.monitor = monitor
        self._attr_device_info = device_info(entry)
        self._attr_unique_id = f"{entry.data[CONF_BASE_TOPIC]}_bluetooth_device"

    @property
    def available(self):
        return super().available and self.monitor.data is not None

    @property
    def options(self):
        return list(self.monitor.data.labels()) if self.monitor.data else []

    @property
    def current_option(self):
        if self.monitor.data:
            return next((label for label, device_id in self.monitor.data.labels().items()
                         if device_id == self.monitor.selected), None)
        return None

    async def async_select_option(self, option):
        self.monitor.select(option)
