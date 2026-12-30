"""Configure a Sony HiFi device by MQTT topic."""

import voluptuous as vol

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC, DEVICE_NAME, DOMAIN
from .coordinator import normalize_base_topic


class SonyHiFiConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the integration without separate MQTT credentials."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        """Select the MQTT namespace."""
        errors = {}
        if user_input is not None:
            topic = normalize_base_topic(user_input[CONF_BASE_TOPIC])
            if topic is None:
                errors[CONF_BASE_TOPIC] = "invalid_topic"
            elif not await mqtt.async_wait_for_mqtt_client(self.hass):
                errors["base"] = "mqtt_not_configured"
            else:
                await self.async_set_unique_id(topic)
                self._abort_if_unique_id_configured()
                title = DEVICE_NAME if topic == DEFAULT_BASE_TOPIC else f"{DEVICE_NAME} ({topic})"
                return self.async_create_entry(
                    title=title, data={CONF_BASE_TOPIC: topic}
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_BASE_TOPIC,
                        default=(user_input or {}).get(
                            CONF_BASE_TOPIC, DEFAULT_BASE_TOPIC
                        ),
                    ): str,
                }
            ),
            errors=errors,
        )
