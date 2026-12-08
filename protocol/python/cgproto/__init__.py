"""CabinGuard-ADI wire formats for Python.

``frames`` and ``hostlink`` call the same C library (``protocol/src``) that runs on both
ESP32 boards, so the CAN and USB formats are defined once. ``emergency`` defines the
signed, encrypted emergency message shared by the Pi telematics and the PSAP.
"""
