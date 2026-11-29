"""Acceptance tests for work item sdg-theme-color-2 (theme-color meta on every page)."""
from html.parser import HTMLParser
from pathlib import Path
import os
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE_COMMIT = '8d2b35f'
EXPECTED_PAGES = {
    'index.html', 'about/index.html', 'disclosure/index.html', 'privacy/index.html',
    'guides/five-minute-desk-reset/index.html', 'guides/label-desk-cables/index.html',
    'guides/monitor-stand-checks/index.html', 'guides/paper-trays/index.html',
    'guides/three-desk-zones/index.html', 'guides/wall-above-desk/index.html',
}
SKIP_DIRS = {'.git', '.github', '.harness', '.claude', 'tests', 'scripts'}
VIEWPORT_LINE = '<meta name="viewport" content="width=device-width, initial-scale=1">\n'


def html_pages():
    out = []
    for p in sorted(ROOT.rglob('*.html')):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


def paper_color():
    css = (ROOT/'assets/site.css').read_text(encoding='utf-8')
    m = re.search(r'--paper\s*:\s*([^;]+);', css)
    assert m, '--paper not found in assets/site.css'
    return m.group(1).strip()


class Tags(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.head = []
        self.theme = []  # (attrs, in_head)
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'head': self.in_head = True
        if tag == 'body': self.in_head = False
        if tag == 'meta' and (a.get('name') or '').strip().lower() == 'theme-color':
            self.theme.append((a, self.in_head))
        if self.in_head and tag != 'head': self.head.append((tag, a))

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag == 'head': self.in_head = False


def strip_theme(text):
    """Remove the single theme-color line directly after the viewport line."""
    i = text.find(VIEWPORT_LINE)
    if i < 0: return None, None
    j = i + len(VIEWPORT_LINE)
    m = re.match(r'[ \t]*(<meta\b[^>\n]*>)[ \t]*\n', text[j:])
    if not m: return None, None
    return text[:j] + text[j+m.end():], m.group(1)


def git_base(rel):
    try:
        r = subprocess.run(['git', '-C', str(ROOT), 'show', f'{BASE_COMMIT}:{rel}'],
                           capture_output=True, timeout=30,
                           env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode('utf-8') if r.returncode == 0 else None


class ThemeColor(unittest.TestCase):
    def test_paper_value(self):
        self.assertRegex(paper_color(), r'^#[0-9a-fA-F]{3,8}$')

    def test_all_expected_pages_present(self):
        self.assertTrue(EXPECTED_PAGES <= set(html_pages()))

    def test_exactly_one_theme_color_after_viewport(self):
        color = paper_color().lower()
        for rel in html_pages():
            with self.subTest(page=rel):
                page = Tags((ROOT/rel).read_text(encoding='utf-8'))
                self.assertEqual(len(page.theme), 1, 'expected exactly one theme-color meta')
                attrs, in_head = page.theme[0]
                self.assertTrue(in_head, 'theme-color must be in <head>')
                self.assertEqual((attrs.get('content') or '').strip().lower(), color)
                self.assertEqual(set(attrs), {'name', 'content'}, 'no extra attributes (e.g. media)')
                idx = [i for i, (t, a) in enumerate(page.head)
                       if t == 'meta' and a.get('name') == 'viewport']
                self.assertEqual(len(idx), 1)
                self.assertLess(idx[0]+1, len(page.head))
                tag, nxt = page.head[idx[0]+1]
                self.assertEqual(tag, 'meta')
                self.assertEqual(nxt.get('name'), 'theme-color',
                                 'theme-color must directly follow the viewport meta')

    def test_literal_tag(self):
        expected = f'<meta name="theme-color" content="{paper_color()}">'
        for rel in html_pages():
            with self.subTest(page=rel):
                _, tag = strip_theme((ROOT/rel).read_text(encoding='utf-8'))
                self.assertIsNotNone(tag, 'no tag line directly after viewport line')
                self.assertEqual(tag.lower(), expected.lower())

    def test_no_other_changes_since_base(self):
        if git_base('index.html') is None:
            self.skipTest('git history for base commit unavailable')
        for rel in sorted(EXPECTED_PAGES):
            with self.subTest(page=rel):
                stripped, _ = strip_theme((ROOT/rel).read_text(encoding='utf-8'))
                self.assertEqual(stripped, git_base(rel))
        for rel in ('assets/site.css', 'assets/favicon.svg', 'sitemap.xml', 'robots.txt'):
            with self.subTest(file=rel):
                self.assertEqual((ROOT/rel).read_bytes().decode('utf-8'), git_base(rel))
        for rel in html_pages():
            self.assertIn(rel, EXPECTED_PAGES, f'unexpected new page {rel}')


if __name__ == '__main__':
    unittest.main()
