# Bench loop

This is not a course. It is the physical half of the radar. Papers do not teach you to attach wires.

**First target (from config):** MCU kits you already own. Consumer IoT and routers come after you can dump *your* board.

**Ethics:** only hardware you own or have written permission to test. No other people's devices, no production cloud you do not control.

## Repeatable loop (board-level RE)

1. **Photograph both sides** of the board. Note silkscreen.
2. **Identify:** power input, ground, MCU/SoC, external flash, crystal, debug header (or test pads).
3. **Find the datasheet** for the MCU and the flash. Pinout first, not the whole book.
4. **Power:** measure rails before you clip anything. 3.3 V and 1.8 V are common; 5 V TTL will kill a 3.3 V UART.
5. **Console:** look for 3 pads in a row (TX/RX/GND). Probe UART. Log the boot.
6. **Debug:** SWD/JTAG pads. Halt the core if you can.
7. **Dump:** SPI clip on external flash, or use the debug port. Save the blob with a hash and a note of voltage and pinout.
8. **Ghidra:** load the blob, set the ISA from the datasheet, find strings, reset vector, and the interesting function.
9. **Backtrack:** whatever you could not name (JTAG, exception levels, calling convention) → `python radar.py backtrack TERM`.
10. **Write a keep-card.** Then pick a harder board.

## Cloud half (same spirit)

One account you control. Introduce one misconfiguration. Detect it in logs. Read the vendor change that would have blocked it. File a keep-card under `cloud`.

## Networking half

CCNA labs are the map. After each lab, open Wireshark or an RFC from the inbox and match one packet to one state in the protocol.
