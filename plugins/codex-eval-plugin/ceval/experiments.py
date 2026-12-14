"""Customer-owned experiment indexes. Never modify a linked suite or run."""
from __future__ import annotations

import os
import re
import uuid
from functools import wraps
from pathlib import Path

from .core import read_json, require, write_json


def manifest_path(value):
    path = Path(value).resolve()
    return path if path.name == 'experiment.json' else path/'experiment.json'


def resolve_reference(manifest, reference):
    return (manifest.parent/reference).resolve()


def locked_update(function):
    @wraps(function)
    def update(value, *args, **kwargs):
        path = manifest_path(value)
        require(path.is_file(), f'Experiment does not exist: {path}')
        lock = path.with_suffix('.lock')
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            require(False, 'Experiment index is being updated; retry after the other command finishes. If it crashed, inspect and remove experiment.lock.')
        try:
            os.close(fd)
            return function(value, *args, **kwargs)
        finally:
            lock.unlink()
    return update


def load_experiment(value):
    path = manifest_path(value)
    data = read_json(path)
    require(isinstance(data, dict) and data.get('schema_version') == 1, 'Invalid experiment schema')
    require(isinstance(data.get('id'), str) and bool(data['id'].strip()), 'Experiment ID is required')
    require(isinstance(data.get('name'), str) and bool(data['name'].strip()), 'Experiment name is required')
    require(isinstance(data.get('task_sets'), list), 'Experiment task_sets must be a list')
    ids, runs = set(), set()
    for task_set in data['task_sets']:
        require(isinstance(task_set, dict), 'Invalid task set')
        key = task_set.get('id')
        require(isinstance(key, str) and bool(re.fullmatch(r'[a-z0-9][a-z0-9_-]*', key)), 'Use a lowercase task-set ID')
        require(key not in ids, 'Duplicate task-set ID')
        ids.add(key)
        require(isinstance(task_set.get('name'), str) and bool(task_set['name'].strip()), 'Task-set name is required')
        require(isinstance(task_set.get('runs'), list), 'Task-set runs must be a list')
        if task_set.get('suite') is not None:
            require(isinstance(task_set['suite'], str) and bool(task_set['suite']), 'Invalid suite reference')
        for reference in task_set['runs']:
            require(isinstance(reference, str) and bool(reference), 'Invalid run reference')
            run = resolve_reference(path, reference)
            require(run not in runs, 'A run can belong to only one task set within an experiment')
            runs.add(run)
    return path, data


def create_experiment(directory, name):
    path = manifest_path(directory)
    require(bool(name.strip()), 'Experiment name is required')
    require(not path.parent.exists(), 'Choose a new experiment directory')
    data = {'schema_version': 1, 'id': str(uuid.uuid4()), 'name': name.strip(), 'task_sets': []}
    path.parent.mkdir(parents=True)
    (path.parent/'.gitignore').write_text('*\n')
    write_json(path, data)
    return show_experiment(path)


def show_experiment(value):
    path, data = load_experiment(value)
    return dict(data, path=str(path), run_count=sum(len(t['runs']) for t in data['task_sets']))


def list_experiments(workspace):
    root = Path(workspace).resolve()
    if not root.exists():
        return []
    if root.name == 'experiment.json' or (root/'experiment.json').is_file():
        return [show_experiment(root)]
    require(root.is_dir(), f'Evaluation workspace does not exist: {root}')
    found = []
    for directory, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(d for d in directories if d not in {
            '.git', '.venv', 'node_modules', '__pycache__', 'attempts', 'engine-snapshots'})
        if 'run.json' in files:
            directories[:] = []
        if 'experiment.json' in files:
            found.append(show_experiment(Path(directory)))
            directories[:] = []
    ids = [e['id'] for e in found]
    require(len(ids) == len(set(ids)), 'Duplicate experiment IDs in workspace')
    return sorted(found, key=lambda e: (e['name'].casefold(), e['id']))


@locked_update
def add_task_set(value, key, name, suite=None):
    path, data = load_experiment(value)
    require(bool(re.fullmatch(r'[a-z0-9][a-z0-9_-]*', key)), 'Use a lowercase task-set ID')
    require(bool(name.strip()), 'Task-set name is required')
    require(not any(t['id'] == key for t in data['task_sets']), 'Task-set ID already exists')
    task_set = {'id': key, 'name': name.strip(), 'runs': []}
    if suite:
        suite = Path(suite).resolve()
        spec = read_json(suite)
        require(isinstance(spec, dict) and isinstance(spec.get('tasks'), list), 'Invalid suite reference')
        task_set['suite'] = os.path.relpath(suite, path.parent)
    data['task_sets'].append(task_set)
    write_json(path, data)
    return show_experiment(path)


@locked_update
def add_run(value, key, run_dir, *, pending=False, suite=None):
    path, data = load_experiment(value)
    target = next((t for t in data['task_sets'] if t['id'] == key), None)
    require(target is not None, 'Unknown task-set ID')
    root = Path(run_dir).resolve()
    require(not (root/'experiment.json').exists(), 'A run reference must not point to an experiment directory')
    if not pending:
        run = read_json(root/'run.json')
        require(isinstance(run, dict) and isinstance(run.get('suite'), dict)
                and isinstance(run.get('schedule'), list), 'Invalid run manifest')
        require(not run.get('simulation'), 'Synthetic demos cannot be added to a live experiment')
    if suite and target.get('suite'):
        require(Path(suite).resolve() == resolve_reference(path, target['suite']),
                'Run suite does not match this task set; register a separate task set for a different suite revision')
    for task_set in data['task_sets']:
        if any(resolve_reference(path, ref) == root for ref in task_set['runs']):
            require(task_set['id'] == key, 'Run already belongs to another task set')
            return show_experiment(path)
    target['runs'].append(os.path.relpath(root, path.parent))
    write_json(path, data)
    return show_experiment(path)
