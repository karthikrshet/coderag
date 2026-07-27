"""
Dependency graph construction -- not yet wired into the indexing
pipeline.

The raw material for this already exists: `SourceFile.symbols` (see
app/models/repository.py) stores each file's full parsed symbol list,
including each function's `calls` (function-call graph edges) and each
class's `bases` (inheritance graph edges), and each file's `imports`
(import graph edges) -- all extracted today by the tree-sitter parsers.

Building the graph is therefore an aggregation step over already-indexed
SourceFile rows, not new extraction work:

    1. Import graph: for each SourceFile, resolve each import string to
       another SourceFile in the same repository (or mark external).
    2. Call graph: for each Symbol with kind in (function, method), for
       each name in `calls`, resolve it to a Symbol defined in the same
       repository (best-effort name matching, or scope-aware resolution
       using `parent` for methods).
    3. Inheritance graph: for each class Symbol, resolve each name in
       `bases` to another class Symbol in the repository.

Output formats to support per the spec: JSON (trivial -- the resolved
edge list), and Mermaid (`graph TD` / `classDiagram` syntax generated
from the same edge list).

This is the foundation a GraphRAG retrieval mode and a multi-agent
Architecture Agent would both build on -- see README "What's
deliberately scoped out" for sequencing.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GraphEdge:
    source: str
    target: str
    edge_type: str  # "imports" | "calls" | "inherits"


@dataclass
class DependencyGraph:
    nodes: list[str]
    edges: list[GraphEdge]

    def to_mermaid(self) -> str:
        lines = ["graph TD"]
        for edge in self.edges:
            lines.append(f'    "{edge.source}" -->|{edge.edge_type}| "{edge.target}"')
        return "\n".join(lines)
