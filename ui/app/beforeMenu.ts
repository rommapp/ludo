/** Run as the in-game menu opens: what must not lie over it. A file of its own,
 *  for those the menu itself needs to load first. */
export const beforeMenu = new Set<() => void>();
