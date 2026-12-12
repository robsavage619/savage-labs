import type { Section, Surface } from "./sections";

/** Do the chars of `needle` appear in `hay`, in order? */
function subsequence(hay: string, needle: string): boolean {
  if (needle.length === 0) return true;
  let i = 0;
  for (let h = 0; h < hay.length; h++) {
    if (hay[h] === needle[i] && ++i === needle.length) return true;
  }
  return false;
}

function normalize(text: string): string {
  return text.normalize("NFKC").toLowerCase().replace(/[-‐‑–—\s]+/g, " ").trim();
}

function score(section: Section, surface: string, q: string): number {
  const label = normalize(section.label);
  const keywords = (section.keywords ?? []).map(normalize);
  if (label === q) return 110;
  if (label.startsWith(q)) return 100;
  if (surface === q) return 95;
  if (keywords.includes(q)) return 90;
  if (label.includes(q)) return 80;
  if (keywords.some((k) => k.startsWith(q))) return 65;
  if (keywords.some((k) => k.includes(q))) return 55;
  if (surface.startsWith(q)) return 45;
  if (surface.includes(q)) return 40;

  const tight = q.replaceAll(" ", "");
  if (subsequence(label.replaceAll(" ", ""), tight)) return 25;
  return keywords.some((k) => subsequence(k.replaceAll(" ", ""), tight)) ? 10 : 0;
}

/** Keep surface groups, but let the strongest match determine where Enter goes. */
export function searchSections(query: string, sections: readonly Section[], surfaces: readonly Surface[]) {
  const q = normalize(query);
  const scope = sections.some((s) => normalize(s.label) === q)
    ? undefined
    : surfaces.find((s) => q.startsWith(normalize(s.label) + " "));
  const term = scope ? q.slice(normalize(scope.label).length + 1) : q;
  const groups = [];
  for (const surface of surfaces) {
    if (scope && scope !== surface) continue;
    const label = normalize(surface.label);
    const hits = sections
      .filter((s) => s.surface === surface.id)
      .map((s) => ({ section: s, rank: score(s, label, term) }))
      .filter((hit) => hit.rank > 0)
      .sort((a, b) => b.rank - a.rank);
    if (hits.length) {
      groups.push({ surface, items: hits.map((hit) => hit.section), rank: hits[0].rank });
    }
  }
  return groups.sort((a, b) => b.rank - a.rank);
}
