/* Rune's Python runs here, off the page's main thread: the page stays
   responsive while a slow plan grinds, and Stop can kill a run outright
   (worker.terminate()). Every number the page shows is measured in Python. */
importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");

const RUNE_FILES = [
  "__init__.py", "lexer.py", "model.py", "parser.py", "optimizer.py", "runner.py",
  "verify.py", "api.py", "race.py", "judge.py",
];

// String.raw keeps any backslash in the Python intact.
const BRIDGE_PY = String.raw`
import ast, json
from rune.api import RuneSyntaxError
from rune.judge import UnsupportedShape, check
from rune.model import Explore
from rune.optimizer import optimize
from rune.parser import parse_program
from rune.race import race, race_kind
from rune.runner import CountedBucket, explore_with_explanation, run_program


def _fmt(r):
    if isinstance(r, list):
        return "[" + ", ".join(_fmt(x) for x in r) + "]"
    if isinstance(r, CountedBucket):
        return f"({r.key!r}: {r.count})"
    if isinstance(r, dict):
        return "{" + ", ".join(f"{k!r}: {v}" for k, v in r.items()) + "}"
    return repr(r)


def analyze(source, data_text):
    try:
        graph = parse_program(source)
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})
    kind = race_kind(source)
    optimized, exps = optimize(graph.steps)
    choices = [{"before": e.before, "after": e.after, "reason": e.reason} for e in exps]
    result = None
    data_text = (data_text or "").strip()
    if data_text:
        try:
            data = ast.literal_eval(data_text)
        except Exception as e:
            return json.dumps({"ok": True, "choices": choices, "result": None, "race_kind": kind,
                               "data_error": f"couldn't read sample data: {e}"})
        try:
            if len(optimized) == 1 and isinstance(optimized[0], Explore):
                res, exp = explore_with_explanation(optimized[0], data)
                choices.append({"before": "EXPLORE (strategy decided from the data)",
                                "after": exp.strategy, "reason": exp.reason})
                result = _fmt(res)
            else:
                result = _fmt(run_program(optimized, data))
        except Exception as e:
            result = f"runtime error: {e}"
    return json.dumps({"ok": True, "choices": choices, "result": result, "race_kind": kind})


def run_race(source, n, data_text, on_lane):
    try:
        data = ast.literal_eval(data_text) if (data_text or "").strip() else None
    except Exception as e:
        return json.dumps({"error": f"couldn't read the sample data: {e}", "lanes": []})
    try:
        report = race(source, n=n, data=data,
                      on_lane=lambda lane: on_lane(json.dumps(lane, default=str)))
    except Exception as e:
        return json.dumps({"error": str(e), "lanes": []})
    return json.dumps(report.to_dict(), default=str)


def run_check(source, code):
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return json.dumps({"error": f"your code has a syntax error on line {e.lineno}: {e.msg}"})
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    if not names:
        return json.dumps({"error": "define your solution as a function (def ...); "
                                    "the last one in the code is judged"})
    namespace = {"__name__": "solution"}
    try:
        exec(compile(tree, "<your solution>", "exec"), namespace)
        report = check(namespace[names[-1]], source)
    except (RuneSyntaxError, UnsupportedShape) as e:
        return json.dumps({"error": str(e)})
    except Exception as e:
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
    failed = not report.passed
    return json.dumps({
        "passed": report.passed, "cases": report.cases, "shape": report.shape,
        "unit": report.unit, "failing_case": report.failing_case,
        "original_size": report.original_size,
        "shrunk_size": len(report.shrunk_input) if failed else None,
        "input": repr(report.shrunk_input) if failed else None,
        "expected": repr(report.expected), "got": repr(report.got),
        "raised": report.raised, "function": names[-1], "text": str(report),
    })
`;

let py = null;

async function boot() {
  py = await loadPyodide();
  // mkdirTree roots a bare name at "/", so build the package path from the
  // working directory that writeFile and sys.path resolve against.
  const pkg = py.FS.cwd() + "/rune";
  py.FS.mkdirTree(pkg);
  await Promise.all(RUNE_FILES.map(async (f) => {
    const r = await fetch("rune/" + f);
    if (!r.ok) throw new Error("could not load rune/" + f + " (" + r.status + ")");
    py.FS.writeFile(pkg + "/" + f, await r.text());
  }));
  py.runPython("import sys; sys.path.insert(0, '.')");
  py.runPython(BRIDGE_PY);
}

const booting = boot();

self.onmessage = async (e) => {
  const { id, type } = e.data;
  try {
    await booting;
    if (type === "boot") { postMessage({ id, type: "ready" }); return; }
    py.globals.set("SRC", e.data.src || "");
    let out;
    if (type === "analyze") {
      py.globals.set("DATA", e.data.data || "");
      out = py.runPython("analyze(SRC, DATA)");
    } else if (type === "race") {
      py.globals.set("DATA", e.data.data || "");
      py.globals.set("N", e.data.n == null ? null : e.data.n);
      py.globals.set("ON_LANE", (lane) => postMessage({ id, type: "lane", lane }));
      out = py.runPython("run_race(SRC, N, DATA, ON_LANE)");
    } else if (type === "check") {
      py.globals.set("CODE", e.data.code || "");
      out = py.runPython("run_check(SRC, CODE)");
    } else {
      throw new Error("unknown request: " + type);
    }
    postMessage({ id, type: "result", payload: JSON.parse(out) });
  } catch (err) {
    // Pyodide's FS errors carry an errno, not a message.
    const message = err.message || (err.errno ? "filesystem error " + err.errno : String(err));
    postMessage({ id, type: "error", message });
  }
};
