// When a lost connection is worth a toast.
//
// The status itself flips at once (banner, dimmed tiles); this only decides
// when to interrupt. A handheld waking from sleep is offline for as long as
// Wi-Fi takes to rejoin, so announcing every drop meant "No internet" followed
// by "Back online" on every single wake. An outage has to last LOST_GRACE_MS
// first, and "Back online" only ever answers a "lost" the user actually saw.

// Long enough for Wi-Fi to rejoin, plus the two 25s backend probes a
// reconnect takes when the browser never reports the link coming back.
export const LOST_GRACE_MS = 60 * 1000;
// A refused sign-in is an answer from the server: waiting won't fix it. Still
// two samples, since a sync restart can blip through any offline state.
export const AUTH_GRACE_MS = 2500;
// How often to look again while an outage is waiting out its grace.
export const RECHECK_MS = 2500;
// No check for this long means the device slept (or the page was frozen)
// mid-outage: that time was not spent waiting for a connection.
const SLEPT_MS = 90 * 1000;

export type Notice = 'lost' | 'restored' | null;

export function connectionNotice() {
  let wasOnline = false;
  let announced = false;
  let offSince: number | null = null;
  let lastOff = 0;

  /** Feed one status sample; `now` is a monotonic clock in ms. `busy` is an
   *  emulator install, which restarts sync itself and narrates its own progress.
   *  `waiting` means look again in RECHECK_MS. */
  return (conn: string | null, reason: string | null | undefined, busy: boolean, now: number):
    { notice: Notice; waiting: boolean } => {
    if (conn === 'online') {
      const notice: Notice = announced ? 'restored' : null;
      wasOnline = true; announced = false; offSince = null;
      return { notice, waiting: false };
    }
    if (conn !== 'offline_cached' && conn !== 'disconnected') return { notice: null, waiting: offSince !== null };
    // Offline since before Ludo ever connected: the banner says so, and there
    // is no lost connection to announce.
    if (!wasOnline || announced) return { notice: null, waiting: false };
    if (busy) { offSince = null; return { notice: null, waiting: false }; }
    if (offSince === null || now - lastOff > SLEPT_MS) offSince = now;
    lastOff = now;
    if (now - offSince < (reason === 'auth_rejected' ? AUTH_GRACE_MS : LOST_GRACE_MS)) {
      return { notice: null, waiting: true };
    }
    announced = true; offSince = null;
    return { notice: 'lost', waiting: false };
  };
}
