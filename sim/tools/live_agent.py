"""Local control agent for the website's LIVE mode: starts the simulation in WSL and serves the site.

Run on the Windows machine that has the simulation installed:  python sim/tools/live_agent.py
Then open http://127.0.0.1:8765 (or the deployed site) and press LIVE.
  GET  /status            {ok, wsl, sim_ready, running, swarm_ready, autorun}  (never starts Ubuntu by itself)
  POST /start             sync this checkout into WSL and open the camp (Gazebo + swarm + base)
  POST /trigger           the landslide            body: {"seed": 19}
  POST /damage            hit a drone              body: {"drone": "scout_1"}
  POST /autorun           the whole mission by itself, then shut down    body: {"seed": 19}
  POST /stop              stop everything
"""
import json
import os
import shlex
import subprocess
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

SIM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(SIM, 'dashboard')
DISTRO = 'Ubuntu-24.04'
PORT = 8765


def wsl_path(p):
    drive, rest = os.path.splitdrive(os.path.abspath(p))
    return shlex.quote('/mnt/%s%s' % (drive[0].lower(), rest.replace('\\', '/')))


NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # no console flashing up for each wsl.exe


def wsl(cmd, wait=True, timeout=20):
    args = ['wsl', '-d', DISTRO, '--', 'bash', '-lc', cmd]
    if not wait:
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=NO_WINDOW)
    try:
        r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                           creationflags=NO_WINDOW)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ''


def distro_running():
    """Is Ubuntu up? Asking `wsl -l --running` does not start it, unlike running any command inside it."""
    try:
        r = subprocess.run(['wsl', '-l', '--running', '-q'], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return False
    text = r.stdout.decode('utf-16-le', 'ignore') if b'\x00' in r.stdout else r.stdout.decode('utf-8', 'ignore')
    return any(ln.strip().strip('\x00') == DISTRO for ln in text.splitlines())


LAST = {'sim_ready': True, 'autorun': None}  # what the last look inside Ubuntu found


def status():
    # The site polls this every few seconds; looking inside a stopped Ubuntu would boot it and keep it running, so
    # while it is stopped (nothing can be running) answer from the last look instead.
    if not distro_running():
        auto = dict(LAST['autorun'], active=False) if LAST['autorun'] else None
        return {'ok': True, 'wsl': True, 'sim_ready': LAST['sim_ready'], 'running': False, 'swarm_ready': False,
                'autorun': auto}
    # [m]/[n] keep pgrep from matching this very command line
    code, out = wsl('test -d ~/resqmesh/sim/ros2_ws/install/resqmesh_mission && echo installed; '
                    'pgrep -f "gz si[m] -" >/dev/null && echo running && test -f ~/resqmesh/run/ready && echo swarm; '
                    'pgrep -f "tools/autoru[n].sh" >/dev/null && echo autorun; cat ~/resqmesh/run/autorun.json 2>/dev/null',
                    timeout=30)
    lines = out.splitlines()
    auto = None
    for ln in lines:
        if ln.startswith('{'):
            try:
                auto = json.loads(ln)
            except ValueError:
                pass
    if auto is not None:
        auto['active'] = 'autorun' in lines
    if code == 0 or out:
        LAST['sim_ready'], LAST['autorun'] = 'installed' in lines, auto
    return {'ok': True, 'wsl': code == 0 or bool(out), 'sim_ready': 'installed' in lines, 'running': 'running' in lines,
            'swarm_ready': 'swarm' in lines, 'autorun': auto}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=SITE, **kw)

    def cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Allow-Private-Network', 'true')

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.cors()
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def do_GET(self):
        if self.path.split('?')[0] == '/status':
            return self.reply(status())
        return super().do_GET()

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except ValueError:
            body = {}
        tools = '~/resqmesh/sim/tools'
        route = self.path.split('?')[0]
        if route == '/start':
            # WSL ends a session's background processes when its wsl.exe exits, so this one stays open while Gazebo runs
            wsl('bash %s/tools/sync.sh && bash %s/run_story.sh; while pgrep -f "gz si[m] -" >/dev/null; do sleep 5; done'
                % (wsl_path(SIM), tools), wait=False)
        elif route == '/autorun':
            if wsl('pgrep -f "tools/autoru[n].sh" >/dev/null && echo busy')[1] == 'busy':
                return self.reply({'ok': False, 'error': 'a run is already going'}, 409)
            # setsid -f detaches the run from this wsl.exe before it returns (a plain `&` can still be in this session
            # when wsl.exe exits and get killed with it); the pause lets the fork settle
            code, _ = wsl('rm -f ~/resqmesh/run/autorun.json; mkdir -p ~/resqmesh/logs; bash %s/tools/sync.sh >/dev/null && '
                          'setsid -f nohup bash %s/autorun.sh %d > ~/resqmesh/logs/autorun.log 2>&1 < /dev/null; sleep 1'
                          % (wsl_path(SIM), tools, int(body.get('seed', 19))), timeout=60)
            if code != 0:
                return self.reply({'ok': False, 'error': 'could not start the run in WSL'}, 500)
            # a hidden session that holds WSL up until the run ends (WSL may stop a distro with no open session)
            wsl('sleep 5; while pgrep -f "tools/autoru[n].sh" >/dev/null; do sleep 10; done', wait=False)
        elif route == '/trigger':
            wsl('bash %s/trigger.sh %d' % (tools, int(body.get('seed', 19))), wait=False)
        elif route == '/damage':
            drone = str(body.get('drone', 'scout_1'))
            if not drone.replace('_', '').isalnum():
                return self.reply({'ok': False, 'error': 'bad drone name'}, 400)
            wsl('bash %s/damage.sh %s' % (tools, drone), wait=False)
        elif route == '/stop':
            wsl('bash %s/kill_all.sh' % tools, wait=False)
        else:
            return self.reply({'ok': False, 'error': 'unknown command'}, 404)
        self.reply({'ok': True, 'command': route[1:]})

    def log_message(self, fmt, *args):
        if sys.stderr:  # None under pythonw (start_agent.cmd)
            sys.stderr.write('%s\n' % (fmt % args))


if __name__ == '__main__':
    print('ResQMesh live agent on http://127.0.0.1:%d  (site: %s)' % (PORT, SITE))
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
