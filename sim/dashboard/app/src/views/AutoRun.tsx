import { useEffect, useRef, useState } from 'react';
import { Play, Square, Loader2, CircleCheck, Circle, CircleX, MonitorX, ArrowUpRight } from 'lucide-react';
import { call, type Status } from '../components/Live';
import { Button, Panel, cn } from '../components/ui';
import { E } from '../lib/engine';
import { useUI } from '../lib/store';

const STEPS: [string, string][] = [
  ['starting', 'Open the camp: Gazebo, the swarm on its pads, the base station'],
  ['landslide', 'Trigger the landslide: the camera follows the debris flow'],
  ['takeoff', 'The alert reaches the camp and the swarm takes off'],
  ['searching', 'Mappers map the debris, Scouts start the search'],
  ['scout_hit', 'scout_1 is hit and goes down'],
  ['reserve_called', 'The planner calls a reserve Scout from the camp'],
  ['reserve_flying', 'The reserve flies out and takes over the search'],
  ['returning', 'Search complete: the camera follows the swarm home and onto its pads'],
  ['complete', 'All drones landed: mission complete'],
  ['done', 'The simulation shuts itself down'],
];
const ORDER = STEPS.map(s => s[0]);
const AGENT_CMD = 'python sim/tools/live_agent.py';

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

export default function AutoRun() {
  const go = useUI(s => s.go);
  const [st, setSt] = useState<Status | null | undefined>(undefined);
  const [seed, setSeed] = useState(19);
  const [sending, setSending] = useState(false);
  const [now, setNow] = useState(Date.now() / 1000);
  const linked = useRef(false);

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      const s = await call('/status', 'GET', undefined, 25000);
      if (!alive) return;
      setSt(s);
      // once the swarm is up, connect the live views (twin, mesh, report) to it
      if (s?.swarm_ready && s.autorun?.active && !linked.current && !E.live.ok) { linked.current = true; E.startLive(); }
    };
    poll();
    const id = setInterval(poll, 4000), tick = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => { alive = false; clearInterval(id); clearInterval(tick); };
  }, []);

  const raw = st?.autorun;
  const active = !!raw?.active;
  // a run that is gone without reaching an end state was cut off (WSL closed, laptop slept…)
  const run = raw && !active && !['done', 'failed', 'stopped', 'stopping'].includes(raw.stage)
    ? { ...raw, text: 'The run was interrupted before it finished. Press Run the simulation to start again.', interrupted: true }
    : raw;
  const finished = run && !active ? (run.stage === 'stopping' ? 'stopped' : 'interrupted' in run ? 'stopped' : run.stage) : null;
  const idx = run ? ORDER.indexOf(run.stage === 'stopping' ? 'done' : run.stage) : -1;

  const start = async () => {
    setSending(true); linked.current = false;
    await call('/autorun', 'POST', { seed }, 30000);
    E.startLive();
    setSending(false);
  };
  const stop = () => call('/stop', 'POST', undefined, 8000);

  return (
    <div className="mx-auto flex max-w-[980px] flex-col gap-3">
      <Panel title="Run the simulation" sub="one click: the whole mission runs on this laptop and shuts itself down"
        actions={active
          ? <Button variant="solid" onClick={stop}><Square size={13} />Stop</Button>
          : <Button variant="accent" disabled={!st?.sim_ready || sending} onClick={start}>
              {sending ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}Run the simulation</Button>}>
        <p className="text-[13px] leading-relaxed text-muted">
          Opens Gazebo on the rescue camp, triggers the landslide, knocks out a Scout once the search is under way, lets the
          planner launch a reserve Scout to take over, and when every drone has landed it closes the simulation. No
          terminal needed: the local agent runs every command in WSL. The full run takes about 20 minutes.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-4 text-[12.5px]">
          <AgentBadge st={st} />
          <label className="flex items-center gap-2 text-muted">
            landslide seed
            <input type="number" min={0} value={seed} disabled={active} onChange={e => setSeed(Math.max(0, parseInt(e.target.value) || 0))}
              className="num w-16 rounded-md border border-white/10 bg-black/40 px-2 py-1 text-fg outline-none focus:border-accent/50" />
          </label>
          {run && <span className="num text-muted">elapsed {mmss((active ? now : run.t) - run.started)}</span>}
          {active && st?.swarm_ready && <Button onClick={() => go('twin')}>watch it live <ArrowUpRight size={13} /></Button>}
        </div>
      </Panel>

      {st === null && <AgentHelp />}

      <Panel title="Mission steps" sub={run ? run.text : 'press Run the simulation to start'}>
        <ol className="space-y-2.5">
          {STEPS.map(([k, label], i) => {
            const failed = (finished === 'failed' || finished === 'stopped') && i === Math.max(idx, 0);
            const done = finished === 'done' ? true : idx > i || (idx === i && !active && !failed);
            const current = active && idx === i;
            return (
              <li key={k} className={cn('flex items-center gap-3 text-[13px]', done || current ? 'text-hi' : 'text-faint')}>
                {failed ? <CircleX size={16} className="shrink-0 text-danger" />
                  : done ? <CircleCheck size={16} className="shrink-0 text-alive" />
                  : current ? <Loader2 size={16} className="shrink-0 animate-spin text-accent" />
                  : <Circle size={16} className="shrink-0" />}
                <span>{label}</span>
              </li>
            );
          })}
        </ol>
        {(finished === 'failed' || finished === 'stopped') && <p className="mt-4 text-[12.5px] text-danger">{run?.text}</p>}
      </Panel>
    </div>
  );
}

function AgentBadge({ st }: { st: Status | null | undefined }) {
  if (st === undefined) return <span className="flex items-center gap-2 text-muted"><Loader2 size={13} className="animate-spin" />looking for the local agent…</span>;
  if (st === null) return <span className="flex items-center gap-2 text-danger"><MonitorX size={14} />local agent not running</span>;
  if (!st.sim_ready) return <span className="flex items-center gap-2 text-cand"><MonitorX size={14} />agent found, but the simulation is not installed in WSL</span>;
  return <span className="flex items-center gap-2 text-alive"><CircleCheck size={14} />local agent ready</span>;
}

function AgentHelp() {
  return (
    <Panel title="Start the local agent" sub="once per login; it is what lets this page run the simulation">
      <p className="text-[13px] text-muted">
        A web page cannot start programs on your computer by itself, so a small agent on this laptop does it. Double-click
        <span className="num text-fg"> sim\tools\start_agent.cmd</span> in the repository folder (it runs hidden), or run:
      </p>
      <pre className="num mt-3 overflow-x-auto rounded-lg border border-white/10 bg-black/50 px-3 py-2.5 text-[12px] text-fg">{AGENT_CMD}</pre>
      <p className="mt-3 text-xs text-faint">If the browser asks whether this site may reach devices on your local network, choose Allow. This page checks again every few seconds.</p>
    </Panel>
  );
}
