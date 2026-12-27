// The border between the game and the picture. Another renderer (isometric, chase camera) gets exactly this and nothing else.
import type { CarState, Course } from "./types.ts";
import type { Pose } from "./timeline.ts";

export interface View { rotate: boolean; zoom: number; reducedMotion: boolean }
export interface Scene {
  now: number; // [ms], for effects
  car: (CarState & Pose) | null;
  driver: "you" | "ai"; // who sits in ``car``
  ghost: Pose | null;
  ghostOpacity: number; // 0 to 1, before the renderer fades it near the player
  moving: boolean; // false: suspended or over, effects stand still
  view: View;
}
export interface Renderer {
  load(course: Course): void;
  /** Forget tire marks and camera position: a new attempt. */
  reset(): void;
  impact(): void;
  /** Driven lines on the road, for replays. */
  paths(lines: { points: number[]; color: number }[]): void;
  draw(s: Scene): void;
}
