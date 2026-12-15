"""Shared bounded Python file operations. No shell or model runtime dependency."""
import fnmatch
import hashlib
from pathlib import Path
import shutil

def spec(name, description, required, optional=()):
    properties = {key: {"type": "string"} for key in (*required, *optional)}
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": list(required), "additionalProperties": False}}}


APP_TOOLS = [
    spec("read_file", "Read a UTF-8 text file. Returns its actual content.", ("path",)),
    spec("copy_file", "Copy a file; keep the source unchanged.", ("source", "destination")),
    spec("move_file", "Move or rename a file; the old path disappears.", ("source", "destination")),
    spec("append_file", "Append a line to a UTF-8 file, preserving existing content. Creates it if absent.", ("path", "content")),
    spec("find_file", "Find files by filename recursively; returns their relative paths.", ("name",), ("directory",)),
    spec("create_directory", "Create a directory.", ("path",)),
    spec("list_directory", "List files and directories.", (), ("path",)),
]
# Native names and arguments follow the specialist author's functions.md.
NATIVE_TOOLS = [
    spec("cat", "Display a UTF-8 file's actual content.", ("file_name",)),
    spec("cp", "Copy a file; keep the source unchanged.", ("source", "destination")),
    spec("mv", "Move or rename a file; the old path disappears.", ("source", "destination")),
    spec("echo", "Append content as a line to file_name, preserving existing content. Creates it if absent; without file_name displays content.", ("content",), ("file_name",)),
    spec("find", "Find files recursively in path, optionally matching filename name. Returns relative paths.", (), ("path", "name")),
    spec("mkdir", "Create a directory.", ("dir_name",)),
    spec("ls", "List files and directories in the current directory.", ()),
]
NATIVE_TOOLS[-1]["function"]["parameters"]["properties"]["a"] = {"type": "boolean"}
PROFILES = {"application": APP_TOOLS, "native": NATIVE_TOOLS}


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


class FileTools:
    """Execute whitelisted Python functions within one isolated case directory."""
    def __init__(self, root, profile):
        self.root = root.resolve()
        self.profile = profile
        self.specs = {t["function"]["name"]: t["function"]["parameters"] for t in PROFILES[profile]}

    def path(self, value):
        if not isinstance(value, str) or not value or "\0" in value:
            raise ValueError("Invalid path")
        # Reject absolute paths from either operating system, including Windows drives.
        if Path(value).is_absolute() or ":" in value or value.startswith(("/", "\\")):
            raise ValueError("Only relative fixture paths are allowed")
        path = (self.root / value).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Path escapes the test directory")
        return path

    def validate(self, name, arguments):
        if not isinstance(name, str) or name not in self.specs:
            raise ValueError("Unknown function: " + str(name))
        if not isinstance(arguments, dict):
            raise ValueError("Function arguments must be an object")
        schema = self.specs[name]
        if set(arguments) - set(schema["properties"]) or not set(schema["required"]) <= set(arguments):
            raise ValueError("Unexpected or missing function arguments")
        for key, value in arguments.items():
            expected_type = schema["properties"][key]["type"]
            if expected_type == "boolean":
                if not isinstance(value, bool):
                    raise ValueError("Expected boolean argument")
            elif not isinstance(value, str) or len(value) > 4096:
                raise ValueError("Invalid function argument type or size")

    def execute(self, name, args):
        try:
            self.validate(name, args)
            if name in ("read_file", "cat"):
                path = self.path(args["path"] if name == "read_file" else args["file_name"])
                if path.stat().st_size > 16384:
                    raise ValueError("File too large")
                text = path.read_text(encoding="utf-8")
                return {"ok": True, "path": path.relative_to(self.root).as_posix(), "content": text}
            if name in ("copy_file", "cp", "move_file", "mv"):
                source, destination = self.path(args["source"]), self.path(args["destination"])
                if not source.is_file():
                    raise FileNotFoundError(args["source"])
                if source == destination:
                    raise ValueError("Source equals destination")
                if name in ("copy_file", "cp"):
                    shutil.copyfile(source, destination)
                else:
                    source.replace(destination)
                return {"ok": True, "source": args["source"], "destination": args["destination"]}
            if name in ("append_file", "echo"):
                filename = args.get("path") if name == "append_file" else args.get("file_name")
                if filename is None and name == "echo":
                    return {"ok": True, "content": args["content"]}
                path = self.path(filename)
                content = args["content"]
                with path.open("a", encoding="utf-8", newline="\n") as target:
                    target.write(content + ("" if content.endswith("\n") else "\n"))
                return {"ok": True, "path": filename, "appended_characters": len(content)}
            if name in ("find_file", "find"):
                directory = self.path(args.get("directory" if name == "find_file" else "path", "."))
                if not directory.is_dir():
                    raise NotADirectoryError("Search path is not a directory")
                pattern = args.get("name", "*")
                if "/" in pattern or "\\" in pattern:
                    raise ValueError("name must be a filename pattern")
                matches = sorted(p.relative_to(self.root).as_posix() for p in directory.rglob("*")
                                 if p.is_file() and fnmatch.fnmatch(p.name, pattern))
                return {"ok": True, "matches": matches[:40]}
            if name in ("create_directory", "mkdir"):
                path = self.path(args["path"] if name == "create_directory" else args["dir_name"])
                path.mkdir()
                return {"ok": True, "path": path.relative_to(self.root).as_posix()}
            if name in ("list_directory", "ls"):
                path = self.path(args.get("path", "."))
                return {"ok": True, "entries": sorted(p.name for p in path.iterdir())}
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as error:
            return {"ok": False, "error_type": type(error).__name__, "error": str(error).replace(str(self.root), ".")}
        return {"ok": False, "error": "Unsupported operation"}


