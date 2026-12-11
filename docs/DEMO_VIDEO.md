# Demo video

Scene list for the 2-minute demo (and a longer version for the submission). Every
scene carries an on-screen label saying what is **real**, **acted**, **replayed** or
**simulated**. Show the exact log lines; they are fixed strings in the firmware.

Legend: **real** = real hardware, real signals, real code running; **acted** = a team
member imitates a sign; **replayed** = recorded data with injected effects; **simulated**
= a stand-in for a part that does not exist in the prototype.

| # | Scene | What is on screen | Real / acted / replayed / simulated |
|---|---|---|---|
| 1 | The system | bench wheel with sensors, Pi + dashboard, 3 m tether, car on the taped track, laptop PSAP | real hardware; PSAP **simulated** (labelled on its page) |
| 2 | Start-up | SDM and car exchange nonces: car log `session key confirmed`; dashboard "CAN security: session ok" | real |
| 3 | Normal driving | driver turns the wheel; dashboard s0 IDLE, four live graphs (ECG, grips, GSR, steering) | real signals, real person |
| 4 | Stroke | driver droops the left mouth corner and lifts the left hand -> dashboard "Pi proposes s3: face droop + one hand off", banner s3 VERIFY, latency onset -> s3 | real pipeline; the stroke is **acted** |
| 5 | Verification | chime + "Squeeze the wheel twice and repeat your sentence"; the driver squeezes with the right hand only; SDM log `attempt 1: squeeze PASS speech ... AI 0 weak left`, louder prompt, `attempt 2 ...`, `stroke confirmed: one-sided weakness on both attempts`, banner s6 | real SDM decision; weakness **acted** |
| 6 | Car reaction | car log `s6 -> MRM: hazards on, decelerating`; hazards flash, two horn bursts every 5 s, the car slows while staying on the black road; `shoulder clear -> right indicator, moving to shoulder` (right LED alone); `left the road -> stop on shoulder`; hazards back on; `phase STANDSTILL` | real car and firmware; the spin-up speed **simulates** a moving vehicle; doors / parking brake status bits **simulated** |
| 7 | Emergency message | PSAP page: "SIMULATED EMERGENCY SERVICE", etiology stroke-suspected, deficit side left, last known well, stop on shoulder, coordinate; no name / VIN / image | real signing, encryption and TLS; service and coordinate **simulated** |
| 8 | Shoulder occupied | a box beside the car before s6 -> `shoulder occupied -> stop in lane` after 5 s | real |
| 9 | Hypoglycemia | dashboard labelled "REPLAY x10 - hypoglycemia injected into a recorded normal drive": steering and eye signs, heart rate and GSR rise -> s2 advisory ("... check your glucose"), then s3 verification with live prompts | **replayed** (recorded team drive + injected effects); prompts and squeeze real; car reaction not shown |
| 10 | Replay attack | `python -m attacker.replay ...` on the Pi -> car log `REJECTED stale counter` | real attack on the real bus |
| 11 | Forgery | `python -m attacker.forge --attack wrong-key --n 10` -> `REJECTED MAC fail` x 8, then `SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on`; the SDM sees the ECU's security fault, logs `ECU reports SECURITY-DEGRADED -> driver warned` and speaks the security prompt | real |
| 12 | Forged emergency command | `--attack phase-jump` (a CG_CMD asking for MRM from IDLE) -> `REJECTED MAC fail`: without the key a forged phase change never reaches the phase check (`REJECTED phase jump` is covered by the unit tests) | real |
| 13 | Flood before commit | during s3, `--attack flood` -> `lease expired -> driver control`, `last command 3xx ms before` | real |
| 14 | SDM loss after commit | unplug the SDM's USB during the manoeuvre -> `lease expired after commit -> stop completes`, the car still stops | real |
| 15 | PSAP offline | stop the receiver, trigger s6 -> Pi log `PSAP unreachable ... stored`; restart -> `emergency message delivered` | real |
| 16 | Driver override | type `OVERRIDE` in the car's serial console during the manoeuvre -> `driver override -> driver control, hazards on` | override input **simulated** (no pedal or steering sensor on the car) |

## Recording checklist

- Start `python -m tools.serial_capture --port <car port> --name ecu` before each take
  and keep the terminal visible for the log lines.
- Keep the dashboard mode label visible in the replay scene.
- Show the PSAP banner in every PSAP shot.
- Do not film faces other than the consenting actor; the camera preview is local only.
- Keep the logs of each take: they are the trials of `logs/trials.csv`.
