// The project as a wall of code. Every strip is a file, every line a line of code.

const BASE = 40;
const PAD = 18;
const HEAD = 17;
const FOLDER = 20;

export class Wall {
  constructor(map, { onOpen, tip }) {
    this.map = map;
    this.onOpen = onOpen;
    this.tip = tip;
    this.tests = false;
    this.lit = [];
    this.links = new Map();
    this.places = new Map();
    for (const [from, to] of map.edges) {
      for (const [a, b, side] of [[from, to, 1], [to, from, 0]]) {
        if (!this.links.has(a)) this.links.set(a, [[], []]);
        this.links.get(a)[side].push(b);
      }
    }
    map.files.forEach((file, at) => file.symbols.forEach((symbol) => this.places.set(symbol[0], [at, symbol])));
    this.box = document.createElement("div");
    this.box.className = "wall";
    this.base = document.createElement("canvas");
    this.over = document.createElement("canvas");
    this.base.setAttribute("role", "img");
    this.base.setAttribute("aria-label", "All files of the project, drawn as strips of code. Use search to reach the same code with the keyboard.");
    this.box.append(this.base, this.over);
    this.base.addEventListener("pointermove", (event) => event.pointerType === "mouse" && this.hover(event));
    this.base.addEventListener("pointerleave", () => this.leave());
    this.base.addEventListener("click", (event) => {
      const found = this.at(event);
      if (found) this.onOpen(found.file.path, found.symbol, found.line);
    });
    new ResizeObserver(() => this.draw()).observe(this.box);
  }

  // `lit`: places to mark, as {path, start_line, end_line, tone}. Tone "bad" is for changed code.
  show(lit, { tests = this.tests } = {}) {
    this.lit = lit;
    this.tests = tests;
    this.draw();
    this.box.scrollTop = 0;
  }

  // On a large project the marks would be far apart, so then only the files with marks are shown.
  layout(width, height) {
    const files = this.map.files.filter((file) => this.tests || !file.test);
    this.arrange(files, width, height);
    const marked = new Set(this.lit.map((item) => item.path));
    const some = files.filter((file) => marked.has(file.path));
    this.partial = some.length > 0 && this.height > 1.6 * height;
    if (this.partial) this.arrange(some, width, height);
  }

  arrange(files, width, height) {
    const folders = new Map();
    for (const file of files) {
      const folder = file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "";
      if (!folders.has(folder)) folders.set(folder, []);
      folders.get(folder).push(file);
    }
    const target = width < 600 ? 62 : 92;
    const gap = width < 600 ? 12 : 18;
    const columns = Math.max(2, Math.floor((width - 2 * PAD + gap) / (target + gap)));
    this.strip = (width - 2 * PAD + gap) / columns - gap;
    const flow = (line, limit) => {
      const parts = [];
      const labels = [];
      let column = 0;
      let y = PAD;
      for (const [folder, items] of folders) {
        items.forEach((file, at) => {
          const total = file.shape.length / 2;
          const top = HEAD + (at ? 0 : FOLDER);
          if (y > PAD && y + top + Math.min(total * line, 26) > limit) {
            column += 1;
            y = PAD;
          }
          if (!at) labels.push({ text: folder || "/", x: column, y: y + 12, folder: true });
          labels.push({ text: file.path.slice(file.path.lastIndexOf("/") + 1), x: column, y: y + top - 5 });
          y += top;
          let from = 0;
          while (from < total) {
            const room = Math.max(1, Math.floor((limit - y) / line));
            const to = Math.min(total, from + room);
            parts.push({ file, from, to, column, y });
            y += (to - from) * line;
            from = to;
            if (from < total) {
              column += 1;
              y = PAD;
            }
          }
          y += 12;
        });
      }
      return { parts, labels, used: column + 1 };
    };
    let line = 3.4;
    let limit = height - PAD;
    let result = flow(line, limit);
    while (result.used > columns && line > 0.6) result = flow((line *= 0.95), limit);
    while (result.used > columns) result = flow(line, (limit *= 1.05));
    this.line = line;
    this.height = Math.max(height, limit + PAD);
    this.x = (column) => PAD + column * (this.strip + gap);
    this.parts = result.parts;
    this.labels = result.labels;
    this.byPath = new Map();
    for (const part of result.parts) this.byPath.set(part.file.path, [...(this.byPath.get(part.file.path) ?? []), part]);
  }

  // The rectangles of some lines of a file. There are several when they run over into the next strip.
  boxes(path, start, end, least = 0) {
    const out = [];
    for (const part of this.byPath.get(path) ?? []) {
      const from = Math.max(part.from, start - 1);
      const to = Math.min(part.to, end);
      if (from >= to) continue;
      const height = (to - from) * this.line;
      const extra = Math.max(0, least - height) / 2;
      out.push({ x: this.x(part.column), y: part.y + (from - part.from) * this.line - extra, h: height + 2 * extra });
    }
    return out;
  }

  color(name) {
    this.box.style.color = `var(--${name})`;
    const value = getComputedStyle(this.box).color;
    this.box.style.color = "";
    return value;
  }

  draw() {
    const width = this.box.clientWidth;
    const height = this.box.clientHeight;
    if (!width || !height) return;
    this.layout(width, height);
    // Phones refuse canvases of more than about 16 million points.
    const scale = Math.min(devicePixelRatio || 1, Math.sqrt(16e6 / (width * this.height)));
    for (const canvas of [this.base, this.over]) {
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(this.height * scale);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${this.height}px`;
    }
    const pen = this.base.getContext("2d");
    pen.scale(scale, scale);
    this.over.getContext("2d").scale(scale, scale);
    const ink = this.color("ink");
    const shown = this.lit.filter((item) => this.byPath.has(item.path));

    for (const item of shown) {
      pen.fillStyle = this.color(item.tone === "bad" ? "bad" : "mark");
      for (const box of this.boxes(item.path, item.start_line, item.end_line, 5)) pen.fillRect(box.x - 4, box.y, this.strip + 8, box.h);
    }

    const unit = this.strip / 84;
    const thick = Math.max(this.line * 0.62, Math.min(this.line, 0.8));
    const paint = (part, from, to) => {
      for (let at = from; at < to; at += 1) {
        const length = part.file.shape.charCodeAt(2 * at + 1) - BASE;
        if (!length) continue;
        const indent = part.file.shape.charCodeAt(2 * at) - BASE;
        pen.fillRect(this.x(part.column) + indent * unit, part.y + (at - part.from) * this.line, Math.min(length, 84 - indent) * unit, thick);
      }
    };
    const bright = new Map();
    for (const item of shown) bright.set(item.path, [...(bright.get(item.path) ?? []), item]);
    pen.fillStyle = ink;
    for (const part of this.parts) {
      pen.globalAlpha = shown.length ? 0.2 : 0.42;
      paint(part, part.from, part.to);
      for (const item of bright.get(part.file.path) ?? []) {
        pen.globalAlpha = 0.85;
        pen.fillStyle = item.tone === "bad" ? this.color("paper") : this.color("mark-ink");
        paint(part, Math.max(part.from, item.start_line - 1), Math.min(part.to, item.end_line));
        pen.fillStyle = ink;
      }
    }
    pen.globalAlpha = 1;
    const soft = this.color("soft");
    for (const label of this.labels) {
      pen.font = label.folder ? "600 11px system-ui, sans-serif" : "11px system-ui, sans-serif";
      pen.fillStyle = label.folder ? ink : soft;
      pen.fillText(fit(pen, label.text, this.strip + 10, label.folder), this.x(label.x), label.y);
    }
  }

  at(event) {
    const { left, top } = this.base.getBoundingClientRect();
    const x = event.clientX - left;
    const y = event.clientY - top;
    const part = this.parts?.find((item) => x >= this.x(item.column) - 4 && x <= this.x(item.column) + this.strip + 6 && y >= item.y - HEAD && y <= item.y + (item.to - item.from) * this.line);
    if (!part) return null;
    const line = Math.max(part.from, part.from + Math.floor((y - part.y) / this.line)) + 1;
    let symbol = null;
    for (const item of part.file.symbols) if (item[2] <= line && line <= item[3] && (!symbol || item[3] - item[2] <= symbol[3] - symbol[2])) symbol = item;
    return { file: part.file, line, symbol };
  }

  hover(event) {
    const found = this.at(event);
    this.base.style.cursor = found ? "pointer" : "";
    if (!found) return this.leave();
    const id = found.symbol?.[0] ?? found.file.path;
    if (id !== this.hovered) {
      this.hovered = id;
      this.drawLinks(found);
    }
    const [usedBy, uses] = (found.symbol && this.links.get(found.symbol[0])) ?? [[], []];
    const counts = [usedBy.length && `used by ${usedBy.length}`, uses.length && `uses ${uses.length}`].filter(Boolean).join(", ");
    this.tip(event, found.symbol ? found.symbol[1] : found.file.path, found.symbol ? `${found.file.path}:${found.symbol[2]}${counts ? ` · ${counts}` : ""}` : `line ${found.line}`);
  }

  leave() {
    this.hovered = null;
    this.tip(null);
    this.over.getContext("2d").clearRect(0, 0, this.over.width, this.over.height);
  }

  drawLinks({ file, symbol }) {
    const pen = this.over.getContext("2d");
    pen.clearRect(0, 0, this.over.width, this.over.height);
    if (!symbol) return;
    const middle = (id) => {
      const [at, item] = this.places.get(id);
      const box = this.boxes(this.map.files[at].path, item[2], item[3], 4)[0];
      return box && { ...box, cx: box.x + this.strip / 2, cy: box.y + box.h / 2 };
    };
    pen.strokeStyle = pen.fillStyle = this.color("ink");
    pen.lineWidth = 2;
    for (const box of this.boxes(file.path, symbol[2], symbol[3], 4)) pen.strokeRect(box.x - 5, box.y - 1, this.strip + 10, box.h + 2);
    const from = middle(symbol[0]);
    if (!from) return;
    pen.lineWidth = 1.4;
    for (const id of new Set((this.links.get(symbol[0]) ?? [[], []]).flat())) {
      const to = middle(id);
      if (!to) continue;
      const near = Math.abs(to.cx - from.cx) < 4;
      const bend = near ? this.strip * 0.9 : 0;
      const [x1, x2] = near ? [from.x + this.strip + 5, to.x + this.strip + 5] : to.cx > from.cx ? [from.x + this.strip + 5, to.x - 5] : [from.x - 5, to.x + this.strip + 5];
      const pull = near ? bend : (x2 - x1) / 2;
      pen.globalAlpha = 0.75;
      pen.beginPath();
      pen.moveTo(x1, from.cy);
      pen.bezierCurveTo(x1 + pull, from.cy, near ? x2 + pull : x2 - pull, to.cy, x2, to.cy);
      pen.stroke();
      pen.globalAlpha = 1;
      pen.beginPath();
      pen.arc(x2, to.cy, 3.5, 0, 7);
      pen.fill();
    }
  }
}

function fit(pen, text, width, fromStart) {
  if (pen.measureText(text).width <= width) return text;
  let short = text;
  while (short && pen.measureText(`…${short}`).width > width) short = fromStart ? short.slice(1) : short.slice(0, -1);
  return fromStart ? `…${short}` : `${short}…`;
}
