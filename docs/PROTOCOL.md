# Protocol

All of it is implemented once, in `protocol/` (portable C99), and used unchanged by the
SDM firmware, the car ECU firmware, the native tests and Python (`cgproto`, via ctypes).
The CAN layout is also described in `cabinguard.dbc` (checked against the C code by
`tests/test_dbc.py`). Constants: `protocol/include/cg_config.h`.

## CAN frames (classic CAN, 500 kbit/s, 11-bit IDs, 8 data bytes)

| ID | Name | Sender | Rate | Bytes 0-2 | Byte 3 | Bytes 4-7 |
|---|---|---|---|---|---|---|
| 0x0A1 | CG_CMD | SDM | 10 Hz | commanded phase | FV low 8 bits | MAC |
| 0x0A2 | CG_DETECT | SDM | 10 Hz | detection summary | FV low 8 bits | MAC |
| 0x0A3 | CG_SYNC | SDM | 1 Hz + on request | bytes 0-3: full 32-bit FV (big-endian) | | MAC over ID, FV, "SYNC" |
| 0x0A4 | CG_ECU_STATUS | ECU | 10 Hz | vehicle phase and outcome | FV low 8 bits | MAC |
| 0x0A5 | CG_KEYX_SDM | SDM | start-up | type + nonce / confirmation | | |
| 0x0A6 | CG_KEYX_ECU | ECU | start-up | type + nonce / confirmation / HELLO | | |

MAC = first 4 bytes of AES-128-CMAC(Ks, ID_hi | ID_lo | bytes 0-2 | FV as 32-bit big-endian).

### Bit layouts (bit 0 = least significant)

**CG_CMD**

| Byte | Bits | Field |
|---|---|---|
| 0 | 0-2 | phase: 0 IDLE (= DRIVE), 1 ADVISORY, 2 VERIFY, 3 MRM_DECEL, 4 POSITIONING, 5 STANDSTILL, 6 CANCEL |
| 0 | 3 | hazards |
| 0 | 4-7 | reserved, must be 0 |
| 1 | 0-3 | safety state s0..s6 (echo) |
| 1 | 4-7 | event: 0 N, 1 H, 2 S, 3 F, 4 U, 5 G, 6 I |
| 2 | 0 | acoustic warning permitted (horn bursts) |
| 2 | 1 | right-edge / pull-over permitted |
| 2 | 2-7 | reserved, must be 0 |

**CG_DETECT**: byte 0 = state (bits 0-3), event (4-7); byte 1 = confidence 0..100 %
(bits 0-6), uncertain (7); byte 2 = availability: camera, ECG, FSR-L, FSR-R, IMU, GSR,
CAN, audio (bits 0..7).

**CG_ECU_STATUS**: byte 0 = phase (0-2), override (3), standstill (4), hazards (5),
resync request (6); byte 1 = faults: horn (0), hazard (1), perception / shoulder sensor
(2), line sensors (3), lease expired (4), SECURITY-DEGRADED (5), SDM stream missing (6),
no session (7); byte 2 = stop location (0-1: none, centered, right edge, shoulder), horn
active (2), parked (3), doors unlocked (4), last command rejected (5).

Receivers reject payloads with reserved bits set or out-of-range values.

## Freshness

- Each direction has its own 32-bit counter. The SDM's counter is shared by CG_CMD,
  CG_DETECT and CG_SYNC; the ECU's by CG_ECU_STATUS. A sender increments before use.
- The receiver rebuilds the full value from its last accepted value FVl and the received
  low byte (`cg_rx_rebuild`) and accepts only if **0 < FVc - FVl <= 16** and the MAC over
  the full counter verifies. Every replay is rejected; up to 15 lost frames are tolerated.
- CG_SYNC carries the full counter; it is accepted if its MAC verifies and the counter is
  **strictly higher** (upward only). The ECU asks for it with the resync-request bit after
  3 rejections in a row; the SDM also sends it once per second.
- **Missing stream**: 3 rejections in a row or 300 ms without an accepted frame.
- **MAC failures** are counted over the whole ignition cycle (not in a sliding window an
  attacker could pace under); the **8th** latches **SECURITY-DEGRADED** until power-off:
  no new actuation, hazards on, the driver is warned (prompt 5), the emergency call is
  kept. A forged frame passes with probability 2^-32, so P(forgery) <= 8 x 2^-32 =
  1.9 x 10^-9 per ignition cycle (`results/analytical.json`).

## Session key (start-up)

```
SDM -> ECU  0x0A5 [01 | nSDM (7 bytes, random)]
ECU -> SDM  0x0A6 [02 | nECU (7 bytes, random)]
both:       Ks = AES-CMAC(Km, "CG-KDF" | nSDM | nECU)
SDM -> ECU  0x0A5 [03 | AES-CMAC(Ks, "CG-KC-SDM" | nSDM | nECU)[0..3] | 00 00 00]
ECU -> SDM  0x0A6 [04 | AES-CMAC(Ks, "CG-KC-ECU" | nSDM | nECU)[0..3] | 00 00 00]
```

- Km is the 16-byte master key flashed in both boards (`firmware/secrets/cg_master_key.h`).
  The repository ships a demo key for quick set-up; a deployment generates a private one
  (`tools/make_master_key.py --force`). The Pi software and the attacker scripts never use it.
- No actuation before the key is confirmed in both directions. The SDM sends no
  authenticated frame while a handshake runs; both counters restart at 0 with a new Ks.
- The ECU keeps its current session until a valid SDM confirmation arrives, so forged
  nonces cannot tear a session down. An ECU without a session sends HELLO (type 05)
  every 500 ms; the SDM then starts a handshake.
- Nonces come from a CMAC counter-mode generator seeded once at boot from the ESP32-S3
  hardware RNG (the true-random source shares the ADC used for the ECG).

## Vehicle rules (car ECU, `firmware/car-ecu/lib/ecu_logic`)

- **Adjacent phases** (`cg_phase_allowed`): from IDLE or ADVISORY -> IDLE, ADVISORY,
  VERIFY; from VERIFY -> also MRM_DECEL; in MRM_DECEL / POSITIONING / STANDSTILL the
  SDM echoes the ECU's own phase or sends CANCEL; after CANCEL -> IDLE or ADVISORY. Any
  other command logs `REJECTED phase jump A->B` and sets the "command rejected" bit.
- **s6 gate**: deceleration starts only if the latest authenticated CG_DETECT reports s6
  and is at most 300 ms old (`REJECTED MRM: no fresh s6 detect`), and never while
  SECURITY-DEGRADED (`REJECTED MRM: security degraded`).
- **Lease**: every accepted CG_CMD renews a 300 ms lease.
- **Commit rule**: before deceleration (IDLE, ADVISORY, VERIFY, CANCEL) an expired lease,
  sync loss or SDM failure returns control to the driver (`lease expired -> driver
  control`, then `last command N ms before`). Once deceleration has started (MRM_DECEL,
  POSITIONING, STANDSTILL) the ECU completes the stop (`lease expired after commit ->
  stop completes`) unless the driver overrides or an authenticated CANCEL arrives.

## SDM <-> Pi USB link

Frame: `A5 5A | type | len | payload | CRC-16/CCITT-FALSE` (big-endian CRC over type, len,
payload). Payload fields are little-endian.

| Type | Direction | Payload |
|---|---|---|
| 0x01 SENSOR | SDM -> Pi, 125 Hz | seq u16, flags u8 (LO+, LO-, ADS ok, IMU ok), ECG x2 u16 (250 Hz), GSR, FSR-L, FSR-R i16, accel x3 i16, gyro x3 i16 (31-byte frame) |
| 0x02 STATUS | SDM -> Pi, 10 Hz | state, event, phase, attempt, last authenticated CG_ECU_STATUS payload (3), flags (session, degraded, ECU link, verifying), MAC failures, deficit side, asymmetry index x100, squeeze and speech results |
| 0x03 PROMPT | SDM -> Pi | prompt id, attempt |
| 0x04 AUDIO | SDM -> Pi | seq u16, attempt, int16 samples at 8 kHz (only inside an answer window or enrolment) |
| 0x05 AUDIO_END | SDM -> Pi | attempt, 1 |
| 0x06 LOG | SDM -> Pi | one ASCII log line |
| 0x81 PROPOSAL | Pi -> SDM, 10 Hz | event, proposed state s0..s4, confidence %, uncertain, availability (camera, CAN), sign bits (face, face side, gaze, collapse, steering, eyes, autonomic), seq |
| 0x82 SPEECH | Pi -> SDM | attempt, verdict (0 INVALID, 1 PASS, 2 FAIL) |
| 0x83 ENROL | Pi -> SDM | (empty) record one enrolment sentence; accepted only in s0 |

## Emergency message (`protocol/python/cgproto/emergency.py`)

Sent once when the SDM reports s6. Content: random id, per-trip pseudonym, minute-rounded
time, etiology (`stroke-suspected`, `possible-hypoglycemia`, `unresponsive-cause-unknown`),
banded confidence, state, vehicle phase / stop location / hazards, location (a fixed
configurable coordinate in the prototype); stroke adds deficit side, signs, gaze-deviation
flag and last-known-well time; hypoglycemia adds whether the last prompt was answered and
the impairment duration. Never a name, VIN, image, audio, raw signal or profile
(`check_minimal` rejects such field names at any depth).

1. Canonical JSON signed with ECDSA P-256 / SHA-256 by the trip's pseudonym key; the
   pseudonym certificate (signed by a pseudonym CA) travels with it, so the PSAP can trust
   a genuine CabinGuard unit without learning which vehicle it is.
2. Encrypted to the PSAP public key: ephemeral P-256 ECDH -> HKDF-SHA256 -> AES-256-GCM,
   AAD = ephemeral key | "CG-EM-v1".
3. HTTPS POST over TLS 1.3 (own CA, server certificate pinned by the CA file), direct
   connection. If the PSAP does not answer, the message stays in `pi/outbox/` and is
   retried every 5 s (store and forward).
4. The PSAP rejects undecryptable, uncertified, wrongly signed, non-minimal or stale
   (> 24 h) messages and answers `duplicate` for an id it has already received.
