"""Wires the Pi parts together for live runs, the hypoglycemia replay and enrolment."""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from cgproto import frames, hostlink

from . import speech
from .config import Cfg, repo_path
from .dashboard import Dashboard, View
from .events import FaceFrame, SensorFrame
from .pipeline import Pipeline, to_wire
from .proposer import Proposal
from .runlog import RunLog, SignalRecorder
from .telematics import Telematics, utc_from_session

STOP_NAMES = {0: "none", 1: "centered in lane", 2: "right edge", 3: "shoulder"}
EVENT_LETTER = {0: "N", 1: "H", 2: "S", 3: "F", 4: "U", 5: "G", 6: "I"}


class App:
    """One CabinGuard run on the Pi (live or replay)."""

    def __init__(self, cfg: Cfg, *, mode: str, use_sdm: bool, camera: bool, can: bool,
                 dashboard: bool, record: bool) -> None:
        self.cfg = cfg
        self.mode = mode
        self.t0 = time.monotonic()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        logdir = repo_path(cfg.logs.dir)
        self.log = RunLog(logdir, stamp)
        self.recorder = SignalRecorder(logdir, stamp) if record else None
        self.pipe = Pipeline(cfg)
        self.lock = threading.Lock()
        self.seq = 0
        self.status: hostlink.Status | None = None
        self.sdm_state = 0
        self.s6_sent = False
        self.last_prop: Proposal | None = None
        self.view = View(mode=mode)
        self.speech_profile = speech.load_profile(repo_path(cfg.speech.profile), repo_path(cfg.speech.profile_key))
        self.audio_q: queue.Queue[tuple[int, np.ndarray]] = queue.Queue()
        self.enrol_audio: queue.Queue[np.ndarray] = queue.Queue()

        self.link = None
        if use_sdm:
            from .serial_link import Handlers, SdmLink

            self.link = SdmLink(cfg.serial.port, Handlers(self.on_sensor, self.on_status, self.on_sdm_log,
                                                          self.on_prompt, self.on_audio), self.clock)
        self.camera = None
        if camera and cfg.camera.enabled:
            c = cfg.camera
            if c.get("source", "picamera") == "dms_udp":   # vision/ CV module running as its own process
                from .dms_bridge import DmsReceiver

                self.camera = DmsReceiver(int(c.get("dms_port", 5005)), self.on_face, self.clock)
            else:
                from .vision import Camera

                self.camera = Camera(int(c.width), int(c.height), int(c.fps), bool(c.mirror), self.on_face,
                                     self.clock)
        self.canmon = None
        if can and cfg.can.enabled:
            from .can_monitor import CanMonitor

            self.canmon = CanMonitor(cfg.can.channel, logdir / f"can_{stamp}.log")
        self.tel = self._telematics()
        self.dash = Dashboard(int(cfg.dashboard.width), int(cfg.dashboard.height)) if dashboard else None

    def clock(self) -> float:
        """Session clock in seconds."""
        return time.monotonic() - self.t0

    def _telematics(self) -> Telematics | None:
        t = self.cfg.telematics
        try:
            tel = Telematics(t.psap_url, repo_path(t.tls_ca), repo_path(t.psap_public_key), repo_path(t.pseudonyms),
                             repo_path(t.outbox), float(t.retry_s), (float(t.location[0]), float(t.location[1])),
                             lambda s: self.log.write("TEL", s))
        except (OSError, ValueError) as exc:
            self.log.write("TEL", f"telematics disabled ({exc}); create keys with python -m psap.keygen")
            return None
        return tel

    # ---------------------------------------------------------------- inputs

    def feed(self, e: SensorFrame | FaceFrame) -> None:
        """Push one frame through the pipeline (any thread)."""
        if self.recorder is not None:
            self.recorder.add(e)
        with self.lock:
            p = self.pipe.feed(e)
        if self.dash is not None and isinstance(e, SensorFrame):
            self.dash.ecg.add(e.ecg[0])
            self.dash.ecg.add(e.ecg[1])
            self.dash.grip_l.add(e.fsr_l)
            self.dash.grip_r.add(e.fsr_r)
            if e.seq % 12 == 0:
                self.dash.gsr.add(e.gsr)
                self.dash.angle.add(self.pipe.detector.steer.angle)
        if p is not None:
            self._on_proposal(p)

    on_sensor = feed
    on_face = feed

    def _on_proposal(self, p: Proposal) -> None:
        prev = self.last_prop
        self.last_prop = p
        if prev is None or (p.state, p.event) != (prev.state, prev.event):
            onset = f" onset={p.onset:.1f}" if p.onset is not None else ""
            self.log.write("PI", f"proposal s{p.state} {p.event} conf={p.confidence:.2f}"
                                 f"{' uncertain' if p.uncertain else ''} reason={p.reason}{onset} t={p.t:.1f}")
            if p.onset is not None and p.state > 0:
                self.log.write("PI", f"latency onset->proposal s{p.state} {p.t - p.onset:.2f} s")
        if self.link is not None:
            self.seq += 1
            self.link.send_proposal(to_wire(p, self.seq, self.canmon is not None and self.canmon.ok))

    def on_sdm_log(self, text: str) -> None:
        """A log line from the SDM."""
        self.log.write("SDM", text)

    def on_prompt(self, prompt_id: int, attempt: int) -> None:
        """The SDM started a prompt."""
        self.log.write("PI", f"prompt {prompt_id} attempt {attempt}")

    def on_audio(self, attempt: int, x: np.ndarray) -> None:
        """An answer (or enrolment) recording arrived; scored off the reader thread."""
        if attempt == 0:
            self.enrol_audio.put(x)
        else:
            self.audio_q.put((attempt, x))

    def on_status(self, st: hostlink.Status) -> None:
        """Authenticated safety state forwarded by the SDM (10 Hz)."""
        self.status = st
        if st.state != self.sdm_state:
            self.log.write("PI", f"sdm state s{st.state} event {EVENT_LETTER.get(st.event, '?')}")
            p = self.last_prop
            if p is not None and p.onset is not None and st.state in (2, 3, 4, 6):
                lat = self.pipe.detector.signs.t - p.onset
                self.view.latency = f"onset -> s{st.state}: {lat:.1f} s"
                self.log.write("PI", f"latency onset->s{st.state} {lat:.2f} s")
            if st.state == 0:
                self.s6_sent = False
            self.sdm_state = st.state
        if st.state == 6 and not self.s6_sent:
            self.s6_sent = True
            self._send_emergency(st)

    def _send_emergency(self, st: hostlink.Status) -> None:
        if self.tel is None:
            self.log.write("TEL", "s6 reached but telematics is disabled")
            return
        ev = EVENT_LETTER.get(st.event, "U")
        ecu = frames.EcuStatus.unpack(bytes(st.ecu))
        vehicle = {"phase": frames.phase_name(ecu.phase) if ecu else "unknown",
                   "stop_location": STOP_NAMES.get(ecu.stop, "none") if ecu else "none",
                   "hazards": bool(ecu.hazards) if ecu else False}
        p = self.last_prop
        now = datetime.now(timezone.utc)
        stroke = hypo = None
        if ev == "S":
            lkw = utc_from_session(self.pipe.detector.signs.t, p.onset) if p and p.onset is not None else now
            signs = p.signs.active() if p else []
            stroke = {"deficit_side": {1: "left", 2: "right"}.get(st.deficit_side, "unknown"),
                      "signs": [s for s in signs if s in ("face", "arm", "gaze")],
                      "gaze_deviation": bool(p and p.signs.gaze), "last_known_well": lkw}
        elif ev in ("H", "G"):
            minutes = int((self.pipe.detector.signs.t - p.onset) / 60) if p and p.onset is not None else 0
            hypo = {"last_prompt_answered": st.squeeze == hostlink.CH_PASS or st.speech == hostlink.CH_PASS,
                    "impairment_minutes": minutes}
        self.tel.emergency(ev, p.confidence if p else 0.0, vehicle, now, stroke=stroke, hypo=hypo)

    # ---------------------------------------------------------------- loops

    def _speech_worker(self) -> None:
        sc = self.cfg.speech
        while True:
            attempt, x = self.audio_q.get()
            verdict, why = speech.score(x if len(x) else None, int(sc.sample_rate), self.speech_profile,
                                        float(sc.articulation_ratio), float(sc.dtw_z))
            self.log.write("PI", f"speech attempt {attempt}: {speech.NAMES[verdict]} ({why})")
            if self.link is not None:
                self.link.send_speech(attempt, verdict)

    def _update_view(self) -> None:
        v = self.view
        st = self.status
        p = self.last_prop
        if p is not None:
            v.pi_state, v.pi_reason = p.state, p.reason or "-"
            v.event, v.confidence, v.uncertain = p.event, p.confidence, p.uncertain
        if st is not None:
            v.sdm_state = st.state
            v.event = EVENT_LETTER.get(st.event, v.event) if st.state else v.event
            ecu = frames.EcuStatus.unpack(bytes(st.ecu))
            if ecu is not None:
                v.ecu = (f"vehicle: {frames.phase_name(ecu.phase)}  stop: {STOP_NAMES.get(ecu.stop, '?')}"
                         f"  hazards {'on' if ecu.hazards else 'off'}  horn {'on' if ecu.horn else 'off'}")
            sess = "session ok" if st.flags & 1 else "NO SESSION"
            v.security = (f"CAN security: {sess}, ECU link {'ok' if st.flags & 4 else 'MISSING'}, "
                          f"MAC fails {st.mac_fails}" + ("  SECURITY-DEGRADED" if st.flags & 2 else ""))
            if st.flags & 8:
                v.verify = f"verifying: attempt {st.attempt}"
            elif st.squeeze or st.speech:
                v.verify = (f"last check: squeeze {speech.NAMES.get(st.squeeze, '?')} "
                            f"speech {speech.NAMES.get(st.speech, '?')}  AI {st.squeeze_ai / 100:.2f}")
        elif self.link is None:
            v.sdm_state = p.state if p else 0
        if self.canmon is not None:
            v.can = f"can0 (listen-only): {sum(self.canmon.counts.values())} frames"
        if self.tel is not None:
            n = len(list(self.tel.outbox.glob("*.json")))
            v.psap = f"emergency outbox: {n} queued" if n else "emergency outbox: empty"
        v.log = list(self.log.tail)
        v.preview = self.camera.preview if self.camera is not None else None

    def run_live(self) -> None:
        """Live operation until Ctrl-C (or q in the dashboard)."""
        self.log.write("PI", f"start mode={self.mode}")
        for part in (self.link, self.camera, self.canmon, self.tel):
            if part is not None:
                part.start()
        threading.Thread(target=self._speech_worker, name="speech", daemon=True).start()
        try:
            self._loop(lambda: True)
        finally:
            self.shutdown()

    def _loop(self, alive: Callable[[], bool]) -> None:
        while alive():
            time.sleep(0.1)
            if self.link is not None and self.last_prop is not None:
                self.seq += 1
                self.link.send_proposal(to_wire(self.last_prop, self.seq, self.canmon is not None and self.canmon.ok))
            self._update_view()
            if self.dash is not None and not self.dash.render(self.view):
                break

    def run_replay(self, events: Iterable[SensorFrame | FaceFrame], label: str, speed: float) -> None:
        """Feed recorded (and injected) frames through the same pipeline at speed x real time."""
        from .hypo_replay import play

        self.log.write("PI", f"start replay: {label}")
        for part in (self.link, self.canmon, self.tel):
            if part is not None:
                part.start()
        threading.Thread(target=self._speech_worker, name="speech", daemon=True).start()
        done = threading.Event()

        def feeder() -> None:
            for e in play(events, speed):
                self.feed(e)
            done.set()

        threading.Thread(target=feeder, name="replay", daemon=True).start()
        try:
            if self.dash is None and self.link is None:
                done.wait()
            else:
                self._loop(lambda: not done.is_set())
        finally:
            self.log.write("PI", "end replay")
            self.shutdown()

    def enrol(self, n: int) -> Path:
        """Record n enrolment sentences through the SDM and save the encrypted profile."""
        if self.link is None:
            raise RuntimeError("enrolment needs the SDM link")
        self.link.start()
        recs = []
        for i in range(n):
            input(f"[{i + 1}/{n}] press Enter, then say your sentence (4 s)...")
            self.link.request_enrol()
            recs.append(self.enrol_audio.get(timeout=10))
        sc = self.cfg.speech
        profile = speech.enrol(recs, int(sc.sample_rate))
        path = repo_path(sc.profile)
        speech.save_profile(profile, path, repo_path(sc.profile_key))
        self.log.write("PI", f"speech profile saved ({n} recordings, rate {profile.rate:.1f}/s)")
        self.shutdown()
        return path

    def shutdown(self) -> None:
        """Stop every part and close files."""
        for part in (self.camera, self.canmon, self.tel, self.link):
            if part is not None:
                try:
                    part.stop()
                except Exception:  # noqa: BLE001 - best effort on exit
                    pass
        if self.dash is not None:
            self.dash.close()
        if self.recorder is not None:
            self.recorder.close()
        self.log.close()
