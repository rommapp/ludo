// Polling that never stacks up.
//
// setInterval fires on schedule whether or not the last call came back. Decky
// answers a plugin's calls one after another, so once the backend is slow --
// a 20 MB/s download under FEX on an ARM handheld was enough -- every surface kept
// adding calls faster than they were answered: 2,000+ queued, the progress
// bar minutes behind, and Stop (and a reopened page's first read) waiting at
// the back of that queue. Here the next run is only scheduled once the last
// one has settled, so a slow backend gets fewer questions, not more.

/** Run `task` now and then `ms` after each run settles, until the returned stop is called. */
export function pollEvery(task: () => unknown, ms: number): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const run = async () => {
    try { await task(); } catch { /* the task handles its own failures */ }
    if (!stopped) timer = setTimeout(run, ms);
  };
  run();
  return () => { stopped = true; if (timer) clearTimeout(timer); };
}
