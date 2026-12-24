# How search was measured

```sh
uv run python eval/run.py            # fetches the five projects at fixed commits, then takes about a minute
uv run python eval/run.py --misses   # also shows the questions that failed
```

There are two sets of questions.

**Written (67).** Plain-language questions about requests, flask, click, express and gin, each with the functions that answer it, in [questions.json](questions.json). A result counts when it overlaps one of these functions. The ranking was not tuned on this set.

**Descriptions (899).** The first sentence of a function's own description is the question, and the function is the answer. The descriptions are taken out of the index first. The weights of the ranking were chosen on this set, so its numbers are a little too kind.

Both are compared with files cut into pieces of 40 lines and ranked with BM25, over the same files.

## Limits

- The same author wrote the questions and the search. The questions were written from the source code of the projects, and not by its users.
- 67 questions are few. A difference of a few percent means nothing.
- After the questions were written, one kind of definition in Express (`defineGetter(req, 'fresh', ...)`) was added to the parser, because its answers could not be found at all without it.
- Three of the five projects are in Python. Kotlin, Swift and the others are covered by tests, but not by this measurement.
- Neural embeddings and written answers were not measured.
