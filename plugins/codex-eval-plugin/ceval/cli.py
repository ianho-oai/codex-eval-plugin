from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import __version__
from .core import DATA, EvalError, digest, load_suite, now, read_json, require, tree, write_json
from .discovery import history, repo_evidence, snapshot, discovery_report
from .report import report, serve
from .runner import clean_env, execute, preflight, execution_summary, run, schedule, validate_graders
from .catalog import examples, portfolio
from .progress import progress
from .reflection import reflect, clear_review_pause
from .copilot_auth import selected_account
from .experiments import create_experiment, list_experiments, show_experiment, add_task_set, add_run


def load_local_keys():
    """Read API keys from the invoking directory without executing shell code."""
    path = Path.cwd() / '.env.local'
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text().splitlines(), 1):
        match = re.match(r'^\s*(?:export\s+)?(OPENAI_API_KEY|ANTHROPIC_API_KEY|COPILOT_GITHUB_TOKEN)\s*=\s*(.*)$', line)
        if not match or match[1] in os.environ:
            continue
        try:
            values = shlex.split(match[2], comments=True)
        except ValueError:
            raise EvalError(f'Invalid API key assignment in .env.local line {number}') from None
        require(len(values) <= 1, f'Invalid API key assignment in .env.local line {number}')
        if values:
            os.environ[match[1]] = values[0]


def initialize(destination, mode, image, purpose='customer'):
    dest = Path(destination).resolve()
    require(not dest.exists(), 'Destination exists; choose a new evaluation directory')
    dest.mkdir(parents=True)
    shutil.copytree(DATA / 'examples', dest / 'tasks')
    # Starter fixtures demonstrate the harness; none meet the new Hard contract.
    for task_path in (dest / 'tasks').glob('*/task.json'):
        task = read_json(task_path)
        task['difficulty'] = 'basic'
        write_json(task_path, task)
    shutil.copy2(DATA / 'rates.json', dest / 'rates.json')
    catalog = read_json(DATA / 'models.json')
    s = {'schema_version': 3, 'purpose': purpose, 'workflows': [], 'name': dest.name, 'tasks': ['tasks/'+p.name for p in sorted((dest/'tasks').iterdir()) if p.is_dir()],
         'matrix': [{'provider': m['provider'], 'model': m['id'], 'efforts': m['efforts']} for m in catalog['models'] if m.get('default')],
         'repeats': 1, 'seed': 42, 'pricing': 'rates.json',
         'limits': {'agent_seconds': None, 'grader_seconds': None, 'spend_stop_usd': None, 'claude_max_turns': 50},
         'execution': {'mode': mode, 'image': image or '', 'codex_bin': 'codex', 'claude_bin': 'claude',
                       'codex_version': '0.153.4', 'claude_version': '2.1.251', 'cpus': 2, 'memory_mb': 4096}}
    write_json(dest / 'suite.json', s)
    write_json(dest / 'discovery.json', {'schema_version': 1, 'state': 'awaiting_customer_discovery',
               'source_choices': [], 'history_consents': [], 'repository_scopes': [], 'workflows': [],
               'assumptions': ['Included tasks are original harness examples; replace with approved customer tasks.'],
               'portfolio_approved': False})
    (dest / '.gitignore').write_text('*\n')
    return {'suite': str(dest/'suite.json'), 'next': 'Complete discovery and replace examples with self-contained tasks using existing local test runners. Pin CLI versions, then validate --check-graders, plan, and approve.' if mode == 'local' else 'Complete discovery and replace examples. Pin the explicitly requested Docker image and CLI versions, then validate --check-graders, plan, and approve.'}


def models(provider, refresh):
    if not refresh:
        catalog = read_json(DATA / 'models.json')
        if provider:
            catalog['models'] = [m for m in catalog['models'] if m['provider'] == provider]
        return catalog
    require(provider != 'copilot', 'Copilot has no integrated account model-list endpoint. Check /model in Copilot CLI; then run a bounded native smoke test. Catalog membership is not access proof.')
    require(provider in ('codex', 'claude'), '--refresh requires --provider')
    key_name = 'OPENAI_API_KEY' if provider == 'codex' else 'ANTHROPIC_API_KEY'
    require(bool(os.environ.get(key_name)), f'{key_name} is missing; set it securely in the invoking terminal')
    endpoint = 'https://api.openai.com/v1/models' if provider == 'codex' else 'https://api.anthropic.com/v1/models?limit=1000'
    headers = {'Authorization': 'Bearer '+os.environ[key_name]} if provider == 'codex' else {'x-api-key': os.environ[key_name], 'anthropic-version': '2023-06-01'}
    found = []
    try:
        while endpoint:
            with urllib.request.urlopen(urllib.request.Request(endpoint, headers=headers), timeout=30) as r:
                payload = json.load(r)
            found.extend(x['id'] for x in payload.get('data', []))
            # Anthropic model listing paginates; OpenAI's /models does not.
            if provider == 'claude' and payload.get('has_more'):
                from urllib.parse import quote
                endpoint = 'https://api.anthropic.com/v1/models?limit=1000&after_id='+quote(payload['last_id'], safe='')
            else:
                endpoint = None
    except urllib.error.HTTPError as e:
        raise EvalError(f'Model listing rejected: HTTP {e.code}; no auth or endpoint fallback attempted') from e
    except (OSError, ValueError) as e:
        raise EvalError('Model listing unavailable: '+type(e).__name__) from e
    return {'provider': provider, 'checked_at': now(), 'models': sorted(found),
            'note': 'Account-visible IDs, not proof of Codex/Claude Code support. Review exact IDs and published pricing before editing a suite.'}


def doctor(suite, check_model_access=False):
    result = preflight(suite)
    if check_model_access:
        for provider in sorted({lane['provider'] for lane in suite['matrix']}):
            probe = result[provider]
            if provider == 'copilot':
                probe.update(account_check_note='Copilot account listing is not integrated; access remains unverified until a bounded native execution succeeds.',
                             model_listing_supported=False)
                continue
            try:
                listing = models(provider, True)
            except EvalError as error:
                probe.update(ok=False, model_listing_error=str(error))
                continue
            probe['account_models_checked_at'] = listing['checked_at']
            for model, check in probe['models'].items():
                check['account_access'] = 'listed' if model in listing['models'] else 'not_listed'
                if check['account_access'] == 'not_listed':
                    probe['ok'] = False
                    check['access_diagnostic'] = 'Exact model ID is absent from the account listing. Verify an alias or access before running, or approve another selection.'
            probe['account_check_note'] = 'Listing is not an inference probe and does not verify every native effort level.'
    return result


def export_plugin(output):
    root = Path(__file__).resolve().parent.parent
    require((root / '.codex-plugin' / 'plugin.json').exists(), 'Export from the source plugin or extracted plugin ZIP')
    all_files = tree(root)
    files = [p for p in all_files if Path(p).parts[0] in {'.codex-plugin', 'bin', 'ceval', 'skills'} or p in {'pyproject.toml', 'README.md', 'LICENSE', 'Dockerfile'}]
    require(len([p for p in files if p.endswith('/SKILL.md')]) == 1, 'Plugin must contain exactly one skill')
    out = Path(output).resolve()
    require(not out.is_relative_to(root), 'Export outside the plugin source directory')
    out.mkdir(parents=True, exist_ok=True)
    target = out / f'codex-eval-plugin-{__version__}.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(files):
            info = zipfile.ZipInfo('codex-eval-plugin/'+rel, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if rel == 'bin/codex-eval' else 0o100644) << 16
            z.writestr(info, (root / rel).read_bytes())
    checksum = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix('.zip.sha256').write_text(checksum+'  '+target.name+'\n')
    return {'zip': str(target), 'sha256': checksum, 'files': len(files)}


def self_check():
    for p in DATA.rglob('*.json'):
        read_json(p)
    root = Path(__file__).resolve().parent.parent
    manifest = read_json(root / '.codex-plugin' / 'plugin.json') if (root / '.codex-plugin').exists() else None
    if manifest:
        require(manifest['version'] == __version__, 'Version mismatch')
        require(len(list((root / 'skills').rglob('SKILL.md'))) == 1, 'Exactly one skill required')
        require((root / 'skills/evaluate/WORKFLOW.md').is_file(), 'Missing shared evaluation workflow')
        require(manifest['repository'] == 'https://github.com/ianho-oai/codex-eval-plugin', 'Repository metadata mismatch')
    for name in ('index.html', 'app.js', 'medians.js', 'style.css'):
        require((DATA / 'web' / name).is_file(), 'Missing dashboard asset')
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)/'example'
        initialize(p, 'local', None, purpose='smoke')
        _, s, tasks, _, seal = load_suite(p/'suite.json')
    return {'version': __version__, 'task_examples': len(tasks), 'scheduled_example_cells': len(schedule(s, tasks)),
            'status': 'passed', 'note': 'Structure validation only. Run validate --check-graders and unit/integration tests for behavior.'}


def cli_pin(provider, binary=None):
    exe = shutil.which(binary or provider)
    require(bool(exe), f'{provider} CLI is not installed or executable; pass --binary with its path')
    exe = str(Path(exe).absolute())
    v = execute([exe, '--version'], None, clean_env(), 30)
    match = re.search(r'\b\d+\.\d+\.\d+\b', v['stdout'])
    require(v['exit_code'] == 0 and match is not None, 'Cannot resolve native CLI version; verify the executable path')
    return exe, match.group()


def smoke(provider, output, model=None, binary=None, repeats=1, effort=None, copilot_account=None,
          copilot_max_ai_credits=None):
    """One-command live check using only the bundled original, trusted slug task."""
    destination = Path(output).resolve()
    require(not destination.exists(), 'Smoke output exists; choose a new directory to preserve the earlier run')
    key = {'codex': 'OPENAI_API_KEY', 'claude': 'ANTHROPIC_API_KEY', 'copilot': 'COPILOT_GITHUB_TOKEN'}[provider]
    require(provider == 'copilot' or (copilot_account is None and copilot_max_ai_credits is None),
            'Copilot authentication and credit options require --provider copilot')
    if provider == 'copilot' and copilot_account:
        selected_account(copilot_account)
    else:
        require(bool(os.environ.get(key)), f'{key} is missing. Set it securely in this terminal or ignored .env.local.'
                + (' Or use --copilot-account LOGIN after copilot login --web-flow.' if provider == 'copilot' else ''))
    exe, version = cli_pin(provider, binary)
    selected_model = model or {'codex': 'gpt-5.6-luna', 'claude': 'claude-sonnet-5', 'copilot': 'gpt-5.4'}[provider]
    capabilities = next((m for m in read_json(DATA/'models.json')['models']
                         if m['provider'] == provider and m['id'] == selected_model), None)
    chosen_effort = effort or (capabilities['default_effort'] if capabilities else 'medium')
    if capabilities:
        require(chosen_effort in capabilities['efforts'], 'Unsupported effort for the selected model; check models --provider '+provider)
    initialize(destination/'suite', 'local', None, purpose='smoke')
    path = destination/'suite/suite.json'
    s = read_json(path)
    s.update(tasks=['tasks/slug-normalization'], repeats=repeats,
             matrix=[{'provider':provider, 'model':selected_model, 'efforts':[chosen_effort]}])
    s['execution'][provider+'_bin'] = exe
    s['execution'][provider+'_version'] = version
    if provider == 'copilot':
        s['limits']['copilot_max_ai_credits'] = copilot_max_ai_credits
        if copilot_account:
            s['execution']['copilot_account'] = copilot_account
    write_json(path,s)
    checks = validate_graders(path)
    seal=load_suite(path)[4]
    write_json(path.parent/'approval.json', {'seal':seal,'approved_at':now(),
               'approved_by':'Explicit CLI smoke command for bundled trusted fixture',
               'validation_digest':digest(read_json(path.parent/'validation.json'))})
    result=run(path,destination/'run')
    report(destination/'run')
    rows=read_json(destination/'run/results.json')['rows']
    return {'output':str(destination/'run'), 'state':result['state'], 'stop_reason':result.get('stop_reason'),
            'rows':[{k:r.get(k) for k in ('task_id','model','completion','status','latency_seconds','input_tokens','output_tokens','cost_usd','cost_source','copilot_ai_credits','copilot_usage_value_usd')} for r in rows],
            'note':'Live trusted-local development smoke test, not a hermetic benchmark. Dashboard: codex-eval dashboard '+str(destination/'run')}


def demo(output):
    """Deterministic synthetic data for dashboard QA only, never a benchmark result."""
    import random
    rng = random.Random(31)
    out = Path(output)
    require(not out.exists(), 'Demo destination exists')
    rows = []
    for task, difficulty in [('facet-filter', 'medium'), ('async-search', 'hard'), ('slug-normalization', 'easy')]:
        for provider, model in [('codex', 'gpt-5.6-sol'), ('claude', 'claude-sonnet-5')]:
            for repeat in range(1, 4):
                completed = rng.random() > .25
                r = {'cell_id': str(len(rows)), 'task_id': task, 'difficulty': difficulty, 'provider': provider,
                     'model': model, 'effort': 'medium', 'repeat': repeat, 'completion': int(completed),
                     'status': 'passed' if completed else 'failed', 'valid': True, 'simulation': True,
                     'execution_mode': 'synthetic', 'latency_seconds': rng.uniform(20, 180),
                     'agent_seconds': rng.uniform(15, 120), 'grader_seconds': 0.1,
                     'cost_usd': rng.uniform(.05, 1), 'cost_source': 'synthetic', 'input_tokens': rng.randrange(2000, 30000),
                     'output_tokens': rng.randrange(300, 9000), 'cache_read_tokens': rng.randrange(100, 2000),
                     'cache_write_tokens': None, 'reasoning_tokens': None, 'turns': 1 if provider == 'codex' else rng.randrange(2, 20),
                     'turn_unit': 'codex_conversation_turn' if provider == 'codex' else 'claude_native_turn', 'tool_calls': rng.randrange(1, 20)}
                rows.append(r)
    rows[-1].update(cost_usd=None, status='provider_error', valid=False, completion=0)
    write_json(out/'run.json', {'schema_version': 1, 'simulation': True, 'created_at': now(), 'state': 'complete',
                               'suite': {'name': 'DEMO — synthetic data'}, 'schedule': [{'cell_id': r['cell_id']} for r in rows]})
    write_json(out/'results.json', {'schema_version': 1, 'rows': rows})
    return {'output': str(out.resolve()), 'simulation': True, 'rows': len(rows)}


def configure(suite, selected_models=None, task_ids=None, repeats=None, all_models=False, all_tasks=False, all_efforts=False, efforts=None, spend_stop_usd=None, no_spend_stop=False,
              copilot_account=None, copilot_token=False, copilot_binary=None,
              copilot_max_ai_credits=None, copilot_no_credit_limit=False, providers=None):
    path, s, _, _, _ = load_suite(suite)
    catalog = read_json(DATA/'models.json')['models']
    require(not (providers is not None and selected_models is not None), 'Choose --provider defaults or exact --model selections')
    if providers is not None:
        require(bool(providers) and set(providers) <= {'codex', 'claude', 'copilot'}, 'Unsupported provider selection')
    if all_models or providers is not None:
        selected = set(providers) if providers is not None else {'codex', 'claude'}
        selected_models = [m['provider']+':'+m['id'] for m in catalog
                           if m['provider'] in selected and (m.get('default') or m.get('provider_default'))]
    if selected_models is not None:
        known = {(m['provider'],m['id']):m['efforts'] for m in catalog}
        if not all_models and providers is None:
            known.update({(m['provider'],m['model']):m['efforts'] for m in s['matrix']})
        matrix = []
        for value in selected_models:
            parts = value.split(':', 1)
            require(len(parts) == 2 and tuple(parts) in known, 'Unknown model selection; use provider:exact-model-id from the catalog or suite')
            provider, model = parts
            matrix.append({'provider':provider,'model':model,'efforts':known[(provider,model)]})
        s['matrix'] = matrix
    require(not (all_efforts and efforts), 'Choose --all-efforts or --effort, not both')
    if all_efforts or efforts is not None:
        supported = {(m['provider'], m['id']): m['efforts'] for m in catalog}
        for lane in s['matrix']:
            key = (lane['provider'], lane['model'])
            require(key in supported, 'Effort capabilities missing from catalog for '+':'.join(key)+'; verify and add them first')
            chosen = supported[key] if all_efforts else efforts
            require(bool(chosen) and all(e in supported[key] for e in chosen),
                    'Unsupported effort for '+':'.join(key)+'; supported: '+', '.join(supported[key]))
            lane['efforts'] = list(chosen)
    if all_tasks:
        s.pop('selection', None)
    elif task_ids is not None:
        s['selection'] = {'task_ids':task_ids}
    if repeats is not None:
        s['repeats'] = repeats
    if any(m['provider'] == 'copilot' for m in s['matrix']):
        s['execution'].setdefault('copilot_bin', 'copilot')
        s['execution'].setdefault('copilot_version', '1.0.88')
        s['limits'].setdefault('copilot_max_ai_credits', None)
        require(not (copilot_account and copilot_token), 'Choose native Copilot account or dedicated token')
        if copilot_account:
            selected_account(copilot_account)
            s['execution']['copilot_account'] = copilot_account
        elif copilot_token:
            s['execution'].pop('copilot_account', None)
        if copilot_binary:
            binary, version = cli_pin('copilot', copilot_binary)
            s['execution'].update(copilot_bin=binary, copilot_version=version)
        require(not (copilot_no_credit_limit and copilot_max_ai_credits is not None), 'Choose a Copilot credit limit or no limit')
        if copilot_no_credit_limit or copilot_max_ai_credits is not None:
            s['limits']['copilot_max_ai_credits'] = None if copilot_no_credit_limit else copilot_max_ai_credits
    else:
        require(not (copilot_account or copilot_token or copilot_binary or copilot_no_credit_limit or copilot_max_ai_credits is not None),
                'Copilot options require a selected Copilot lane')
    require(not (no_spend_stop and spend_stop_usd is not None), 'Choose a spend stop or no spend stop')
    if no_spend_stop or spend_stop_usd is not None:
        s['limits']['spend_stop_usd'] = None if no_spend_stop else spend_stop_usd
    # Validate the complete proposed suite before replacing the customer's file.
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', prefix='.configure-', dir=path.parent, delete=False) as f:
        json.dump(s, f)
        candidate = Path(f.name)
    try:
        _, _, tasks, _, seal = load_suite(candidate)
    finally:
        candidate.unlink(missing_ok=True)
    write_json(path, s)
    return {'suite':str(path), 'matrix':s['matrix'],
            'copilot_configuration': {k:s['execution'][k] for k in ('copilot_account','copilot_bin','copilot_version') if k in s['execution']} if any(m['provider'] == 'copilot' for m in s['matrix']) else None,
            'copilot_max_ai_credits':s['limits'].get('copilot_max_ai_credits'),
            'task_ids':s.get('selection', {}).get('task_ids', [t['spec']['id'] for t in tasks]),
            'spend_stop_usd':s['limits']['spend_stop_usd'], 'repeats':s['repeats'], 'scheduled_cells':len(schedule(s,tasks)), 'seal':seal,
            'next':'Run validate --check-graders, review plan, then approve before execution. Prior approvals do not authorize changed settings.'}


def parser():
    p = argparse.ArgumentParser(prog='codex-eval', description='Discover, freeze, run, grade, and compare native coding agents.')
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='command', required=True)
    a = sub.add_parser('experiment', help='Organize task sets and runs without changing their evidence')
    commands = a.add_subparsers(dest='experiment_command', required=True)
    b = commands.add_parser('create'); b.add_argument('directory'); b.add_argument('--name', required=True)
    b = commands.add_parser('list'); b.add_argument('workspace', nargs='?', default='evaluations')
    b = commands.add_parser('show'); b.add_argument('experiment')
    b = commands.add_parser('add-task-set'); b.add_argument('experiment'); b.add_argument('id'); b.add_argument('--name', required=True); b.add_argument('--suite')
    b = commands.add_parser('add-run'); b.add_argument('experiment'); b.add_argument('task_set'); b.add_argument('run_dir')
    a = sub.add_parser('init'); a.add_argument('directory'); a.add_argument('--mode', choices=['docker', 'local'], default='local', help='Execution environment (default: local; Docker only when explicitly requested)'); a.add_argument('--image')
    for name in ('plan', 'validate', 'approve', 'doctor'):
        a = sub.add_parser(name); a.add_argument('suite')
        if name == 'validate': a.add_argument('--check-graders', action='store_true')
        if name == 'approve': a.add_argument('--by', required=True)
        if name == 'doctor': a.add_argument('--check-model-access', action='store_true', help='Also check exact model IDs against authenticated provider listings; no inference calls')
    a = sub.add_parser('configure'); a.add_argument('suite'); a.add_argument('--repeats', type=int)
    a.add_argument('--provider', action='append', choices=['codex', 'claude', 'copilot'], help='Select catalog defaults only for these harnesses; repeat to compare providers. Replaces model selection; cannot combine with --model.')
    auth = a.add_mutually_exclusive_group(); auth.add_argument('--copilot-account', metavar='LOGIN'); auth.add_argument('--copilot-token', action='store_true', help='Use COPILOT_GITHUB_TOKEN; remove any native account selection')
    a.add_argument('--copilot-binary', metavar='PATH', help='Resolve and pin this installed Copilot executable and version')
    credits = a.add_mutually_exclusive_group(); credits.add_argument('--copilot-max-ai-credits', type=float); credits.add_argument('--copilot-no-credit-limit', action='store_true')
    b = a.add_mutually_exclusive_group(); b.add_argument('--spend-stop-usd', type=float); b.add_argument('--no-spend-stop', action='store_true')
    m = a.add_mutually_exclusive_group(); m.add_argument('--model', action='append'); m.add_argument('--all-models', action='store_true')
    e = a.add_mutually_exclusive_group(); e.add_argument('--all-efforts', action='store_true', help='Use every catalog-supported effort for each selected model'); e.add_argument('--effort', action='append', help='Select an effort supported by every selected model; repeat for more')
    t = a.add_mutually_exclusive_group(); t.add_argument('--task', action='append'); t.add_argument('--all-tasks', action='store_true')
    a = sub.add_parser('run'); a.add_argument('suite'); a.add_argument('--output', required=True); a.add_argument('--resume', action='store_true'); a.add_argument('--workers', type=int, default=5, help='Concurrent attempts; refill each freed slot (default: 5)'); a.add_argument('--slot-pool', help='Share the worker limit with other batches using this directory'); a.add_argument('--transient-retries', '--rate-limit-retries', dest='rate_limit_retries', type=int, default=3, help='Cumulative additional attempts per cell for rate limits or explicit capacity errors; invocation-wide ceiling (default: 3)'); a.add_argument('--retry-delay', type=float, default=30, help='Initial retry delay in seconds, doubled per retry (default: 30)')
    a.add_argument('--experiment', help='Explicit experiment chosen by the customer'); a.add_argument('--task-set', help='Task-set ID within that experiment')
    a = sub.add_parser('models'); a.add_argument('--provider', choices=['codex', 'claude', 'copilot']); a.add_argument('--refresh', action='store_true')
    sub.add_parser('benchmarks'); sub.add_parser('self-check')
    a = sub.add_parser('examples'); a.add_argument('--query', default=''); a.add_argument('--workflow'); a.add_argument('--limit', type=int, default=10); a.add_argument('--inventory', action='store_true')
    a = sub.add_parser('portfolio'); a.add_argument('discovery'); a.add_argument('--suite'); a.add_argument('--output')
    a = sub.add_parser('discovery-report'); a.add_argument('discovery'); a.add_argument('--evidence', action='append', default=[]); a.add_argument('--output', required=True)
    a = sub.add_parser('history'); a.add_argument('--source-kind', choices=['direct', 'export', 'unspecified'], default='unspecified'); a.add_argument('--provider', required=True, choices=['codex', 'claude']); a.add_argument('--root'); a.add_argument('--days', type=int, default=90, help='Session history lookback in days (default: 90, about three months)'); a.add_argument('--consent', action='store_true'); a.add_argument('--output', required=True)
    a = sub.add_parser('repo'); a.add_argument('--path'); a.add_argument('--provider', choices=['github', 'gitlab']); a.add_argument('--repo'); a.add_argument('--days', type=int, default=30); a.add_argument('--host'); a.add_argument('--output', required=True)
    a = sub.add_parser('snapshot'); a.add_argument('--repo', required=True); a.add_argument('--commit', required=True); a.add_argument('--output', required=True)
    a = sub.add_parser('report'); a.add_argument('run_dir')
    a = sub.add_parser('progress', help='Read saved run checkpoints for Codex progress views'); a.add_argument('run_dir', nargs='+')
    a = sub.add_parser('reflect', help='Review failure patterns without changing grades'); a.add_argument('run_dir', nargs='+')
    a.add_argument('--min-attempts', type=int, default=3, help='Scorable attempts per task before a failure-rate trigger (default: 3)')
    a.add_argument('--failure-rate', type=float, default=0.5, help='Per-task failure fraction triggering review (default: 0.5)')
    a.add_argument('--pause-on-review', action='store_true', help='Request graceful pause of active runs with review signals')
    a = sub.add_parser('review-clear', help='Record review and clear only a drained task-quality pause')
    a.add_argument('run_dir'); a.add_argument('--by', required=True); a.add_argument('--reason', required=True)
    a = sub.add_parser('dashboard'); a.add_argument('run_dir', nargs='*', default=['evaluations'], help='Experiment or workspace directories. Defaults to registered experiments in evaluations/, or live runs if no indexes exist'); a.add_argument('--port', type=int, default=8765); a.add_argument('--scope', action='store_true', help='Show only the supplied run(s) or directory tree; do not expand to the entire evaluation workspace')
    a = sub.add_parser('export'); a.add_argument('--output', default='dist')
    a = sub.add_parser('demo'); a.add_argument('--output', default='evaluations/demo')
    a = sub.add_parser('image-pin'); a.add_argument('suite'); a.add_argument('--image', required=True)
    a = sub.add_parser('smoke'); a.add_argument('--provider', required=True, choices=['codex','claude','copilot']); a.add_argument('--output', required=True); a.add_argument('--model'); a.add_argument('--binary'); a.add_argument('--repeats', type=int, default=1)
    a.add_argument('--effort', help='Exact model effort to probe (default: catalog default)'); a.add_argument('--copilot-account', metavar='LOGIN', help='Use this explicitly selected native github.com account instead of a token')
    a.add_argument('--copilot-max-ai-credits', type=float, help='Optional soft credit limit, minimum 30 (default: no credit limit)')
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        load_local_keys()
        c = a.command
        if c == 'init': result = initialize(a.directory, a.mode, a.image)
        elif c == 'experiment':
            if a.experiment_command == 'create': result = create_experiment(a.directory, a.name)
            elif a.experiment_command == 'list': result = {'experiments': list_experiments(a.workspace)}
            elif a.experiment_command == 'show': result = show_experiment(a.experiment)
            elif a.experiment_command == 'add-task-set': result = add_task_set(a.experiment, a.id, a.name, a.suite)
            else: result = add_run(a.experiment, a.task_set, a.run_dir)
        elif c in ('plan', 'validate', 'approve', 'doctor'):
            path, s, tasks, pricing, seal = load_suite(a.suite)
            if c == 'doctor': result = doctor(s, a.check_model_access)
            elif c == 'validate' and a.check_graders: result = {'checks': validate_graders(a.suite), 'seal': seal}
            elif c == 'approve':
                receipt = read_json(path.parent / 'validation.json')
                require(receipt.get('seal') == seal, 'Run validate --check-graders against these exact inputs first')
                require(bool(a.by.strip()), '--by must identify the approver')
                result = {'seal': seal, 'approved_by': a.by, 'approved_at': now(), 'validation_digest': digest(receipt)}
                write_json(path.parent / 'approval.json', result)
            else:
                result = {'seal': seal, 'suite': s, 'tasks': [t['spec'] for t in tasks],
                          'execution_summary': execution_summary(s), 'scheduled_cells': len(schedule(s, tasks)), 'pricing_checked_at': pricing.get('checked_at'),
                          'note': 'Review tasks, limits, CLI versions, exact model IDs, rates, and execution mode before approval. Model support and API access need doctor/live validation.'}
        elif c == 'configure': result = configure(a.suite, a.model, a.task, a.repeats, a.all_models, a.all_tasks, a.all_efforts, a.effort, a.spend_stop_usd, a.no_spend_stop,
                                                  a.copilot_account, a.copilot_token, a.copilot_binary, a.copilot_max_ai_credits, a.copilot_no_credit_limit, a.provider)
        elif c == 'run':
            from .parallel import run as queued_run
            require(bool(a.experiment) == bool(a.task_set), 'Use --experiment and --task-set together')
            if a.experiment:
                add_run(a.experiment, a.task_set, a.output, pending=True, suite=a.suite)
            result = queued_run(a.suite, a.output, a.resume, a.workers, a.slot_pool, a.rate_limit_retries, a.retry_delay)
        elif c == 'models': result = models(a.provider, a.refresh)
        elif c == 'benchmarks': result = read_json(DATA/'benchmarks.json')
        elif c == 'examples':
            require(1 <= a.limit <= 100, '--limit must be 1..100')
            result = examples(a.query, a.workflow, a.limit, a.inventory)
        elif c == 'portfolio': result = portfolio(a.discovery, a.suite, a.output)
        elif c == 'discovery-report': result = discovery_report(a.discovery, a.evidence, a.output)
        elif c == 'history': result = history(a.provider, a.root or ('~/.codex/sessions' if a.provider == 'codex' else '~/.claude/projects'), a.days, a.consent, a.output, a.source_kind)
        elif c == 'repo':
            result = repo_evidence(a.path, a.provider, a.repo, a.days, a.host)
            write_json(a.output, result)
            result = {'output': a.output, 'coverage_note': result['coverage_note']}
        elif c == 'snapshot': result = snapshot(a.repo, a.commit, a.output)
        elif c == 'report': result = report(a.run_dir)
        elif c == 'progress': result = progress(a.run_dir)
        elif c == 'reflect': result = reflect(a.run_dir, a.min_attempts, a.failure_rate, a.pause_on_review)
        elif c == 'review-clear': result = clear_review_pause(a.run_dir, a.by, a.reason)
        elif c == 'dashboard': serve(a.run_dir, a.port, scope=a.scope); return 0
        elif c == 'export': result = export_plugin(a.output)
        elif c == 'self-check': result = self_check()
        elif c == 'demo': result = demo(a.output)
        elif c == 'smoke': result = smoke(a.provider, a.output, a.model, a.binary, a.repeats, a.effort, a.copilot_account, a.copilot_max_ai_credits)
        elif c == 'image-pin':
            s = read_json(a.suite)
            r = execute(['docker', 'image', 'inspect', a.image, '--format', '{{.Id}}'], None, clean_env(), 30)
            require(r['exit_code'] == 0 and r['stdout'].strip().startswith('sha256:'), 'Image must already be built/pulled and inspectable')
            s['execution']['image'] = r['stdout'].strip()
            write_json(a.suite, s)
            result = {'image': s['execution']['image'], 'note': 'Image pin changed. Revalidate and approve before running.'}
        else: raise EvalError('Unknown command')
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
        if c == 'doctor' and any(not result[lane['provider']]['ok'] for lane in s['matrix']):
            return 1
        if c == 'smoke' and (not result['rows'] or any(r['completion'] != 1 for r in result['rows'])):
            return 1
        if c == 'run' and result.get('state') != 'complete':
            return 1
        return 0
    except (EvalError, OSError, KeyError, TypeError, ValueError) as e:
        # No raw upstream HTTP bodies or environment dumps.
        from .core import redact
        print('Error: '+redact(str(e)), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
