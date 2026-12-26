"""Read the user mode and the slots, and change them safely."""

import logging
from typing import TYPE_CHECKING

from .exceptions import (
    BlockReadError,
    ChangeFailedError,
    ChangeFailure,
    ForbiddenWriteError,
    ModbusResponseError,
    SajConnectionError,
    SlotsNotReadableError,
)
from .models import Settings
from .registers import SLOT_LAYOUTS, USER_MODE_BLOCK
from .slots import (
    SlotKind,
    check_slots,
    decode_slots,
    enable_bit,
    encode_slot,
    slot_ids,
)
from .writer import may_write

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from .models import Registers
    from .reader import BlockReader
    from .slots import SlotId, Slots
    from .writer import RegisterWriter

_LOGGER = logging.getLogger(__name__)

_FAILURES_BEFORE_NEXT_LAYOUT = 2
"""Reads in a row that a way to read the slots may fail, each with its own retries.

The device refuses good requests now and then, so one is not enough.
"""

_CONFIRMATIONS = 2
"""Times that a value is read back before saying that the device did not take it."""

_WORD = 0xFFFF


class DeviceSettings:
    """The registers of the CONFIG bucket.

    ``registers`` has what the device said last. It is empty before the first read and
    after a change that nobody could confirm.
    """

    def __init__(self, reader: BlockReader, writer: RegisterWriter) -> None:
        """Start without having read anything."""
        self._reader = reader
        self._writer = writer
        self._layout = 0
        self._layout_failures = 0
        self.registers: Registers = {}

    @property
    def slot_requests(self) -> int:
        """Requests that it takes to read the slots, or 0 if they cannot be read."""
        return len(SLOT_LAYOUTS[self._layout]) if self._slots_readable else 0

    @property
    def _slots_readable(self) -> bool:
        return self._layout < len(SLOT_LAYOUTS) - 1

    async def read(self) -> Registers:
        """Read the whole bucket.

        Raises:
            BlockReadError: The device refused a block every time.
            SajConnectionError: It did not answer.

        """
        mode = await self._reader.read_all((USER_MODE_BLOCK,))
        await self._reader.pause()
        self.registers = {**mode, **await self._read_slots()}
        return self.registers

    async def _read_slots(self) -> Registers:
        """Read the slots, right after the device has answered with the user mode.

        That tells a request that the device cannot answer from an outage. If it goes on
        failing, the next way to read them is tried from then on. Without that, a device
        that does not answer would never get to the energy counters, read after this.
        """
        try:
            registers = await self._reader.read_all(SLOT_LAYOUTS[self._layout])
        except BlockReadError, SajConnectionError:
            self._layout_failures += 1
            if (
                self._layout_failures >= _FAILURES_BEFORE_NEXT_LAYOUT
                and self._slots_readable
            ):
                self._layout += 1
                self._layout_failures = 0
                _LOGGER.info(
                    "The device does not answer when all the slots are asked for."
                    " Reading %s from now on",
                    " and ".join(map(str, SLOT_LAYOUTS[self._layout])),
                )
            raise
        self._layout_failures = 0
        return registers

    async def change(
        self, plan: Callable[[Settings], Settings], *, with_slots: bool
    ) -> None:
        """Read the settings, write what ``plan`` changes in them, and confirm it.

        See ``SajAs1Client.change_settings``, which adds the lock and the backoff.
        """
        if with_slots and not self._slots_readable:
            raise SlotsNotReadableError("the slots cannot be read")
        await self._refresh(with_slots=with_slots)
        current = Settings(
            user_mode=self.registers[USER_MODE_BLOCK.address],
            slots=decode_slots(self.registers) if with_slots else None,
        )
        wanted = plan(current)
        if wanted.user_mode != current.user_mode and not may_write(
            USER_MODE_BLOCK.address, wanted.user_mode
        ):
            raise ForbiddenWriteError(USER_MODE_BLOCK.address, wanted.user_mode)
        if wanted.slots and current.slots:
            check_slots(wanted.slots, current.slots)

        # Until here nothing has been written.
        known = False
        try:
            if wanted.slots and current.slots:
                await self._write_slots(current.slots, wanted.slots)
            if wanted.user_mode != current.user_mode:
                # Last, so that the device never follows slots that are not ready.
                await self._write_and_confirm(
                    {USER_MODE_BLOCK.address: wanted.user_mode}, with_slots=False
                )
            known = True
        except ChangeFailedError:
            # It has been read again just before.
            known = True
            raise
        except (SajConnectionError, BlockReadError) as err:
            raise ChangeFailedError(ChangeFailure.INTERRUPTED, str(err)) from err
        finally:
            if not known:
                self.registers = {}

    async def _refresh(self, *, with_slots: bool) -> None:
        if with_slots:
            await self.read()
        else:
            mode = await self._reader.read_all((USER_MODE_BLOCK,))
            self.registers = {**self.registers, **mode}

    async def _write_slots(self, current: Slots, wanted: Slots) -> None:
        """Write the slots that differ, so that none is ever in use half written.

        First, the ones that are not wanted, and the ones that need more than one write,
        are taken out of use. Then their registers are written. And only when the device
        has confirmed them all are they put in use.

        One single register needs none of that. The slot goes from the old value to the
        new one, and it does not stop meanwhile.
        """
        changed = [i for i in slot_ids() if wanted[i] != current[i]]
        contents = {
            address: value
            for slot_id in changed
            for address, value in encode_slot(slot_id, wanted[slot_id]).items()
            if value != self.registers[address]
            and not wanted[slot_id].holds_the_same_as(current[slot_id])
        }
        pause = [
            i
            for i in changed
            if current[i].enabled and (not wanted[i].enabled or len(contents) > 1)
        ]
        await self._put_in_use(pause, in_use=False)
        await self._write_and_confirm(contents, with_slots=True)
        await self._put_in_use([i for i in changed if wanted[i].enabled], in_use=True)

    async def _put_in_use(self, slots: Collection[SlotId], *, in_use: bool) -> None:
        """Set or clear the bits of these slots, and leave the others as they are.

        The others are the ones of the last read, and not of the beginning of the
        change. SAJ's app may have changed them meanwhile.
        """
        words: dict[int, int] = {}
        masks: dict[int, int] = {}
        for kind in SlotKind:
            mask = sum(enable_bit(i) for i in slots if i[0] is kind)
            before = self.registers[kind.enable_register]
            after = before | mask if in_use else before & ~mask
            if after != before:
                words[kind.enable_register] = after
                masks[kind.enable_register] = mask
        await self._write_and_confirm(words, with_slots=True, masks=masks)

    async def _write_and_confirm(
        self,
        values: Registers,
        *,
        with_slots: bool,
        masks: Registers | None = None,
    ) -> None:
        """Write some registers and read them back.

        ``masks`` has the bits to compare, for the registers in which not all matter.
        """
        if not values:
            return
        rejection: ModbusResponseError | None = None
        try:
            for address, value in values.items():
                await self._writer.write(address, value)
        except ModbusResponseError as err:
            rejection = err
        different: list[str] = []
        for _ in range(_CONFIRMATIONS):
            await self._writer.settle()
            await self._refresh(with_slots=with_slots)
            if rejection:
                raise ChangeFailedError(
                    ChangeFailure.REJECTED, str(rejection)
                ) from rejection
            different = [
                f"0x{address:04X}"
                for address, value in values.items()
                if (self.registers[address] ^ value) & (masks or {}).get(address, _WORD)
            ]
            if not different:
                return
        raise ChangeFailedError(
            ChangeFailure.NOT_CONFIRMED,
            f"the device holds other values in {', '.join(different)}",
        )
