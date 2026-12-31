// Electron sets these in its own environment once its window system is up. The
// emulators must not inherit them: with GDK_BACKEND=wayland, Xenia opens a
// window it can't draw in and the game stays white. This file is loaded before
// that happens, so remember what the user's session really had.
const ELECTRON_SETS = ["GDK_BACKEND", "NO_AT_BRIDGE"];
const STARTED = Object.fromEntries(ELECTRON_SETS.map((name) => [name, process.env[name]]));

/** `baseEnv` with Electron's own settings back to what Ludo was started with. */
function startedEnv(baseEnv, started = STARTED) {
  const env = { ...baseEnv };
  for (const name of ELECTRON_SETS) {
    if (started[name] === undefined) delete env[name];
    else env[name] = started[name];
  }
  return env;
}

// Environment handed to the Python backend.
//
// LUDO_DEBUG is a developer escape hatch, but a packaged AppImage is a release
// runtime even when it was launched from a terminal that happens to export the
// variable. Do not let that ambient shell state enable developer-only features
// (notably screenshot mode's Nintendo filter) in a production build.
function backendEnv(baseEnv, host, port, packaged, platform = process.platform, started = STARTED) {
  const env = { ...startedEnv(baseEnv, started), ROMM_HOST: host, ROMM_PORT: String(port) };
  if (platform === "win32") {
    // Environment names on Windows are case insensitive, including in launchers
    // that assembled an ordinary JS object with mixed-case keys.
    for (const key of Object.keys(env)) {
      if (/^(PYTHON.*|__PYVENV_LAUNCHER__|LUDO_OWNER_PIPE|ROMM_HOST|ROMM_PORT)$/i.test(key) ||
          (packaged && /^LUDO_DEBUG$/i.test(key))) delete env[key];
    }
    Object.assign(env, {
      ROMM_HOST: host, ROMM_PORT: String(port), LUDO_OWNER_PIPE: "1",
      PYTHONNOUSERSITE: "1", PYTHONIOENCODING: "utf-8",
    });
  }
  if (packaged) delete env.LUDO_DEBUG;
  return env;
}

module.exports = { backendEnv, startedEnv };
