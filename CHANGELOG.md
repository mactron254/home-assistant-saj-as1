# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-27

**Changing the mode from Home Assistant and saving from the card have never been done on a real battery**, only with a simulated device. The slots have been changed on a real one, with the actions. Check your first changes in SAJ's app.

**Before updating:** changes to the battery are now off until you turn on **Allow changes** on the device page. Until then, automations and scripts that change the mode or the slots fail with an error that says so.

### Added

- A switch, Allow changes. While it is off, which is the default, nothing in Home Assistant can change the battery: neither the card, nor the mode entity, nor the actions.
- A sensor with the real capacity of the battery, learned from its long discharges. It is unknown until there has been one of 50 % or more.
- The card draws the week, with the hours in which the battery charges and discharges each day. It follows what is being edited.
- The title of the card can be hidden, with `hide_title`.

### Changed

- The card has a new design. It takes its colors, sizes and corners from the theme, fits from half a section on a phone to a whole screen, and works in the sections, masonry, sidebar and panel views. The buttons to save only show when there is something to save.
- The time left uses the capacity that has been learned, once there is one.

### Documentation

- A guide for those who come from `saj_as1_modbus`: the steps, and which entity takes the place of each one.
- What to do when the battery is replaced, and what happens to its history and to the Energy dashboard.
- The slots have been changed on a real battery, with `saj_as1.set_slot` and `saj_as1.set_slots`, also from an automation, and SAJ's app showed the same afterwards. Changing the mode, and saving from the card, have still only been tried with a simulated device.
- What the battery does outside its slots in the time of use mode, and what SAJ's app does when it saves or removes slots.

## [0.2.1] - 2026-12-27

### Fixed

- The power of the house was wrong, because the value that the device gives is. It was 0 W whenever the house used little, and too high while the battery was charging or discharging. It is worked out from the other powers of the same reading now. The value of the device is still in the diagnostics, as `reported_load_power`. The energy used by the house has not changed.

## [0.2.0] - 2026-12-26

First published version. 0.1.0 was only used for the tests on one Home Assistant, which has run it since 2026-12-23.

**Changing the mode and the slots has only been tried with a simulated device.** Check the first changes in SAJ's app.

### Added

- Setup from the user interface, which checks that the device is a SAJ AS1. The address can be changed later without losing the history.
- 42 sensors. The 24 that matter most are enabled: power, state of charge, energy, time left, and whether the battery is charging, discharging or idle. The signs are the ones that the Energy dashboard expects.
- Battery charge and discharge power, and grid import and export power, as sensors that are never negative. The signed ones are still there.
- Energy of today: solar, battery charge and discharge, grid import and export, and load. They start again at local midnight and go on after a restart. The first day is complete.
- Time left to charge and to discharge at the average power of the last 10 minutes, down to the minimum charge configured in the battery.
- The mode of the battery can be changed: self-use, time of use or backup.
- Up to 7 charge and 7 discharge slots, each with its start, end, days and power. They can be added, changed and removed.
- A dashboard card for the mode and the slots. It comes with the integration, so there is nothing else to install.
- Actions for automations: `saj_as1.set_slot` changes one slot, `saj_as1.set_slots` replaces them, and `saj_as1.get_slots` returns them.
- Before each change the settings are read again, only what differs is written, and it is read back. If the battery has not taken it, there is an error that says so.
- Error and Warning, two binary sensors that turn on when the inverter or a battery module reports a problem, and say which one. They have not been tried with a real fault yet.
- Several batteries, each one identified by its serial number.
- Short outages of the AIO3 do not show: the last good value stays for a while.
- The energy totals never go down. The device forgets part of the energy that it has counted most midnights, and the integration remembers it and adds it back, also after a restart. The totals end up above those of SAJ's app.
- Protection against a false reading that lowers an energy counter, which would spoil the Energy dashboard. Each one is counted in the diagnostics.
- A repair notice while the earlier integration, `saj_as1_modbus`, reads the same battery. If it is ignored, it stays ignored after a reload or a restart.
- The log says once when readings stop and once when they return, at the `info` level.
- The device page shows the serial number, and the software and hardware versions that the battery gives.
- Diagnostics without the address, the serial number or the product code.
- English and Spanish translations.

[Unreleased]: https://github.com/mactron254/home-assistant-saj-as1/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/mactron254/home-assistant-saj-as1/compare/v0.2.1...v1.0.0
[0.2.1]: https://github.com/mactron254/home-assistant-saj-as1/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/mactron254/home-assistant-saj-as1/releases/tag/v0.2.0
