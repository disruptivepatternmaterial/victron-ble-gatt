"""Blue Smart IP22 charge preset and charger/power supply function, only when control is allowed."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VictronConfigEntry
from . import registers as r
from .client import VictronSmartError
from .coordinator import VictronCoordinator
from .entity import VictronEntity

FUNCTIONS = {r.FUNCTION_CHARGER: "charger", r.FUNCTION_POWER_SUPPLY: "power_supply"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VictronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.allow_control or r.NIGHT_MODE.vreg not in coordinator.data.raw:
        return  # night mode marks the Blue Smart chargers; MPPTs share 0xEDF1 with other values
    entities: list[SelectEntity] = []
    if r.BATTERY_TYPE.vreg in coordinator.data.raw:
        entities.append(VictronSelect(coordinator, r.BATTERY_TYPE, "charge_preset", r.CHARGE_PRESETS))
    if r.DEVICE_FUNCTION.vreg in coordinator.data.raw:
        entities.append(VictronSelect(coordinator, r.DEVICE_FUNCTION, "function", FUNCTIONS))
    async_add_entities(entities)


class VictronSelect(VictronEntity, SelectEntity):
    """A register whose value is one of a fixed list of named options."""

    def __init__(
        self, coordinator: VictronCoordinator, register: r.Register, key: str, options: dict[int, str]
    ) -> None:
        super().__init__(coordinator, key)
        self._register = register
        self._by_value = options
        self._by_option = {name: value for value, name in options.items()}
        self._attr_translation_key = key
        self._attr_options = list(options.values())

    @property
    def current_option(self) -> str | None:
        return self._by_value.get(self.coordinator.data.values.get(self._register.vreg))

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.async_write(self._register, self._by_option[option])
        except VictronSmartError as err:
            raise HomeAssistantError(str(err)) from err
