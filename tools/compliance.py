"""C6: seller.py must be stdlib-only, Python 3.9 compatible, free of unsafe constructs.

Python 3.9 itself is not installed here, so this is a static check:
  * ast.parse(feature_version=(3, 9))  (best effort per the docs: catches match, parenthesised with, etc.)
  * banned names/attributes introduced after 3.9
  * import whitelist
  * no I/O, network, subprocess, eval/exec, file access in the seller
Exit code 0 = clean.
"""
import ast
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED_IMPORTS = {"math", "re", "sys"}
# introduced after 3.9 (names or attributes); any use fails the check
BANNED_ATTRS = {"bit_count", "pairwise", "removeprefix_dummy", "aiter", "anext", "get_annotations", "StrEnum",
                "TaskGroup", "ExceptionGroup", "tomllib", "batched", "Self", "LiteralString", "TypeAlias_dummy"}
BANNED_NAMES = {"aiter", "anext", "ExceptionGroup", "BaseExceptionGroup", "EncodingWarning"}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "open", "input", "__import__", "breakpoint", "exit", "quit"}
FORBIDDEN_IMPORTS = {"os", "subprocess", "socket", "urllib", "http", "requests", "random", "time", "datetime", "pickle",
                     "ctypes", "threading", "multiprocessing", "importlib", "builtins"}


def check(path):
    problems = []
    src = open(path, encoding="utf-8").read()
    try:
        tree = ast.parse(src, filename=path, feature_version=(3, 9))
    except SyntaxError as e:
        return ["syntax (3.9): %s line %s" % (e.msg, e.lineno)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                if root not in ALLOWED_IMPORTS:
                    problems.append("import %s not allowed (line %d)" % (a.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if node.level or root not in ALLOWED_IMPORTS:
                problems.append("from-import %s not allowed (line %d)" % (node.module, node.lineno))
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
            problems.append("attribute .%s needs newer Python (line %d)" % (node.attr, node.lineno))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            problems.append("name %s needs newer Python (line %d)" % (node.id, node.lineno))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            problems.append("call %s() not allowed (line %d)" % (node.func.id, node.lineno))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "zip":
            if any(k.arg == "strict" for k in node.keywords):
                problems.append("zip(strict=) needs 3.10 (line %d)" % node.lineno)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "int":
            pass
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            # X | Y between annotations / isinstance targets is 3.10+; flag when either side is a type-ish name
            for side in (node.left, node.right):
                if isinstance(side, ast.Name) and side.id in {"int", "str", "float", "bool", "list", "dict", "tuple", "None"}:
                    problems.append("X | Y type union needs 3.10 (line %d)" % node.lineno)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append("global/nonlocal state not allowed (line %d)" % node.lineno)
    for banned in FORBIDDEN_IMPORTS:
        if ("import " + banned) in src:
            problems.append("text 'import %s' present" % banned)
    for i, line_ in enumerate(src.splitlines(), 1):
        if "match " in line_ and line_.strip().startswith("match "):
            problems.append("match statement (line %d)" % i)
        if "print(" in line_:
            problems.append("print() in seller (line %d): stdout is not ours" % i)
    return problems


def main(argv=None):
    path = os.path.join(REPO, "seller.py")
    problems = check(path)
    for p in problems:
        print("FAIL", p)
    print("compliance:", "PASS" if not problems else "FAIL (%d)" % len(problems))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
