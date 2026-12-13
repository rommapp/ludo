// What a screen reader is told about every control on the page.
//
// Chromium's own accessibility tree, not a reading of the attributes: the name
// a control ends up with comes from its text, its images and its labels
// together, and only the browser knows the result.

/** Every visible control: `{ role, name, states, hint }`. */
export async function auditControls(page) {
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send("Accessibility.enable");
    await page.evaluate(() => {
      let n = 0;
      for (const old of document.querySelectorAll("[data-a11y-n]")) old.removeAttribute("data-a11y-n");
      for (const e of document.querySelectorAll('[tabindex="0"], [role="tab"], button, input, textarea, select, a[href]')) {
        // Covered by a closed panel or a page underneath: nobody can reach it.
        if (e.offsetParent === null || e.closest('[aria-hidden="true"]')) continue;
        e.setAttribute("data-a11y-n", String(n++));
      }
    });
    const { root } = await cdp.send("DOM.getDocument", { depth: 0 });
    const { nodeIds } = await cdp.send("DOM.querySelectorAll", { nodeId: root.nodeId, selector: "[data-a11y-n]" });
    const out = [];
    for (const nodeId of nodeIds) {
      const { nodes } = await cdp.send("Accessibility.getPartialAXTree", { nodeId, fetchRelatives: false });
      const ax = nodes[0];
      const { outerHTML } = await cdp.send("DOM.getOuterHTML", { nodeId });
      const states = {};
      for (const p of ax.properties ?? []) {
        if (["checked", "selected", "expanded", "disabled", "pressed"].includes(p.name)) states[p.name] = p.value.value;
      }
      out.push({
        role: ax.role?.value ?? "none",
        name: (ax.name?.value ?? "").replace(/\s+/g, " ").trim(),
        states,
        hint: outerHTML.replace(/\s+/g, " ").slice(0, 260),
      });
    }
    return out;
  } finally {
    await cdp.detach();
  }
}

const ROLES = new Set(["button", "link", "textbox", "searchbox", "tab", "switch", "checkbox", "radio",
  "slider", "spinbutton", "combobox", "menuitem", "menuitemradio", "option",
  // Read, not pressed: a row the pad can land on, the walkthrough reader's page.
  "group", "document"]);

/** The controls a screen reader could not announce. */
export const unannounced = (controls) => controls.filter((c) => !ROLES.has(c.role) || !c.name);
