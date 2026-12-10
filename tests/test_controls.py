"""Charger on/off and charge current limit against the simulated MPPT."""

import struct
from homeassistant.components.number import ATTR_VALUE, SERVICE_SET_VALUE
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.victron_ble_gatt.const import CONF_ALLOW_CONTROL, DOMAIN

from .conftest import ADDRESS, inject, service_info

SWITCH = "switch.array1_charging"
NUMBER = "number.array1_charge_current_limit"


async def _setup(hass: HomeAssistant, allow: bool) -> MockConfigEntry:
    inject(hass, service_info(manufacturer_id=None))
    await hass.async_block_till_done()
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        title="Array1",
        data={"address": ADDRESS},
        options={CONF_ALLOW_CONTROL: allow},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_no_controls_unless_allowed(hass: HomeAssistant, enable_bluetooth, mppt):
    await _setup(hass, allow=False)
    assert hass.states.get(SWITCH) is None
    assert hass.states.get(NUMBER) is None


async def test_charging_switch(hass: HomeAssistant, enable_bluetooth, mppt):
    await _setup(hass, allow=True)
    assert hass.states.get(SWITCH).state == "on"
    await hass.services.async_call("switch", SERVICE_TURN_OFF, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert mppt.registers[0x0200] == bytes([4])
    assert hass.states.get(SWITCH).state == "off"
    assert hass.states.get("sensor.array1_charger_mode").state == "off"
    # turning back on right away is never blocked
    await hass.services.async_call("switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert mppt.registers[0x0200] == bytes([1])
    assert hass.states.get(SWITCH).state == "on"


async def test_current_limit(hass: HomeAssistant, enable_bluetooth, mppt):
    await _setup(hass, allow=True)
    state = hass.states.get(NUMBER)
    assert state.state == "70.0"
    assert state.attributes["max"] == 70.0  # rated current of the simulated charger
    await hass.services.async_call(
        "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: NUMBER, ATTR_VALUE: 35}, blocking=True
    )
    assert mppt.registers[0xEDF0] == struct.pack("<H", 350)
    assert hass.states.get(NUMBER).state == "35.0"
    # the same value again is not written (settings memory wear)
    writes = len(mppt.writes)
    await hass.services.async_call(
        "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: NUMBER, ATTR_VALUE: 35}, blocking=True
    )
    assert len(mppt.writes) == writes
    # a different value straight away is refused
    with pytest.raises(HomeAssistantError, match="wait"):
        await hass.services.async_call(
            "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: NUMBER, ATTR_VALUE: 30}, blocking=True
        )
    assert mppt.registers[0xEDF0] == struct.pack("<H", 350)


async def test_refused_write(hass: HomeAssistant, enable_bluetooth, mppt):
    await _setup(hass, allow=True)
    mppt.refuse.add(0xEDF0)
    with pytest.raises(HomeAssistantError, match="refused"):
        await hass.services.async_call(
            "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: NUMBER, ATTR_VALUE: 20}, blocking=True
        )
    assert hass.states.get(NUMBER).state == "70.0"


async def test_blue_smart_charger_controls(hass: HomeAssistant, enable_bluetooth, mppt):
    mppt.registers.update(
        {
            0xE001: bytes([0]),
            0x0206: bytes([0]),
            0xEDF1: bytes([4]),
            0xEDE9: struct.pack("<H", 1420),
            0x2211: struct.pack("<H", 1280),
            0x2212: struct.pack("<H", 1750),
            0xEDCB: struct.pack("<H", 150),
        }
    )
    await _setup(hass, allow=True)
    preset, function = "select.array1_charge_preset", "select.array1_function"
    night, voltage = "switch.array1_night_mode", "number.array1_power_supply_voltage"
    assert hass.states.get(preset).state == "li_ion"
    assert hass.states.get(function).state == "charger"
    assert hass.states.get(voltage).attributes["max"] == 17.5
    for entity, option, vreg, raw in (
        (preset, "high_recondition", 0xEDF1, bytes([3])),
        (function, "power_supply", 0x0206, bytes([1])),
    ):
        await hass.services.async_call(
            "select", "select_option", {ATTR_ENTITY_ID: entity, "option": option}, blocking=True
        )
        assert mppt.registers[vreg] == raw
        assert hass.states.get(entity).state == option
    await hass.services.async_call("switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: night}, blocking=True)
    assert mppt.registers[0xE001] == bytes([2])
    await hass.services.async_call(
        "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: voltage, ATTR_VALUE: 13.8}, blocking=True
    )
    assert mppt.registers[0xEDE9] == struct.pack("<H", 1380)
