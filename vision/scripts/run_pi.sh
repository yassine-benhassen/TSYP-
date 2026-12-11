#!/usr/bin/env bash
# Start the driver monitor on the Pi in the background, with the browser stream.
#   bash scripts/run_pi.sh                 # passive start: just drive (3 min learning, then detection)
#   bash scripts/run_pi.sh --reuse-profile # same driver restarting: skip the learning
# Stop:  pkill -f "python.*main.py"        Log:  tail -f logs/live.txt
cd "$(dirname "$0")/.."
pkill -f "python.*main.py" 2>/dev/null
sleep 1
mkdir -p logs
CFG=config.yaml
[ -f config_pi.yaml ] && CFG=config_pi.yaml   # Pi settings: rpicam, hand zones of our camera mounting
nohup .venv/bin/python -u main.py --config "$CFG" --headless --stream 8080 --log logs/live.jsonl "$@" > logs/live.txt 2>&1 &
IP=$(hostname -I | awk '{print $1}')
echo "Driver monitor running (pid $!)"
echo "  view : http://$IP:8080"
echo "  stop : pkill -f \"python.*main.py\""
echo "  log  : tail -f logs/live.txt"
