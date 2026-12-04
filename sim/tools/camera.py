"""Point the Gazebo GUI camera at the action, for the one-click mission (autorun.sh).

  camera.py landslide <pid>              ride along the debris front until process <pid> (the landslide) ends
  camera.py follow <model> [dx dy dz]    chase a drone from an offset (m, world frame)
  camera.py look <x> <y> <dist> <heading_deg> <elev_deg>   look at a ground point from a distance
  camera.py camp                         the rescue camp from above
  camera.py landing                      trail the swarm home, then watch it touch down on the pads (runs until killed)
  camera.py pads                         close-up of the landing pads
"""
import json
import math
import os
import re
import subprocess
import sys
import time

import numpy as np

SIM = os.path.expanduser('~/resqmesh/sim')
INFO = json.load(open(os.path.join(SIM, 'config', 'wayanad.json')))
WORLD = INFO['world']
GT = np.load(os.path.join(SIM, 'config', 'ground_truth.npz'))


def gz(service, reqtype, req, reptype='gz.msgs.Boolean'):
    subprocess.run(['gz', 'service', '-s', service, '--reqtype', reqtype, '--reptype', reptype, '--timeout', '3000',
                    '--req', req], capture_output=True, text=True)


def ground(x, y):
    z, res, x0, y0 = GT['z'], float(GT['res']), float(GT['x0']), float(GT['y0'])
    i = min(max((y - y0) / res, 0), z.shape[0] - 2)
    j = min(max((x - x0) / res, 0), z.shape[1] - 2)
    i0, j0 = int(i), int(j)
    fi, fj = i - i0, j - j0
    return float(z[i0, j0] * (1 - fi) * (1 - fj) + z[i0 + 1, j0] * fi * (1 - fj) + z[i0, j0 + 1] * (1 - fi) * fj
                 + z[i0 + 1, j0 + 1] * fi * fj)


def unfollow():
    gz('/gui/follow', 'gz.msgs.StringMsg', 'data: ""')


def look(x, y, dist, heading, elev):
    """Camera `dist` m from ground point (x, y), looking along `heading` (deg, from +x) and `elev` deg down."""
    h, e = math.radians(heading), math.radians(elev)
    tz = ground(x, y)
    cx, cy, cz = x - dist * math.cos(e) * math.cos(h), y - dist * math.cos(e) * math.sin(h), tz + dist * math.sin(e)
    cz = max(cz, ground(cx, cy) + 25)      # never under a hillside
    # yaw h, pitch e (positive pitch tips the camera's x axis down), roll 0
    cy_, sy, cp, sp = math.cos(h / 2), math.sin(h / 2), math.cos(e / 2), math.sin(e / 2)
    q = (-sy * sp, cy_ * sp, sy * cp, cy_ * cp)  # x, y, z, w
    gz('/gui/move_to/pose', 'gz.msgs.GUICamera',
       'pose: {position: {x: %.1f, y: %.1f, z: %.1f}, orientation: {x: %.5f, y: %.5f, z: %.5f, w: %.5f}}'
       % ((cx, cy, cz) + q))


def follow(model, dx=-22.0, dy=-22.0, dz=14.0):
    gz('/gui/follow/offset', 'gz.msgs.Vector3d', 'x: %.1f, y: %.1f, z: %.1f' % (dx, dy, dz))
    gz('/gui/follow', 'gz.msgs.StringMsg', 'data: "%s"' % model)


def camp():
    unfollow()
    look(0.0, 0.0, 140.0, 95.0, 35.0)


PADS = INFO['pads']
PAD_X = sum(p[0] for p in PADS.values()) / len(PADS)
PAD_Y = sum(p[1] for p in PADS.values()) / len(PADS)


def drone_poses():
    """{model: (x, y, z)} for every drone in the world, from one message of the pose topic."""
    r = subprocess.run(['gz', 'topic', '-e', '-n', '1', '-t', '/world/%s/dynamic_pose/info' % WORLD],
                       capture_output=True, text=True, timeout=15)
    out, name, xyz = {}, None, {}
    for ln in r.stdout.splitlines():
        ln = ln.strip()
        if ln.startswith('name:'):
            n = ln.split('"')[1] if '"' in ln else ''
            name = n if re.fullmatch(r'resqmesh_(scout|mapper|relay)_\d+', n) else None
            xyz = {}
        elif name and ln[:2] in ('x:', 'y:', 'z:') and name not in out:
            xyz[ln[0]] = float(ln[2:])
            if len(xyz) == 3:            # the first x/y/z after the name is the position
                out[name] = (xyz['x'], xyz['y'], xyz['z'])
    return out


def pads(heading=None):
    unfollow()
    look(PAD_X, PAD_Y, 75.0, 90.0 if heading is None else heading, 28.0)


def landing():
    """Trail the swarm on its way home, then hold a close-up of the pads while the drones touch down."""
    unfollow()
    close = False
    heading = None
    while True:
        try:
            poses = drone_poses()
        except subprocess.TimeoutExpired:
            continue
        flying = [(x, y) for x, y, z in poses.values() if z - ground(x, y) > 4.0]
        if flying:
            cx, cy = sum(p[0] for p in flying) / len(flying), sum(p[1] for p in flying) / len(flying)
            far = max(math.hypot(x - PAD_X, y - PAD_Y) for x, y in flying)
            # look from behind the swarm towards the camp, so the drones fly away from us onto their pads
            heading = math.degrees(math.atan2(PAD_Y - cy, PAD_X - cx)) if math.hypot(PAD_X - cx, PAD_Y - cy) > 20 else heading
            if far < 110:                    # everyone is over the camp: the touchdown close-up
                if not close:
                    close = True
                    pads(heading)
            elif not close:
                mx, my = (cx + PAD_X) / 2, (cy + PAD_Y) / 2
                spread = max(math.hypot(x - mx, y - my) for x, y in flying + [(PAD_X, PAD_Y)])
                look(mx, my, max(120.0, spread * 1.8), heading if heading is not None else 90.0, 35.0)
        time.sleep(2.0)


def debris_placed():
    r = subprocess.run(['gz', 'model', '--list'], capture_output=True, text=True, timeout=20)
    return sum(1 for ln in r.stdout.splitlines() if 'resqmesh_debris_' in ln)


def landslide(pid):
    segs = sorted(INFO['landslide']['debris'], key=lambda d: d['s0'])
    unfollow()
    shown = -99
    while True:
        try:
            os.kill(pid, 0)
        except OSError:
            break
        try:
            n = debris_placed()
        except subprocess.TimeoutExpired:
            continue
        k = min(max(n - 1, 0), len(segs) - 1)
        if k - shown >= 3 or shown < 0:     # move every few segments, so the glide stays smooth
            shown = k
            a, b = segs[max(k - 4, 0)]['center'], segs[k]['center']
            heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) if k else 65.0
            # beside and behind the front, looking down the flow
            look(b[0], b[1], 320.0, heading + 35.0, 32.0)
        time.sleep(1.0)
    # the debris field the swarm is about to search
    z = INFO['sectors'][0]
    look((z['start'][0] + z['end'][0]) / 2, (z['start'][1] + z['end'][1]) / 2, 330.0, 110.0, 38.0)


if __name__ == '__main__':
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == 'landslide':
        landslide(int(args[0]))
    elif cmd == 'follow':
        follow(args[0], *map(float, args[1:4]))
    elif cmd == 'look':
        unfollow()
        look(*map(float, args[:5]))
    elif cmd == 'camp':
        camp()
    elif cmd == 'landing':
        landing()
    elif cmd == 'pads':
        pads()
