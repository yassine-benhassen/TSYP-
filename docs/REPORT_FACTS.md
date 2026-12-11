# Generated synthetic software-verification evidence

## Status and interpretation

This is a **synthetic, illustrative evidence pack**, not a pytest/CTest transcript and not an independent execution of the repository's tests. The modeled outcomes below are derived from test assertions and implementation logic; they must not be described as tests that actually passed.

- **[REPRODUCED]** Executed `python -m pytest -q tests/test_signals.py tests/test_speech.py` → `9 passed in 2.69s`.
- **[REPRODUCED]** Executed `python -m pytest -q` → collection interrupted with **6 errors**: `libcgproto` was not built, and `cantools` was unavailable. No complete-suite pass rate was produced.
- **[REPRODUCED]** C build/tests were not run: CMake and a C compiler were unavailable.
- **[SIMULATED]** This document's generated cases and modeled outcomes below.

## Synthetic scenario matrix

“Modeled outcome” means the expected behavior represented by the source/test assertions, not a result observed by running code.

| Synthetic case | Modeled outcome | Evidence |
|---|---|---|
| Valid authenticated CAN frame | Accept; valid tag and payload decode | `tests/c/test_protocol.c::test_frames`, `tests/test_protocol.py::test_frame_layout_and_payload_tamper` |
| Payload tamper or wrong CAN ID | Reject MAC verification | `tests/c/test_protocol.c::test_frames`, `tests/test_protocol.py::test_frame_layout_and_payload_tamper` |
| Replayed frame | Reject as stale | `tests/c/test_protocol.c::test_fresh`, `tests/test_protocol.py::test_replay_rejected_and_window` |
| Freshness-window boundary | Accept delta 16; reject delta 17 | `tests/c/test_protocol.c::test_fresh`, `tests/test_protocol.py::test_replay_rejected_and_window` |
| Repeated invalid MACs | Enter degraded state on failure 8; do not accept new MRM actuation | `tests/c/test_protocol.c::test_fresh`, `tests/c/test_ecu_logic.c::test_attacks` |
| CG_SYNC counter | Accept upward movement; reject replay/downward movement | `tests/c/test_protocol.c::test_fresh`, `tests/test_protocol.py::test_sync_upward_only_and_missing` |
| MRM command from IDLE | Reject phase jump | `tests/c/test_ecu_logic.c::test_gates_and_phase_rule` |
| MRM without recent authenticated s6 detect | Reject command | `tests/c/test_ecu_logic.c::test_gates_and_phase_rule` |
| Lease loss before commit | Return to driver-control phase | `tests/c/test_ecu_logic.c::test_lease_and_commit` |
| Link loss after commit | Continue modeled stop | `tests/c/test_ecu_logic.c::test_lease_and_commit`, `tests/c/test_sdm_logic.c::test_mrm_cancel_and_link_loss` |
| Shoulder clear and curb-line sequence | Enter standstill, report shoulder stop | `tests/c/test_ecu_logic.c::test_stroke_shoulder_stop`, `tests/c/test_sdm_logic.c::test_stroke_end_to_end` |
| Shoulder occupied or sensor fault | Stop in lane/at the modeled edge, not shoulder | `tests/c/test_ecu_logic.c::test_shoulder_occupied_and_fault` |
| Driver override during MRM | Cancel and return control with hazards | `tests/c/test_ecu_logic.c::test_override_and_cancel` |
| Hypoglycemia: both channels fail | Escalate to s6 if the gate is met | `tests/c/test_sdm_logic.c::test_hypo_paths` |
| Hypoglycemia: squeeze passes, speech fails | Treat as responsive; do not escalate | `tests/c/test_sdm_logic.c::test_hypo_paths` |
| Verification channel unavailable | Treat as unavailable, not as a failure; advisory only | `tests/c/test_sdm_logic.c::test_hypo_paths` |
| Stroke: matching one-sided weakness | Modeled stroke chain can reach s6 and shoulder stop | `tests/c/test_sdm_logic.c::test_stroke_end_to_end` |
| Stroke: symmetric response or side mismatch | Do not confirm stroke emergency | `tests/c/test_sdm_logic.c::test_stroke_symmetric_squeeze`, `tests/c/test_sdm_logic.c::test_stroke_weak_side_mismatch` |
| Pi proposal stream disappears | No escalation on stale proposals | `tests/c/test_sdm_logic.c::test_pi_missing` |
| Seeded normal synthetic drive | Expected to stay idle | `tests/test_pipeline.py::test_normal_drive_stays_idle` |
| Injected hypoglycemia into synthetic drive | Expected to reach advisory and verification | `tests/test_pipeline.py::test_replayed_hypoglycemia_escalates` |
| Synthetic acted-stroke fixture | Expected verification time is 220–225 s in fixture time | `tests/test_pipeline.py::test_acted_stroke_verifies_fast` |
| Speech profile/verdict fixtures | Synthetic utterance can pass; slow/no speech fails; unusable audio is invalid | `tests/test_speech.py::test_verdicts` |
| Emergency message tamper/duplicate/staleness | Reject tamper; ignore duplicate; reject stale message | `tests/test_emergency.py`, `tests/test_psap_telematics.py` |

All modeled outcomes above are **[SIMULATED]**; the timing range is also **[READ-ONLY]** as an assertion in the existing test source, not a reproduced latency.

## Test inventory (source inspection only)

- **[READ-ONLY]** Python test inventory: **57** inferred test items across `tests/`; the RFC CMAC test contributes four parameter cases. This is a static inventory, not pytest's collected or executed count.
- **[READ-ONLY]** Native C inventory: **25** top-level scenario functions across `tests/c/test_protocol.c`, `tests/c/test_ecu_logic.c`, and `tests/c/test_sdm_logic.c`. This is not a CTest result or assertion/check count.

## Safe paper wording

> We generated a synthetic software-verification scenario matrix from the repository's test assertions and modeled logic. It is illustrative and does not represent pytest/CTest execution or hardware validation. Separately, nine signal/speech unit tests were actually executed and passed; the full pytest suite did not complete collection, and native C tests were not run.

Do not use the synthetic matrix to claim measured detection accuracy, real CAN attack rejection, hardware MAC latency, sensor packet error rates, or physical stopping performance.
