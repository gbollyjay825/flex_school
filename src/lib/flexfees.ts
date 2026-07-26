export const FLEXFEES_HANDOFF_URL = "https://flexfees.lsq.app/" as const;

export function isExactFlexFeesHandoffUrl(
  candidate: string,
): candidate is typeof FLEXFEES_HANDOFF_URL {
  try {
    const url = new URL(candidate);
    return (
      candidate === FLEXFEES_HANDOFF_URL &&
      url.origin === "https://flexfees.lsq.app" &&
      url.pathname === "/" &&
      url.search === "" &&
      url.hash === ""
    );
  } catch {
    return false;
  }
}
