"""Static check: a button's `clicked` (and a menu action's `triggered`) signal carries a bool. PySide passes it to
any slot that can take an argument, so `btn.clicked.connect(self.run_job)` calls run_job(False) and the bool lands
in the slot's first optional parameter. This check finds every such connection in the app.

It also lists names that are used but defined nowhere (needs pyflakes; skipped without it).

    python3 sim/signal_args_check.py        exit code 1 if anything is found
"""
import ast
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "edgeburn")
BOOL_SIGNALS = {"clicked", "triggered"}


def params(fn):
    a = fn.args
    names = [x.arg for x in a.posonlyargs + a.args]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    return names, bool(a.vararg)


def check():
    bad = []
    trees = {}
    classes = {}                                   # class name → {method: (names, vararg)}
    for path in sorted(glob.glob(os.path.join(APP, "*.py"))):
        trees[path] = ast.parse(open(path, encoding="utf-8").read())
        for c in ast.walk(trees[path]):
            if isinstance(c, ast.ClassDef):
                classes.setdefault(c.name, {}).update(
                    {f.name: params(f) for f in c.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))})
    everywhere = {}
    for methods in classes.values():
        for k, v in methods.items():
            everywhere.setdefault(k, []).append(v)

    def visit(node, cls, path):
        for n in ast.iter_child_nodes(node):
            visit(n, n.name if isinstance(n, ast.ClassDef) else cls, path)
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "connect"):
                continue
            sig = n.func.value
            if not (isinstance(sig, ast.Attribute) and sig.attr in BOOL_SIGNALS) or len(n.args) != 1:
                continue
            slot = n.args[0]
            if not isinstance(slot, ast.Attribute) or slot.attr == "emit":   # lambdas choose their own arguments;
                continue                                                      # another signal's emit takes none
            own = isinstance(slot.value, ast.Name) and slot.value.id == "self"
            if own and cls and slot.attr in classes.get(cls, {}):
                cands = [classes[cls][slot.attr]]                 # self.method: the enclosing class decides
            else:
                cands = everywhere.get(slot.attr, [])             # self.canvas.fit and the like: any class
            for names, vararg in cands:
                if names or vararg:
                    bad.append((os.path.basename(path), n.lineno, sig.attr, slot.attr, names))
                    break

    for path, tree in trees.items():
        visit(tree, None, path)
    return bad


def undefined_names():
    """Names used but never defined (a NameError waiting for the one code path that reaches it), found with
    pyflakes when it is installed. theme.py is exempt: it sets its colour names at run time."""
    try:
        from pyflakes import api, reporter
    except ImportError:
        return None
    import io
    out = io.StringIO()
    rep = reporter.Reporter(out, out)
    for path in sorted(glob.glob(os.path.join(APP, "*.py"))) + [os.path.join(os.path.dirname(APP), "main.py")]:
        if os.path.basename(path) != "theme.py":
            api.checkPath(path, rep)
    return [ln for ln in out.getvalue().splitlines() if "undefined name" in ln]


def text_opens_without_encoding():
    """open() in text mode without encoding= uses the system's default: UTF-8 on Linux, the local code page on
    Windows (cp1252, cp932 …). A log line with a character that page lacks then raises — in the watchdog that was
    the line written just before the laser-off sequence. Every text open in the app must name its encoding."""
    out = []
    for path in sorted(glob.glob(os.path.join(APP, "*.py"))) + [os.path.join(os.path.dirname(APP), "main.py")]:
        tree = ast.parse(open(path, encoding="utf-8").read())
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"):
                continue
            mode = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
            mode = mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else ("r" if mode is None else "?")
            if "b" in mode or any(k.arg == "encoding" for k in n.keywords):
                continue
            out.append(f"{os.path.basename(path)}:{n.lineno}: open(…, {mode!r}) without encoding=")
        for n in ast.walk(tree):                            # pathlib: .read_text() / .write_text(…)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("read_text", "write_text") \
                    and not any(k.arg == "encoding" for k in n.keywords) \
                    and not (n.func.attr == "read_text" and n.args) and not (n.func.attr == "write_text" and len(n.args) > 1):
                out.append(f"{os.path.basename(path)}:{n.lineno}: .{n.func.attr}() without encoding=")
    return out


if __name__ == "__main__":
    bad = check()
    enc = text_opens_without_encoding()
    for ln in enc:
        print(ln)
    for f, line, sig, slot, names in bad:
        print(f"{f}:{line}: {sig} → {slot}({', '.join(names)}) receives the signal's bool as '{names[0] if names else '*args'}'")
    undef = undefined_names()
    for ln in undef or []:
        print(ln)
    n = len(bad) + len(undef or []) + len(enc)
    print(f"{len(bad)} connection(s) pass a stray bool, {len(undef or [])} undefined name(s), "
          f"{len(enc)} text file(s) opened without an encoding" if n else
          "OK: no clicked/triggered signal feeds a bool into a slot parameter; every text file names its encoding"
          + ("; no undefined names" if undef is not None else " (pyflakes not installed: undefined names not checked)"))
    sys.exit(1 if n else 0)
