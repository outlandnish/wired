export type Dict<T> = { [k: string]: T };
export const PASS = new Set(["jb", "joint", "junction"]);     // pins wires pass through: J/B, harness joints, junction connectors
export const num = (a: string, b: string) => a.localeCompare(b, undefined, { numeric: true });
export const uniq = <T>(xs: T[]) => [...new Set(xs)];
/** a page's `system` names one or more sections, joined with " / " */
export const splitSystems = (title?: string): string[] => uniq((title || "").split(" / ").map(s => s.trim()).filter(Boolean));
