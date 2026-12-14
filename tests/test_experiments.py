import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'plugins/codex-eval-plugin'))
from ceval.cli import demo, initialize, main, parser
from ceval.core import EvalError, digest, read_json, write_json
from ceval.experiments import add_run, add_task_set, create_experiment, list_experiments, load_experiment
from ceval.report import dashboard_dataset, dashboard_experiments, selected_dashboard, csv_text, filtered_export_rows


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.exp = self.root/'experiment'
        create_experiment(self.exp, 'First experiment')

    def tearDown(self):
        self.temp.cleanup()

    def live_fixture(self, name):
        root = self.root/name
        demo(root)
        run = read_json(root/'run.json')
        run['simulation'] = False
        write_json(root/'run.json', run)
        rows = read_json(root/'results.json')['rows']
        for row in rows:
            row['simulation'] = False
            dest = root/'attempts'/row['cell_id']
            write_json(dest/'result.json', row)
            write_json(dest/'result.sha256.json', {'sha256': digest(row)})
        write_json(root/'results.json', {'rows': rows})
        return root

    def test_empty_experiment_and_missing_workspace_are_usable(self):
        self.assertEqual(list_experiments(self.root/'missing'), [])
        data = selected_dashboard([self.root])
        self.assertEqual(data['experiment']['name'], 'First experiment')
        self.assertEqual(data['rows'], [])
        self.assertEqual(data['summary']['scheduled'], 0)
        self.assertEqual(len(dashboard_experiments([self.exp, self.root])), 1)
        with self.assertRaises(EvalError): create_experiment(self.exp, 'Overwrite')
        with self.assertRaises(EvalError): selected_dashboard([self.root], experiment_id='unknown')

    def test_task_sets_isolate_identical_task_names_without_rewriting_evidence(self):
        one, two = self.live_fixture('one'), self.live_fixture('two')
        before = {str(p):p.read_bytes() for root in (one,two) for p in root.rglob('*.json')}
        for key, root in [('a',one),('b',two)]:
            add_task_set(self.exp, key, key.upper())
            add_run(self.exp, key, root)
        add_run(self.exp, 'a', one)  # idempotent
        with self.assertRaises(EvalError): add_run(self.exp, 'b', one)
        data = dashboard_dataset(self.exp)
        self.assertEqual(len(data['rows']), 36)
        self.assertEqual(len(data['averages']), 12)
        self.assertEqual({r['task_set_id'] for r in data['rows']}, {'a','b'})
        self.assertEqual(len({(r['task_set_id'],r['task_id']) for r in data['rows']}), 6)
        self.assertEqual(len(selected_dashboard([self.exp], task_set_id='a')['rows']), 18)
        self.assertIn('task_set_id', csv_text(data['rows']).splitlines()[0])
        self.assertEqual(before, {str(p):p.read_bytes() for root in (one,two) for p in root.rglob('*.json')})
        path, manifest = load_experiment(self.exp)
        self.assertEqual(manifest['task_sets'][0]['runs'], ['../one'])

    def test_experiment_selection_does_not_expand_to_workspace(self):
        other = self.root/'second-experiment'
        create_experiment(other, 'Second experiment')
        for exp, name in [(self.exp,'one'),(other,'two')]:
            add_task_set(exp, 'a', 'Tasks')
            add_run(exp, 'a', self.live_fixture(name))
        self.live_fixture('unregistered')
        selected = load_experiment(other)[1]['id']
        data = selected_dashboard([self.root], experiment_id=selected)
        self.assertEqual(len(data['rows']), 18)
        self.assertEqual({r['source_run'] for r in data['rows']}, {str(self.root/'two')})
        self.assertEqual(len(dashboard_dataset(self.exp)['rows']), 18)

    def test_export_filters_preserve_duplicate_task_identity_and_provider(self):
        for key in ('a', 'b'):
            add_task_set(self.exp, key, key.upper())
            add_run(self.exp, key, self.live_fixture(key))
        rows = dashboard_dataset(self.exp)['rows']
        first = rows[0]
        task = [first[k] for k in ('experiment_id', 'task_set_id', 'task_id', 'difficulty')]
        selection = {'omitTasks': [json.dumps(task)]}
        remaining = filtered_export_rows(rows, json.dumps(selection))
        self.assertLess(len(remaining), len(rows))
        self.assertTrue(any(r['task_id'] == first['task_id'] and r['task_set_id'] != first['task_set_id'] for r in remaining))
        selection['omitModels'] = [json.dumps([first['provider'], first['model']])]
        remaining = filtered_export_rows(rows, json.dumps(selection))
        self.assertTrue(remaining)
        self.assertFalse(any((r['provider'], r['model']) == (first['provider'], first['model']) for r in remaining))
        selection['omitModels'] = list({json.dumps([r['provider'], r['model']]) for r in rows})
        self.assertEqual(filtered_export_rows(rows, json.dumps(selection)), [])
        legacy = [{'task_id': 'same', 'difficulty': 'hard', 'provider': p, 'model': 'shared'} for p in ('codex', 'claude')]
        self.assertEqual(filtered_export_rows(legacy, json.dumps({'omitModels': [json.dumps(['codex', 'shared'])]})), legacy[1:])
        self.assertEqual(filtered_export_rows(legacy, json.dumps({'omitTasks': [json.dumps(['same', 'hard'])]})), [])
        self.assertEqual(filtered_export_rows(rows), rows)

    def test_export_rejects_malformed_selection_instead_of_exporting_everything(self):
        for value in ('invalid', '[]', 'null', '{"omitTask": []}', '{"omitTasks": 1}', '{"omitModels": [1]}', '{"omitTasks": ["[]"]}'):
            with self.subTest(value=value), self.assertRaises(EvalError):
                filtered_export_rows([], value)

    def test_invalid_and_pending_runs_are_visible_but_not_scored(self):
        add_task_set(self.exp, 'a', 'Tasks')
        good, bad = self.live_fixture('good'), self.live_fixture('bad')
        add_run(self.exp, 'a', good)
        add_run(self.exp, 'a', bad)
        artifact = next((bad/'attempts').glob('*/result.json'))
        artifact.write_text('{}')
        add_run(self.exp, 'a', self.root/'pending', pending=True)
        data = dashboard_dataset(self.exp)
        self.assertEqual(len(data['rows']), 18)
        self.assertEqual(data['summary']['unavailable_runs'], 2)
        self.assertEqual(data['run']['state'], 'partial')
        self.assertTrue(any('integrity' in r['diagnostic'] for r in data['unavailable_runs']))
        self.assertEqual(data['summary']['scheduled'], 18)

    def test_incomplete_manifests_cannot_hide_valid_runs(self):
        add_task_set(self.exp, 'a', 'Tasks')
        add_run(self.exp, 'a', self.live_fixture('good'))
        for key, raw in [('unnamed', {'suite': {}, 'schedule': []}),
                         ('missing', {'suite': {'name': 'Lost'}, 'schedule': [{}], 'completed_cells': 1}),
                         ('malformed', {'suite': {'name': 'Bad'}, 'schedule': [None]})]:
            root = self.root/key
            add_run(self.exp, 'a', root, pending=True)
            write_json(root/'run.json', raw)
        data = selected_dashboard([self.exp])
        self.assertEqual(data['summary']['unavailable_runs'], 3)
        self.assertEqual(data['summary']['scheduled'], 18)
        self.assertEqual(len(data['rows']), 18)

    def test_validation_and_update_lock_preserve_index(self):
        add_task_set(self.exp, 'a', 'Tasks')
        before = (self.exp/'experiment.json').read_bytes()
        for key in ('a','../escape','UPPER'):
            with self.assertRaises(EvalError): add_task_set(self.exp, key, 'Bad')
        with self.assertRaises(EvalError): add_run(self.exp, 'missing', self.root/'pending', pending=True)
        with self.assertRaises(EvalError): add_run(self.exp, 'a', self.exp, pending=True)
        demo(self.root/'demo')
        with self.assertRaises(EvalError): add_run(self.exp, 'a', self.root/'demo')
        lock = self.exp/'experiment.lock'
        lock.write_text('')
        with self.assertRaises(EvalError): add_task_set(self.exp, 'b', 'Busy')
        self.assertTrue(lock.exists())
        self.assertEqual(before, (self.exp/'experiment.json').read_bytes())

    def test_cli_registers_before_dispatch_and_rejects_mismatched_suite(self):
        suite = self.exp/'task-sets'/'a'
        initialize(suite, 'local', None, purpose='smoke')
        add_task_set(self.exp, 'a', 'Tasks', suite/'suite.json')
        with self.assertRaises(EvalError):
            add_run(self.exp, 'a', self.root/'output', pending=True, suite=self.root/'other.json')
        args = ['run',str(suite/'suite.json'),'--output',str(self.root/'output'),
                '--experiment',str(self.exp),'--task-set','a']
        def dispatch(*args):
            self.assertEqual(len(load_experiment(self.exp)[1]['task_sets'][0]['runs']), 1)
            return {'state':'complete'}
        with patch('ceval.parallel.run',side_effect=dispatch), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)
        with patch('ceval.parallel.run') as dispatch, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(args[:-2]), 2)
            dispatch.assert_not_called()
        self.assertEqual(parser().parse_args(['experiment','list']).workspace, 'evaluations')

    def test_malformed_and_duplicate_manifest_entries_are_rejected(self):
        add_task_set(self.exp, 'a', 'Tasks')
        path, manifest = load_experiment(self.exp)
        manifest['task_sets'].append(manifest['task_sets'][0])
        write_json(path, manifest)
        with self.assertRaises(EvalError): load_experiment(self.exp)


if __name__ == '__main__':
    unittest.main()
