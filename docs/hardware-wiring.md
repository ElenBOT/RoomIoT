# Hardware and wiring

## Board

- Orange Pi Zero (Allwinner H2+/H3, armv7l), 484 MB RAM, Armbian (Debian trixie).
- 26-pin header. Pin numbers below are **physical header positions**.
- Device-tree overlays in `/boot/armbianEnv.txt`: `overlays=usbhost2 usbhost3 i2c0 i2c1`.
- The board needs a **manual power cycle** to reboot. Changing overlays needs root and then a power cycle.

## Sensors

| Sensor | Measures | Bus | Address | Plugin |
|---|---|---|---|---|
| AHT20 | Room temperature and humidity (**the only source of room temp/humidity**) | `/dev/i2c-1` | 0x38 | `drivers/aht20/driver.c` |
| AHT21 | Temperature and humidity on the ENS160 combo board; kept raw, used for ENS160 compensation and comparison | `/dev/i2c-0` | 0x38 | `drivers/aht21/driver.c` |
| ENS160 | Air quality: eCO2, TVOC, AQI, validity | `/dev/i2c-0` | 0x52 | `drivers/ens160/driver.c` (depends on `aht21`) |
| BH1750 | Light (lux) | `/dev/i2c-0` | 0x23 | `drivers/bh1750/driver.c` |

All four sample every 60 s by default. Allowed range: 2-3600 s (AHT20, AHT21), 30-3600 s (BH1750, ENS160).

The AHT20 and AHT21 share the fixed address 0x38, so they sit on different buses.
The AHT20 is on a 20-30 cm lead away from the board's heat. The AHT21 sits next to the ENS160 heater and reads warmer than the room.

## Header pins

| Header pin | SoC | Function | Connected to |
|---|---|---|---|
| 1 (and 17) | - | 3.3 V | AHT21+ENS160 3V3 and CS, BH1750 VCC, IR LED anode, SYN115 VCC |
| 3 | PA12 | I2C0 SDA | AHT21+ENS160 SDA, BH1750 SDA |
| 5 | PA11 | I2C0 SCL | AHT21+ENS160 SCL, BH1750 SCL |
| 6 / 9 / 14 / 20 / 25 | - | GND | Module grounds, BH1750 ADD, ENS160 ADD, S8050 emitter, SYN115 GND |
| 7 | PA6 | GPIO output | 1 kOhm to the S8050 base (IR LED driver) |
| 11 | PA1 | GPIO output | SYN115 DAT (433 MHz transmitter) |
| 16 | PA19 | I2C1 SDA | AHT20 SDA |
| 17 | - | 3.3 V | AHT20 VCC |
| 18 | PA18 | I2C1 SCL | AHT20 SCL |
| 20 | - | GND | AHT20 GND |

Combo board (AHT21 + ENS160): VIN and NT not connected, CS to 3.3 V (I2C mode), ADD to GND.

## Controls (wired, software under development)

**IR transmitter** (`controllers/ac/manifest.json`):
- S8050 NPN transistor, emitter to GND.
- S8050 base through 1 kOhm to PA6 (header pin 7).
- S8050 collector through 22 Ohm to the IR LED cathode; IR LED anode to 3.3 V.
- PA6 high turns the IR LED on. IR transmit is not implemented yet; commands are only logged (dry-run).

**RF 433 MHz transmitter** (`controllers/rf433/manifest.json`):
- SYN115 module: VCC to 3.3 V, GND to GND, DAT from PA1 (header pin 11).
- Antenna: 14 cm wire, bent in a meander.
- RF transmit is not implemented yet.

Real GPIO access from user space needs `libgpiod` and permissions on `/dev/gpiochip*` (see `setup.md` section 5).
