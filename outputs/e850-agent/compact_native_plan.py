"""Host-only native tool planner with literal IDs, keeping trained tool names."""
import json
from pathlib import Path
import time
import urllib.request

from accurate_file_agent import PlanRejected
from indexed_file_plan import literals

DEFINITIONS = {
    'read_file': ('읽기. Read content.', ('path',)),
    'copy_file': ('복사. Preserve source.', ('source', 'destination')),
    'move_file': ('이름 변경/이동. Remove old path.', ('source', 'destination')),
    'append_file': ('기존 내용 뒤에 추가. Append text.', ('path', 'content')),
    'write_file': ('새 파일 생성+내용 저장. Never overwrite.', ('path', 'content')),
    'find_file': ('이름으로 검색 후 읽기.', ('path',)),
    'create_directory': ('새 폴더 생성.', ('path',)),
    'list_directory': ('폴더 안 항목 목록.', ('path',)),
    'request_clarification': ('이름/내용 불명확하면 질문.', ()),
}

SYSTEM = ('Select ONE tool. Arguments are integer IDs from the literal table, NOT text. '
          'Functions search, verify and read back automatically: copy then read = copy_file. '
          'Respect negation. Rename = move_file. Preserve literal spelling/content. '
          'Use previous success for followups. Missing name/content or delete/overwrite: request_clarification.')


def request_plan(prompt, endpoint, context=(), feedback=None, root=None, model_alias='tool-compare', transport=None):
    values = literals(prompt, context, root)
    table = []
    for index, value in enumerate(values, 1):
        kind = 'literal'
        if root:
            p = (Path(root) / value).resolve()
            if p.is_relative_to(Path(root).resolve()):
                kind = 'folder' if p.is_dir() else 'file' if p.is_file() else 'new/text'
        table.append([index, value, kind])
    body = prompt + '\nLiteral IDs: ' + json.dumps(table, ensure_ascii=False, separators=(',', ':'))
    if context:
        body += '\nPrevious success: ' + json.dumps(list(context), ensure_ascii=False)
    if feedback:
        body += '\nPreflight failed; nothing changed: ' + feedback
    tools = [{'type': 'function', 'function': {'name': name, 'description': desc,
              'parameters': {'type': 'object', 'properties': {key: {'type': 'integer'} for key in keys},
                             'required': list(keys), 'additionalProperties': False}}}
             for name, (desc, keys) in DEFINITIONS.items()]
    payload = {'model': model_alias, 'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': body}],
               'tools': tools, 'tool_choice': 'required', 'parallel_tool_calls': False, 'temperature': 0,
               'seed': 42, 'max_tokens': 80, 'cache_prompt': True, 'chat_template_kwargs': {'enable_thinking': False}}
    start = time.monotonic()
    if transport:
        message = transport(endpoint, payload)
        usage, timings, finish = message.get('_usage', {}), message.get('_timings', {}), message.get('_finish_reason')
    else:
        req = urllib.request.Request(endpoint + '/v1/chat/completions', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=120) as response:
            data = json.load(response)
        choice = data['choices'][0]
        message, usage, timings, finish = choice['message'], data.get('usage', {}), data.get('timings', {}), choice.get('finish_reason')
    if finish == 'length':
        raise PlanRejected('Compact native plan truncated')
    calls = message.get('tool_calls') or []
    if len(calls) != 1:
        raise PlanRejected('Expected one compact native call')
    fn = calls[0]['function']
    name = fn['name']
    args = json.loads(fn['arguments']) if isinstance(fn['arguments'], str) else fn['arguments']
    if name not in DEFINITIONS or set(args) != set(DEFINITIONS[name][1]) or any(type(n) is not int or not 1 <= n <= len(values) for n in args.values()):
        raise PlanRejected('Invalid literal IDs')
    args = {key: values[n - 1] for key, n in args.items()}
    if name == 'request_clarification':
        step = {'op': 'ask', 'path': '파일 이름과 쓸 내용을 구체적으로 알려줘.', 'value': ''}
    elif name in {'copy_file', 'move_file'}:
        step = {'op': 'copy' if name == 'copy_file' else 'move', 'path': args['source'], 'value': args['destination']}
    else:
        op = {'read_file': 'read', 'find_file': 'find', 'append_file': 'append', 'write_file': 'write', 'create_directory': 'mkdir', 'list_directory': 'list'}[name]
        step = {'op': op, 'path': args['path'], 'value': args.get('content', '')}
    return {'steps': [step]}, {'phases': [{'message': {k: v for k, v in message.items() if not k.startswith('_')},
            'usage': usage, 'timings': timings, 'elapsed_seconds': round(time.monotonic() - start, 3)}]}
