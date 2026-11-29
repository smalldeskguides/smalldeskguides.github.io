"""Acceptance tests for sdg-favicon-test-fix: tests/test_favicon.py must not freeze the site.

The favicon tests must keep checking the SVG file and the one-icon-link-per-page
rule, but must not compare the site with git history or reject new pages.
"""
import ast
import importlib.util
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT/'tests/test_favicon.py'
SKIP_DIRS = {'.git', '.github', '.harness', '.claude', 'tests', 'scripts'}
KEPT_TESTS = {
    'FaviconFile': {'test_small_svg_with_viewbox', 'test_no_text_or_external_references',
                    'test_has_geometric_shape', 'test_colors_come_from_site_css',
                    'test_every_shape_has_explicit_paint'},
    'FaviconLinks': {'test_one_icon_link_directly_after_stylesheet'},
}


def _no_process(*a, **k):
    raise AssertionError('favicon tests must not start subprocesses (git)')


def run_favicon_module(path, name):
    """Import the favicon test module at path and run it with process spawning blocked."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    with mock.patch('subprocess.run', _no_process), \
         mock.patch('subprocess.Popen', _no_process), \
         mock.patch('subprocess.check_output', _no_process), \
         mock.patch('os.system', _no_process):
        spec.loader.exec_module(module)
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    return result


def describe(result):
    return '\n'.join(f'{t.id()}: {msg}' for t, msg in
                     result.failures + result.errors + result.skipped)


def copy_site(dst):
    for p in ROOT.rglob('*.html'):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts[:-1]):
            continue
        (dst/rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst/rel)
    for rel in ('assets/site.css', 'assets/favicon.svg', 'sitemap.xml', 'robots.txt',
                'tests/test_favicon.py'):
        if (ROOT/rel).is_file():
            (dst/rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/rel, dst/rel)


def new_page(depth_prefix, title):
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<title>{title}</title>\n'
            f'<link rel="stylesheet" href="{depth_prefix}assets/site.css">\n'
            f'<link rel="icon" href="{depth_prefix}assets/favicon.svg" type="image/svg+xml">\n'
            '</head>\n<body>\n<main><p>New page.</p></main>\n</body>\n</html>\n')


class Source(unittest.TestCase):
    def setUp(self):
        self.text = TARGET.read_text(encoding='utf-8')
        self.tree = ast.parse(self.text)

    def test_frozen_site_test_removed(self):
        names = {n.name for n in ast.walk(self.tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        self.assertNotIn('test_no_other_changes_since_base', names)
        self.assertNotIn('git_base', names)

    def test_base_commit_and_git_references_removed(self):
        assigned = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Name):
                assigned.add(n.id)
        self.assertNotIn('BASE_COMMIT', assigned)
        self.assertNotIn('6baa73d', self.text)
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                self.assertNotEqual(n.value.strip().lower(), 'git',
                                    'favicon tests must not invoke git')

    def test_unused_imports_removed(self):
        imported = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                imported |= {a.name.split('.')[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                imported.add(n.module.split('.')[0])
        self.assertNotIn('subprocess', imported)
        if 'os' in imported:
            uses = [n for n in ast.walk(self.tree)
                    if isinstance(n, ast.Name) and n.id == 'os']
            self.assertTrue(uses, 'os is imported but no longer used')

    def test_other_favicon_tests_kept(self):
        classes = {n.name: n for n in self.tree.body if isinstance(n, ast.ClassDef)}
        for cls, methods in KEPT_TESTS.items():
            with self.subTest(cls=cls):
                self.assertIn(cls, classes)
                have = {m.name for m in classes[cls].body if isinstance(m, ast.FunctionDef)}
                self.assertTrue(methods <= have, f'missing {sorted(methods - have)}')


class Behaviour(unittest.TestCase):
    def test_favicon_tests_pass_without_git_or_skips(self):
        result = run_favicon_module(TARGET, '_sdg_favicon_under_test_repo')
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(result.failures + result.errors, [], describe(result))
        self.assertEqual(result.skipped, [], describe(result))

    def test_favicon_tests_allow_new_page_and_other_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp)
            copy_site(dst)
            page = dst/'checklists/index.html'
            page.parent.mkdir(parents=True)
            page.write_text(new_page('../', 'Checklists'), encoding='utf-8')
            with (dst/'assets/site.css').open('a', encoding='utf-8') as f:
                f.write('\n/* later change */\n.note { margin: 0; }\n')
            with (dst/'sitemap.xml').open('a', encoding='utf-8') as f:
                f.write('\n<!-- later change -->\n')
            idx = dst/'index.html'
            idx.write_text(idx.read_text(encoding='utf-8').replace(
                '</main>', '<p>Extra body text.</p></main>', 1), encoding='utf-8')
            result = run_favicon_module(dst/'tests/test_favicon.py',
                                        '_sdg_favicon_under_test_copy')
            self.assertGreater(result.testsRun, 0)
            self.assertEqual(result.failures + result.errors, [], describe(result))
            self.assertEqual(result.skipped, [], describe(result))


if __name__ == '__main__':
    unittest.main()
