type Child = Node | string | null | undefined | false;
type Props = Record<string, unknown>;

/** h("button.primary", { onclick }, "Start") */
export function h<K extends keyof HTMLElementTagNameMap>(spec: K | `${K}.${string}`, props: Props | Child = {}, ...children: Child[]): HTMLElementTagNameMap[K] {
  const [tag, ...classes] = (spec as string).split(".");
  const el = document.createElement(tag) as HTMLElementTagNameMap[K];
  if (classes.length) el.className = classes.join(" ");
  if (props instanceof Node || typeof props === "string" || !props) children.unshift(props as Child);
  else for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k in el && k !== "list" && !k.startsWith("aria")) (el as unknown as Props)[k] = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children) if (c) el.append(c);
  return el;
}

/** A row of choices, one of them selected. Arrow keys work because these are radio buttons. */
export function choice<T extends string>(label: string, options: { value: T; text: string; note?: string; disabled?: boolean }[], value: T, onpick: (v: T) => void) {
  const name = `c${Math.random().toString(36).slice(2)}`;
  return h("fieldset.choice", h("legend", label), h("div.options", ...options.map((o) => h("label", { title: o.note ?? "" },
    h("input", { type: "radio", name, checked: o.value === value, disabled: !!o.disabled, onchange: () => onpick(o.value) }),
    h("span", o.text, o.note ? h("small", o.note) : null)))));
}

/** Lines on a canvas that fit its box, at the screen's resolution. */
export function prepareCanvas(c: HTMLCanvasElement, w: number, hgt: number): CanvasRenderingContext2D {
  const r = Math.min(devicePixelRatio || 1, 2);
  if (c.width !== Math.round(w * r) || c.height !== Math.round(hgt * r)) {
    c.width = Math.round(w * r);
    c.height = Math.round(hgt * r);
    c.style.width = `${w}px`;
    c.style.height = `${hgt}px`;
  }
  const g = c.getContext("2d")!;
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, w, hgt);
  return g;
}
