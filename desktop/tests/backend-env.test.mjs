import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { backendEnv } = require("../electron/backend-env.cjs");

test("source runs may opt into backend debug mode", () => {
  const env = backendEnv({ LUDO_DEBUG: "1", KEEP: "yes" }, "127.0.0.1", 8723, false);
  assert.equal(env.LUDO_DEBUG, "1");
  assert.equal(env.KEEP, "yes");
  assert.equal(env.ROMM_HOST, "127.0.0.1");
  assert.equal(env.ROMM_PORT, "8723");
});

test("packaged builds cannot inherit backend debug mode", () => {
  const original = { LUDO_DEBUG: "1", KEEP: "yes" };
  const env = backendEnv(original, "127.0.0.1", 9000, true);
  assert.equal(env.LUDO_DEBUG, undefined);
  assert.equal(env.KEEP, "yes");
  assert.equal(env.ROMM_PORT, "9000");
  assert.equal(original.LUDO_DEBUG, "1", "the parent environment is not mutated");
});

test("Windows isolates Python and preserves profile selection", () => {
  const env = backendEnv({
    PythonHome: "old interpreter", PYTHONPATH: "old modules", Ludo_Debug: "1", LUDO_PROFILE: "İzmir",
    romm_port: "7", Path: "C:\\Windows",
  }, "127.0.0.1", 8888, true, "win32");
  assert.deepEqual(env, {
    LUDO_PROFILE: "İzmir", Path: "C:\\Windows", ROMM_HOST: "127.0.0.1", ROMM_PORT: "8888",
    LUDO_OWNER_PIPE: "1", PYTHONNOUSERSITE: "1", PYTHONIOENCODING: "utf-8",
  });
});

test("emulators don't inherit the window system Electron picked for itself", () => {
  const now = { GDK_BACKEND: "wayland", NO_AT_BRIDGE: "1", WAYLAND_DISPLAY: "wayland-0" };
  const env = backendEnv(now, "127.0.0.1", 8723, true, "linux", {});
  assert.equal("GDK_BACKEND" in env, false);
  assert.equal("NO_AT_BRIDGE" in env, false);
  assert.equal(env.WAYLAND_DISPLAY, "wayland-0");
  const chosen = backendEnv(now, "127.0.0.1", 8723, true, "linux", { GDK_BACKEND: "x11" });
  assert.equal(chosen.GDK_BACKEND, "x11", "a value the user set stays");
});
