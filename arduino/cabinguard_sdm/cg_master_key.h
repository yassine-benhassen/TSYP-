/*
 * CAN master key Km shared by the SDM and the car ECU (AES-128, 16 bytes).
 *
 * DEMO KEY, committed on purpose so every sketch builds and the two boards pair with no
 * set-up. The CAN security works exactly the same (MACs, freshness, session keys); only the
 * secrecy of Km is given up: anyone with this repository could forge frames. For a real
 * deployment generate a private key with `python tools/make_master_key.py --force` and keep
 * it out of git (see docs/SAFETY_AND_LIMITATIONS.md).
 */
#pragma once
#define CG_MASTER_KEY_BYTES {0x4d, 0x11, 0x24, 0xd3, 0x96, 0x0a, 0x1e, 0xb5, 0x0f, 0x54, 0x0b, 0xb6, 0x7b, 0xd4, 0xcd, 0x13}
