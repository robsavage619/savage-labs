import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import test from "node:test";
import { SECTIONS, SURFACES } from "./sections.ts";

const root = new URL("../", import.meta.url);
const walk = (dir) =>
  readdirSync(new URL(dir, root)).flatMap((n) => {
    const p = `${dir}${n}`;
    return statSync(new URL(p, root)).isDirectory() ? walk(`${p}/`) : /\.tsx$/.test(n) ? [p] : [];
  });
const sources = [...walk("app/"), ...walk("components/")].map((p) => [p, readFileSync(new URL(p, root), "utf8")]);

// A mounted target is a literal id on an element, or a Section-style wrapper prop.
const targets = (id) =>
  sources.flatMap(([file, text]) => {
    const re = new RegExp(`\\b(?:id|sectionId|anchor)=(?:"${id}"|\\{["'\`]${id}["'\`]\\})`, "g");
    return [...text.matchAll(re)].map(() => file);
  });

test("every registered section id has exactly one mounted target", () => {
  const bad = SECTIONS.map((s) => [s.id, targets(s.id)]).filter(([, t]) => t.length !== 1);
  assert.deepEqual(
    bad.map(([id, t]) => `${id}: ${t.length === 0 ? "no target" : `${t.length} targets in ${t.join(", ")}`}`),
    [],
  );
});

test("section ids and surface nav entries are unique", () => {
  const dup = (xs) => xs.filter((x, i) => xs.indexOf(x) !== i);
  assert.deepEqual(dup(SECTIONS.map((s) => s.id)), []);
  assert.deepEqual(dup(SURFACES.map((s) => s.id)), []);
  assert.deepEqual(dup(SURFACES.map((s) => s.route)), []);
  assert.deepEqual(dup(SURFACES.map((s) => s.label)), []);
  for (const s of SECTIONS) assert.ok(SURFACES.some((v) => v.id === s.surface), `${s.id} surface`);
});

// Panels deliberately absent from the palette, each with the reason.
const NOT_IN_REGISTRY = {};

test("every Panel or Block id on the Lab page has a registry row", () => {
  const page = readFileSync(new URL("app/lab/page.tsx", root), "utf8");
  const ids = [...page.matchAll(/<(?:Panel|Block)\b(?:[^>=]|=(?!>)|=>)*?\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(ids.length > 20, `found ${ids.length} Lab ids; the pattern may have drifted`);
  const known = new Set(SECTIONS.map((s) => s.id));
  assert.deepEqual(ids.filter((id) => !known.has(id) && !(id in NOT_IN_REGISTRY)), []);
  assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), []);
});
