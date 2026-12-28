// What crosses the wire (contracts/protocol.md). Metres, seconds, radians counter-clockwise from +x, steering positive to the left.

export interface CarState {
  x: number; y: number; yaw: number; delta: number; v_mps: number; slip: number; yaw_rate: number; accel: number;
  slip_front: number; slip_rear: number; under: number[]; tires_in: number;
}
export type Phase = "countdown" | "driving" | "suspended" | "ended";
export interface StateMessage extends CarState {
  v: 1; type: "state"; attempt: string; phase: Phase; tick: number; ack: number; event_seq: number;
  gap: number | null; gear: "F" | "R"; station_m: number; sector: number; valid: boolean; wrong_way: boolean; lap: number; lap_start: number;
  assist?: AssistView;
}
// driving help
export type HelpMode = "off" | "speed" | "steering" | "coach";
export type Guide = "line" | "speed" | "steering" | "cues" | "sound";
export type Hands = "you" | "ai";
export type Zone = [from: number, to: number, kind: "go" | "coast" | "brake"]; // [m] along the recommended line, beyond its length at the end of a lap
export interface Assist { mode: HelpMode; pace: number; guides: Guide[] }
export interface Advice {
  s: number; speed: number; steer: number; pedal: number; action: "go" | "hold" | "coast" | "brake"; brake_in: number | null; zones: Zone[];
  corner: { distance: number; side: "left" | "right"; kind: string; speed: number } | null;
}
/** Who has what now, and the advice. After a failure of the help there is none. */
export interface AssistView extends Partial<Advice> {
  steering: Hands; pedals: Hands; gear: "F" | "R"; ai_pedal?: number; state: "driving" | "off" | "spin" | "lost" | "blocked" | "backwards" | "failed";
}
export interface Guideline { points: number[]; step: number; length: number }
export type Outcome = "finished" | "wall" | "fault" | "gave_up";
export interface EventMessage {
  v: 1; type: "event"; attempt: string; seq: number; ranked: boolean; event: string; tick?: number; reason?: string | null;
  sector?: number; time?: number | null; outcome?: Outcome; valid?: boolean; splits?: number[]; ghost_splits?: number[]; ghost_time?: number | null;
  lap?: number; wait?: number;
}
export interface SavedMessage {
  v: 1; type: "saved"; attempt: string; saved: boolean; error?: string; replay?: string; best?: boolean; previous?: number | null; record?: Best | null; // the new personal best
}
export interface RestartedMessage { v: 1; type: "restarted"; attempt: string; key: string }
export type Message = StateMessage | EventMessage | SavedMessage | RestartedMessage | { v: 1; type: "pong"; t: number };

export interface Course {
  name: string; track: string; direction: string; digest: string; length: number; half_width: number;
  center: number[]; s0: number; ds: number; walls: { outer: number[]; holes: number[][] }[]; verges: number[][]; curbs: number[][]; gravel: number[][];
  gates: number[][]; splits: number[]; bounds: [number, number, number, number];
}
export interface Recording { v: 1; dt: number; meta: LapMeta; columns: Record<string, number[]> }
export interface LapMeta {
  kind: "ai" | "human"; id: string; label: string; outcome: Outcome; valid: boolean; reason: string | null; lap_time: number | null; splits: number[];
  driver?: DriverSpec; solver_fallbacks?: number;
  laps?: { lap: number; time: number; valid: boolean }[]; offset?: number; lap?: number;
  course?: string; ghost?: string | null; ghost_meta?: LapMeta | null; mode?: Mode; handling?: Handling; event?: { track: string; direction: string; grip: number };
  assist?: Assist | null;
}
export interface Best { lap_time: number; replay: string; splits: number[]; driven_at: string }
export type Mode = "race" | "practice" | "personal" | "watch";
export type Handling = "simulation" | "simcade";
export interface DriverSpec {
  controller: string; seed: number | null; line: string; v_cap: number; a_acc: number; a_dec: number; a_lat: number; weights?: Record<string, number>;
}
/** What the keys do. 1 is the standard. */
export interface KeyboardOrder { preset: "beginner" | "smooth" | "standard" | "aggressive" | "custom"; steering: number; release: number; throttle: number; brake: "immediate" | "progressive"; progressive: boolean }
export interface Order {
  mode: Mode; track: string; direction: string; grip: number; handling: Handling; power?: number; device?: string; keyboard?: KeyboardOrder; assist?: Assist;
  opponent?: { level?: string; driver?: DriverSpec; replay?: string };
}
export interface Prepared {
  status: "ready"; attempt: string; mode: Mode; handling: Handling; course: string; ghost: string | null; ghost_meta: LapMeta | null;
  event: { track: string; direction: string; grip: number; key: string }; record_class: string; best: Best | null;
  start: { x: number; y: number; yaw: number; v: number }; assist: Assist | null; guide: Guideline | null;
}
export interface Level { name: string; driver: Partial<DriverSpec>; time: number | null; missing_policy: boolean }
export interface TrackInfo { name: string; installed: boolean; lines: Record<string, string>; levels: Record<string, Level[]> }
export interface Catalog {
  tracks: TrackInfo[]; directions: string[]; grips: Record<string, number>; handling: Handling[]; controllers: Record<string, string>;
  policies: Record<string, boolean>; driver_defaults: DriverSpec; mpc_weights: Record<string, number>; versions: Record<string, string>;
  car: { length: number; width: number }; assist?: { modes: HelpMode[]; guides: Guide[]; pace: [number, number] };
}
export interface Result {
  attempt: string; driven_at: string; mode: Mode; track: string; direction: string; grip: number; handling: Handling; record_class: string;
  outcome: Outcome; reason: string | null; lap_time: number | null; replay: string | null; valid: boolean; best: boolean; splits: number[];
  laps: number; course: string | null; ghost: string | null; ghost_label: string | null; ghost_time: number | null; assist: Pick<Assist, "mode" | "pace"> | null;
}
