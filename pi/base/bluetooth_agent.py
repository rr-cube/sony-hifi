#!/usr/bin/env python3
"""BlueZ pairing agent: new devices only during the explicit pairing window."""
import dbus
import dbus.service
import dbus.mainloop.glib
from gi.repository import GLib

BLUEZ = "org.bluez"
AGENT_PATH = "/sony/hifi/agent"
AGENT_IFACE = "org.bluez.Agent1"
PROPS = "org.freedesktop.DBus.Properties"
ADAPTER = "/org/bluez/hci0"
AUDIO_UUIDS = {
    f"0000{short}-0000-1000-8000-00805f9b34fb"
    for short in ("110a", "110b", "110c", "110d", "110e", "110f")
}


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


class Agent(dbus.service.Object):
    def properties(self, path):
        return dbus.Interface(bus.get_object(BLUEZ, path), PROPS)

    def pairing_allowed(self):
        adapter = self.properties(ADAPTER)
        return bool(
            adapter.Get("org.bluez.Adapter1", "Pairable")
            and adapter.Get("org.bluez.Adapter1", "Discoverable")
        )

    def check_device(self, device):
        if not str(device).startswith(ADAPTER + "/dev_"):
            raise Rejected("Unsupported adapter")
        props = self.properties(device)
        if props.Get("org.bluez.Device1", "Trusted") and props.Get("org.bluez.Device1", "Paired"):
            return
        if not self.pairing_allowed():
            raise Rejected("Pairing mode is disabled")

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Release(self):
        loop.quit()

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        if not self.pairing_allowed():
            raise Rejected("Pairing mode is disabled")
        self.check_device(device)
        print("Pairing authorized", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        if not self.pairing_allowed():
            raise Rejected("Pairing mode is disabled")
        self.check_device(device)
        print("Pairing confirmed", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        if str(uuid).lower() not in AUDIO_UUIDS:
            raise Rejected("Unsupported service")
        self.check_device(device)

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Cancel(self):
        print("Pairing cancelled", flush=True)


def properties_changed(interface, changed, invalidated, path):
    if interface != "org.bluez.Device1" or not str(path).startswith(ADAPTER + "/dev_"):
        return
    try:
        if changed.get("Paired", False) and agent.pairing_allowed():
            props = agent.properties(path)
            props.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True))
            print("Device trusted", flush=True)
    except dbus.DBusException:
        print("Device disappeared during pairing", flush=True)


dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()
loop = GLib.MainLoop()
agent = Agent(bus, AGENT_PATH)
adapter = agent.properties(ADAPTER)
# BlueZ itself also enforces a finite window, even if the helper timer fails.
adapter.Set("org.bluez.Adapter1", "Discoverable", dbus.Boolean(False))
adapter.Set("org.bluez.Adapter1", "Pairable", dbus.Boolean(False))
adapter.Set("org.bluez.Adapter1", "DiscoverableTimeout", dbus.UInt32(180))
adapter.Set("org.bluez.Adapter1", "PairableTimeout", dbus.UInt32(180))
bus.add_signal_receiver(properties_changed, dbus_interface=PROPS,
                        signal_name="PropertiesChanged", path_keyword="path")
manager = dbus.Interface(bus.get_object(BLUEZ, "/org/bluez"), "org.bluez.AgentManager1")
manager.RegisterAgent(AGENT_PATH, "NoInputNoOutput")
manager.RequestDefaultAgent(AGENT_PATH)
print("Sony Bluetooth Agent ready", flush=True)
loop.run()
