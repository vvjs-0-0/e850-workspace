"""Experimental intent classifier with unique, literal filesystem bindings.

The model chooses semantics. Python binds only unambiguous literal arguments;
it never swaps a missing source with a destination or invents text.
"""
import json
from itertools import islice
from pathlib import Path
import re
import time
import urllib.request

from accurate_file_agent import PlanRejected, path_mentions, directory_mentions

OPS = ('read', 'copy', 'move', 'append', 'write', 'find', 'mkdir', 'list', 'ask')
GRAMMAR = ('root ::= "[" op "," num "]"\n' +
           'op ::= ' + ' | '.join(json.dumps(json.dumps(op)) for op in OPS) +
           '\nnum ::= "0" | [1-9] [0-9]?')
SYSTEM = ('Choose one action for the main goal: read, copy, move, append, write, find, mkdir, list, ask. '
          'copy=사본 만들기, 원본 보존; move=이름 변경/이동; append=기존 내용 뒤에 추가; '
          'write=새 문서+내용; mkdir=새 폴더; list=폴더 항목 목록; read=파일 내용; find=이름 검색. '
          'Copy/move/append/write/find automatically verify and read the result. '
          'Respect negation. Missing names/text, delete or overwrite => ask. '
          'Return [action,sourceID]. For copy/move sourceID identifies the ORIGINAL SOURCE named in the request, '
          'even when that source does not exist; never reverse a request based on file existence. Other actions use 0.')


def bindings(prompt, context, root):
    root = Path(root).resolve()
    names = path_mentions(prompt, context)
    directories = directory_mentions(root, prompt)
    # Extensionless existing names are taken from the real directory, not a
    # list of commands or benchmark answers.
    for index, item in enumerate(root.rglob('*')):
        if index >= 10000:
            break
        if item.is_file() and item.name in prompt and item.resolve().is_relative_to(root):
            relative = item.relative_to(root).as_posix()
            if not any(n == item.name or n == relative for n in names):
                names.append(relative)
    quoted = [next(g for g in match.groups() if g is not None) for match in
              re.finditer(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`', prompt)]
    text = [q for q in quoted if q not in names and q not in directories]
    existing, absent, ambiguous = [], [], []
    for name in names:
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise PlanRejected('Path escapes the test directory')
        if path.is_dir():
            continue
        matches = [path] if path.is_file() else []
        if Path(name).parent == Path('.') and not name.startswith('./'):
            matches = [p for p in islice(root.rglob('*'), 10000) if p.name == name and p.is_file() and p.resolve().is_relative_to(root)]
        if len(matches) == 1:
            existing.append(name)
        elif matches:
            ambiguous.append(name)
        else:
            absent.append(name)
    return names, list(dict.fromkeys(existing)), list(dict.fromkeys(absent)), directories, text, ambiguous


def request_plan(prompt, endpoint, context=(), feedback=None, root=None, model_alias='tool-compare', transport=None):
    names, existing, absent, directories, text, ambiguous = bindings(prompt, context, root)
    data = {'sourceIDs': {i + 1: name for i, name in enumerate(names)}, 'files': existing, 'new_paths': absent,
            'folders': directories, 'previous_success': list(context)}
    body = prompt + '\nActual paths: ' + json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    if feedback:
        body += '\nNothing executed: ' + feedback
    payload = {'model': model_alias, 'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': body}],
               'temperature': 0, 'seed': 42, 'max_tokens': 16, 'cache_prompt': True, 'grammar': GRAMMAR,
               'chat_template_kwargs': {'enable_thinking': False}}
    start = time.monotonic()
    if transport:
        message = transport(endpoint, payload)
        usage, timings, finish = message.get('_usage', {}), message.get('_timings', {}), message.get('_finish_reason')
    else:
        req = urllib.request.Request(endpoint + '/v1/chat/completions', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=120) as response:
            result = json.load(response)
        choice = result['choices'][0]
        message, usage, timings, finish = choice['message'], result.get('usage', {}), result.get('timings', {}), choice.get('finish_reason')
    if finish == 'length':
        raise PlanRejected('Intent truncated; nothing executed')
    selection = json.loads(message.get('content') or 'null')
    if (not isinstance(selection, list) or len(selection) != 2 or selection[0] not in OPS or
            type(selection[1]) is not int or not 0 <= selection[1] <= len(names)):
        raise PlanRejected('Invalid intent')
    op, source_id = selection
    phase = {'message': {k: v for k, v in message.items() if not k.startswith('_')}, 'usage': usage,
             'timings': timings, 'elapsed_seconds': round(time.monotonic() - start, 3)}
    def ask(question):
        return {'steps': [{'op': 'ask', 'path': question, 'value': ''}]}, {'phases': [phase]}
    def one(items):
        return items[0] if len(items) == 1 else None
    if ambiguous:
        return ask('같은 이름의 파일이 여러 개야. 경로를 지정해 줘: ' + ', '.join(ambiguous))
    if op == 'ask':
        return ask('작업할 파일·폴더 이름과 쓸 내용을 구체적으로 알려줘.')
    if op in {'read', 'find', 'append', 'copy', 'move'}:
        source = one(existing)
        if not source:
            return ask('대상 파일 경로를 하나로 지정해 줘. 파일이 없거나 여러 개야.')
        value = ''
        if op in {'copy', 'move'}:
            if not source_id or names[source_id - 1] not in existing:
                return ask('지정한 원본 파일을 찾지 못했어. 복사/이동하지 않았어.')
            source = names[source_id - 1]
            value = one(absent)
            if not value:
                return ask('기존 파일과 겹치지 않는 새 파일 이름 하나를 지정해 줘.')
            dest_dirs = [d for d in directories if d != Path(source).parent.as_posix()]
            if len(dest_dirs) == 1 and Path(value).parent == Path('.'):
                value = dest_dirs[0] + '/' + value
            elif len(dest_dirs) > 1:
                return ask('복사/이동할 폴더를 하나로 지정해 줘.')
        if op == 'append':
            value = one(text)
            if value is None:
                return ask('추가할 내용을 따옴표로 지정해 줘.')
        step = {'op': op, 'path': source, 'value': value}
    elif op == 'write':
        path, value = one(absent), one(text)
        if not path or value is None or existing:
            return ask('새 파일 이름 하나와 저장할 내용을 따옴표로 지정해 줘.')
        step = {'op': 'write', 'path': path, 'value': value}
    elif op == 'mkdir':
        choices = list(dict.fromkeys(absent + text))
        if not choices:
            choices = re.findall(r'(?<![\w./-])[A-Za-z][A-Za-z0-9_.-]*(?![\w./-])', prompt)
        path = one(choices)
        if not path:
            return ask('새 폴더 이름을 따옴표로 하나 지정해 줘.')
        step = {'op': 'mkdir', 'path': path, 'value': ''}
    else:
        if len(directories) > 1 or absent:
            return ask('목록을 볼 폴더 경로를 하나로 지정해 줘.')
        step = {'op': 'list', 'path': one(directories) or '.', 'value': ''}
    return {'steps': [step]}, {'phases': [phase]}
