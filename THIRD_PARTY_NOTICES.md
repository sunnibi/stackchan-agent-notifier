# Third-party software

Application code is a new MIT implementation. No firmware or host code from a
private reference project is included. Dependencies are fetched by PlatformIO;
there is no vendored library source in this repository.

| Dependency | Pin | License / upstream |
| --- | --- | --- |
| M5Stack-Avatar | `578db7e827d3ca7474e52853047b0ee2babf1107` (v0.10.0) | MIT, Copyright 2018 Shinya Ishikawa; [license](https://github.com/stack-chan/m5stack-avatar/blob/578db7e827d3ca7474e52853047b0ee2babf1107/LICENSE.txt) |
| M5StackChan / StackChan-BSP | `e2f3b02dbe7f28e26a02adc72bef3aa2c545e4a0` | MIT, Copyright 2026 M5Stack Technology CO LTD; [license](https://github.com/m5stack/StackChan-BSP/blob/e2f3b02dbe7f28e26a02adc72bef3aa2c545e4a0/LICENSE) |
| M5Unified | `0.3.1` | MIT, M5Stack; [license](https://github.com/m5stack/M5Unified/blob/0.3.1/LICENSE) |
| M5GFX | `0.3.1` | MIT, M5Stack / Lovyan03; includes separately attributed fonts and graphics components; [license](https://github.com/m5stack/M5GFX/blob/0.3.1/LICENSE) |
| Arduino-ESP32 | PlatformIO espressif32 `6.12.0` (Arduino 2.0.17) | LGPL-2.1, Espressif and Arduino contributors; [license](https://github.com/espressif/arduino-esp32/blob/2.0.17/LICENSE.md) |
| ESP-IDF (Arduino dependency) | Framework distribution above | Apache-2.0 and component licenses; [license](https://github.com/espressif/esp-idf/blob/v4.4.7/LICENSE) |
| Unity (native tests only) | `2.6.1` | MIT, ThrowTheSwitch; [license](https://github.com/ThrowTheSwitch/Unity/blob/v2.6.1/LICENSE.txt) |

The K151 servo API is supplied by the official **M5StackChan BSP** (`Motion` /
`stackchan::motion::Servo`), rather than a separately published package named
`StackChanServo`. Its bundled FTServo_Arduino driver and Smooth UI Toolkit retain
their own MIT notices in the downloaded BSP. NFC and infrared dependencies are
excluded from the build; the application does not initialize those features.
The CoreS3 screen variant does not initialize the K151 BSP.

When distributing a binary, retain the full notices supplied by the fetched
libraries, including bundled driver and font notices, and comply with the
framework's LGPL source/relinking obligations. This table does not replace
those license texts.
