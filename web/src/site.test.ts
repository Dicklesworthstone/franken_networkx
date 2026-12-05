/** What the guide's descriptions and the link-preview cards promise: every page has both, and they read as sentences. */
import { expect, test } from "bun:test";
import { cardHtml, cards, SHELF_COLOUR } from "./cards";
import { pages, shelves } from "./guide";

test("every guide page has a description that is a sentence, not a lead-in", () => {
  for (const p of pages) {
    expect(p.summary.length, p.title).toBeGreaterThan(15);
    expect(p.summary.length, p.title).toBeLessThanOrEqual(240);
    expect(p.summary, p.title).not.toMatch(/:$/);
    expect(p.summary, p.title).not.toMatch(/[`*]|\]\(/);
  }
});

test("every page has exactly one card, with alt text and its shelf's colour", () => {
  const all = cards();
  const names = new Set(all.map((c) => c.name));
  expect(names.size).toBe(all.length);
  const paths = new Set(all.map((c) => c.path));
  for (const p of pages) expect(paths.has(p.url), p.url).toBe(true);
  expect(paths.has("/")).toBe(true);
  expect(paths.has("/guide/")).toBe(true);
  for (const c of all) {
    expect(c.alt.length, c.name).toBeGreaterThan(30);
    expect(c.name).toMatch(/^[\w-]+$/);
  }
  for (const s of shelves) expect(SHELF_COLOUR[s.name], s.name).toBeDefined();
});

test("a card renders at both sizes and says which page it previews", () => {
  for (const c of cards().slice(0, 3)) {
    for (const h of [630, 600]) {
      const html = cardHtml(c, 1200, h);
      expect(html.startsWith("<!doctype html>")).toBe(true);
      expect(html).toContain(`height:${h}px`);
      if (c.kind !== "home") expect(html).toContain(`franken-networkx.com${c.path}`);
    }
  }
});
