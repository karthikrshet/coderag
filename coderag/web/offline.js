// Search and change impact inside the browser, for a website that was exported and has no server.

const packed = Uint8Array.from(atob(document.getElementById("data").textContent), (char) => char.charCodeAt(0));
const data = await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"))).json();

const filesByPath = new Map(data.files.map((file, at) => [file.path, at]));
const symbols = new Map(
  data.symbols.map(([id, file, name, qualname, kind, signature, doc, start_line, end_line, rank]) => [
    id,
    { id, name, qualname, kind, signature, doc, start_line, end_line, rank, path: data.files[file].path, is_test: data.files[file].is_test },
  ]),
);
const usedBy = new Map();
const uses = new Map();
for (const [src, dst, kind, sure, line] of data.edges) {
  if (!usedBy.has(dst)) usedBy.set(dst, []);
  if (!uses.has(src)) uses.set(src, []);
  usedBy.get(dst).push({ id: src, edge: kind, sure: !!sure, line });
  uses.get(src).push({ id: dst, edge: kind, sure: !!sure, line });
}

const neighbors = (map, id) =>
  (map.get(id) ?? [])
    .filter((link) => link.edge !== "import")
    .map((link) => ({ ...symbols.get(link.id), ...link }))
    .sort((a, b) => a.is_test - b.is_test || b.sure - a.sure || b.rank - a.rank);

function findSymbol(name) {
  const [path, qualname] = name.includes("::") ? name.split("::") : ["", name];
  return [...symbols.values()].find((symbol) => symbol.qualname === qualname && (!path || symbol.path === path));
}

// Words, the same way as tokens.py

const splitWord = (word) => {
  const parts = (word.match(/[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[^\x00-\x7f]+/g) ?? []).map((part) => part.toLowerCase());
  return parts.length > 1 ? [...parts, parts.join("")] : parts;
};
const splitWords = (text) => (text.match(/[\p{L}\p{N}]+(?:_+[\p{L}\p{N}]+)*/gu) ?? []).flatMap(splitWord);
const ENDINGS = ["ations", "ation", "ings", "ing", "ied", "ies", "ers", "er", "ed", "es", "s", "e"];
const stem = (word) => {
  const ending = ENDINGS.find((item) => word.endsWith(item) && word.length - item.length >= 3);
  return ending ? word.slice(0, -ending.length) : word;
};
const stop = new Set(data.stop_words);

let index;

function buildIndex() {
  const postings = new Map();
  const lengths = [];
  const texts = data.files.map((file) => file.text.split("\n"));
  data.chunks.forEach(([file, symbol, start, end, title], at) => {
    const about = symbols.get(symbol);
    const fields = [
      [6, about ? `${about.name} ${about.qualname}` : title],
      [2, data.files[file].path],
      [3, about?.doc ?? ""],
      [1, texts[file].slice(start - 1, end).join("\n")],
    ];
    const seen = new Map();
    let length = 0;
    for (const [weight, text] of fields) {
      for (const word of splitWords(text)) {
        const key = stem(word);
        seen.set(key, (seen.get(key) ?? 0) + weight);
        length += 1;
      }
    }
    lengths.push(length);
    for (const [word, weight] of seen) {
      if (!postings.has(word)) postings.set(word, []);
      postings.get(word).push([at, weight]);
    }
  });
  return { postings, lengths, average: lengths.reduce((sum, length) => sum + length, 0) / (lengths.length || 1), texts };
}

const bytes = (text) => new Int8Array(Uint8Array.from(atob(text), (char) => char.charCodeAt(0)).buffer);
const model = data.model && { ...data.model, place: new Map(data.model.terms.map((term, at) => [term, at])), vectors: bytes(data.model.vectors), chunks: bytes(data.model.chunks) };

function meaning(terms) {
  if (!model) return null;
  const size = model.size;
  const question = new Float32Array(size);
  for (const term of new Set(terms)) {
    const at = model.place.get(term);
    if (at === undefined) continue;
    for (let i = 0; i < size; i += 1) question[i] += model.idf[at] * model.scale[at] * model.vectors[at * size + i];
  }
  const near = new Float32Array(data.chunks.length);
  for (let at = 0; at < near.length; at += 1) for (let i = 0; i < size; i += 1) near[at] += question[i] * model.chunks[at * size + i];
  const sorted = [...near].sort((a, b) => b - a);
  const [top, floor] = [sorted[0], sorted[sorted.length >> 1]];
  return top > floor ? near.map((value) => Math.max(0, (value - floor) / (top - floor))) : null;
}

function searchHere(question) {
  index ??= buildIndex();
  const all = [...new Set(splitWords(question))];
  const useful = all.filter((word) => !stop.has(word) && (word.length > 1 || /\d/.test(word)));
  const terms = (useful.length ? useful : all).map(stem);
  const scores = new Map();
  for (const term of new Set(terms)) {
    const found = index.postings.get(term) ?? [];
    const idf = Math.log((data.chunks.length - found.length + 0.5) / (found.length + 0.5) + 1);
    for (const [at, weight] of found) scores.set(at, (scores.get(at) ?? 0) + (idf * weight * 2.2) / (weight + 1.2 * (0.25 + (0.75 * index.lengths[at]) / index.average)));
  }
  const best = Math.max(...scores.values(), 1e-9);
  for (const [at, score] of scores) scores.set(at, score / best);
  meaning(terms)?.forEach((value, at) => value > 0.3 && scores.set(at, (scores.get(at) ?? 0) + value));
  const names = (question.match(/[A-Za-z_$][\w$]*(?:\.[\w$]+)*/g) ?? []).filter((name) => /[._]|[a-z][A-Z]/.test(name) || question.trim() === name).map((name) => name.toLowerCase());
  data.chunks.forEach(([, symbol], at) => {
    const about = symbols.get(symbol);
    if (about && names.some((name) => about.name.toLowerCase() === name || `.${about.qualname.toLowerCase()}`.endsWith(`.${name}`))) scores.set(at, (scores.get(at) ?? 0) + 1);
  });
  const aboutTests = /\btests?\b/i.test(question);
  return [...scores]
    .map(([at, score]) => {
      const [file, symbol, start_line, end_line, title] = data.chunks[at];
      const about = symbols.get(symbol);
      const penalty = (data.files[file].is_test && !aboutTests ? 0.4 : 1) * (about ? 1 : 0.6);
      return { path: data.files[file].path, start_line, end_line, title, symbol: about ?? null, score: score * penalty, text: index.texts[file].slice(start_line - 1, end_line).join("\n") };
    })
    .sort((a, b) => b.score - a.score)
    .slice(0, 12);
}

function impactHere(id) {
  const reached = new Map([[id, { steps: 0, sure: true }]]);
  const queue = [id];
  while (queue.length) {
    const at = queue.shift();
    const { steps, sure } = reached.get(at);
    if (steps >= 3) continue;
    for (const link of usedBy.get(at) ?? []) {
      if (link.edge === "import" || reached.has(link.id)) continue;
      reached.set(link.id, { steps: steps + 1, sure: sure && link.sure });
      queue.push(link.id);
    }
  }
  reached.delete(id);
  const items = [...reached].map(([other, found]) => ({ ...symbols.get(other), ...found })).sort((a, b) => a.steps - b.steps || b.sure - a.sure || b.rank - a.rank);
  const tests = items.filter((item) => item.is_test);
  const changed = { ...symbols.get(id), change: "changed" };
  return {
    changed: [changed],
    removed: [],
    affected: items.filter((item) => !item.is_test),
    tests,
    test_files: [...new Set(tests.map((item) => item.path))].sort(),
    untested: tests.length || changed.is_test ? [] : [changed],
  };
}

function fileHere(path) {
  const file = data.files[filesByPath.get(path)];
  if (!file) return null;
  const links = [];
  for (const [src, dst, kind, , line] of data.edges) {
    if (line && kind !== "import" && symbols.get(src).path === path) links.push([line, symbols.get(dst).name, dst, symbols.get(dst).qualname, symbols.get(dst).path]);
  }
  return { ...file, links };
}

globalThis.coderagOffline = {
  link: data.link,
  get(name, query) {
    const found = {
      project: () => data.project,
      search: () => searchHere(query.q),
      symbol: () => {
        const symbol = findSymbol(query.name);
        return symbol && { ...symbol, used_by: neighbors(usedBy, symbol.id), uses: neighbors(uses, symbol.id) };
      },
      file: () => fileHere(query.path),
      impact: () => impactHere(Number(query.id)),
    }[name]();
    if (!found) throw new Error("Not found");
    return found;
  },
};
