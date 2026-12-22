---
name: embedded-c
description: Bare metal: registers, GPIO/I2C/SPI, STM32/ESP32, SWD
---

# Embedded C

## Bare-metal fundamentals

- Read the reference manual for the peripheral's register map; define
  `#define GPIOA_BASE 0x40010800UL` / `#define GPIOA ((GPIO_TypeDef *)
  GPIOA_BASE)` with `volatile` members.
- Startup: vector table in the linker script (`link.ld` with FLASH/RAM
  regions, `_estack`, `_sidata/_sdata/_edata`), `Reset_Handler` copies
  .data, zeroes .bss, calls `main`.
- Minimal main: clock enable, pin mode, loop. Use `-nostdlib` when
  pulling `printf` in is too much.

## Peripherals

- GPIO: MODER/OTYPER/OSPEEDR/PUPDR, set/reset via BSRR.
- I2C: start, address write, register, read with ACK/NACK, stop;
  polling first, then interrupts + DMA.
- SPI: CPOL/CPHA, `DR` write then read; CS manual or hardware.
- Timers: prescaler + ARR for ms ticks; `SysTick` for a 1 ms base.

## Flash and debug

- STM32: `openocd -f interface/stlink.cfg -f target/stm32f4x.cfg`, then
  `telnet localhost 4444` -> `program build/app.elf verify reset`; or
  `st-flash write app.bin 0x8000000`.
- ESP32: `idf.py set-target esp32 && idf.py build flash monitor`;
  `xtensa-esp32-elf-objdump -d` to inspect.
- SWD pins: SWDIO/SWCLK/GND/VCC; pull-ups may be needed on long wires.

## Safety in code

- `volatile` on hardware registers and ISR-shared flags; short ISRs
  (set flag, do work in main); atomic section for shared 32-bit access.
- Watchdog: feed it only when the main loop is healthy.

## Output

ELF/bin built, flashed, and a log/UART line proving the peripheral works.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
