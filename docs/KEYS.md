# CAN master key (Km)

`firmware/secrets/cg_master_key.h` holds a **demo key** so that anyone can build and run the
prototype without a setup step. It is public, so it protects nothing outside the bench.

For a real vehicle each car gets its own key, generated on a trusted machine and never
committed:

```bash
python tools/make_master_key.py --force
```

Then flash both boards (SDM and car ECU) with the same new key. In production the key would
be injected at the factory into the ESP32 eFuse / encrypted flash (flash encryption and
secure boot enabled) instead of a header, and session keys Ks are derived per ignition from
Km with fresh nonces (`protocol/src/cg_keyx.c`), so a captured session key is useless in the
next cycle.
