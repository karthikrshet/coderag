# CodeRAG

Ask questions about a codebase, and see what a change can break. CodeRAG runs on your computer, with no server, no database and no key.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/search-dark.png">
  <img alt="A search in the web interface. Every file is drawn as a strip of code, and the functions that answer the question are marked in yellow." src="docs/search-light.png">
</picture>

Try it on any public repository. This needs [uv](https://docs.astral.sh/uv/) and git:

```sh
uvx --from git+https://github.com/karthikrshet/coderag coderag ui -p pallets/flask
```

It reads Flask in about a second and a half, and opens the page above in your browser.

## What it does

- **Search by meaning and by name.** "Where are expired sessions removed" finds the function, even when it uses other words.
- **Answers with citations that are checked.** With an AI provider, an answer cites the exact lines. CodeRAG then checks, without AI, that these lines were in the code the model read, and that every function it names exists. What does not hold is crossed out.
- **What a change can break.** It follows calls, inheritance and imports to everything that uses the code you changed, lists the tests to run, and reports removed functions that are still used.
- **Tools for Claude, Cursor and other AI apps** over MCP, so that they look at callers before they edit.
- **A website of your project in one file.** Search, code and links work in the browser, with no server behind it.

It reads Python, JavaScript, TypeScript (with JSX and TSX), Go, Rust, Java, Kotlin, Scala, C, C++, C#, Ruby, PHP, Swift, Bash and Lua. Markdown and other text files can be searched too.

## Install

```sh
uv tool install git+https://github.com/karthikrshet/coderag
```

or `pipx install git+https://github.com/karthikrshet/coderag`. It needs Python 3.11 or later.

## Use

Every command works on the current folder. `-p` chooses another folder, or a repository such as `-p gin-gonic/gin`. The first command reads the project, and later ones only read what changed.

| Command | What you get |
| --- | --- |
| `coderag ui` | the web interface |
| `coderag search "how are redirects followed"` | the functions that do it |
| `coderag ask "how does login work?"` | a written answer with checked citations |
| `coderag show Session.request` | a function, what uses it, and what it uses |
| `coderag impact` | what your uncommitted changes can break |
| `coderag impact --base main` | the same for a branch |
| `coderag impact Session.request` | the same for a function you plan to change |
| `coderag path login send_mail` | how one function reaches another |
| `coderag map` | the most used code, as a short overview |
| `coderag export site/` | the project as a website in one file |

To run only the tests that a change can affect:

```sh
pytest $(coderag impact --base main --format tests)
```

### Written answers

`ask`, and the Ask button in the web interface, need an AI provider. Set one of these keys, or run a model on your own computer with `--provider ollama`:

`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`

`--model` chooses another model. Only the pieces of code that fit the question are sent, after secrets in known formats are taken out.

### In Claude Code and Cursor

```sh
claude mcp add coderag -- uvx --from git+https://github.com/karthikrshet/coderag coderag mcp
```

For Cursor and other apps, add this to their MCP settings (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "coderag": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/karthikrshet/coderag", "coderag", "mcp", "-p", "${workspaceFolder}"]
    }
  }
}
```

The tools are `search_code`, `get_symbol`, `impact`, `project_map`, `find_path` and `read_lines`. All of them only read.

### On pull requests

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/impact-dark.png">
  <img alt="The impact of a change in the web interface. The function that changes is red, and the code and tests that use it are yellow." src="docs/impact-light.png">
</picture>

This workflow keeps one comment on each pull request with what the change can break, removed code that is still used, and the tests to run. It needs no key, and runs none of the code in the pull request.

```yaml
name: Change impact
on: pull_request
permissions:
  contents: read
  pull-requests: write
jobs:
  impact:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: karthikrshet/coderag@main
        with:
          fail-on-broken: false # true fails the check when something removed is still used
```

Pull requests from forks cannot write comments. For those, the result is in the summary of the run.

## How it works

1. [tree-sitter](https://tree-sitter.github.io/) splits each file into functions, classes, calls and imports.
2. The graph links each call to its definition. It follows imports, re-exports, base classes, the types of variables and fields, and what functions return. Where only the name fits, the link is marked "likely".
3. Search combines four signals: words (BM25), meaning, exact names, and the graph. The meaning comes from vectors that are learned from your project itself, so no model is downloaded. `coderag index --embeddings openai` (or `gemini`, `voyage`, `ollama`) uses a neural model instead.
4. Everything is in one SQLite file, `.coderag/index.db`. It is kept out of git.

## How good it is

Search was measured on five projects (requests, flask, click, express and gin) against the usual way of cutting files into pieces of 40 lines and ranking those by words. The number is how often the right function is among the first results.

| | Questions | First result | First 5 | First 10 |
| --- | ---: | ---: | ---: | ---: |
| 40-line pieces | 67 written by hand | 13% | 48% | 61% |
| **CodeRAG** | 67 written by hand | **39%** | **75%** | **81%** |
| 40-line pieces | 899 from descriptions in the code | 14% | 36% | 48% |
| **CodeRAG** | 899 from descriptions in the code | **35%** | **65%** | **73%** |

In a sample of 75 links from the same projects, read one by one, all 50 "sure" links were right, and so were 23 of the 25 "likely" ones. [eval/](eval/) has the questions, the limits of this measurement, and the command to repeat it.

Reading a project for the first time, on a machine with two cores: requests (90 files) 0.7 seconds, gin (126 files) 1.6 seconds, Django (3,612 files, 730,000 lines) 38 seconds. After one changed file in Django: 5 seconds.

## Limits

- Calls that are only decided while the program runs are not seen: names built from strings, dependency injection, events, and most methods on objects without a known type. "Can notice" is therefore not complete, and "no test found" is not proof that there is none.
- The check of an answer shows that the cited lines exist and were read. It does not prove that the sentence in front of them is right, so open the citation.
- The AI and embedding providers are tested against a stand-in that speaks their protocols, not against the paid services.

## Safety

- Nothing leaves your computer unless you use a provider. A project cannot change that: `.coderag.toml` can only list files to `ignore`.
- Files such as `.env` and private keys are never read. Secrets in known formats are taken out before code is sent or exported. This works by pattern, so it is a safety net and not a guarantee.
- The web interface only listens on your computer, and refuses requests from other websites. With `--host`, the link holds a secret.
- An exported website holds the code of the project.

## Develop

```sh
git clone https://github.com/karthikrshet/coderag && cd coderag
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

The tests need no key and no internet. `CODERAG_BROWSER=chrome uv run --with playwright pytest tests/test_page.py` also tests the web interface in Chrome.

[MIT](LICENSE)
