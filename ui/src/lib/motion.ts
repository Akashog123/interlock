// One motion scale for the app (seconds). Overlays close at ~60% of their open time; nothing bounces.
export const ease = [0.22, 1, 0.36, 1] as const
/** For elements that travel across the screen (side sheets). */
export const travel = [0.65, 0, 0.35, 1] as const
export const quick = 0.15
export const fast = 0.25
export const medium = 0.35

/** Fade-and-rise used for content entering on load or as it scrolls into view. `data-reveal` lets print undo it. */
export const reveal = {
  'data-reveal': '',
  initial: { opacity: 0, y: 8 },
  whileInView: { opacity: 1, y: 0 },
  viewport: { once: true, margin: '0px 0px -32px 0px' },
  transition: { duration: medium, ease },
} as const
