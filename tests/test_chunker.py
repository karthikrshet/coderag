from app.indexer.chunker import ast_chunk, sliding_window_chunk
from app.parsers.python_parser import PythonParser


def test_ast_chunk_produces_one_chunk_per_function():
    code = """
def a():
    return 1

def b():
    return 2
"""
    result = PythonParser().parse(code)
    chunks = ast_chunk(result)
    assert len(chunks) == 2
    assert {c.symbol_name for c in chunks} == {"a", "b"}


def test_ast_chunk_class_trims_before_first_method():
    code = '''
class Service:
    """A service."""
    def method(self):
        return 1
'''
    result = PythonParser().parse(code)
    chunks = ast_chunk(result)
    class_chunk = next(c for c in chunks if c.chunk_type == "class")
    method_chunk = next(c for c in chunks if c.chunk_type == "method")
    assert class_chunk.end_line < method_chunk.start_line


def test_sliding_window_respects_overlap():
    source = "\n".join(f"line {i}" for i in range(150))
    chunks = sliding_window_chunk(source, window_lines=60, overlap=10)
    assert len(chunks) >= 3
    # second chunk should start before first chunk's end (overlap)
    assert chunks[1].start_line < chunks[0].end_line


def test_sliding_window_covers_full_file():
    source = "\n".join(f"line {i}" for i in range(25))
    chunks = sliding_window_chunk(source, window_lines=60, overlap=10)
    assert len(chunks) == 1
    assert chunks[0].end_line == 25
