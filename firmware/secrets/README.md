# firmware/secrets

`cg_master_key.h` holds the 16-byte CAN master key Km shared by the SDM and the car ECU.
It is generated and never committed (see `.gitignore`):

```bash
python tools/make_master_key.py
```

Both firmwares include it (`-I ../secrets`). Generate it once, flash both boards from
the same checkout, and keep it off the Raspberry Pi: the Pi (bus monitor and attacker
node) must not be able to forge frames. In a production ECU the key would sit in a
secure element or in eFuse-protected encrypted flash; on the DevKits it is in plain
flash (see docs/SAFETY_AND_LIMITATIONS.md).
