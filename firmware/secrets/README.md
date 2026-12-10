# firmware/secrets

`cg_master_key.h` holds the 16-byte CAN master key Km shared by the SDM and the car ECU.

The repository ships a **demo key**, committed on purpose: every sketch builds and the two
boards pair with no set-up. The protocol is unchanged (MACs, freshness, session keys,
SECURITY-DEGRADED), but the key is not secret: anyone with this repository could forge
frames. The attacker scripts never use it, so the security demo still shows what an
outsider can do.

For a real deployment, make a private key, re-export the Arduino sketches, flash both
boards, and do not commit the new file:

```bash
python tools/make_master_key.py --force
```

A production ECU would keep the key in a secure element or eFuse-protected encrypted flash.
