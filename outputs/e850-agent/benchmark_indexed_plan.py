"""Host experiment: run identical file checks with short literal-ID plans."""
import argparse
import json
from pathlib import Path
import shutil
import statistics
import time
from unittest.mock import patch

import accurate_file_agent
import indexed_file_plan
import compact_native_plan
import intent_file_plan
import benchmark_file_plan as suite
import compare_tool_models as baseline
import file_plan_acceptance

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models', nargs='+', default=['qwen17'])
    parser.add_argument('--planner', choices=['indexed', 'native', 'intent'], default='indexed')
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    planner = {'indexed': indexed_file_plan, 'native': compact_native_plan, 'intent': intent_file_plan}[args.planner]
    run = ROOT / 'tool-compare' / (args.planner + '-' + time.strftime('%Y%m%d-%H%M%S'))
    run.mkdir()
    shutil.copyfile(planner.__file__, run / Path(planner.__file__).name)
    report = {'host_only': True, 'results': [], 'summary': {}}
    cases = file_plan_acceptance.cases() + file_plan_acceptance.extra_cases()
    if args.limit:
        cases = cases[:args.limit]
    for name in args.models:
        with baseline.server(ROOT / suite.MODELS[name], run / (name + '-server.log')) as (endpoint, command):
            with patch.object(accurate_file_agent, 'request_plan', planner.request_plan):
                for case in cases:
                    item = suite.run_case(endpoint, run / name / case['id'], case)
                    item.update(model=name, rejection_test=case.get('reject', False))
                    report['results'].append(item)
                    (run / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                    print(name, item['id'], 'PASS' if item['passed'] else 'FAIL', item['elapsed_pc_seconds'], flush=True)
        rows = [r for r in report['results'] if r['model'] == name]
        phases = [p for r in rows for turn in r['runs'] for plan in turn['plans'] for p in plan['response']['phases']]
        report['summary'][name] = {'passed': sum(r['passed'] for r in rows), 'total': len(rows),
            'median_pc_seconds': statistics.median(r['elapsed_pc_seconds'] for r in rows),
            'median_input_tokens': statistics.median(p['usage']['prompt_tokens'] for p in phases),
            'median_output_tokens': statistics.median(p['usage']['completion_tokens'] for p in phases)}
        (run / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report['summary'], indent=2), flush=True)
    print(run, flush=True)


if __name__ == '__main__':
    main()
