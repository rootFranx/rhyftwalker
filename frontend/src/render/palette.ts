import type { TunnelState } from "../api/types";
import type { Tone } from "../graph/emphasis";

/** Canvas renderers cannot read Tailwind classes. Keep in step with tailwind.config.js. */
export const INFERNO = {
  void: "#000000",
  surface: "#080000",
  blood: "#760D18",
  crimson: "#D62F32",
  ember: "#F07835",
  gold: "#F5C76B",
  ivory: "#F5EEE5",
} as const;

/** The two in-between states are ember and ivory at reduced strength over black. */
export const STATE_COLOR: Record<TunnelState, string> = {
  connected: INFERNO.ember,
  reachable: "#A85425",
  unknown: "#87837E",
  disconnected: INFERNO.crimson,
};

export const TONE_COLOR: Partial<Record<Tone, string>> = {
  selected: INFERNO.gold,
  highlighted: INFERNO.gold,
  critical: INFERNO.crimson,
};
