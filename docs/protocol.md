# The AS1 and the AIO3 over Modbus

What is known about a SAJ AS1 behind its AIO3 stick, and why `custom_components/saj_as1/api` reads it and writes to it the way it does. It is for whoever changes that code. To use the integration, see the [README](../README.md).

The addresses, types and scales come from two sources that were compared with each other: SAJ's protocol document and the [`saj_as1_modbus`](https://github.com/mactron254/home-assistant-saj-as1-modbus) integration (v1.0.2), which includes it. The behaviour comes from four 30-minute runs against a real device, which only read. [What is written](#changing-the-settings) has been tried with a real one for the slots, but not for the user mode.

## The `api` package

It reads and decodes the registers, and decides what is due, when to try again and how long to wait. It only imports the standard library, never Home Assistant or the rest of the integration, so it could be split out one day. `tests/api/test_boundary.py` checks that.

It does not open connections. It is given a `ModbusTransport`, an object with three methods:

- `read_holding_registers(address, count)` connects if it has to and returns the registers. It raises `ModbusResponseError` if the device answers with an exception response, and `SajConnectionError` if there is no usable answer. It must not try again after an exception response, because the client does.
- `write_register(address, value)` does the same with one register, and raises the same errors.
- `disconnect()` drops the link, so that the next request opens a new one.

In the integration, that is `UnitTransport` over the unit that Home Assistant's `modbus` integration shares. Its `disconnect()` drops the link for every integration that uses the same device.

Only two functions are ever sent: 0x03 (read holding registers) and 0x06 (write a single register). The second one only goes to the registers in [Changing the settings](#changing-the-settings).

## What is read, and when

Four buckets, always in this order:

| Bucket | Every | Blocks (address × registers) |
| --- | --- | --- |
| HIGH | 30 s | `0x406D`×1, `0x406F`×1, `0x4099`×13 |
| MEDIUM | 60 s | `0x4004`×13, `0x4031`×3, `0xA000`×18 |
| CONFIG | 300 s | `0x3371`×4, `0x3604`×44 |
| LOW | 300 s | `0x40BF`×80 |

There is a pause of 0.3 s between blocks. The link is dropped after each poll, because all the runs on the real device worked like that.

`0x4004`×13 was three separate requests in the runs: `0x4004`, `0x400F` and `0x4010`. The real device later answered the whole block in one, 2 of 2 times and in less than 100 ms.

Two requests are longer than in the runs, to get more without asking more often: `0x3371` was ×1, and `0x40BF`×80 was `0x40C5`×74. The real device answers both.

`0x3604`×44 has all the slots. The real device answers it in one request. Before it there were two requests, `0x3608` and `0x361D`, so now there is one less per poll. If the device refuses it or does not answer it in two polls in a row, right after it has answered with the user mode, the client asks in another way from then on, until the entry is loaded again:

1. `0x3604`×44.
2. `0x3604`×2, `0x3606`×21 and `0x361B`×21.
3. `0x3608`×1 and `0x361D`×1, as before. The slots can then be neither shown nor changed, but everything else works.

`requests_for_the_slots` in the diagnostics says which one is in use: 1, 3 or 0.

The identity, `0x8F00`×29, is only read on request. It follows the same rules as a normal block. The real device returned those 29 registers through the AIO3 in one request.

## When a read fails

The AIO3 fails in two ways, and they need different treatment.

| What happens | What the client does |
| --- | --- |
| **Exception response** to a normal block | Waits 1 s and asks once more over the same link. In the run that tried this, 8 of 8 cases recovered |
| Another exception response | Gives up on that bucket, opens a new link and goes on with the next one. The bucket is due again in the next poll, not after its whole interval |
| **No usable answer**: refused or lost connection, timeout, incomplete reply | Does not ask again. It drops the link, ends the poll and starts the backoff. The buckets already read are kept |
| Either of them on a **sensitive register** (`0x3371` and the slots) | Tries up to 3 times, 1.5 s apart, and drops the link in between. After the third failure, the rules above apply |

The exception code says nothing. In the 27 cases seen it was the high byte of the requested address, such as `0x40` for `0x406D`, and not a standard Modbus code. It is only logged, at `debug` level.

### Backoff

The AIO3 stopped accepting connections twice in the runs, for about a minute each time. After each failure in a row it is left alone for longer: 8, 16, 32 and 60 s, then always 60 s. A call during that time raises `BackoffActiveError` without touching the network. A call that comes up to 1 s early is let through, so that a regular timer does not lose a turn over a few tenths. The first call that ends without a connection failure resets the count.

## Changing the settings

`SajAs1Client.change_settings` is the only way to write. It gets a function that takes the settings of the device and returns the ones that it should have.

**These are the only registers that may be written:** `0x3371`, the user mode, and `0x3604` to `0x362F`, the slots. `api/writer.py` refuses any other, and also a value that makes no sense for the register, before contacting the device. The user mode can be 1, 2 or 3, never 4, the manual maintenance. The rest of `0x33xx` has the settings that protect the grid.

It goes like this, with no poll and no other change in between:

1. It reads the serial number. If another device has taken the address, nothing is written.
2. It reads the user mode and, if they matter, the slots. What was read minutes before is not used, because SAJ's app may have changed it.
3. It checks the slots that change. One that makes no sense, or that overlaps with another one, ends it here.
4. It takes out of use the slots that are no longer wanted, and the ones that need more than one write.
5. It writes their registers. Only the ones that differ.
6. It puts them in use.
7. It writes the user mode, if it changes.

The integration only calls it while the switch "Allow changes" is on. It is off until the user turns it on, and it is kept in the options of the entry. A change that has already begun goes on if it is turned off.

After each step from 4 to 7 it reads everything again, and only goes on if the device holds what was written. So the device never follows a slot that is half written, nor a new mode with the old slots. A change of one single register, such as the power of a slot, goes straight from the old value to the new one, without steps 4 and 6.

| | |
| --- | --- |
| Before each write | The link is dropped, and 1 s goes by |
| Each write | Over a link of its own. If it fails, two more attempts 12 s apart. It is always the same value, so it does not matter if one arrived |
| Before reading it back | 5 s without a link |
| If the device holds something else | It is read once more, 5 s later |

That takes about 10 s for one register, and from 15 to 25 s for a new slot, with the simulated device. The real one took 8 s to take a slot out of use, and 25 s to replace a slot and take two more out of use. It accepted every write at the first attempt. The times are the ones of `saj_as1_modbus`, which arrived at them with a real device.

If it fails after starting to write, it stops there and does not try to undo it. What was read last is shown, or nothing until the next poll if there was no answer. Asking for the same change again puts it right.

## Registers

`i16` and `u16` take one register, and `u32` takes two, high word first. The names are the ones in `api/models.py`.

### HIGH

| Field | Register | Type | Unit | In `saj_as1_modbus` |
| --- | --- | --- | --- | --- |
| `battery_power` | `0x406D` | i16 | W, positive while discharging | `battery_power`, with the opposite sign |
| `battery_soc` | `0x406F` | u16 | 0.01 % | `bat1_soc` |
| `grid_to_load_power` | `0x409A` | i16 | W | `grid_import_power` ⚠ |
| `pv_to_grid_power` | `0x409B` | i16 | W | `grid_export_power` ⚠ |
| `battery_to_grid_power` | `0x409C` | i16 | W | not used |
| `battery_to_load_power` | `0x409D` | i16 | W | `battery_discharging_power` ⚠ |
| `pv_to_battery_power` | `0x409E` | i16 | W | not used |
| `grid_to_battery_power` | `0x409F` | i16 | W | not used |
| `reported_load_power` | `0x40A0` | i16 | W | `total_load_power` ⚠ |
| `grid_power` | `0x40A1` | i16 | W, positive while importing | not used ⚠ |
| `pv_power` | `0x40A5` | i16 | W | `total_pv_power` |

The flows, `reported_load_power` and `pv_power` only go one way. Small negative readings are noise around zero and are returned as 0.

### MEDIUM

| Field | Register | Type | Unit | In `saj_as1_modbus` |
| --- | --- | --- | --- | --- |
| `working_mode` | `0x4004` | u16 | see [Working mode](#working-mode) | `working_mode` ⚠ |
| `display_faults` | `0x4005` | u32 | bits, see [Faults](#faults) | not used ⚠ |
| `master_faults` | `0x4007` | u32 | bits | not used ⚠ |
| `master_faults_2` | `0x4009` | u32 | not known | not used ⚠ |
| `slave_faults` | `0x400B` | u32 | bits | not used ⚠ |
| `slave_faults_2` | `0x400D` | u32 | not known | not used ⚠ |
| `error_count` | `0x400F` | u16 | raw | `error_count` ⚠ |
| `radiator_temperature` | `0x4010` | i16 | 0.1 °C | `radiator_temp` |
| `grid_voltage` | `0x4031` | u16 | 0.1 V | `grid_voltage_l1` |
| `grid_current` | `0x4032` | i16 | 0.01 A | `grid_current_l1` |
| `grid_frequency` | `0x4033` | u16 | 0.01 Hz | `grid_frequency_l1` |
| `battery_count` | `0xA000` | u16 | – | `bat_number` |
| `module_faults` | `0xA002`, `0xA004`, `0xA006`, `0xA008` | u16 | bits, one word per module | not used |
| `module_warnings` | `0xA003`, `0xA005`, `0xA007`, `0xA009` | u16 | bits, one word per module | not used |
| `battery_soh` | `0xA00D` | u16 | 0.01 % | `bat1_soh` |
| `battery_voltage` | `0xA00E` | u16 | 0.1 V | `bat1_voltage` |
| `battery_current` | `0xA00F` | i16 | 0.01 A, positive while discharging | `bat1_current` |
| `battery_temperature` | `0xA010` | i16 | 0.1 °C | `bat1_temp` |
| `battery_cycles` | `0xA011` | u16 | – | `bat1_cycles` |

#### Working mode

SAJ's document of the AS1 does not list the values of `0x4004`. These are the ones of its protocol for the R5, R6 and C6 inverters, where the register has the same address and name:

| Value | `WorkingMode` | Seen on an AS1 |
| --- | --- | --- |
| 0 | `INITIALIZING` | no |
| 1 | `WAITING` | yes, with no power flowing |
| 2 | `RUNNING` | yes, while working |
| 3 | `OFF_GRID` | no |
| 4 | `ON_GRID_WITH_LOAD` | no |
| 5 | `FAULT` | no |
| 6 | `UPDATE` | no |
| 7 | `DEBUG` | no |
| 8 | `SELF_CHECK` | no |
| 9 | `RESET` | no |

Any other value makes the entity unknown, and stays as it is in the diagnostics.

#### Faults

`api/faults.py` has the names. SAJ prints some codes in red and the others in yellow, and its manual of the AS1 calls them errors and alarms. Here they are errors and warnings, and each group has its own entity.

> [!IMPORTANT]
> **Which word holds which codes is probable, not confirmed.** SAJ's document of the AS1 has the words and the codes, but does not connect them. The connection comes from its protocol for the R5, R6 and C6 inverters. There, codes 33 to 64 are in `0x4009`. The AS1 has a second word of the master controller at that address, so they should be in `0x400B`, the first one of the slave controller. No real fault has been seen: the words of the inverter were 0 in the two readings there are, and the ones of the modules were 0 in all of them.

| Word | Codes | The lowest code is |
| --- | --- | --- |
| `master_faults` | 1 to 32 | bit 0 |
| `slave_faults` | 33 to 64 | bit 0 |
| `display_faults` | 65 to 96 | bit 0 |
| `master_faults_2`, `slave_faults_2` | not known, so they are only in the diagnostics | – |

| Error | Name |
| --- | --- |
| 1 | `controller_communication_lost` |
| 2 | `temperature_high` |
| 3 | `temperature_low` |
| 4 | `dc_injection` |
| 5 | `sync_pulse` |
| 6 | `relay` |
| 7 | `memory` |
| 8 | `battery_input_short_circuit` |
| 9 | `battery_voltage_high` |
| 10 | `battery_open_circuit` |
| 11 | `dc_overcurrent` |
| 12 | `battery_discharge` |
| 13 | `battery_controller_overcurrent` |
| 14 | `bus_soft_start_timeout` |
| 15 | `bus_voltage_high` |
| 16 | `bus_voltage_low` |
| 17 | `bus_voltage_high_hardware` |
| 18 | `inverter_overcurrent` |
| 19 | `inverter_overcurrent_hardware` |
| 20 | `inverter_short_circuit` |
| 21 | `overload` |
| 33 | `fan` |
| 34 | `output_terminal` |
| 35 | `inverter_waveform` |
| 36 | `bms_communication_lost` |
| 65 | `display_communication_lost` |
| 66 | `display_memory` |
| 67 | `display_clock` |
| 68 | `bms` |

| Warning | Name |
| --- | --- |
| 25 and 57 | `grid_voltage_high` |
| 26 and 58 | `grid_voltage_low` |
| 27 and 59 | `grid_frequency_high` |
| 28 and 60 | `grid_frequency_low` |
| 29 and 61 | `grid_lost` |
| 30 | `grid_voltage_high_10_min` |
| 31 | `overload` |
| 49 | `grid_voltage_mismatch` |
| 50 | `grid_frequency_mismatch` |
| 51 | `ground_lost` |
| 52 | `live_neutral_wrong` |
| 53 | `can_communication_lost` |
| 54 | `battery_charge_low` |
| 55 | `battery_voltage_high` |
| 56 | `battery_voltage_low` |
| 81 | `cell_voltage_high` |
| 82 | `cell_voltage_low` |
| 83 | `battery_charge_current_high` |
| 85 | `battery_discharge_current_high` |
| 86 | `battery_discharge_temperature_high` |
| 87 | `battery_charge_temperature_high` |
| 88 | `bms_voltage_low` |
| 89 | `bms_communication_lost` |
| 91 | `meter_communication_lost` |
| 92 | `drm0` |

The codes that are missing are reserved: 22 to 24, 32, 37 to 48, 62 to 64, 69 to 80, 84, 90 and 93 to 96. They never count as a fault, but the raw words in the diagnostics show them. Five warnings have two codes, one for each controller.

Each battery module has a fault word and a warning word. SAJ's document has room for four modules, and does not say in so many words that this table is for these registers.

| Bit | Name | In the warning word |
| --- | --- | --- |
| 1 | `module_voltage_high` | yes |
| 2 | `module_voltage_low` | yes |
| 3 | `module_temperature_high` | yes |
| 4 | `module_temperature_low` | yes |
| 5 | `module_mosfet_temperature_high` | yes |
| 6 | `module_ambient_temperature_high` | yes |
| 7 | `module_discharge_current_high` | yes |
| 8 | `module_charge_current_high` | yes |
| 9 | `module_short_circuit` | yes |
| 11 | `module_internal` | yes |
| 12 | `module_voltage_detection` | reserved |
| 13 | `module_current_detection` | reserved |
| 14 | `module_temperature_detection` | reserved |
| 15 | `module_mosfet_detection` | reserved |

Bits 0 and 10 are reserved in both words, and 12 to 15 in the warning word.

### CONFIG

| Field | Register | Type | Unit | In `saj_as1_modbus` |
| --- | --- | --- | --- | --- |
| `user_mode` | `0x3371` | u16 | see `UserMode` | `user_mode` |
| `minimum_soc` | `0x3374` | u16 | % | not used ⚠ |
| `charge_power_percent` | `0x3608` | low byte | % | `first_charge_power_pct` ⚠ |
| `discharge_power_percent` | `0x361D` | low byte | % | `first_discharge_power_pct` ⚠ |
| `slots` | `0x3604` to `0x362F` | see below | | not used |

#### Slots

There is room for 7 charge slots and 7 discharge slots. The device follows them in the time of use mode.

| Registers | Content |
| --- | --- |
| `0x3604` | Charge slots in use. Bit 0 is the first one |
| `0x3605` | Discharge slots in use, the same way |
| `0x3606` + 3 × (n − 1) | Start of charge slot n. The hour is in the high byte and the minute in the low one |
| the next one | End, the same way |
| the next one | Days in the high byte, power in the low one |
| `0x361B` + 3 × (n − 1) and the next two | The same for discharge slot n |

- **Days:** bit 0 is Monday and bit 6 is Sunday, as compared with the schedule in SAJ's app.
- **Power:** a percentage of the rated power, from 0 to 100. The integration shows it in W, with the 3000 W of the AS1-3KS-5.1, so a step is 30 W. It is not known what the device does with 0.
- **A slot that is not in use keeps its times, its days and its power.** So removing one here only clears its bit.
- **Outside its slots, in the time of use mode, the device does nothing.** The battery stayed at 0 W and `working_mode` at 1 for about 4 minutes, with some 350 W of sun going out to the grid. Back in self-consumption, it was still like that half a minute after the mode was read, and then it started to charge.
- **Being in a charge slot was not enough to charge from the grid.** In the time of use mode, inside a slot of 2790 W and at 17 %, it only took the sun during the 5 minutes at most that it was watched. The reason is not known.
- **SAJ's app sets the user mode to 2 when it saves slots.** It has no holes in its list: when the second of three was removed, it showed the third one as the second. But in the device only the bit of the third one had been cleared, and the registers of the second one were the same as before. So the slot that had been removed was still in use. After opening the app again, it showed that too. Seen once.
- **It is not known how SAJ's app shows slots in use with a hole between them,** which is what removing one here can leave.
- **It is not known what the device does with slots that overlap** or that cross midnight. Here none can be saved. The ones that SAJ's app may have saved are shown as they are, and do not get in the way of other changes.

### LOW

Counters in 0.01 kWh, all `u32`. The ones that start with `total_` are the lifetime ones, and the others are [the ones of the day](#the-energy-of-the-day).

| Field | Register | In `saj_as1_modbus` |
| --- | --- | --- |
| `total_pv_energy` | `0x40C5` | `total_pv_energy` |
| `total_battery_charge_energy` | `0x40CD` | `total_battery_charge_energy` |
| `total_battery_discharge_energy` | `0x40D5` | `total_battery_discharge_energy` |
| `total_load_energy` | `0x40E5` | `total_load_energy` |
| `total_grid_export_energy` | `0x40F5` | not used ⚠ |
| `total_grid_import_energy` | `0x40FD` | `total_grid_export_energy` ⚠ |
| `total_grid_consumption_energy` | `0x410D` | `total_grid_import_energy` ⚠ |
| `pv_energy` | `0x40BF` | not used ⚠ |
| `battery_charge_energy` | `0x40C7` | not used |
| `battery_discharge_energy` | `0x40CF` | not used |
| `load_energy` | `0x40DF` | not used |
| `grid_export_energy` | `0x40EF` | not used |
| `grid_import_energy` | `0x40F7` | not used |

> [!WARNING]
> **`total_grid_import_energy` and `total_grid_export_energy` also exist in `saj_as1_modbus`, but for other registers:** `0x410D` and `0x40FD`. The history of one is not the history of the other.

A counter that has not been read yet is missing, never 0. Home Assistant would take a 0 for a reset of a `total_increasing` sensor, and add the whole lifetime total again.

#### Counters that go down

The device does not keep its counters well. **Most midnights they go back in one step**, and go on from there. In 11 weeks of history of one battery, the import counter did it on six days out of seven, nine times out of ten at midnight. It lost up to several kWh each time.

- What is lost is about what was counted since the battery reached its minimum charge and stopped. It looks as if the device does not save its counters while it waits. That is a guess.
- It is real energy. On 47 days without car charging, the counter grew by 67 % of the import that an independent meter measured on the same grid connection. With the drops added back it was 95 %.
- Import and loads lose the most, about a third and a quarter in December. Solar and battery lose less than 2 %.
- Once, the counters had the lost energy again some hours later.

Home Assistant subtracts a small drop of a `total_increasing` sensor. A large one passes for a reset, so one false reading that is too low would add the whole lifetime total again when the right value returns. None was seen in the runs, but the damage can only be repaired by hand.

So `api/counters.py` does not take a reading in which any counter is lower than before. The previous values stay until the next reading, 5 minutes later:

- If they are back to normal, the false reading is forgotten.
- If they go on from the reading held back, the drop was real. That is, no counter is lower than in it, and none has grown more than 5 kWh. In 5 minutes that would take 60 kW.
- If they are still low but do not go on from it, that reading is held back instead. A drop followed by a long outage may look like this. The reading after it confirms it.

What happens with a real drop depends on its size, for each counter:

- **Up to 100 kWh, it is energy that the device has forgotten.** It is added to every reading from then on, so the totals never go down. They end up above those of SAJ's app.
- **Above that, it is a reset.** The total starts again with the device.

If every counter that dropped grows at least that much from one reading to the next, the device has its energy again, and it is no longer added. A lot of use in a short time may look like this. Then the total is short by the last drop, and never by more.

What is used between the last reading before the drop and the first one after it is lost, up to 5 minutes a night.

The confirmation waits for the normal interval, because a device that answers zeros while it starts could do so for a while. A reading that is held back is not a fresh one: it does not make the last good values any younger, so they are shown for as long as after a failed read.

The log names every drop with its values, at the `info` level, or as a warning if it is a reset. The diagnostics have the number of readings held back since the entry was loaded, and in `energy_lost_by_the_device` what is being added to each counter.

The integration stores the last reading and what is being added in `.storage/saj_as1.<entry ID>`, after every reading of the counters. It is deleted with the entry. That way a restart does not lose it, and a drop while Home Assistant was off is noticed too. In that case there is nothing to show until the next reading confirms it.

This does not cover a value that is too high, the very first reading of a new entry, or the same false value twice in a row.

#### The energy of the day

There were two ways to know it, and `api/day.py` uses the first one:

| | What the totals grow since midnight | The daily counters of the device |
| --- | --- | --- |
| Starts again | at midnight in Home Assistant | when the clock of the device says so, and it is not known who sets that clock |
| At midnight | known: the totals already have the forgotten energy added | right on the one night that was checked. The lifetime counters go back at that very time |
| A false reading | already held back | nothing to compare it with |
| First day | starts at 0 | complete |
| Home Assistant off at midnight | what was used before it counts for the new day | right |

The daily counters are better in the last two rows, so they are used there, and only there: for the first reading of all, and if more than 15 minutes went by between the last reading of a day and the first one of the next. So on a normal night nothing depends on what they do.

What is used between the last reading before midnight and the first one taken after it counts for the new day. That is 5 minutes, or 10 on the nights in which a reading is held back.

The sensors are of the class `total` with `last_reset`, and not `total_increasing`. That way the statistics know that it is another day even if the value is higher than the last one of the day before, as after a night with Home Assistant off.

It is stored in `.storage/saj_as1.<entry ID>.day`, apart from the counters. The other file has the same format as in 0.1.0, so both versions can read it.

**What is known about the daily counters.** In the readings of one afternoon, the lifetime counter minus the daily one was exactly the same all the time. In one of the next day it was lower than the lifetime counter had been the evening before. So the device seems to work out its totals as a start value plus the counter of the day, and at midnight it starts again from a value that it had saved hours earlier. That would explain the energy that it forgets. It is a deduction.

To see what they do at midnight, compare `device_day` and `energy_today` in the diagnostics on a morning: they should differ by a few hundredths.

### Time left

`api/time_left.py` works it out from what is already read:

- **Capacity:** the one that has been [learned](#learned-capacity), a different one for each direction. Until then, 5.12 kWh × `battery_count` × `battery_soh`. A module is 100 Ah at 51.2 V. `0xA001` has 100 with one module, but SAJ's document does not say whether it is the sum with more of them, so it is not used. Neither is the state of health of the other modules, in `0xA013`, `0xA019` and `0xA01F`: it would take a longer request.
- **Until it is full:** capacity × (100 % − `battery_soc`) / power.
- **Until the minimum:** capacity × (`battery_soc` − `minimum_soc`) / power. It is 0 below the minimum.
- **Power:** the average of `battery_power` in the last 10 minutes, only with the readings in the same direction as the last one. If a kettle turns a charge into a discharge for three minutes, the average of both would be close to 0, and the time left would shoot up.
- **Idle:** below 30 W there is no time left to show. In the runs the device gave exactly 0 while it was idle, and more than 40 W the rest of the time.

It does not know that the charge slows down near the end, nor the losses. Until the capacity has been learned, it takes the word of the device for its state of health, so with a battery that no longer holds its charge the time is too long. A worn battery may also give most of its energy in the first half, and then the time is too long even with the learned capacity.

### Learned capacity

`api/capacity.py` compares `battery_soc` with the counters of the battery, `total_battery_charge_energy` and `total_battery_discharge_energy`:

- **A charge or a discharge** goes from the point where the level turned to the next one. The level has to go back 5 % to be over.
- **It counts if the level moved at least 50 %.** Then the capacity is the energy that went in, less the one that came out, divided by that part.
- **Charges and discharges are apart.** The battery takes more than it gives.
- **The result is the median of the last 5** of each.
- **A run is thrown away** if more than an hour goes by between two readings, or if a counter goes down or jumps.

Home Assistant keeps it in `.storage/saj_as1.<entry ID>.capacity`, because it takes days to learn. It is deleted with the entry.

### Identity

| Field | Register | Content |
| --- | --- | --- |
| `device_type` | `0x8F00` | `0x0052` for the AS1 series |
| `serial_number` | `0x8F03`×10 | Of the device, not of its battery modules |
| `product_code` | `0x8F0D`×10 | |
| `display_software_version`, `master_software_version`, `slave_software_version` | `0x8F17` to `0x8F19` | Thousandths: 1234 is version 1.234 |
| `display_hardware_version`, `control_hardware_version`, `power_hardware_version` | `0x8F1A` to `0x8F1C` | The same |

Texts are ASCII, high byte first. One that is empty, all zeros or not printable is returned as `None`, and so is a version of `0xFFFF`, which marks it as not valid.

## Signs

They are the ones that the Energy dashboard of Home Assistant 2026.12.3 expects, so nothing has to be inverted.

| In the dashboard | Field | Sign |
| --- | --- | --- |
| Grid power | `grid_power` | positive while importing, negative while exporting |
| Battery power | `battery_power` | positive while discharging, negative while charging |
| Solar power | `pv_power` | never negative |

## What is not certain

The fields marked with ⚠ differ from `saj_as1_modbus` or have a doubtful meaning.

- **How close the energy counters are to the utility meter is not known.** `total_grid_import_energy` (`0x40FD`) and `total_grid_export_energy` (`0x40F5`) match the lifetime import and export that SAJ's app shows, so they are the right registers. SAJ calls them `Total_FeedInEnergy` and `Total_SellEnergy`, and the first name is misleading. Comparing a full month with the electricity bill would tell how accurate they are.
- **`total_grid_consumption_energy` (`0x410D`) is not all of the import.** SAJ calls it `Total_GridConsumpEnergy`. Its total is 4 % lower than that of `0x40FD`. Grid energy that charges the battery, `Total_BatChgGridEnergy` (`0x4135`), explains most of the difference, but not all of it. It is not the one for the Energy dashboard.
- **The minimum charge (`0x3374`) has not been compared with the app.** SAJ calls it `ACC_BatSetSOC_L` and says that it is valid while connected to the grid, 40 % by default. It should be the minimum that the app shows, which is where the battery stops. If it is not a percentage, there is no time left to discharge. In the backup mode the device keeps another reserve, `BackModSOCRetain` (`0x3377`), which is not read.
- **What the daily counters do at midnight has been checked on one night only.** On it they started again within a few minutes of midnight. See [The energy of the day](#the-energy-of-the-day).
- **`grid_power` (`0x40A1`) comes from SAJ's document only.** In 153 of 232 readings it is exactly the sum of the grid flows. In 68 the flows are 0 and the meter shows 50 W or less. In the other 11 they differ by 15 W at most.
- **In a three-phase home, `grid_power` is the sum of the three phases.** See [Homes with three phases](#homes-with-three-phases).
- **The flows `0x409A`, `0x409B` and `0x409D` are partial:** grid to load, PV to grid and battery to load. In one reading the battery was exporting to the grid and `0x409B` was 0. Use `grid_power` for all of the import and export, and `battery_power` for the battery.
- **`reported_load_power` (`0x40A0`) is not the power of the house**, so no entity shows it. SAJ calls it `SysTotalLoadWatt`, and there is no other register for the whole house. With the battery idle it is 0 until the grid gives some 150 W. While the battery works it is close to `pv_power + battery_power`, so it counts what goes to the grid and what the inverter itself uses.
- **The integration works out `load_power` instead:** `pv_power + grid_power + battery_to_load_power + battery_to_grid_power - pv_to_battery_power - grid_to_battery_power`. It agrees with the energy counter of the loads, also while the battery works. SAJ's app gets the energy used in the same way: solar, plus import, less export, plus discharged, less charged. Its power of the house is `0x40A0`, with the same 0 W at night. The flows of the battery are on the side of the house, without what the inverter uses, and `battery_power` is at the battery. The three flows to the house also agree with the counter, but the flows of the grid are 0 up to 50 W, so their sum jumps more from one reading to the next.
- **`working_mode` has names from another model.** Only 1 and 2 have been seen. See [Working mode](#working-mode). `saj_as1_modbus` calls 1 "Self Use" and 2 "Peak Shaving", but both appeared while the user mode stayed the same.
- **No real fault has been seen.** See [Faults](#faults).
- **`error_count` does not count the active errors.** It had the same value, other than 0, in every reading, also with every fault word at 0. It has no entity and is only in the diagnostics.
- **The power limits are returned as they are.** `saj_as1_modbus` turns 0 and anything above 100 into 100.
- **Writing the user mode has not been tried with a real device by this code.** The slots have, with the actions and from an automation. The timing comes from `saj_as1_modbus`, which writes the user mode and the two power limits. See [Changing the settings](#changing-the-settings).

## Homes with three phases

The AS1 is a single-phase device, but it can work with three-phase meters. This is what was found in an installation with two of them: meter 1 on the grid side and meter 2 on the solar side.

- **`grid_power` (`0x40A1`) is the sum of the three phases of the grid meter.** They were equal in 4 of 7 samples, and the other 3 were taken while the power was changing. So one phase can export while the others import, and the total is still close to 0.
- **The grid meter has energy counters of its own, `0xA038` for import and `0xA03A` for export. They are not used.** They are about twice the ones of the inverter, in both directions. Counting each phase on its own would explain that, because energy that leaves by one phase while it enters by another would count both ways.
- **The net total of the two pairs is not the same either.** The inverter seems to leave out flows of 50 W or less, and that may explain part of it.

Neither explanation is proven.
