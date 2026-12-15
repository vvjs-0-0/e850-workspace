"""Bounded file plans: model interprets intent; Python validates and executes once.

Host candidate only. No shell, no board installation, no benchmark-specific rules.
"""
import json
from pathlib import Path
import re
import urllib.request

from file_operations import FileTools, APP_TOOLS, spec

class PlanRejected(ValueError):
    pass


def path_mentions(prompt, context=()):
    quote_pattern = r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`'
    quoted = [next(group for group in match.groups() if group is not None)
              for match in re.finditer(quote_pattern, prompt)]
    unquoted = re.sub(quote_pattern, lambda match: " " * len(match.group(0)), prompt)
    files = re.findall(r'[\w./-]+\.[A-Za-z0-9]{1,12}', unquoted)
    return list(dict.fromkeys(files + [q for q in quoted if re.search(r'\.[A-Za-z0-9]{1,12}$', q)] + list(context)))


def directory_mentions(root, prompt):
    result = []
    for index, path in enumerate(Path(root).rglob("*")):
        if index >= 10000:
            break
        if path.is_dir() and path.resolve().is_relative_to(Path(root).resolve()):
            name = path.name
            if re.search(r'(?<![\w./-])' + re.escape(name) + r'(?=$|[\s"\'`]|[가-힣])', prompt):
                result.append(path.relative_to(root).as_posix())
    return list(dict.fromkeys(result))


def request_plan(prompt, endpoint, context=(), feedback=None, root=None, model_alias="tool-compare", transport=None):
    responses = []
    def post(payload):
        payload.update(model=model_alias, temperature=0, seed=42, max_tokens=384, cache_prompt=True,
                       chat_template_kwargs={"enable_thinking": False})
        if transport:
            message = transport(endpoint, payload)
            result = {"choices": [{"message": {k: v for k, v in message.items() if not k.startswith("_")},
                       "finish_reason": message.get("_finish_reason")}], "usage": message.get("_usage", {})}
        else:
            req = urllib.request.Request(endpoint + "/v1/chat/completions", json.dumps(payload).encode(),
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.load(response)
        choice = result["choices"][0]
        responses.append({"message": choice["message"], "usage": result.get("usage", {}), "timings": result.get("timings", {})})
        if choice.get("finish_reason") == "length":
            raise PlanRejected("Plan output truncated; nothing executed")
        return choice["message"]

    body = prompt + ("\n이전 실제 성공 경로: " + json.dumps(list(context), ensure_ascii=False) if context else "")
    all_tools = APP_TOOLS + [spec("write_file", "Create a NEW UTF-8 text file with content; never overwrite an existing file.", ("path", "content")),
                            spec("request_clarification", "Ask for missing or ambiguous information.", ("question",))]
    tools = json.loads(json.dumps(all_tools))
    descriptions = {
        "read_file": "파일 내용을 읽어 보여준다. 파일 위치는 자동 검색한다.",
        "copy_file": "원본을 보존하고 사본을 만든다. 복사/복제/하나 더 만들기. 사본을 검증하고 내용도 읽어 반환한다.",
        "move_file": "파일 이름 또는 위치를 변경한다. 원래 경로는 없어짐. 새 파일을 검증하고 내용도 읽어 반환한다.",
        "append_file": "기존 내용을 지우지 않고 마지막에 content 한 줄 추가. 수정 후 내용을 검증하고 읽어서 반환한다.",
        "write_file": "새 파일을 만들고 content를 저장한다. 저장 후 실제 내용을 읽어 반환한다. 기존 파일 덮어쓰기 불가.",
        "find_file": "파일 이름을 재귀 검색하고 유일한 파일이면 실제 내용도 읽어 반환한다.",
        "create_directory": "새 폴더를 만든다.", "list_directory": "지정 폴더의 파일/폴더 목록. 현재 폴더는 path='.'.",
        "request_clarification": "대상 이름/쓸 내용이 없거나 지원하지 않는 요청이면 필요한 질문을 한다."}
    # These candidates come only from the actual request/context, never a gold
    # benchmark answer. Enum constraints prevent changing renamed -> rename.
    mentions = path_mentions(prompt, context)
    existing, absent = [], []
    directories = directory_mentions(root, prompt) if root else []
    if root:
        paths = FileTools(Path(root), "application")
        for name in mentions:
            try:
                path = paths.path(name)
                matches = [path] if path.is_file() else []
                if Path(name).parent == Path(".") and not name.startswith("./"):
                    matches = []
                    for index, found in enumerate(Path(root).rglob("*")):
                        if index >= 10000:
                            break
                        if found.name == name and found.is_file() and found.resolve().is_relative_to(Path(root).resolve()):
                            matches.append(found)
                if len(matches) == 1:
                    existing.append(name)
                elif not matches and not path.exists():
                    absent.append(name)
            except ValueError:
                pass
    possible_destinations = list(absent)
    for directory in directories:
        for name in absent:
            if Path(name).parent == Path("."):
                possible_destinations.append(directory + "/" + name)
    source_parents = {Path(name).parent.as_posix() for name in existing}
    destination_directories = [name for name in directories if name not in source_parents]
    if destination_directories and existing and all(Path(name).parent == Path(".") for name in existing):
        possible_destinations = [name for name in possible_destinations if Path(name).parent.as_posix() in destination_directories]
    if feedback and existing and not possible_destinations:
        tools = [tool for tool in tools if tool["function"]["name"] != "write_file"]
    if feedback and "Unaddressed new file targets" in feedback:
        tools = [tool for tool in tools if tool["function"]["name"] not in {"read_file", "find_file", "list_directory"}]
    if feedback and "Filename was specified, not a directory" in feedback:
        tools = [tool for tool in tools if tool["function"]["name"] != "create_directory"]
    if feedback and "Requested path is a directory" in feedback:
        tools = [tool for tool in tools if tool["function"]["name"] in {"list_directory", "create_directory", "request_clarification"}]
    for tool in tools:
        fn = tool["function"]
        fn["description"] = descriptions[fn["name"]]
        if "destination" in fn["parameters"]["properties"]:
            fn["parameters"]["properties"]["destination"]["description"] = "Full destination FILE path. Combine the specified folder and new filename; never use a directory alone."
        for key in ("source", "destination", "path", "name", "content"):
            if not feedback:
                continue  # Stable tool prefix permits prompt-cache reuse.
            if key == "content":
                if key in fn["parameters"]["properties"]:
                    quoted = [next(g for g in m.groups() if g is not None) for m in re.finditer(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', prompt)]
                    literals = [value for value in quoted if value not in mentions]
                    if literals:
                        fn["parameters"]["properties"][key]["enum"] = list(dict.fromkeys(literals))
                continue
            if fn["name"] == "create_directory" and key == "path":
                quoted = [next(g for g in m.groups() if g is not None) for m in re.finditer(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', prompt)]
                candidates = list(dict.fromkeys(quoted + re.findall(r'[A-Za-z][A-Za-z0-9_.-]*', prompt)))
                if candidates:
                    fn["parameters"]["properties"][key]["enum"] = candidates
                continue
            if fn["name"] == "list_directory" and key == "path":
                fn["parameters"]["properties"][key]["enum"] = directories or ["."]
            elif key in fn["parameters"]["properties"] and mentions:
                if fn["name"] == "create_directory" or re.search(r'폴더|directory|folder', prompt, re.I):
                    if key != "destination":
                        continue
                choices = mentions
                if key == "source" or fn["name"] in {"read_file", "append_file", "find_file"}:
                    choices = existing or mentions
                if key == "destination" or fn["name"] == "write_file":
                    choices = possible_destinations or mentions
                fn["parameters"]["properties"][key]["enum"] = choices
    instruction = ("Choose ONE high-level function for the user's main goal; return one function call. "
        "Do not decompose copy into read/write. The Python functions already search unknown file locations, "
        "verify changes and read back their results. Thus copy then read = copy_file, rename then read = move_file, "
        "create then verify = write_file, find then read = find_file or read_file. "
        "Copy must preserve source; rename must remove old path. Preserve names and content verbatim. "
        "Follow negation: '복사하지 말고 내용만' means read_file. "
        "If filename or literal content is unspecified, ask. Deletion/overwrite are unsupported: ask.")
    content = body
    if root:
        content += "\n실제로 존재하는 요청 파일: " + json.dumps(existing, ensure_ascii=False)
        content += "\n아직 없는 요청 경로: " + json.dumps(absent, ensure_ascii=False)
        content += "\n요청에 나온 실제 폴더: " + json.dumps(directories, ensure_ascii=False)
        content += "\n지정 가능한 새 파일 경로: " + json.dumps(possible_destinations, ensure_ascii=False)
    if feedback:
        content += "\n실행 전 오류(아직 변경 없음): " + feedback
    message = post({"messages": [{"role": "system", "content": instruction}, {"role": "user", "content": content}],
                    "tools": tools, "tool_choice": "required", "parallel_tool_calls": False})
    calls = message.get("tool_calls") or []
    if not 1 <= len(calls) <= 6:
        raise PlanRejected("Expected 1 to 6 function calls")
    steps = []
    names = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    for call in calls:
        function = call["function"]
        name, args = function["name"], function["arguments"]
        args = json.loads(args) if isinstance(args, str) else args
        if name not in names or not isinstance(args, dict) or set(args) - set(names[name]["properties"]) or not set(names[name]["required"]) <= set(args) or any(not isinstance(v, str) for v in args.values()):
            raise PlanRejected("Invalid function arguments")
        if name in {"copy_file", "move_file"}:
            step = {"op": "copy" if name == "copy_file" else "move", "path": args["source"], "value": args["destination"]}
        elif name in {"append_file", "write_file"}:
            step = {"op": "append" if name == "append_file" else "write", "path": args["path"], "value": args["content"]}
        elif name == "request_clarification":
            step = {"op": "ask", "path": args["question"], "value": ""}
        else:
            op = {"read_file": "read", "find_file": "find", "create_directory": "mkdir", "list_directory": "list"}[name]
            step = {"op": op, "path": args.get("name", args.get("path", ".")), "value": args.get("directory", "")}
        steps.append(step)
    return {"steps": steps}, {"phases": responses}


class FilePlanAgent:
    def __init__(self, root, endpoint, model_alias="tool-compare", transport=None):
        self.root = Path(root).resolve()
        self.endpoint = endpoint
        self.model_alias, self.transport = model_alias, transport
        self.tools = FileTools(self.root, "application")
        self.context = []
        self.finished_requests = {}

    def compile(self, plan, prompt):
        """Preflight every step without writing. Dynamic unique-file resolution."""
        if not isinstance(plan, dict) or set(plan) != {"steps"} or not isinstance(plan["steps"], list):
            raise PlanRejected("Expected a steps array")
        if not 1 <= len(plan["steps"]) <= 6:
            raise PlanRejected("Plan needs 1 to 6 steps")
        virtual, compiled, resolutions, seen = {}, [], [], set()
        directory = object()

        def literal(value):
            return (value == "." or value in prompt or value in self.context
                    or (len(Path(value).parts) > 1 and ".." not in Path(value).parts
                        and all(part in prompt for part in Path(value).parts if part != ".")))

        def state(path):
            if path in virtual:
                return virtual[path]
            if path.is_dir():
                return directory
            if path.is_file():
                if path.stat().st_size > 1024 * 1024:
                    raise PlanRejected("This text-file candidate supports files up to 1 MiB")
                return path.read_bytes()
            return None

        def source(value):
            path = self.tools.path(value)
            if state(path) is directory:
                raise PlanRejected("Requested path is a directory, not a file; use list_directory for its contents")
            if (Path(value).parent != Path(".") or value.startswith("./")) and state(path) is not None:
                return path
            if Path(value).parent != Path("."):
                raise PlanRejected("Source path does not exist: " + value)
            matches = set()
            for index, candidate in enumerate(self.root.rglob("*")):
                if index >= 10000:
                    raise PlanRejected("Search limit reached; specify a directory")
                if candidate.name != value:
                    continue
                resolved = self.tools.path(candidate.relative_to(self.root).as_posix())
                if isinstance(state(resolved), bytes):
                    matches.add(resolved)
            for candidate, data in virtual.items():
                if candidate.name == value and isinstance(data, bytes):
                    matches.add(candidate)
            if len(matches) != 1:
                choices = ", ".join(sorted(p.relative_to(self.root).as_posix() for p in matches))
                raise PlanRejected(("Ambiguous filename: " if matches else "File not found: ") + value + (" [" + choices + "]" if choices else ""))
            path = matches.pop()
            resolutions.append({"name": "find_file", "arguments": {"name": value},
                                "result": {"ok": True, "matches": [path.relative_to(self.root).as_posix()]},
                                "origin": "unique_source_resolver"})
            return path

        # A read-only answer cannot silently ignore another user-named new file.
        # This is a coverage rejection, not an inferred replacement operation.
        raw_ops = {step.get("op") for step in plan["steps"] if isinstance(step, dict)}
        if raw_ops and raw_ops <= {"read", "find", "list"}:
            named = path_mentions(prompt)
            present = [name for name in named if self.tools.path(name).is_file()]
            absent = [name for name in named if not self.tools.path(name).exists()]
            if present and absent:
                raise PlanRejected("Unaddressed new file targets in the request: " + str(absent))

        for step in plan["steps"]:
            if not isinstance(step, dict) or set(step) != {"op", "path", "value"} or any(not isinstance(v, str) for v in step.values()):
                raise PlanRejected("Invalid step fields")
            op, raw_path, value = step["op"], step["path"], step["value"]
            if op in {"append", "write"}:
                quoted = [next(g for g in m.groups() if g is not None) for m in re.finditer(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', prompt)]
                exact_literals = set(text for text in quoted if text.strip() == value.strip())
                if len(exact_literals) == 1:
                    literal_value = exact_literals.pop()
                    if value != literal_value:
                        resolutions.append({"name": "bind_literal", "arguments": {"model_text": value, "request_literal": literal_value},
                                            "result": {"ok": True}, "origin": "exact_request_literal_binding"})
                    value = literal_value
            identity = (op, raw_path, value)
            if identity in seen:
                raise PlanRejected("Repeated identical operation; return each requested step once")
            seen.add(identity)
            if op == "ask":
                if len(plan["steps"]) != 1:
                    raise PlanRejected("Clarification cannot be mixed with writes")
                return [], [], raw_path
            if op not in {"copy", "move", "read", "append", "write", "find", "mkdir", "list"}:
                raise PlanRejected("Unknown operation")
            if not raw_path or not literal(raw_path):
                raise PlanRejected("Path must be copied literally from the request or prior successful paths: " + raw_path)
            if op in {"copy", "move"} and (not value or not literal(value)):
                raise PlanRejected("Destination must be copied literally from the request: " + value)
            if op in {"append", "write"} and value.removesuffix("\n") not in prompt:
                raise PlanRejected("Written content must occur literally in the request")
            if op not in {"copy", "move", "append", "write", "find"} and value:
                raise PlanRejected("Unused value must be empty")
            path = source(raw_path) if op in {"copy", "move", "read", "find"} else self.tools.path(raw_path)
            relative = path.relative_to(self.root).as_posix()
            if op in {"copy", "move"}:
                data = state(path)
                if not isinstance(data, bytes):
                    raise PlanRejected("Source must be a file")
                target = self.tools.path(value)
                named_directories = directory_mentions(self.root, prompt)
                source_parent = path.parent.relative_to(self.root).as_posix()
                if named_directories and source_parent not in named_directories and target.parent == self.root and not value.startswith("./"):
                    raise PlanRejected("User named a destination directory; include it in the destination file path: " + str(named_directories))
                if state(target) is not None:
                    raise PlanRejected("Destination already exists; no overwrite: " + value)
                if state(target.parent) is not directory:
                    raise PlanRejected("Destination directory does not exist: " + value)
                virtual[target] = data
                if op == "move":
                    virtual[path] = None
                compiled.append(("copy_file" if op == "copy" else "move_file", {"source": relative, "destination": value}))
            elif op == "read":
                if not isinstance(state(path), bytes):
                    raise PlanRejected("Read target is not a file")
                compiled.append(("read_file", {"path": relative}))
            elif op in {"append", "write"}:
                data = state(path)
                if data is directory or state(path.parent) is not directory:
                    raise PlanRejected("Invalid append path")
                if op == "write" and data is not None:
                    raise PlanRejected("New-file write cannot overwrite an existing file")
                virtual[path] = (data or b"") + (value + ("" if value.endswith("\n") else "\n")).encode("utf-8")
                compiled.append(("append_file" if op == "append" else "write_file", {"path": relative, "content": value}))
            elif op == "mkdir":
                if raw_path in path_mentions(prompt) and not re.search(r'폴더|디렉터리|directory|folder', prompt, re.I):
                    raise PlanRejected("Filename was specified, not a directory; preserve the file target type")
                if state(path) is not None or state(path.parent) is not directory:
                    raise PlanRejected("Directory already exists or parent missing")
                virtual[path] = directory
                compiled.append(("create_directory", {"path": relative}))
            elif op == "list":
                named_directories = directory_mentions(self.root, prompt)
                if named_directories and relative not in named_directories:
                    raise PlanRejected("List the directory explicitly named by the user: " + str(named_directories))
                if relative == "." and path_mentions(prompt) and not named_directories:
                    raise PlanRejected("A filename was specified; listing the current directory does not read that file")
                if state(path) is not directory:
                    raise PlanRejected("List target is not a directory")
                compiled.append(("list_directory", {"path": relative}))
            else:
                if value and not literal(value):
                    raise PlanRejected("Search directory must be a literal path")
                compiled.append(("find_file", {"name": Path(raw_path).name, "directory": value or "."}))
        return compiled, resolutions, None

    def run(self, prompt, request_id=None):
        if request_id and request_id in self.finished_requests:
            return self.finished_requests[request_id]
        result = {"prompt": prompt, "plans": [], "events": [], "ok": False}
        # This candidate has no overwrite operation. Never reinterpret that
        # unsupported request as append after a failed new-file write.
        operation_text = re.sub(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', ' ', prompt)
        for name in path_mentions(prompt):
            operation_text = operation_text.replace(name, " ")
        overwrite = re.search(r'덮어\s*(?:쓰|써)(?!지)|\boverwrite\b', operation_text, re.I)
        denied_english = re.search(r"(?:do not|don't|never)\s+overwrite", operation_text, re.I)
        if overwrite and not denied_english:
            result["question"] = "기존 파일 전체를 덮어쓰는 기능은 아직 지원하지 않아. 새 파일 이름을 지정해 줘."
            result["rejection_origin"] = "unsupported_operation_guard"
            return result
        if re.search(r'삭제\s*(?:해|하(?!지)|부탁|바랍)', operation_text):
            result["question"] = "이 파일 도우미는 삭제 기능을 지원하지 않아. 파일은 변경하지 않았어."
            result["rejection_origin"] = "unsupported_operation_guard"
            return result
        feedback = None
        for attempt in range(2):
            try:
                plan, response = request_plan(prompt, self.endpoint, self.context, feedback, root=self.root,
                                             model_alias=self.model_alias, transport=self.transport)
                result["plans"].append({"plan": plan, "response": response})
                compiled, resolutions, question = self.compile(plan, prompt)
                if question:
                    result["question"] = question
                    return result
                break
            except (ValueError, OSError) as error:
                feedback = str(error)
                result["validation_error"] = feedback
                factual = ("Ambiguous filename:", "File not found:", "Source path does not exist:",
                           "Destination already exists;", "Destination directory does not exist:",
                           "Path escapes", "Only relative fixture paths", "Search limit reached")
                if isinstance(error, OSError) or feedback.startswith(factual):
                    result["question"] = feedback
                    result["rejection_origin"] = "filesystem_preflight"
                    return result
        else:
            result["question"] = feedback
            return result
        result["events"].extend(resolutions)
        completed_paths = []
        for name, arguments in compiled:
            expected = None
            if name in {"copy_file", "move_file"}:
                original = self.tools.path(arguments["source"]).read_bytes()
                expected = original
            elif name in {"append_file", "write_file"}:
                path = self.tools.path(arguments["path"])
                old = path.read_bytes() if path.is_file() else b""
                text = arguments["content"]
                expected = old + (text + ("" if text.endswith("\n") else "\n")).encode("utf-8")
            if name == "write_file":
                try:
                    with self.tools.path(arguments["path"]).open("xb") as target:
                        target.write(expected)
                    output = {"ok": True, "path": arguments["path"]}
                except OSError as error:
                    output = {"ok": False, "error": str(error)}
            else:
                output = self.tools.execute(name, arguments)
            result["events"].append({"name": name, "arguments": arguments, "result": output, "origin": "validated_plan"})
            if not output.get("ok"):
                result["error"] = output
                return result
            path = arguments.get("destination", arguments.get("path"))
            if expected is not None:
                actual = self.tools.path(path).read_bytes()
                preserved = (name != "copy_file" or self.tools.path(arguments["source"]).read_bytes() == original)
                removed = name != "move_file" or not self.tools.path(arguments["source"]).exists()
                if actual != expected or not preserved or not removed:
                    result["error"] = "Post-execution file verification failed"
                    return result
                verified = self.tools.execute("read_file", {"path": path})
                result["events"].append({"name": "read_file", "arguments": {"path": path},
                                         "result": verified, "origin": "post_write_verification"})
            elif name == "find_file" and len(output.get("matches", [])) == 1:
                path = output["matches"][0]
                verified = self.tools.execute("read_file", {"path": path})
                result["events"].append({"name": "read_file", "arguments": {"path": path},
                                         "result": verified, "origin": "unique_find_readback"})
            if path and path not in completed_paths:
                completed_paths.append(path)
        result["ok"] = True
        result.pop("validation_error", None)
        self.context = completed_paths[-4:]
        if request_id:
            self.finished_requests[request_id] = result
        return result
