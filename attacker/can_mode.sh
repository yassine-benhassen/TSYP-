#!/usr/bin/env bash
# Switch the Pi's MCP2515 (can0) between listen-only (monitor, normal operation)
# and normal mode (attacker node for the demo). Usage: attacker/can_mode.sh listen|attack
set -euo pipefail
mode="${1:?usage: can_mode.sh listen|attack}"
sudo ip link set can0 down
if [ "$mode" = "listen" ]; then
  sudo ip link set can0 up type can bitrate 500000 listen-only on
else
  sudo ip link set can0 up type can bitrate 500000 listen-only off
fi
ip -details link show can0 | grep -E "can |state"
