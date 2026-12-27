// What crosses the wire (contracts/protocol.md). Metres, seconds, radians counter-clockwise from +x, steering positive to the left.

export interface CarState {
  x: number; y: number; yaw: number; delta: number; v_mps: number; slip: number; yaw_rate: number; accel: number;
  slip_front: number; slip_rear: number; under: number[]; tires_in: number;
}
export type Phase = "countdown" | "driving" | "suspended" | "ended";
export interface StateMessage extends CarState {
  v: 1; type: "state"; attempt: string; phase: Phase; tick: number; ack: number; event_seq: number;
  gap: number | null; station_m: number; sector: number; valid: boolean; wrong_way: boolean; lap: number; lap_start: number;
}
export type Outcome = "finished" | "wall" | "fault" | "gave_up";
export interface EventMessage {
  v: 1; type: "event"; attempt: string; seq: number; ranked: boolean; event: string; tick?: number; reason?: string | null;
  sector?: number; time?: number | null; outcome?: Outcome; valid?: boolean; splits?: number[]; ghost_splits?: number[]; ghost_time?: number | null;
  lap?: number; wait?: number;
}
export interface SavedMessage {
  v: 1; type: "saved"; attempt: string; saved: boolean; error?: string; replay?: string; best?: boolean; previous?: number | null;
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
}
export interface Best { lap_time: number; replay: string; splits: number[]; driven_at: string }
export type Mode = "race" | "practice" | "personal" | "watch";
export type Handling = "simulation" | "simcade";
export interface DriverSpec {
  controller: string; seed: number | null; line: string; v_cap: number; a_acc: number; a_dec: number; a_lat: number; weights?: Record<string, number>;
}
export interface Order {
  mode: Mode; track: string; direction: string; grip: number; handling: Handling; power?: number; device?: string;
  opponent?: { level?: string; driver?: DriverSpec; replay?: string };
}
export interface Prepared {
  status: "ready"; attempt: string; mode: Mode; handling: Handling; course: string; ghost: string | null; ghost_meta: LapMeta | null;
  event: { track: string; direction: string; grip: number; key: string }; record_class: string; best: Best | null;
  start: { x: number; y: number; yaw: number; v: number };
}
export interface Level { name: string; driver: Partial<DriverSpec>; time: number | null; missing_policy: boolean }
export interface TrackInfo { name: string; installed: boolean; lines: Record<string, string>; levels: Record<string, Level[]> }
export interface Catalog {
  tracks: TrackInfo[]; directions: string[]; grips: Record<string, number>; handling: Handling[]; controllers: Record<string, string>;
  policies: Record<string, boolean>; driver_defaults: DriverSpec; mpc_weights: Record<string, number>; versions: Record<string, string>;
  car: { length: number; width: number };
}
export interface Result {
  attempt: string; driven_at: string; mode: Mode; track: string; direction: string; grip: number; handling: Handling; record_class: string;
  outcome: Outcome; reason: string | null; lap_time: number | null; replay: string | null; valid: boolean; best: boolean; splits: number[];
  laps: number; course: string | null; ghost: string | null; ghost_label: string | null; ghost_time: number | null;
}
