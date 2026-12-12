const WARMUP = 5 * 60;
const READ_AT = [315, 330, 345, 360];
const END = READ_AT[READ_AT.length - 1];

const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
export const READS = READ_AT.map(clock);

export function testClock(start: number, now: number) {
  if (!start) {
    return { time: "0:00", phase: "5 min warm-up, then 6 min at one fixed load.", running: false };
  }
  const elapsed = Math.max(0, Math.floor((now - start) / 1000));
  if (elapsed < WARMUP) {
    return {
      time: clock(elapsed),
      phase: `Warm up. Set the test load in ${clock(WARMUP - elapsed)}.`,
      running: true,
    };
  }
  const seconds = elapsed - WARMUP;
  if (seconds >= END) {
    return { time: clock(END), phase: "Final reading at 6:00. Cool down and save.", running: false };
  }
  const next = READ_AT.find((at) => at >= seconds)!;
  const phase = next === seconds
    ? `Take the ${clock(next)} reading now.`
    : `Hold the load. Reading at ${clock(next)}, in ${clock(next - seconds)}.`;
  return { time: clock(seconds), phase, running: true };
}
