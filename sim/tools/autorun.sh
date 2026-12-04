#!/usr/bin/env bash
# One-click mission: open the camp, trigger the landslide, hit a Scout once the search starts, let a reserve take
# over, and shut everything down when every drone has landed. Progress goes to ~/resqmesh/run/autorun.json.
# usage: autorun.sh [seed]
source "$(dirname "$0")/story_env.sh"
SEED=${1:-19}
ST=$RUN/autorun.json
T0=$(date +%s)

say() {
  printf '{"stage":"%s","text":"%s","t":%d,"started":%d}\n' "$1" "$2" "$(date +%s)" "$T0" > "$ST.tmp" && mv "$ST.tmp" "$ST"
  echo "[autorun $(date +%T)] $1: $2"
}
wait_for() {  # wait_for <text in the planner log> <timeout s>
  local end=$(( $(date +%s) + $2 ))
  until grep -q "$1" "$LOG/stack.log" 2>/dev/null; do
    [ "$(date +%s)" -ge "$end" ] && return 1
    sleep 3
  done
}
cam() { python3 "$SIM/tools/camera.py" "$@" >/dev/null 2>&1; }
finish() {
  [ -n "$LANDCAM" ] && kill "$LANDCAM" 2>/dev/null
  say stopping "Shutting the simulation down"
  bash "$SIM/tools/kill_all.sh" >/dev/null 2>&1
  say "$1" "$2"
  exit 0
}
trap 'finish stopped "Stopped before the mission finished"' INT TERM

say starting "Opening the camp: Gazebo, the swarm and the base station (3 to 5 minutes)"
bash "$SIM/tools/run_story.sh"
[ -f "$RUN/ready" ] || finish failed "The camp did not come up"

say landslide "Swarm ready on the pads. Triggering the landslide (seed $SEED)"
bash "$SIM/tools/trigger.sh" "$SEED" >/dev/null 2>&1 &
TRIG=$!
cam landslide "$TRIG" &                  # the camera rides along the debris front
wait "$TRIG"; wait

wait_for "Deploying the swarm" 180 || finish failed "The swarm never received the landslide alert"
say takeoff "Alert received at the camp: the swarm is taking off"
cam follow resqmesh_mapper_5 -40 -40 22
wait_for "Scouts cleared to sweep" 600 || finish failed "The Scouts were never cleared to search"

say searching "Lidar map ready: Scouts are sweeping the debris"
cam follow resqmesh_scout_1 -18 -18 10
sleep 20

say scout_hit "Hitting scout_1 mid-search: motor failure"
bash "$SIM/tools/damage.sh" scout_1 >/dev/null 2>&1
sleep 12                                 # watch it go down
wait_for "Requesting reserve" 180 && { say reserve_called "scout_1 is down. The planner called a reserve Scout from the camp"; cam camp; }
wait_for "reserve from the camp) is on the mesh" 300 && {
  say reserve_flying "Reserve Scout launched and took over the lost Scout's search"
  cam follow resqmesh_scout_3 -18 -18 10
}

wait_for "Search complete" 1800 || finish failed "The search did not finish within 30 minutes"
say returning "Search complete: every drone is flying back to the camp"
python3 "$SIM/tools/camera.py" landing >/dev/null 2>&1 &   # trail the swarm home, then the pads close-up
LANDCAM=$!
wait_for "Mission complete" 600 || finish failed "Not every drone landed within 10 minutes"

say complete "All drones landed at the camp. Mission complete"
kill "$LANDCAM" 2>/dev/null; LANDCAM=
cam pads
sleep 30
finish done "Mission complete. The simulation has shut itself down"
