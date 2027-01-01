// Makes ui/app/padArt.ts, the controllers on the first-game screen, from
// AL2009man's Gamepad-Asset-Pack (MIT, see ui/app/padArt.LICENSE):
//
//   npm i --no-save svgo && node tools/pad-art.mjs <folder with the five .svg below>
//
// The makers' logos are left out, each button the menu can have is marked with
// its place, and the rest is squeezed.
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { optimize } from "svgo";

const side = (names) => Object.fromEntries(names.split(" ").map((n, i) => [["s", "e", "w", "n"][i], n.replaceAll("_", " ")]));
const PADS = {
  xbox: { light: 1.5, file: "Xbox_Series_X_Controller_VSCView_Black", drop: [], ring: ["Xbox Guide Button"],
    at: { l2: "Left Trigger", r2: "Right Trigger", l3: "Left Stick", r3: "Right Stick", select: "View Button", start: "Menu Button",
      ...side("A_Button B_Button X_Button Y_Button") }, split: "Bumpers",
    base: { l3: "Analog Stick Outline Body - Left", r3: "Analog Stick Outline Body - Right" } },
  ps5: { light: 1.35, file: "DualSense_VSCView_SVG_Midnight_Black", drop: ["PS Button"],
    at: { l1: "L1", r1: "R1", l2: "L2 Triggers", r2: "R2 Trigger", l3: "Left Stick", r3: "Right Stick", select: "Create Button", start: "Option Button",
      ...side("Crosss Circle Square Triangle_") },
    base: { l3: "Joystick Zone Outline - Left", r3: "Joystick Zone Outline - Right" } },
  ps4: { light: 1.45, file: "DS4_V2_VSC_SVG", drop: ["PS Icon"],
    at: { l1: "L1", r1: "R1", l2: "Left Trigger", r2: "Right Trigger", l3: "Left Stick", r3: "Right Stick", select: "Share Button", start: "Option Button",
      ...side("Cross Circle Square Triangle") }, base: {} },
  switch: { light: 1, file: "Switch_Pro_Controller_VSCView", drop: ["Nintendo Switch Logo"],
    at: { l1: "L Bumper", r1: "R Bumper", l2: "ZL Trigger", r2: "ZR Trigger", l3: "Left Joystick", r3: "Right Joystick", select: "Minus", start: "Plus",
      ...side("B_Button A_Button Y_Button X_Button") },
    base: { l3: "Analog Stick Outline Body - Left", r3: "Analog Stick Outline Body - Right" } },
  deck: { light: 1.15, file: "Steam_Deck_VSCView_Overlay", drop: [], show: ["Triggers"], screen: "Touchscreen",
    at: { l1: "L1 Button", r1: "R1 Button", l2: "L2 Trigger", r2: "R2 Trigger", l3: "Left Joystick", r3: "Right Joystick", select: "View", start: "Menu",
      ...side("A_Button B_Button X_Button Y_Button") }, base: {} },
};

const from = process.argv[2];
const browser = await chromium.launch();
const page = await browser.newPage();
const out = {};
for (const [name, pad] of Object.entries(PADS)) {
  await page.setContent(`<body style="margin:0">${fs.readFileSync(path.join(from, pad.file + ".svg"), "utf8").replace(/^[\s\S]*?(?=<svg)/, "")}</body>`);
  const made = await page.evaluate((pad) => {
    const svg = document.querySelector("svg"), NS = svg.namespaceURI;
    const named = (e) => e.getAttribute("inkscape:label") ?? "";
    const find = (label, all) => {
      const hits = [...svg.querySelectorAll("*")].filter((e) => named(e) === label);
      if (!hits.length) throw new Error(`no "${label}"`);
      return all ? hits : hits[0];
    };
    for (const l of pad.show ?? []) find(l).style.display = "inline";
    for (const e of [...svg.querySelectorAll("*")]) if (e.style?.display === "none") e.remove();
    for (const l of pad.drop) for (const e of find(l, true)) e.remove();
    const [, , vw, vh] = svg.getAttribute("viewBox").split(/[ ,]+/).map(Number);
    svg.setAttribute("width", vw); svg.setAttribute("height", vh);
    const box = (e) => { const b = e.getBoundingClientRect(), o = svg.getBoundingClientRect(); return { x: b.x - o.x, y: b.y - o.y, w: b.width, h: b.height }; };
    const round = (e) => { const b = box(e); return [b.x + b.w / 2, b.y + b.h / 2, (b.w + b.h) / 4]; };
    for (const l of pad.ring ?? []) {
      const e = find(l), [x, y, r] = round(e), c = document.createElementNS(NS, "circle");
      for (const [k, v] of Object.entries({ cx: x, cy: y, r, fill: "#2a2a2a", stroke: "#808080", "stroke-width": vw / 400 })) c.setAttribute(k, v);
      e.remove(); svg.append(c);
    }
    if (pad.screen) for (const e of find(pad.screen).querySelectorAll("path,rect")) { e.style.fill = "#15131c"; }
    const marks = { ...pad.at };
    if (pad.split) {
      // One shape for both bumpers: a copy for each half, under the outline.
      const whole = find(pad.split).querySelector("path"), b = whole.getBBox();
      for (const [id, x] of [["l1", b.x], ["r1", b.x + b.width * 0.725]]) {
        const clip = document.createElementNS(NS, "clipPath"), r = document.createElementNS(NS, "rect"), g = document.createElementNS(NS, "g");
        clip.id = `clip-${id}`;
        for (const [k, v] of Object.entries({ x, y: b.y, width: b.width * (id === "l1" ? 0.303 : 0.275), height: b.height })) r.setAttribute(k, v);
        clip.append(r);
        const copy = whole.cloneNode(); copy.removeAttribute("id"); copy.setAttribute("clip-path", `url(#clip-${id})`);
        g.setAttribute("inkscape:label", id); copy.setAttribute("inkscape:label", "Color"); g.append(clip, copy); whole.after(g); marks[id] = id;
      }
    }
    const at = {};
    for (const [id, label] of Object.entries(marks)) {
      const e = find(label), key = [...e.children].filter((c) => /^Color$/.test(named(c)));
      const keys = key.length ? key : e.tagName === "g" ? [...e.querySelectorAll("path,ellipse")].slice(-1) : [e];
      if (/^[lr]3$/.test(id)) {
        const cap = keys.length ? keys[0] : e, base = pad.base[id] && find(pad.base[id]);
        const whole = e.tagName === "g" && !key.length ? e : cap;
        at[id] = [...round(whole), ...(base ? round(base) : [])];
        continue;
      }
      e.setAttribute("data-b", id);
      for (const c of keys) c.classList.add("c");
      if (e.tagName === "g") for (const c of e.children) if (/Symbol|Text|Icon/.test(named(c))) c.classList.add("s");
      const clip = id in { l1: 1, r1: 1 } && pad.split && svg.querySelector(`#clip-${id} rect`);
      const b = box(keys[0]);
      if (clip) { const c = clip.getBBox(), all = clip.ownerSVGElement && keys[0].getBBox(); b.x += (c.x - all.x) / all.width * b.w; b.w *= c.width / all.width; }
      at[id] = [b.x + b.w / 2, b.y + b.h / 2, Math.min(b.w, b.h) / 2, e.querySelector(".s") ? 1 : 0];
    }
    // Near black on a dark page: lighter, but for what is written on it.
    for (const e of svg.querySelectorAll("path,ellipse,circle,rect")) {
      if (e.closest("defs,clipPath,.s") || (pad.screen && find(pad.screen).contains(e))) continue;
      for (const k of ["fill", "stroke"]) {
        const rgb = getComputedStyle(e)[k].match(/^rgb\((\d+), (\d+), (\d+)\)$/);
        if (rgb) e.style[k] = "#" + rgb.slice(1).map((v) => Math.min(255, Math.round(v * pad.light)).toString(16).padStart(2, "0")).join("");
      }
    }
    const all = [...svg.querySelectorAll("path,ellipse,circle,rect")].filter((e) => !e.closest("defs,clipPath")).map(box).filter((b) => b.w && b.h);
    const x = Math.min(...all.map((b) => b.x)), y = Math.min(...all.map((b) => b.y));
    const w = Math.max(...all.map((b) => b.x + b.w)) - x, h = Math.max(...all.map((b) => b.y + b.h)) - y;
    return { svg: new XMLSerializer().serializeToString(svg), box: [x, y, w, h], at };
  }, pad);
  const fine = made.box[2] > 1000 ? 1 : 2, n = (v) => +v.toFixed(fine);
  let { data } = optimize(made.svg, { multipass: true, floatPrecision: fine, plugins: [
    { name: "preset-default", params: { overrides: { cleanupIds: { minify: true } } } },
    "convertStyleToAttrs", "removeStyleElement", "removeDimensions",
    { name: "prefixIds", params: { prefix: name, delim: "-", prefixClassNames: false } },
  ] });
  data = data.replace(/^[\s\S]*?<svg[^>]*>|<\/svg>\s*$/g, "").replace(/ (?:-inkscape-[\w-]+|inkscape:\w+|sodipodi:\w+|color|fill-opacity="1"|stroke-miterlimit|stroke-dasharray="none")(?:="[^"]*")?/g, (m) => (/fill-opacity|stroke-dasharray/.test(m) || m.includes("=") ? "" : m));
  out[name] = { box: made.box.map(n), at: Object.fromEntries(Object.entries(made.at).map(([k, v]) => [k, v.map(n)])), art: data };
  console.log(name, Math.round(data.length / 1024) + " KB", JSON.stringify(out[name].box), JSON.stringify(out[name].at));
}
await browser.close();
fs.writeFileSync(new URL("../../ui/app/padArt.ts", import.meta.url), `// Made by desktop/tools/pad-art.mjs: change that instead.
// Drawn by Al. Lopez (AL2009man/Gamepad-Asset-Pack), MIT: see padArt.LICENSE.
export type PadArt = {
  /** What to show of it: x, y, width, height. */
  box: number[];
  /** Where each button is: middle, radius, and 1 when it has its own name on it.
   *  A stick has its cap, then the middle and radius of what it stands in.
   *  The face buttons are by side: s, e, w, n. */
  at: Record<string, number[]>;
  art: string;
};
export const PAD_ART: Record<"${Object.keys(out).join('" | "')}", PadArt> = ${JSON.stringify(out, null, 1)};
`);
