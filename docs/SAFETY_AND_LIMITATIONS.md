# Safety and limitations

CabinGuard-ADI is a student research prototype for the TSYP14 challenge. It is **not a
medical device**, makes **no diagnosis**, has **no clinical validation**, and must never
control a real vehicle. It detects patterns compatible with impairment, not diseases,
and is not meant to identify or restrict people with a medical history.

## What the evidence can and cannot show

- **Stroke** is *acted* by healthy team members (one-sided mouth droop, one hand off the
  wheel, one-sided squeeze). The demo shows the pipeline and the response; it says
  nothing about sensitivity in real strokes. Public facial-palsy data are mostly
  peripheral (Bell's) palsy, which, unlike stroke, involves the forehead.
- **Hypoglycemia** is *replayed*: literature-derived effects are injected into a recorded
  normal drive. This tests the logic and its robustness, not clinical sensitivity. The
  injected amplitudes are design values (`pi/hypo_profile.yaml`); real hypoglycemia is
  idiosyncratic, the heart-rate rise is small, and beta-blockers blunt it.
- **Fatigue** is only a confuser; its detection is not evaluated as a target.
- Trial counts will be small; every proportion is reported with an exact 95 % interval,
  which will be wide.
- The car is a 2WD stand-in on a taped track: speeds, deceleration and distances are
  scaled, there are no real brakes, doors or parking brake, and "shoulder" is a strip of
  floor.

## Fail-safe behaviour (implemented and unit-tested)

| Fault or attack | Behaviour | Where tested |
|---|---|---|
| Replayed, tampered, forged or wrong-key frame | rejected and logged; 8th MAC failure -> SECURITY-DEGRADED (no new actuation, hazards, driver warned, emergency call kept) | `tests/c`, `tests/test_protocol.py` |
| Command skipping a phase | `REJECTED phase jump` | `tests/c` |
| s6 command without a fresh authenticated s6 detection | rejected | `tests/c` |
| SDM silent / crash / flood before the commit | lease expires after 300 ms -> driver control | `tests/c` |
| Same after the commit | the ECU completes the stop | `tests/c` (SDM + ECU end to end) |
| Pi silent (> 500 ms) | no escalation on stale data | `tests/c` |
| Grip sensors or speaker/prompt failure | channel INVALID, never FAIL -> no actuation from it | `tests/c` |
| Speech unavailable | speech INVALID: a hypoglycemia attempt cannot fail (that needs both channels valid and failing); a stroke can still be confirmed by a same-side squeeze weakness | `tests/c` |
| Shoulder sensor fault / shoulder occupied > 5 s | stop centred in the lane | `tests/c` |
| Sensor fault during the move to the shoulder | stop where it is | `tests/c` |
| PSAP unreachable | message kept and retried (store and forward) | `tests/test_psap_telematics.py` |
| SDM firmware hangs (loop stops) | task watchdog resets it after 1 s (`restarted by watchdog`); meanwhile its silence expires the lease: driver control before the commit, stop completed after it; on boot a new session key is negotiated | firmware (hardware test pending) |
| Car ECU firmware hangs | task watchdog resets it after 1 s; it boots with the motors off, phase DRIVE, no session (HELLO -> new key exchange) | firmware (hardware test pending) |
| Camera covered / no face | camera signs unavailable; stroke cannot escalate from the camera | `pi/detector.py` (availability) |

## Known limitations

- **Daylight camera only**; glasses, night and strong backlight degrade the landmarks.
  The mouth-gap measure assumes a roughly frontal face.
- **Speech verdict comes from the Pi (Z1).** By the paper's rule, a failed speech check
  on both attempts confirms a stroke when a face sign is present. A compromised Pi could
  fake both the face sign and two speech failures and so confirm a stroke without arm
  weakness. Mitigations for a product: speech scoring on the SDM, a signed detector
  (threat T8), or requiring the squeeze channel to agree.
- **"Prompt delivered"** means the samples reached the I2S output; nothing measures the
  speaker current, so a broken speaker wire goes unnoticed.
- **Key storage.** The repository ships a **demo** CAN master key so the boards pair with no
  set-up; it is therefore not secret, and anyone with the repository could forge frames
  (the attacker scripts deliberately do not use it). A deployment generates a private key
  (`tools/make_master_key.py --force`). Km is compiled into both firmwares and sits in plain
  flash; there is no secure boot or flash encryption on the DevKits. A product needs a
  secure element or eFuse-protected encrypted flash.
- **Clocks and counters.** The SDM's counter restarts at 0 with each new session key; a
  key exchange is triggered at every boot, so counters never wrap in practice
  (`CG_RX_REKEY` guards the 2^32 limit).
- **Car ECU reset during a manoeuvre.** A watchdog reset of the car ECU stops the
  motors where the car is (it boots with them off) but also turns the hazards off and
  forgets the manoeuvre; a production ECU would keep the manoeuvre state in a
  non-volatile record and resume the warnings after a reset.
- **CAN availability.** A flood of high-priority frames (0x000) blocks the bus; the system
  then degrades to driver control before the commit (by design) but cannot prevent the
  denial of service.
- **MCP2515 logic levels**: 5 V modules driven by 3.3 V logic (WIRING.md).
- **No real vehicle signals** (speed, pedals, steering torque, turn signals): no context
  gate for manoeuvres; a fast steering manoeuvre may look like a steering sign.
- **Baselines** are learned from the first 120 s of each drive; an impaired start
  would be learned as normal.
- **Fusion weights are not trained**, and the confidence is therefore not calibrated in a
  statistical sense; it is used only as a blocking gate.
- **Clinical thresholds** (Table I) are starting values to tune, not clinical cut-offs.
- The demo runs one right-hand-traffic layout; intersections, tunnels and level crossings
  are not handled.

## Privacy

- Raw signals stay in RAM on the Pi and the SDM. They are written to disk only with
  `python -m pi run --record`, for consented test drives of team members, and only as
  sensor values and face *features* (never images or audio).
- The microphone is read only during the 4 s answer windows opened by the SDM (and
  during an enrolment requested in s0); the audio is scored and discarded.
- The speech profile holds features only and is AES-GCM encrypted.
- The camera preview is shown on the local dashboard and never stored.
- The emergency message carries only the minimal set (PROTOCOL.md), is encrypted to the
  PSAP and signed with a one-trip pseudonym.
- `logs/` is never committed; share only `results/`.
