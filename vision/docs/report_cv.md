# Computer-Vision Module – report section (IEEE style)

### C. In-Cabin Computer Vision

**Sensing and processing.** A Raspberry Pi Camera v1.3 (640×480) facing the driver feeds a Raspberry
Pi 4. MediaPipe Face Landmarker [1] gives 478 face and iris landmarks per frame, from which we compute
head pose, eye aspect ratio (EAR) [2], iris position and mouth/eye asymmetry. The hands are only
partly visible on the wheel rim, so hands-on-wheel is judged by the appearance of two small rim zones.
The module reports *signs*, not a diagnosis: its JSON output (10 Hz, UDP) is fused with the other
sensors, which separate hypoglycemia from drowsiness.

**Models and parameters.** No model is trained by us: we use pre-trained models and explainable rules.
- **Face Landmarker** (MediaPipe Tasks, float16 bundle, 3.7 MB). A BlazeFace short-range detector [3]
  finds the face. A face-mesh regressor then gives 478 3-D landmarks, including the irises [4], [5],
  plus the facial transformation matrix that gives head yaw, pitch and roll.
- **Settings:** VIDEO mode (the face is tracked between frames; the detector re-runs only when tracking
  is lost), one face, detection / presence / tracking confidence 0.5, blendshapes off to save CPU.
- **Capture:** 640×480 RGB at 30 fps. Only the newest frame is processed: frames are dropped, never
  queued, so latency stays low.
- **Hand Landmarker** (21 landmarks per hand [6]; 2 hands, confidence 0.4, every 5th frame). It is
  used when the hands are fully visible. With our mounting the hands are cut by the image edge, so on
  the Pi each hand is judged from a 16×16 CIE-Lab thumbnail of its rim zone. The hand is "off" when
  the RMS distance to the learned "hand on" look exceeds a learned limit (kept between 12 and 40).
- **Measures:** EAR from 6 landmarks per eye. Mouth droop = height difference of the two mouth
  corners ÷ outer eye-corner distance, corrected for head pitch (slope re-learned per driver).
  Values are smoothed with 1 s rolling medians.

**Signs.** *Hypoglycemia* (impaired alertness [7]): PERCLOS-P80 > 15 % over 60 s [8], eye closure
≥ 1.5 s (microsleep) and ≥ 3 s (sleep) [9], repeated head nods, sustained head drop. *Stroke*
(FAST / Cincinnati scale [10], [11]): one-sided mouth-corner droop (asymmetry normalised by eye-corner
distance and corrected for head pitch), conjugate gaze deviation [12] (≥ 20° for 5 s, no turn
signal), one arm off the wheel for 10 s. A stroke ALERT needs two signs, or droop held 5 s, or both
hands off 10 s; an alertness ALERT needs two signs, or eyes closed 3 s, or head drop held 3 s.

**Thresholds adapted on every drive.** The driver is never asked to calibrate. Each drive starts
fresh (the driver may change): a 5 s baseline from normal driving, then 3 min of passive learning.
Each threshold becomes *clip(median + 3·1.4826·MAD, standard value, ceiling)*. The robust MAD [13]
ignores mirror checks and sneezes. The literature value is the floor, so no driver gets a more
sensitive rule. The ceiling stops an already-impaired driver from becoming "the new normal". The
baseline is re-centred on the real driving posture. Each hand zone's normal look is learned by
splitting its samples at the natural gap (Otsu [14]). The collapse rules (sleep, head drop, both
hands off) stay active during learning. In our test the learning moved nod 15°→22°, head drop
25°→35° and mouth droop 0.020→0.035 (ceiling) for an expressive driver.

**Confidence and fault handling.** Confidence = (1 − Π(1 − wᵢeᵢ))·q. eᵢ is how far each sign has
progressed toward its rule, wᵢ its weight (0.9 for signs that alert alone), and q the data quality
(face-visible ratio × frame-rate factor). Stroke confidence is multiplied by 0.6 when the sides
disagree (droop and arm must be on the same side, gaze toward the opposite side). Missing data is
*unknown*, never normal: driver not visible after 5 s, camera-fault heartbeat with automatic
restart, hand signs ignored while the face is lost.

**Results (live, Pi 4, 1 actor, 2 sessions).** In the second session a guide announced each test (3
repetitions). Latency is measured from the moment the action really starts in the data; every alert
was checked against the video.

| Sign | Detected | Latency (mean, min–max) | Confidence (mean) |
|---|---|---|---|
| Eyes closed (sleep) | 3/3 | 3.6 s (2.9–4.7) | 0.88 |
| Head drop | 6/6 | 3.1 s (3.0–3.2) | 0.90 face visible; 0–0.28 face lost |
| Face droop | 4/4 | 5.1 s (5.0–5.1) | 0.90 |
| Gaze deviation (sign) | 2/3 | 5.1 s | 0.60 |
| One hand off (sign) | 3/3 | 9.9 s (9.4–10.1) | 0.50 |
| Both hands off | 2/2 | 10.1 s | 0.90 |
| Driver not visible | 3/3 | 5.0 s (4.9–5.1) | – |

Other measured results:
- **Overall:** 23 of 24 measurable tests detected. The missed gaze test was not held for 5 s.
- **Hands on wheel:** 97–100 % of frames correct, in labelled sessions.
- **Face droop:** normal driving p99 0.014, acted droop 0.030–0.048.
- **Speed:** 12.0 fps; 76 ms of processing per frame; 104 ms from camera frame to output.
- **False alarms:** none in 2 min of normal driving. There were 18 false alertness alerts while the
  driver looked down at the hands, because from the low camera angle downward-looking eyes look closed.
- **Lower confidence:** a one-hand or gaze sign scores 0.5–0.6 on its own, because it needs a second
  sign. Head-drop confidence falls when the face leaves the image.

**Assumptions.** Our test environment assumes **daylight** (the camera has no infrared lighting). It
also assumes the driver drives correctly, with **both hands on the wheel at the 10:10 position**. The
hand zones sit where the hands grip the rim in that position, and a hand counts as "off" when it
leaves its zone.

**Limitations.** The sessions were short, with one actor, so no false-alarm rate per hour is claimed
yet (the benchmark tool is provided). Looking down is still confused with eye closure from a low
camera. A hand zone that changes a lot during learning is set to "unknown" by design: in session 2
this disabled the left-hand and both-hands tests. The hand zones depend on the camera mounting. There
is no IR lighting, so the system is untested at night. Yaw and pitch are limited to about ±20°.

### References

[1] C. Lugaresi *et al.*, "MediaPipe: A framework for building perception pipelines," arXiv:1906.08172, 2019.
[2] T. Soukupová and J. Čech, "Real-time eye blink detection using facial landmarks," in *Proc. 21st Computer Vision Winter Workshop*, 2016.
[3] V. Bazarevsky *et al.*, "BlazeFace: Sub-millisecond neural face detection on mobile GPUs," arXiv:1907.05047, 2019.
[4] Y. Kartynnik *et al.*, "Real-time facial surface geometry from monocular video on mobile GPUs," arXiv:1907.06724, 2019.
[5] I. Grishchenko *et al.*, "Attention Mesh: High-fidelity face mesh prediction in real-time," arXiv:2006.10962, 2020.
[6] F. Zhang *et al.*, "MediaPipe Hands: On-device real-time hand tracking," arXiv:2006.10214, 2020.
[7] D. J. Cox *et al.*, "Progressive hypoglycemia's impact on driving simulation performance," *Diabetes Care*, vol. 23, no. 2, pp. 163–170, 2000.
[8] D. F. Dinges and R. Grace, "PERCLOS: A valid psychophysiological measure of alertness as assessed by psychomotor vigilance," FHWA, Tech. Rep. FHWA-MCRT-98-006, 1998.
[9] Euro NCAP, "Assessment Protocol – Safety Assist: Safe Driving (Driver State Monitoring)," 2023.
[10] R. Kothari *et al.*, "Cincinnati Prehospital Stroke Scale: reproducibility and validity," *Ann. Emerg. Med.*, vol. 33, no. 4, pp. 373–378, 1999.
[11] J. Harbison *et al.*, "Diagnostic accuracy of stroke referrals from primary care, emergency room physicians, and ambulance staff using the Face Arm Speech Test," *Stroke*, vol. 34, no. 1, pp. 71–76, 2003.
[12] C. C. Tijssen, J. A. van Gisbergen, and B. P. Schulte, "Conjugate eye deviation: side, site, and size of the hemispheric lesion," *Neurology*, vol. 41, no. 6, pp. 846–850, 1991.
[13] C. Leys *et al.*, "Detecting outliers: Do not use standard deviation around the mean, use absolute deviation around the median," *J. Exp. Soc. Psychol.*, vol. 49, no. 4, pp. 764–766, 2013.
[14] N. Otsu, "A threshold selection method from gray-level histograms," *IEEE Trans. Syst., Man, Cybern.*, vol. 9, no. 1, pp. 62–66, 1979.
