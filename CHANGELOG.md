# Changelog

## 1.0.0

CodeRAG is rebuilt. It used to be a server that needed Postgres, Redis, Qdrant, Celery, Docker and an API key before it could answer anything. It is now one command that runs on your computer.

### New

- Works without a server, a database or a key. Search by meaning uses vectors learned from the project itself.
- Reads 16 programming languages instead of Python and JavaScript
- A graph of calls, inheritance and imports. The old version announced one, but did not have it.
- Citations and names in an answer are checked against the code
- `coderag impact`: what a change can break, and which tests to run. Also as a GitHub Action that comments on pull requests.
- An MCP server for Claude, Cursor and others
- A web interface that draws the project as a wall of code and marks the answers on it
- `coderag export`: a project as a website in one file
- Answers from Anthropic, OpenAI, Gemini, Groq, OpenRouter and Ollama

### Removed

- The HTTP API with its GitHub login, and the Docker setup. The routes of that API did not ask for a login, so whoever reached the server could index and read any folder on it. **If you run the old version where others can reach it, stop it.**
- Postgres, Redis, Qdrant, Celery and `sentence-transformers`
- `config.yaml` and `.env`. Settings are options of the command, and keys come from the environment.

An index of the old version cannot be used again. The first command makes a new one.
