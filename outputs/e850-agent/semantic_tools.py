"""Model-facing intent tools. The board owns file discovery and execution."""
import json


def schema(kind, description, choices=None):
    result = {"type": kind, "description": description}
    if choices:
        result["enum"] = list(choices)
    return result


def tool(name, description, properties, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": list(required), "additionalProperties": False}}}


TOOLS = [
    tool("discover", "Find real files by category, name fragment, saved time, or order. 녹음, 벤치마크, 이름 일부, 최신순.", {
        "kind": schema("string", "recording for headset recordings; benchmark for benchmark reports; file for other files.", ("recording", "benchmark", "file")),
        "name": schema("string", "Literal filename fragment if the user supplied one."),
        "day": schema("string", "Saved day, on the board clock. Defaults to any.", ("any", "today", "yesterday")),
        "order": schema("string", "Order by saved modification time. Defaults to newest.", ("newest", "oldest")),
        "limit": schema("integer", "Number of results the user asked for, 1 to 20. Default 5."),
        "open": schema("boolean", "For benchmark reports only: true for results, success counts, scores or status; false for file locations. Other categories list matches."),
    }, ("kind", "open")),
    tool("open_item", "Read a numbered result, or show the previous actual file again.", {
        "number": schema("integer", "1-based index of a result the user selected."),
    }),
    tool("analyze_file", "Interpret or summarize a real text file, rather than display raw contents. Use the last opened file when referred to.", {
        "name": schema("string", "Verbatim workspace filename if given in the user's request."),
        "number": schema("integer", "1-based result number when the user selected one."),
    }),
    tool("workspace_action", "Run file work requested by the user: copy, rename, read named workspace files, save, append, create or list directories. No shell commands.", {}),
]

SYSTEM = (
    "You route Korean requests for a Debian board. Use at most one tool. "
    "For actual board files and actions, use a tool rather than inventing a result. "
    "Use discover for requests by category/date/order, and workspace_action for ordinary explicit file operations. "
    "For benchmark success counts, scores, or results, call discover(kind=benchmark, open=true). "
    "Use open_item for a selected result and analyze_file for interpretation. "
    "If an essential detail is missing or an action is unsupported, ask briefly. "
    "For informational questions reply directly in Korean. Give at most three short read-only examples for general Bash advice. "
    "Never claim that you ran a command or saw board state before a tool was called. Never execute shell commands. "
    "Only use supported search conditions and ask if a requested condition cannot be expressed. Keep replies brief."
)


def request(prompt, last_file, results):
    return {"model": "e850-analysis", "temperature": 0, "max_tokens": 160, "stream": False, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False}, "tools": TOOLS, "tool_choice": "auto",
            "parallel_tool_calls": False, "messages": [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps({"request": prompt, "last_opened_file": last_file,
                    "recent_results": results}, ensure_ascii=False)}]}


def selected_tool(message):
    calls = message.get("tool_calls") or []
    if not calls:
        return None
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        raise ValueError("한 가지 작업을 먼저 지정해 줘.")
    function = calls[0].get("function")
    if not isinstance(function, dict):
        raise ValueError("모델이 선택한 작업을 읽을 수 없어.")
    name = function.get("name")
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    spec = next((item["function"]["parameters"] for item in TOOLS if item["function"]["name"] == name), None)
    if spec is None or not isinstance(arguments, dict) or set(arguments) - set(spec["properties"]) or not set(spec["required"]) <= set(arguments):
        raise ValueError("모델이 지원하는 작업을 고르지 못했어.")
    for key, value in arguments.items():
        expected = spec["properties"][key]
        kind = {"string": str, "integer": int, "boolean": bool}[expected["type"]]
        if type(value) is not kind or ("enum" in expected and value not in expected["enum"]):
            raise ValueError("작업 조건을 확인해 줘.")
    return name, arguments
