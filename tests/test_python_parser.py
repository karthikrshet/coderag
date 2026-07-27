from app.parsers.python_parser import PythonParser


def test_extracts_function_with_docstring_and_params():
    code = '''
def add(a: int, b: int = 0) -> int:
    """Add two numbers."""
    return a + b
'''
    result = PythonParser().parse(code)
    assert len(result.symbols) == 1
    fn = result.symbols[0]
    assert fn.kind == "function"
    assert fn.name == "add"
    assert fn.docstring == "Add two numbers."
    assert fn.parameters == ["a", "b"]


def test_extracts_class_with_inheritance_and_methods():
    code = """
class Base:
    pass

class Child(Base, Mixin):
    def method(self):
        return helper()
"""
    result = PythonParser().parse(code)
    kinds = {s.name: s for s in result.symbols}
    assert kinds["Child"].bases == ["Base", "Mixin"]
    assert kinds["method"].parent == "Child"
    assert kinds["method"].kind == "method"


def test_extracts_method_calls_not_object_name():
    code = """
class Service:
    def run(self):
        result = self.compute(1)
        return result
"""
    result = PythonParser().parse(code)
    method = next(s for s in result.symbols if s.name == "run")
    assert "compute" in method.calls
    assert "self" not in method.calls


def test_extracts_imports():
    code = "import os\nfrom typing import List\n"
    result = PythonParser().parse(code)
    assert "os" in result.imports
    assert "typing" in result.imports


def test_decorators_captured():
    code = """
@app.get("/health")
def health():
    return {"ok": True}
"""
    result = PythonParser().parse(code)
    assert len(result.symbols[0].decorators) == 1
