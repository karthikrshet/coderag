from app.parsers.javascript_parser import TypeScriptParser


def test_extracts_exported_function_with_jsdoc():
    code = """
/** Health check handler */
export function healthCheck(req, res) {
  return res.json({status: "ok"});
}
"""
    result = TypeScriptParser().parse(code)
    fn = next(s for s in result.symbols if s.name == "healthCheck")
    assert fn.docstring == "Health check handler"
    assert fn.parameters == ["req", "res"]


def test_extracts_class_with_extends_implements_and_methods():
    code = """
export class UserService extends BaseService implements IUserService {
  async getUser(id: string) {
    return this.repo.findById(id);
  }
}

interface IUserService {
  getUser(id: string): Promise<User>;
}
"""
    result = TypeScriptParser().parse(code)
    by_name = {s.name: s for s in result.symbols}
    assert "BaseService" in by_name["UserService"].bases
    assert "IUserService" in by_name["UserService"].bases
    assert by_name["getUser"].parent == "UserService"
    assert by_name["IUserService"].kind == "interface"


def test_extracts_imports():
    code = 'import { useState } from "react";\nimport express from "express";\n'
    result = TypeScriptParser().parse(code)
    assert "react" in result.imports
    assert "express" in result.imports
