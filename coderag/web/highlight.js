// Colors for code: comments, strings, numbers and keywords. Good enough to read, and small.

const C_LIKE = "if else for while do switch case default break continue return new this super class interface enum extends implements import package public private protected static final abstract void try catch finally throw throws true false null instanceof";
const KEYWORDS = {
  python: "and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield None True False self",
  javascript: "async await break case catch class const continue debugger default delete do else export extends finally for from function if import in instanceof let new null of return static super switch this throw true false try typeof undefined var void while yield",
  go: "break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var nil true false",
  rust: "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
  java: `${C_LIKE} var record int long double float boolean char byte short synchronized`,
  kotlin: "as break by class companion continue data do else enum false for fun if import in interface internal is null object open override package private protected public return sealed super suspend this throw true try typealias val var when while",
  scala: "abstract case catch class def do else enum extends false final finally for given if implicit import lazy match new null object override package private protected return sealed super then this throw trait true try type using val var while with yield",
  c: "auto break case char const continue default do double else enum extern float for goto if inline int long register return short signed sizeof static struct switch typedef union unsigned void volatile while NULL",
  cpp: "auto bool break case catch char class const constexpr continue default delete do double else enum explicit false float for friend if inline int long namespace new noexcept nullptr operator override private protected public return short sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void while",
  csharp: `${C_LIKE} async await base bool string int long var using namespace get set internal override readonly record sealed struct virtual where yield is as in out ref foreach`,
  ruby: "alias and begin break case class def do else elsif end ensure extend false for if in include module next nil not or private protected public raise redo require require_relative rescue retry return self super then true unless until when while yield attr_reader attr_accessor",
  php: "abstract array as break case catch class const continue default do echo else elseif extends final finally fn for foreach function if implements instanceof interface match namespace new null private protected public readonly return static switch throw trait true false try use var while",
  swift: "as associatedtype async await break case catch class continue default defer do else enum extension false fileprivate for func guard if import in init inout internal is let nil open override private protocol public return self Self some static struct super switch throw throws true try var where while",
  bash: "case do done elif else esac export fi for function if in local readonly return select set shift then unset until while",
  lua: "and break do else elseif end false for function goto if in local nil not or repeat return then true until while self",
};
KEYWORDS.typescript = `${KEYWORDS.javascript} abstract as asserts declare enum implements interface is keyof namespace never private protected public readonly satisfies type unknown any string number boolean`;
KEYWORDS.tsx = KEYWORDS.typescript;

const HASH = /#[^\n]*/;
const SLASH = /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/;
const COMMENTS = { python: HASH, ruby: HASH, bash: /(?<=^|\s)#[^\n]*/m, lua: /--\[\[[\s\S]*?(?:\]\]|$)|--[^\n]*/, php: /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|#(?!\[)[^\n]*/ };
const QUOTES = /"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?/;
const STRINGS = {
  python: /"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?/,
  rust: /"(?:\\[\s\S]|[^"\\])*"?|'(?:\\.|[^'\\\n])'/,
  go: /`[^`]*`?|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?/,
  bash: /"(?:\\[\s\S]|[^"\\])*"?|'[^']*'?/,
};
for (const name of ["javascript", "typescript", "tsx"]) STRINGS[name] = /`(?:\\[\s\S]|[^`\\])*`?|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?/;
const cache = new Map();

function rules(language) {
  if (!cache.has(language)) {
    const words = KEYWORDS[language];
    const source = `(${(COMMENTS[language] ?? SLASH).source})|(${(STRINGS[language] ?? QUOTES).source})|(\\b\\d[\\w.]*)|([A-Za-z_$][\\w$]*)`;
    cache.set(language, words && { pattern: new RegExp(source, "gm"), words: new Set(words.split(" ")) });
  }
  return cache.get(language);
}

// Lines of [kind, text]. Kinds: c comment, s string, n number, k keyword, w other word, and "" for the rest.
export function highlight(text, language) {
  const lines = [[]];
  const add = (kind, value) => {
    value.split("\n").forEach((piece, at) => {
      if (at) lines.push([]);
      if (piece) lines.at(-1).push([kind, piece]);
    });
  };
  const rule = rules(language);
  if (!rule) {
    add("", text);
    return lines;
  }
  let last = 0;
  for (const match of text.matchAll(rule.pattern)) {
    if (match.index > last) add("", text.slice(last, match.index));
    const kind = match[1] ? "c" : match[2] ? "s" : match[3] ? "n" : rule.words.has(match[0]) ? "k" : "w";
    add(kind, match[0]);
    last = match.index + match[0].length;
  }
  add("", text.slice(last));
  return lines;
}
