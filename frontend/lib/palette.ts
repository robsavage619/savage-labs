/** Literal counterparts of globals.css for Recharts and alpha calculations. */
const BG = "#090b17";
const BG_ELEVATED = "#101326";
const CARD_HOVER = "#191d34";
const HAIRLINE = "#282b43";
const HAIRLINE_STRONG = "#373b59";
const TEXT_PRIMARY = "oklch(0.965 0.003 250)";
const TEXT_MUTED = "oklch(0.760 0.010 250)";
const TEXT_DIM = "#abb3d1";
const TEXT_FAINT = "#939cbb";
const ACCENT = "#5feaff";
const PINK = "#ff59ae";
const VIOLET = "#a991ff";
const OK = "oklch(0.760 0.130 155)";
const WARN = "oklch(0.800 0.135 78)";
const BAD = "oklch(0.680 0.170 25)";

/** Append an alpha channel to a six-digit hex or `oklch(l c h)` literal from this module. */
export function withAlpha(color: string, a: number): string {
  if (color.startsWith("#")) return color + Math.round(a * 255).toString(16).padStart(2, "0");
  return color.replace(/\)\s*$/, ` / ${a})`);
}

export const CHART = {
  // surfaces
  bg: BG,
  surface: BG_ELEVATED,
  tooltip: CARD_HOVER,
  // lines
  hairline: HAIRLINE,
  hairlineStrong: HAIRLINE_STRONG,
  grid: "#303550",
  cursor: withAlpha(VIOLET, 0.12),
  // text / axes
  text: TEXT_PRIMARY,
  textMuted: TEXT_MUTED,
  textDim: TEXT_DIM,
  axis: TEXT_FAINT,
  // series
  line: ACCENT,
  lineDim: withAlpha(ACCENT, 0.25),
  baseline: TEXT_FAINT,
  band: withAlpha(VIOLET, 0.16),
  ctl: ACCENT,
  atl: PINK,
  // semantic
  ok: OK,
  warn: WARN,
  bad: BAD,
} as const;
