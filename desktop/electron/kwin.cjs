// Changing which window is in front, on KDE, without a window appearing.
//
// KWin animates every window that appears: scaled up from 80% and faded in, a
// ghost of the game over the game when Ludo's in-game menu does it. It won't let
// a window raise itself from behind a full-screen game, but a script of its own
// may, and nothing is animated then.

const fs = require("fs");
const os = require("os");
const path = require("path");
const { execFile } = require("child_process");

let busy = Promise.resolve();
let count = 0;
// Long enough for a game to draw a frame, too short to notice.
const UNSEEN_MS = 60;

function call(args) {
  // An AppImage's own libraries are no use to the system's tools.
  const env = { ...process.env };
  delete env.LD_LIBRARY_PATH;
  return new Promise((done, fail) => {
    execFile("busctl", ["--user", "call", "org.kde.KWin", ...args], { env, timeout: 1000 },
      (e, out) => (e ? fail(e) : done(String(out))));
  });
}

// Run `code` inside KWin, once.
//
// Not by the number loadScript answers with: that is how many are loaded, so
// after one was taken out the next gets the number of one still there, and
// running it does nothing. "start" runs whatever isn't running yet.
function script(code) {
  const run = async () => {
    const name = `ludo-${process.pid}-${++count}`;
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ludo-kwin-"));
    const file = path.join(dir, "front.js");
    try {
      fs.writeFileSync(file, code);
      const out = await call(["/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", file, name]);
      if (!(Number(out.trim().split(/\s+/)[1]) >= 0)) throw new Error(`not loaded: ${out}`);
      await call(["/Scripting", "org.kde.kwin.Scripting", "start"]);
    } finally {
      // Not at once: the file is read after the answer, and its timer would go
      // with the script.
      setTimeout(() => {
        fs.rmSync(dir, { recursive: true, force: true });
        call(["/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", name]).catch(() => {});
      }, 1000);
    }
  };
  busy = busy.then(run, run);
  return busy;
}

const MINE = (pid) => `const mine = workspace.stackingOrder.filter((w) => w.pid === ${Number(pid)} && w.normalWindow).pop();`;

// Not opaque to KWin, which looks for exactly 1, and to the eye it is: even 0.99
// shows the game through a dark picture, as KWin may mix the two in linear light.
const UNSEEN = 0.9999;

/** Ludo's window in front, with the focus. Never quite opaque: a window that is
 *  covered altogether isn't asked to draw, and RetroArch's last picture from
 *  before it went on, with its pause icon, would flash when it is uncovered. */
const front = (pid = process.pid) => script(`${MINE(pid)}
if (mine) { mine.opacity = ${UNSEEN}; workspace.activeWindow = mine; }`);

/** The window right under Ludo's in front: the game the menu was opened over.
 *  Seen through at first, with Ludo's same picture behind it: it only draws
 *  again now that it has the focus. Above, so that no panel shows in between.
 *
 *  That window may be a question the emulator asks over its game. The full
 *  screen under it then comes along, or Ludo would stay between the two. */
const under = (pid = process.pid) => script(`${MINE(pid)}
const all = workspace.stackingOrder;
const below = all.slice(0, all.indexOf(mine)).filter((w) => w.normalWindow && !w.minimized).reverse();
const game = Math.max(0, below.findIndex((w) => w.fullScreen));
const back = below.slice(0, game + 1).reverse();
if (mine && back.length) {
  const above = mine.keepAbove;
  const timer = new QTimer();
  timer.singleShot = true;
  timer.interval = ${UNSEEN_MS};
  timer.timeout.connect(() => { for (const w of back) w.opacity = 1; mine.opacity = 1; mine.keepAbove = above; });
  timer.start();
  mine.keepAbove = true;
  for (const w of back) { w.opacity = 0.01; workspace.activeWindow = w; }
}`);

/** The game is gone: Ludo's window in front, as it was before all this. */
const alone = (pid = process.pid) => script(`${MINE(pid)}
if (mine) { mine.opacity = 1; workspace.activeWindow = mine; }`);

const isKde = (env = process.env) => /(^|:)KDE(:|$)/i.test(env.XDG_CURRENT_DESKTOP || "");

module.exports = { front, under, alone, isKde };
