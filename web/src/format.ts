export const lapTime = (t: number | null | undefined): string => {
  if (t == null || !Number.isFinite(t)) return "–";
  const ms = Math.round(Math.max(0, t) * 1000), m = Math.floor(ms / 60000), s = ((ms % 60000) / 1000).toFixed(3);
  return m ? `${m}:${s.padStart(6, "0")}` : s;
};
/** Negative: ahead. */
export const gap = (g: number | null | undefined, digits = 3): string => (g == null ? "–" : `${g < 0 ? "−" : "+"}${Math.abs(g).toFixed(digits)}`);
export const side = (g: number): "ahead" | "behind" => (g <= 0 ? "ahead" : "behind");
export const trackName = (t: string) => t.replace(/([a-z])([A-Z])/g, "$1 $2").replace("Nuerburgring", "Nürburgring").replace("Sao Paulo", "São Paulo");
export const REASONS: Record<string, string> = {
  off_track: "All four tires left the track", missed_checkpoint: "Part of the track was cut", suspended: "The run was paused",
};
export const OUTCOMES: Record<string, string> = { finished: "Finished", wall: "Hit a wall", fault: "Simulation fault", gave_up: "Got stuck" };
