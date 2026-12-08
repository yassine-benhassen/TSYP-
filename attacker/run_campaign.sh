#!/usr/bin/env bash
# Security campaign on the real bus. Start the SDM and the car ECU first and capture
# the car's USB log in parallel (python -m tools.serial_capture --port /dev/ttyACM1).
# Then: python -m tools.logs_to_results security
set -euo pipefail
N="${N:-200}"
cd "$(dirname "$0")/.."
attacker/can_mode.sh attack
python -m attacker.capture --seconds 20 --out logs/capture_campaign.log
python -m attacker.replay --capture logs/capture_campaign.log --only all
python -m attacker.replay --capture logs/capture_campaign.log --only sync
for a in wrong-key bad-mac tamper phase-jump stale keyx; do
  python -m attacker.forge --attack "$a" --n "$N"
  sleep 2
done
python -m attacker.forge --attack flood --seconds 3
attacker/can_mode.sh listen
