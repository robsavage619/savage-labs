# Savage Labs • Afterburn

## Visual theme
Build a dark 1980s sports instrument. The chrome wordmark, signed pink Labs and striped horizon belong to the Today masthead. Use the compact mark on every other surface. The three slashes introduce a section. Keep chrome, flares and moving decoration outside plots.

## Palette
Use the tokens in `app/globals.css`. The dark theme is the product default. There is no light variant.

| Role | Token | Value |
| --- | --- | --- |
| Midnight canvas | `--bg` | #090b17 |
| Panel | `--card` | #101326 |
| Active surface | `--card-hover` | #191d34 |
| Grid | `--chart-grid` | #303550 |
| Primary observation | `--series-1` | #5feaff |
| Comparison | `--series-2` | #ff59ae |
| Third series, interval, Lab accent | `--series-3` | #a991ff |

Use `--chart-band` for range fills. Pair color with labels, symbols, or line styles. Green, amber and red carry the existing status meanings. Keep thresholds and gates in the domain layer. The Recharts literals live in `lib/palette.ts`.

## Typography
Use `--font-display` at 800 italic for large verdicts and 21–29 px uppercase section titles. Keep chart titles upright, 19 px and 700. Use `--font-body` for sentences and `--font-data` at 11–12 px with tabular figures for axes, units and readouts. Put the unit near the value or in the chart title.

## Components
Use `SurfaceShell` and the existing route layout. In `components/kit.tsx`, use `Section`, `Panel`, `Lines`, `Bars`, or `StackBars`. Use the Fill variants for panels with flexible height. Existing Training and Today blocks share the same styling through `app/afterburn.css`. Add reusable chart styling there.

- Trends use a 2 px line, a diamond at the latest value, and sparse square or round samples. Keep missing intervals open. Fill only a continuous single series. Use violet shading for uncertainty.
- Counts start at zero. Use segmented bars for standalone magnitudes. Keep stacked segments solid. A seam is decoration and never represents a rep. Preserve labels for very small values.
- Use horizontal intervals and a point for estimates. Keep zero and clinical references visible. Show the meaning of the interval in the guide.
- Use a real button for actions. Preserve global tactile feedback, visible keyboard focus and reduced motion. Provide a readable alternative to hover.

## Layout
Keep each panel about one question. Show the measurement, comparison period, and a short reading. Put methods in the guide. Retain existing anchors and register new destinations in `lib/sections.ts`.

## Depth
Use 6 px corners on panels, a single thin border, and a subtle top edge. Use shadow on overlays. Keep plot wells darker than their panels. Reserve the bright stripe for section numbers and eyebrows.

## Data integrity
Use DailyState for readiness, HRV, sleep, training load and gates. Show imperial units. Separate loading, empty, stale and failure states. Do not infer a zero from a missing reading. Hevy owns set logging. Use synthetic data for public examples.

## Responsive behavior
Measure custom SVG plots with `useWidth`. Recompute coordinates and tick density at the actual width. Keep text at its pixel size. At phone widths, stack panels, preserve safe areas and allow vertical scrolling across a plot. Use touch targets of at least 44 px for controls. Recharts bars require `isAnimationActive={false}`.

## Agent checklist
Start with the kit and existing tokens. Check a narrow phone, tablet and wide desktop. Exercise touch, keyboard, empty and gapped series, dense labels and reduced motion. Keep legends, guide text and tooltips in sync. From `frontend`, run `node --test lib/palette.test.mjs` and the project type check.
