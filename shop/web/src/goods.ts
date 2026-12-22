/** How each product in the seed data looks and which shelf it is on. The API only knows names. */
const KINDS: Record<string, readonly number[]> = {
  "Tea and coffee": [1, 2, 3, 7],
  Desk: [5, 6, 8, 10],
  "Home and travel": [4, 9, 11, 12],
};
const DRAWN = new Set(Object.values(KINDS).flat());

export const kindNames = Object.keys(KINDS);
export const isKind = (id: number, kind: string) => KINDS[kind]?.includes(id) ?? false;

const SVG = "http://www.w3.org/2000/svg";

/** A drawing from goods.svg. A product without one is shown as a parcel. */
export function picture(id: number): SVGSVGElement {
  const svg = document.createElementNS(SVG, "svg");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `goods.svg#${DRAWN.has(id) ? `p${id}` : "parcel"}`);
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("picture");
  svg.append(use);
  return svg;
}
