import { highlight } from "./highlight.js";
import { Wall } from "./wall.js";

// The exported website brings its data along. Otherwise the local server has it.
const offline = globalThis.coderagOffline;

async function get(name, query = {}) {
  if (offline) return offline.get(name, query);
  const reply = await fetch(`/api/${name}?${new URLSearchParams(query)}`);
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error);
  return data;
}

async function* askServer(body) {
  const reply = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!reply.ok) throw new Error((await reply.json()).error);
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) {
      const event = JSON.parse(line);
      if (event.type === "error") throw new Error(event.error);
      yield event;
    }
  }
}

// Text always goes in as text, never as HTML: names and comments of a project are not to be trusted.
function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2).toLowerCase(), value);
    else if (name in node && name !== "list") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(9).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const $ = (id) => document.getElementById(id);
const side = $("side");
const stage = $("stage");
const input = $("question");
const count = (number, one, many = `${one}s`) => `${number.toLocaleString("en")} ${number === 1 ? one : many}`;
const place = (item) => `${item.path}:${item.start_line}`;
const reference = (item) => `${item.path}::${item.qualname}`;
// Long names may break after a dot, a slash or an underscore, not in the middle of a word.
const breakable = (text, after = /(?<=[./_])/) => text.split(after).flatMap((part) => [part, document.createElement("wbr")]);
const baseName = (path) => path.slice(path.lastIndexOf("/") + 1);

let project;
let wall;
let turns = [];
let lit = [];
let withTests = false;

// Where you are is in the address, so Back works and a view can be shared.

const EMPTY = { side: "home", q: "", about: "", base: "", tab: "map", path: "", lines: "", symbol: "" };
let state = { ...EMPTY };
let drawn = null;

const address = (value) => `#${new URLSearchParams(Object.entries(value).filter(([key, item]) => item && item !== EMPTY[key]))}`;
const read = () => ({ ...EMPTY, ...Object.fromEntries([...new URLSearchParams(location.hash.slice(1))].filter(([key]) => key in EMPTY)) });

function go(change) {
  state = { ...state, ...change };
  if (address(state) !== location.hash) history.pushState(null, "", address(state));
  draw();
}

function draw() {
  const changed = (...keys) => !drawn || keys.some((key) => drawn[key] !== state[key]);
  const newSide = changed("side", "q", "about", "base");
  const newStage = changed("tab", "path", "lines", "symbol");
  drawn = { ...state };
  if (newSide) drawSide();
  if (newStage) drawStage();
}

addEventListener("popstate", () => {
  state = read();
  if (project) draw();
});

// The innermost function around a line, so that a citation leads to the calls of its function too.
function around(path, line) {
  const symbols = project.map.files.find((file) => file.path === path)?.symbols.filter((symbol) => symbol[2] <= line && line <= symbol[3]) ?? [];
  return symbols.reduce((best, symbol) => (best && best[3] - best[2] < symbol[3] - symbol[2] ? best : symbol), null)?.[1];
}

function open(item, { lines = `${item.start_line}-${item.end_line}`, tab = state.tab === "calls" ? "calls" : "code" } = {}) {
  const qualname = item.qualname ?? around(item.path, item.start_line);
  go({ tab: item.qualname ? tab : "code", path: item.path, lines, symbol: qualname ? reference({ ...item, qualname }) : "" });
  if (matchMedia("(max-width: 860px)").matches) stage.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function sayHint() {
  const box = $("hint");
  if (box) box.textContent = wall.partial ? `${hint} Only the files with marked code are shown.` : hint + (project.map.left_out ? ` The ${project.map.left_out} least used files are left out.` : "");
}

const HINT = "Every strip is a file, every line a line of code. Select a function to open it.";
let hint = HINT;

function light(places, options) {
  lit = places;
  hint = options?.hint ?? HINT;

  withTests = options?.tests ?? withTests;
  if (wall) {
    wall.show(lit, { tests: withTests });
    sayHint();
  }
  const box = $("tests");
  if (box) box.checked = withTests;
}

// The left side

let work = 0;

async function drawSide() {
  const mine = ++work;
  const show = (...children) => {
    if (mine !== work) return false;
    side.replaceChildren(h("div", { className: "stack" }, children));
    side.scrollTop = 0;
    return true;
  };
  input.placeholder = state.side === "ask" ? "Ask a follow-up question" : project.ai ? "What do you want to know about this code?" : "Search by name, or by what the code does";
  if (state.side !== "ask") turns = [];
  side.dataset.page = state.side;
  const pages = { search: searchPage, ask: askPage, impact: impactPage, changes: changesPage };
  try {
    await (pages[state.side] ?? homePage)(show);
  } catch (error) {
    show(h("h1", {}, "That did not work"), h("p", { className: "error", role: "alert" }, error.message));
  }
}

function homePage(show) {
  light([], { tests: false });
  show(
    h("div", { className: "group" }, h("h1", {}, project.name), h("p", { className: "soft" }, `${count(project.symbols, "function or class", "functions and classes")} in ${count(project.files, "file")}, with ${count(project.edges, "link")} between them.`)),
    project.top.length && h("div", { className: "group" }, h("h2", {}, "The code that everything else leans on"), h("div", { className: "results" }, project.top.map((item) => result(item, item.doc)))),
    aiNote(),
  );
}

function aiNote() {
  if (offline) {
    return h("p", { className: "note" }, "This page has no server: search and links run in your browser. ", h("a", { href: "https://github.com/karthikrshet/coderag" }, "Run CodeRAG"), " on your own code to also get written answers with checked citations.");
  }
  if (project.ai) return h("p", { className: "soft small" }, `Written answers come from ${project.ai.model} (${project.ai.provider}). It only gets the pieces of code that fit your question.`);
  return h("p", { className: "note" }, "To get written answers, set a key such as ", h("code", {}, "ANTHROPIC_API_KEY"), " and start CodeRAG again, or run ", h("code", {}, "coderag ui --provider ollama"), ". Everything else on this page works without AI.");
}

function result(item, text, extra) {
  const name = item.qualname ?? item.title;
  return h(
    "button",
    { type: "button", className: "result", "data-place": `${item.path}:${item.start_line}`, onClick: () => open(item) },
    h("strong", {}, name || baseName(item.path)),
    item.kind && h("span", { className: "kind" }, ` ${extra ?? item.kind}`),
    h("span", { className: "mono" }, place(item)),
    text && h("p", {}, text),
  );
}

async function searchPage(show) {
  show(h("h1", {}, "Searching"));
  const hits = await get("search", { q: state.q });
  const items = hits.map((hit) => ({ ...(hit.symbol ?? {}), path: hit.path, start_line: hit.start_line, end_line: hit.end_line, title: hit.title, doc: hit.symbol?.doc || hit.symbol?.signature || firstLine(hit.text) }));
  const shown = show(
    h("div", { className: "group" }, h("h1", {}, state.q), h("p", { className: "soft", role: "status" }, items.length ? `${count(items.length, "place")}, best first` : "Nothing matches. Try the words the code itself would use.")),
    h("div", { className: "results" }, items.map((item) => result(item, item.doc))),
    items.length > 0 && !project.ai && !offline && aiNote(),
  );
  if (shown) light(items, { tests: items.some((item) => item.is_test) });
}

const firstLine = (text) => text.split("\n").find((line) => /\w/.test(line))?.trim() ?? "";

// Answers

function askPage(show) {
  if (!turns.some((turn) => turn.question === state.q)) turns.push({ question: state.q, text: "", sources: [], state: "idle" });
  show(turns.map((turn) => (turn.node = h("article", { className: "turn" }))), turns.length > 1 && h("p", {}, h("button", { type: "button", className: "plain", onClick: () => go({ side: "home", q: "" }) }, "Start over")));
  turns.forEach(drawTurn);
  const last = turns.at(-1);
  if (last.state === "new") answer(last);
  if (turns.length > 1) last.node.scrollIntoView({ block: "start" });
}

async function answer(turn, deep = false) {
  Object.assign(turn, { state: "running", text: "", sources: [], check: null, error: "" });
  drawTurn(turn);
  const history = turns.slice(0, turns.indexOf(turn)).filter((item) => item.state === "done").flatMap((item) => [
    { role: "user", content: item.question },
    { role: "assistant", content: item.text },
  ]);
  try {
    for await (const event of askServer({ question: turn.question, deep, history })) {
      if (event.type === "sources") {
        turn.sources = event.sources;
        if (turn === turns.at(-1)) light(turn.sources, { tests: turn.sources.some((item) => /test/i.test(item.path)) });
      } else if (event.type === "text") turn.text += event.text;
      else Object.assign(turn, { text: event.answer, check: event.check, state: "done" });
      drawTurn(turn);
    }
    if (turn.check && turn === turns.at(-1)) light(turn.check.citations.filter((item) => item.valid));
    if (turn.state !== "done") throw new Error("The answer stopped early. Ask again.");
  } catch (error) {
    Object.assign(turn, { state: "failed", error: error.message });
    drawTurn(turn);
  }
}

function drawTurn(turn) {
  if (!turn.node) return;
  const again = (label, deep) => h("button", { type: "button", className: "plain", onClick: () => answer(turn, deep) }, label);
  const running = turn.state === "running";
  turn.node.replaceChildren(
    ...[
      h("h1", {}, turn.question),
      running && !turn.text && h("p", { className: "soft wait", role: "status" }, turn.sources.length ? `Reading ${count(turn.sources.length, "piece")} of code` : "Looking for the code"),
      turn.text && h("div", { className: `answer${running ? " wait-inside" : ""}` }, markdown(turn.text, turn)),
      turn.check && checks(turn),
      turn.error && h("p", { className: "error", role: "alert" }, turn.error),
      turn.state === "done" && h("p", {}, again("Search wider and answer again", true)),
      turn.state === "failed" && h("p", {}, again("Try again", false)),
      turn.state === "idle" && h("p", {}, again("Ask this", false)),
    ].filter(Boolean),
  );
}

function checks({ check }) {
  const lines = [];
  if (!check.citations.length) lines.push(h("p", { className: "bad" }, "This answer cites no code, so treat it as a guess."));
  else if (check.invalid) lines.push(h("p", { className: "bad" }, `${check.invalid} of ${check.citations.length} citations ${check.invalid === 1 ? "points" : "point"} to lines that were not in the code it read. ${check.invalid === 1 ? "It is" : "They are"} crossed out.`));
  else lines.push(h("p", { className: "good" }, check.citations.length === 1 ? "The citation points to real lines" : `All ${check.citations.length} citations point to real lines`));
  if (check.unknown_names.length) lines.push(h("p", { className: "bad" }, `Not in the code it read: ${check.unknown_names.join(", ")}`));
  if (check.citations.length && check.without_citation.length) lines.push(h("p", {}, `${count(check.without_citation.length, "statement has", "statements have")} no citation. Check ${check.without_citation.length === 1 ? "it" : "them"} yourself.`));
  return h("div", { className: "checks" }, lines);
}

const INLINE = /\[(\d{1,2}):(\d+)(?:\s*[-–]\s*(\d+))?\]|`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;

function inline(text, turn) {
  const out = [];
  let last = 0;
  // While text arrives, the start of a citation should not flash by.
  const shown = turn.state === "running" ? text.replace(/\[[\d:,;\s–-]*$/, "") : text;
  for (const match of shown.matchAll(INLINE)) {
    out.push(shown.slice(last, match.index));
    last = match.index + match[0].length;
    if (match[4]) out.push(h("code", { className: turn.check?.unknown_names.includes(match[4]) ? "unknown" : "" }, match[4]));
    else if (match[5]) out.push(h("strong", {}, match[5]));
    else out.push(citation(turn, Number(match[1]), Number(match[2]), Number(match[3] ?? match[2])));
  }
  out.push(shown.slice(last));
  return out;
}

function citation(turn, number, start, end) {
  const source = turn.sources.find((item) => item.number === number);
  const label = `${source ? baseName(source.path) : "?"}:${start}${end > start ? `–${end}` : ""}`;
  if (!source || start < source.start_line || end > source.end_line || end < start) return h("span", { className: "cite wrong", title: "These lines were not in the code it read" }, label);
  return h("button", { type: "button", className: "cite", title: `${source.path}, line ${start}`, "data-place": `${source.path}:${start}`, onClick: () => open({ path: source.path, start_line: start, end_line: end }) }, label);
}

function markdown(text, turn) {
  const out = [];
  const blocks = text.split(/(```[^\n]*\n[\s\S]*?(?:```|$))/);
  for (const block of blocks) {
    if (block.startsWith("```")) {
      out.push(h("pre", {}, h("code", {}, block.replace(/^```[^\n]*\n/, "").replace(/\n?```$/, ""))));
      continue;
    }
    let list = null;
    for (const line of block.split("\n")) {
      const item = /^\s*(?:([-*])|(\d+)[.)])\s+(.*)$/.exec(line);
      if (item) {
        const tag = item[1] ? "UL" : "OL";
        if (list?.tagName !== tag) out.push((list = h(tag)));
        list.append(h("li", {}, inline(item[3], turn)));
      } else if (line.trim()) {
        if (list && /^\s{2,}/.test(line)) list.lastChild.append(" ", ...inline(line.trim(), turn));
        else {
          list = null;
          out.push(h("p", {}, inline(line.replace(/^#+\s*/, ""), turn)));
        }
      }
    }
  }
  return out;
}

// What a change can break

async function impactPage(show) {
  show(h("h1", {}, "Following the links"));
  const symbol = await get("symbol", { name: state.about });
  const found = await get("impact", { id: symbol.id });
  const files = new Set(found.affected.map((item) => item.path)).size;
  const text = found.affected.length ? `${count(found.affected.length, "other place")} in ${count(files, "file")} can notice.` : "Nothing else in this project uses it, as far as the code shows.";
  if (show(h("div", { className: "group" }, h("h1", {}, "If you change ", h("mark", {}, symbol.qualname)), h("p", { className: "soft", role: "status" }, text)), impactLists(found))) lightImpact(found);
}

async function changesPage(show) {
  show(h("h1", {}, "Comparing"));
  const form = h(
    "form",
    { className: "group", onSubmit: (event) => (event.preventDefault(), go({ side: "changes", base: event.target.base.value.trim() })) },
    h("label", { className: "soft small", htmlFor: "base" }, "Compare with a branch or commit"),
    h("div", { className: "row" }, h("input", { id: "base", name: "base", value: state.base, placeholder: "the last commit", autocomplete: "off", spellcheck: false }), h("button", { className: "plain" }, "Compare")),
  );
  let found;
  try {
    found = await get("impact", state.base ? { base: state.base } : {});
  } catch (error) {
    show(h("h1", {}, "Your changes"), form, h("p", { className: "error", role: "alert" }, error.message));
    return;
  }
  const own = found.changed.filter((item) => !item.is_test);
  const quiet = !found.changed.length && !found.removed.length;
  const text = quiet ? "No function or class changed." : `${count(found.changed.length + found.removed.length, "function or class", "functions and classes")} changed. ${count(found.affected.length, "other place")} can notice.`;
  const shown = show(
    h("div", { className: "group" }, h("h1", {}, "Your changes"), h("p", { className: "soft", role: "status" }, text)),
    form,
    found.removed.filter((item) => item.still_used.length).map((item) =>
      group(`${item.qualname} is gone, but still used`, "bad", item.still_used.map((use) => result({ path: use.path, start_line: use.line, end_line: use.line, title: baseName(use.path) }, h("code", {}, use.code)))),
    ),
    group("New signature", "", found.changed.filter((item) => item.change === "signature").map((item) => result(item, `Before: ${item.old_signature}`))),
    group("Changed", "", own.filter((item) => item.change !== "signature").map((item) => result(item, "", item.change === "added" ? "added" : item.kind))),
    impactLists(found),
  );
  if (shown) lightImpact(found);
}

function lightImpact(found) {
  const broken = found.removed.flatMap((item) => item.still_used.map((use) => ({ path: use.path, start_line: use.line, end_line: use.line, tone: "bad" })));
  light([...found.affected, ...found.tests, ...found.changed.map((item) => ({ ...item, tone: "bad" })), ...broken], { tests: found.tests.length > 0, hint: found.changed.length || found.removed.length ? "Red is what changes, yellow is what can notice." : HINT });
  if (state.tab !== "map") go({ tab: "map" });
}

const group = (title, tone, items) => items.length > 0 && h("div", { className: "group" }, h("h2", { className: tone }, title), h("div", { className: "results" }, items));

function impactLists(found) {
  const more = (items, make) => {
    const rest = items.slice(25);
    const button = rest.length > 0 && h("button", { type: "button", className: "plain", onClick: () => button.replaceWith(...rest.map(make)) }, `Show ${rest.length} more`);
    return [...items.slice(0, 25).map(make), ...(button ? [button] : [])];
  };
  const steps = (item) => `${item.steps === 1 ? "uses it directly" : `${item.steps} steps away`}${item.sure ? "" : ", likely"}`;
  return [
    group("Can notice the change", "", more(found.affected, (item) => result(item, "", steps(item)))),
    found.test_files.length > 0 && h("div", { className: "group" }, h("h2", {}, "Tests to run"), h("p", { className: "soft" }, `${count(found.tests.length, "test")} in ${count(found.test_files.length, "file")} reach this code.`), h("pre", { className: "note mono" }, found.test_files.join("\n"))),
    group("No test found that reaches", "", more(found.untested, (item) => result(item))),
  ];
}

// The right side

let stageWork = 0;

async function drawStage() {
  const mine = ++stageWork;
  const tab = (name, label, disabled) =>
    h("button", { type: "button", role: "tab", id: `tab-${name}`, "aria-selected": String(state.tab === name), "aria-controls": "view", disabled, onClick: () => go({ tab: name }) }, label);
  const view = h("div", { className: "view", id: "view", role: "tabpanel", "aria-labelledby": `tab-${state.tab}` });
  const about = state.symbol;
  const bar = h(
    "div",
    { className: "tabs" },
    h("div", { role: "tablist", "aria-label": "View" }, tab("map", "Map"), tab("code", "Code", !state.path), tab("calls", "Calls", !about)),
    h("span", { className: "where mono", title: state.path }, h("bdi", {}, state.path)),
    offline?.link && state.path && h("a", { className: "source", href: `${offline.link}/${state.path.split("/").map(encodeURIComponent).join("/")}#L${state.lines.replace("-", "-L")}` }, "Source"),
    about && h("button", { type: "button", className: "breaks", onClick: () => go({ side: "impact", about, tab: "map" }) }, h("span", { className: "long" }, "What can this break?"), h("span", { className: "short" }, "What breaks?")),
  );
  markCurrent();
  if (state.tab === "map" || !state.path) {
    view.append(mapView());
    stage.replaceChildren(bar, view);
    wall.show(lit, { tests: withTests });
    sayHint();
    return;
  }
  try {
    const content = state.tab === "calls" && about ? await callsView() : await codeView();
    if (mine !== stageWork) return;
    view.append(content.node);
    stage.replaceChildren(bar, view);
    content.shown?.();
  } catch (error) {
    if (mine === stageWork) stage.replaceChildren(bar, h("p", { className: "error pad", role: "alert" }, error.message));
  }
}

function markCurrent() {
  const now = `${state.path}:${state.lines.split("-")[0]}`;
  for (const node of side.querySelectorAll("[data-place]")) node.setAttribute("aria-current", String(state.tab !== "map" && node.dataset.place === now));
}

function mapView() {
  wall ??= new Wall(project.map, {
    tip,
    onOpen: (path, symbol, line) => open(symbol ? { path, qualname: symbol[1], start_line: symbol[2], end_line: symbol[3] } : { path, start_line: line, end_line: line }, { tab: "code" }),
  });
  const tests = project.map.files.some((file) => file.test);
  return h(
    "div",
    { className: "map" },
    h("div", { className: "hint" }, h("span", { id: "hint" }), tests && h("label", {}, h("input", { type: "checkbox", id: "tests", checked: withTests, onChange: (event) => light(lit, { hint, tests: event.target.checked }) }), "Tests")),
    wall.box,
  );
}

function tip(event, title, text) {
  const node = $("tip");
  node.hidden = !event;
  if (!event) return;
  node.replaceChildren(h("strong", {}, title), h("br"), text);
  const { width, height } = node.getBoundingClientRect();
  node.style.left = `${Math.min(event.clientX + 14, innerWidth - width - 8)}px`;
  node.style.top = `${event.clientY + 18 + height > innerHeight ? event.clientY - height - 10 : event.clientY + 18}px`;
}

const files = new Map();
const PIECE = 100;

async function codeView() {
  if (!files.has(state.path)) files.set(state.path, await get("file", { path: state.path }));
  const file = files.get(state.path);
  const [first, last = first] = state.lines.split("-").map(Number);
  const links = new Map();
  for (const [line, name, , qualname, path] of file.links) links.set(`${line}:${name}`, { path, qualname });
  const lines = highlight(file.text.replace(/\n$/, ""), file.language);
  const node = h("div", { className: "code", tabIndex: 0, role: "region", "aria-label": file.path });
  let target;
  for (let from = 0; from < lines.length; from += PIECE) {
    const piece = h("div", { className: "piece" });
    piece.style.containIntrinsicSize = `auto ${Math.min(PIECE, lines.length - from) * 21}px`;
    lines.slice(from, from + PIECE).forEach((parts, at) => {
      const number = from + at + 1;
      const on = number >= first && number <= last;
      const row = h(
        "div",
        { className: on ? "l on" : "l" },
        h("span", { className: "no" }, number),
        h("span", { className: "t" }, parts.map(([kind, text]) => {
          const link = kind === "w" && links.get(`${number}:${text}`);
          if (link) return h("button", { type: "button", className: "to", title: link.qualname, onClick: () => openSymbol(link) }, text);
          return kind && kind !== "w" ? h("span", { className: kind }, text) : text;
        })),
      );
      if (number === first) target = row;
      piece.append(row);
    });
    node.append(piece);
  }
  return {
    node,
    shown: () => {
      if (!target) return;
      // Twice, because the browser only knows the real height of the pieces once they are on the screen.
      const center = () => (node.scrollTop += target.getBoundingClientRect().top - node.getBoundingClientRect().top - Math.min(120, node.clientHeight / 4));
      center();
      requestAnimationFrame(center);
    },
  };
}

async function openSymbol(item) {
  open(await get("symbol", { name: reference(item) }));
}

async function callsView() {
  const symbol = await get("symbol", { name: state.symbol });
  const node = h("div", { className: "calls", tabIndex: 0, role: "region", "aria-label": `Links of ${symbol.qualname}` });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const cards = [];
  const column = (title, none, items, direction) => {
    const own = items.filter((item) => !item.is_test);
    const tests = items.length - own.length;
    const make = (item) => {
      const card = h("button", { type: "button", className: "node", onClick: () => open(item, { tab: "calls" }) }, breakable(item.qualname), h("small", {}, breakable(place(item), /(?<=[/_])/)), item.edge === "override" && h("small", {}, direction === "out" ? "can run instead" : "defines it first"), !item.sure && h("small", {}, "likely"));
      cards.push([card, direction, item.sure]);
      return card;
    };
    const shown = own.slice(0, 14).map(make);
    const more = own.length > 14 && h("button", { type: "button", className: "plain", onClick: () => (more.replaceWith(...own.slice(14).map(make)), join()) }, `Show ${own.length - 14} more`);
    return h("div", { className: "column" }, h("h3", {}, items.length ? title : none), shown, more, tests > 0 && h("p", { className: "soft small" }, `${count(tests, "test")} too`));
  };
  const center = h("div", { className: "node center" }, breakable(symbol.qualname), h("small", {}, breakable(place(symbol), /(?<=[/_])/)));
  const flow = h(
    "div",
    { className: "flow" },
    svg,
    column("Used by", "Nothing uses it, as far as the code shows", symbol.used_by, "in"),
    h("div", { className: "column" }, center, symbol.doc && h("p", { className: "soft small" }, symbol.doc)),
    column("Uses", "Uses nothing else in this project", symbol.uses, "out"),
  );
  node.append(flow);
  function join() {
    const box = flow.getBoundingClientRect();
    const middle = center.getBoundingClientRect();
    svg.replaceChildren(
      ...cards.map(([card, direction, sure]) => {
        const to = card.getBoundingClientRect();
        const [x1, y1, x2, y2] = direction === "in" ? [to.right, to.top + to.height / 2, middle.left, middle.top + middle.height / 2] : [middle.right, middle.top + middle.height / 2, to.left, to.top + to.height / 2];
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        const [ax, bx] = [x1 - box.left, x2 - box.left];
        path.setAttribute("d", `M${ax} ${y1 - box.top}C${(ax + bx) / 2} ${y1 - box.top} ${(ax + bx) / 2} ${y2 - box.top} ${bx} ${y2 - box.top}`);
        if (!sure) path.setAttribute("class", "maybe");
        return path;
      }),
    );
  }
  new ResizeObserver(join).observe(flow);
  return { node, shown: join };
}

// The bar at the top

const loading = Promise.resolve().then(() => get("project"));

$("find").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  const q = input.value.trim();
  if (!q) return input.focus();
  if (!project) await loading; // whoever types fast does not have to wait and type again
  const wantsAnswer = button?.id !== "search" && project.ai;
  if (!wantsAnswer) return go({ side: "search", q, about: "", base: "" });
  if (turns.at(-1)?.state === "running") return;
  turns = [...(state.side === "ask" ? turns : []).filter((turn) => turn.question !== q), { question: q, text: "", sources: [], state: "new" }];
  input.value = "";
  drawn = { ...drawn, side: "" };
  go({ side: "ask", q, about: "", base: "" });
});

$("home").addEventListener("click", () => {
  if (!project) return;
  input.value = "";
  go(EMPTY);
});
$("changes").addEventListener("click", () => {
  drawn = { ...drawn, side: "" };
  go({ side: "changes", q: "", about: "", tab: "map" });
});

addEventListener("keydown", (event) => {
  if (event.key === "/" && !event.metaKey && !event.ctrlKey && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) {
    event.preventDefault();
    input.focus();
    input.select();
  }
});

// Light and dark

const root = document.documentElement;
const dark = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : dark.matches);

function theme(value) {
  if (value) root.dataset.theme = value;
  $("theme").textContent = isDark() ? "☀" : "☾";
  $("theme").setAttribute("aria-label", isDark() ? "Use light colors" : "Use dark colors");
  wall?.draw();
}

$("theme").addEventListener("click", () => {
  theme(isDark() ? "light" : "dark");
  try {
    localStorage.setItem("coderag-theme", root.dataset.theme);
  } catch {
    // The choice then lasts until the page is closed.
  }
});
dark.addEventListener("change", () => theme());
let saved;
try {
  saved = localStorage.getItem("coderag-theme");
} catch {
  saved = null;
}
theme(saved);

try {
  project = await loading;
  document.title = `${project.name} · CodeRAG`;
  $("project").textContent = project.name;
  $("ask").hidden = !project.ai;
  $("changes").hidden = offline || !project.git;
  state = read();
  if (state.side === "search") input.value = state.q;
  draw();
} catch (error) {
  side.replaceChildren(h("h1", {}, "CodeRAG could not read the project"), h("p", { className: "error", role: "alert" }, error.message));
}
