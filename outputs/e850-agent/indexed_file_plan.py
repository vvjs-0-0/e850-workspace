"""Experimental short planner. Model selects an operation and literal IDs only."""
import json
from pathlib import Path
import re
import time
import urllib.request

from accurate_file_agent import PlanRejected, path_mentions, directory_mentions

GRAMMAR = '''root ::= "[" ws op ws "," ws num ws "," ws num ws "]"
op ::= "\\\"R\\\"" | "\\\"C\\\"" | "\\\"M\\\"" | "\\\"A\\\"" | "\\\"W\\\"" | "\\\"F\\\"" | "\\\"D\\\"" | "\\\"L\\\"" | "\\\"Q\\\""
num ::= "0" | [1-9] [0-9]?
ws ::= [ \\t\\n]*'''

INSTRUCTION = '''Select ONE action as [operation, first ID, second ID] using the literal table.
R=read(file,0), F=find and read(file,0), C=copy(source,destination), M=rename/move(source,destination), A=append(file,text), W=create NEW file(file,text), D=make directory(path,0), L=list directory(path,0), Q=ask(0,0).
Copy preserves source; rename removes old path. Respect negation. Copy/rename/create/append already verify and read the result: do not plan another read. Use previous successful paths for "that file". Missing name/text or unsupported delete/overwrite => Q. Choose IDs, never generate filenames or content.'''


def literals(prompt, context, root):
    values = ["."]
    values += path_mentions(prompt, context)
    values += [next(g for g in m.groups() if g is not None) for m in
               re.finditer(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', prompt)]
    if root:
        values += directory_mentions(root, prompt)
        for index, item in enumerate(Path(root).rglob("*")):
            if index >= 10000:
                break
            if item.name in prompt and item.resolve().is_relative_to(Path(root).resolve()):
                values.append(item.relative_to(root).as_posix())
    values += re.findall(r'(?<![\w./-])[A-Za-z][A-Za-z0-9_.-]*(?![\w./-])', prompt)
    return list(dict.fromkeys(values))[:90]


def request_plan(prompt, endpoint, context=(), feedback=None, root=None, model_alias="tool-compare", transport=None):
    values = literals(prompt, context, root)
    table = []
    for index, value in enumerate(values, 1):
        kind = "literal"
        if root:
            path = (Path(root) / value).resolve()
            if path.is_relative_to(Path(root).resolve()):
                kind = "directory" if path.is_dir() else "file" if path.is_file() else "new/literal"
        table.append([index, value, kind])
    body = prompt + "\nIDs: " + json.dumps(table, ensure_ascii=False, separators=(",", ":"))
    if context:
        body += "\nPrevious success: " + json.dumps(list(context), ensure_ascii=False)
    if feedback:
        body += "\nPreflight error (nothing changed): " + feedback
    payload = {"model": model_alias, "messages": [{"role": "system", "content": INSTRUCTION},
               {"role": "user", "content": body}], "temperature": 0, "seed": 42,
               "max_tokens": 32, "cache_prompt": True, "grammar": GRAMMAR,
               "chat_template_kwargs": {"enable_thinking": False}}
    start = time.monotonic()
    if transport:
        message = transport(endpoint, payload)
        result = {"message": {k: v for k, v in message.items() if not k.startswith("_")},
                  "usage": message.get("_usage", {}), "timings": message.get("_timings", {})}
        finish = message.get("_finish_reason")
    else:
        req = urllib.request.Request(endpoint + "/v1/chat/completions", json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as response:
            data = json.load(response)
        choice = data["choices"][0]
        result = {"message": choice["message"], "usage": data.get("usage", {}), "timings": data.get("timings", {})}
        finish = choice.get("finish_reason")
    result["elapsed_seconds"] = round(time.monotonic() - start, 3)
    if finish == "length":
        raise PlanRejected("Short plan truncated; nothing executed")
    selected = json.loads(result["message"].get("content") or "null")
    if (not isinstance(selected, list) or len(selected) != 3 or
            selected[0] not in "R C M A W F D L Q".split() or
            any(type(n) is not int or not 0 <= n <= len(values) for n in selected[1:])):
        raise PlanRejected("Invalid literal selection")
    op, first, second = selected
    if op == "Q":
        return {"steps": [{"op": "ask", "path": "작업할 파일·폴더 이름과 쓸 내용을 더 구체적으로 알려줘.", "value": ""}]}, {"phases": [result]}
    if not first or (op in "C M A W".split() and not second):
        raise PlanRejected("Missing literal ID")
    step = {"op": {"R": "read", "F": "find", "C": "copy", "M": "move", "A": "append", "W": "write", "D": "mkdir", "L": "list"}[op],
            "path": values[first - 1], "value": values[second - 1] if second else ""}
    return {"steps": [step]}, {"phases": [result]}
