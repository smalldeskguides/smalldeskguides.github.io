"""Acceptance tests for work item sdg-favicon (SVG favicon on every page)."""
from html.parser import HTMLParser
from pathlib import Path
import os
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
FAVICON = ROOT/'assets/favicon.svg'
BASE_COMMIT = '6baa73d'
SVG_NS = '{http://www.w3.org/2000/svg}'
EXPECTED_PAGES = {
    'index.html', 'about/index.html', 'disclosure/index.html', 'privacy/index.html',
    'guides/five-minute-desk-reset/index.html', 'guides/label-desk-cables/index.html',
    'guides/monitor-stand-checks/index.html', 'guides/paper-trays/index.html',
    'guides/three-desk-zones/index.html', 'guides/wall-above-desk/index.html',
}
SKIP_DIRS = {'.git', '.github', '.harness', '.claude', 'tests', 'scripts'}
STYLESHEET = re.compile(r'<link rel="stylesheet" href="([^"]*)assets/site\.css">')
SHAPES = {'rect', 'circle', 'ellipse', 'path', 'polygon', 'polyline', 'line'}
FORBIDDEN = {'text', 'tspan', 'textPath', 'image', 'script', 'foreignObject', 'a',
             'iframe', 'video', 'audio', 'feImage'}
COLOR_PROPS = ('fill', 'stroke', 'stop-color', 'flood-color', 'lighting-color', 'color')


def html_pages():
    out = []
    for p in sorted(ROOT.rglob('*.html')):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


class HeadTags(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.head = []
        self.all_links = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'head': self.in_head = True
        if tag == 'body': self.in_head = False
        if tag == 'link': self.all_links.append((a, self.in_head))
        if self.in_head and tag != 'head': self.head.append((tag, a))

    def handle_endtag(self, tag):
        if tag == 'head': self.in_head = False


def rel_tokens(attrs):
    return (attrs.get('rel') or '').lower().split()


def hexnorm(value):
    v = value.lower().lstrip('#')
    if len(v) in (3, 4): v = ''.join(c*2 for c in v)
    return '#'+v


def css_colors():
    css = (ROOT/'assets/site.css').read_text(encoding='utf-8')
    return {hexnorm(h) for h in re.findall(r'#[0-9a-fA-F]{3,8}\b', css)}


def split_style(style):
    out = {}
    for decl in (style or '').split(';'):
        if ':' in decl:
            k, v = decl.split(':', 1)
            out[k.strip().lower()] = v.strip()
    return out


def strip_icon(text):
    """Return text with the icon link (directly after the stylesheet link) removed."""
    m = STYLESHEET.search(text)
    if not m: return None, None
    rest = re.match(r'\s*(<link\b[^>]*>)', text[m.end():])
    if not rest: return None, None
    return text[:m.end()] + text[m.end()+rest.end():], rest.group(1)


# Later work item sdg-dark-mode adds a color-scheme meta and a dark media block;
# remove those before comparing against the favicon base commit.
COLOR_SCHEME_META = re.compile(
    r'[ \t]*<meta\s+name="color-scheme"\s+content="light dark"\s*/?>[ \t]*\r?\n?')


def without_later_items(text, css=False):
    if not css:
        return COLOR_SCHEME_META.sub('', text)
    m = re.search(r'\s*@media[^{;]*\(\s*prefers-color-scheme\s*:\s*dark\s*\)[^{;]*\{', text)
    if not m:
        return text
    depth, k = 1, m.end()
    while k < len(text) and depth:
        depth += {'{': 1, '}': -1}.get(text[k], 0)
        k += 1
    return text[:m.start()] + ' ' + text[k:]


def ws(text):
    return re.sub(r'\s+', ' ', text).strip()


def git_base(rel):
    try:
        r = subprocess.run(['git', '-C', str(ROOT), 'show', f'{BASE_COMMIT}:{rel}'],
                           capture_output=True, timeout=30,
                           env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode('utf-8') if r.returncode == 0 else None


class FaviconFile(unittest.TestCase):
    def setUp(self):
        self.assertTrue(FAVICON.is_file(), 'assets/favicon.svg is missing')
        self.raw = FAVICON.read_bytes()
        self.text = self.raw.decode('utf-8')
        self.root = ET.fromstring(self.raw)

    def test_small_svg_with_viewbox(self):
        self.assertLess(len(self.raw), 2048)
        self.assertEqual(self.root.tag, SVG_NS+'svg')
        box = (self.root.get('viewBox') or '').replace(',', ' ').split()
        self.assertEqual(len(box), 4, 'viewBox must have four numbers')
        nums = [float(x) for x in box]
        self.assertGreater(nums[2], 0); self.assertGreater(nums[3], 0)

    def test_no_text_or_external_references(self):
        low = self.text.lower()
        for bad in ('<!doctype', '<!entity', '@import', '<?xml-stylesheet'):
            self.assertNotIn(bad, low)
        for url in re.findall(r'url\(\s*([^)]*)\)', self.text):
            self.assertTrue(url.strip('\'" ').startswith('#'), f'external url(): {url}')
        for el in self.root.iter():
            local = el.tag.split('}')[-1]
            self.assertTrue(el.tag.startswith(SVG_NS), f'non-SVG element {el.tag}')
            self.assertNotIn(local, FORBIDDEN, f'forbidden element <{local}>')
            if local not in ('style', 'title', 'desc'):
                self.assertFalse((el.text or '').strip(), f'text content in <{local}>')
            for k, v in el.attrib.items():
                name = k.split('}')[-1]
                if name == 'href':
                    self.assertTrue(v.startswith('#'), f'external href {v}')
                self.assertNotIn('://', v, f'URL in attribute {k}')
                self.assertFalse(v.strip().lower().startswith('data:'), f'data URI in {k}')

    def test_has_geometric_shape(self):
        shapes = [el for el in self.root.iter() if el.tag.split('}')[-1] in SHAPES]
        self.assertGreaterEqual(len(shapes), 1)

    def test_colors_come_from_site_css(self):
        allowed = css_colors()
        values = []
        for el in self.root.iter():
            for prop in COLOR_PROPS:
                if el.get(prop) is not None: values.append(el.get(prop))
            for k, v in split_style(el.get('style')).items():
                if k in COLOR_PROPS: values.append(v)
            if el.tag == SVG_NS+'style':
                values += re.findall(r'(?:^|[;{\s])(?:fill|stroke|stop-color|flood-color|color)\s*:\s*([^;}]+)', el.text or '')
        values += re.findall(r'#[0-9a-fA-F]{3,8}\b', self.text)
        hexes = 0
        for v in values:
            v = v.strip().lower()
            if v in ('none',) or v.startswith('url(#'): continue
            self.assertRegex(v, r'^#[0-9a-f]{3,8}$', f'non-hex color {v!r}; use site.css colors')
            self.assertIn(hexnorm(v), allowed, f'color {v} is not used in assets/site.css')
            hexes += 1
        self.assertGreater(hexes, 0, 'no colors declared')

    def test_every_shape_has_explicit_paint(self):
        """A shape with no fill anywhere renders in default black, which site.css doesn't use."""
        def walk(el, fill, stroke):
            f = split_style(el.get('style')).get('fill', el.get('fill', fill))
            s = split_style(el.get('style')).get('stroke', el.get('stroke', stroke))
            if el.tag.split('}')[-1] in SHAPES and el.tag.split('}')[-1] not in ('line', 'polyline'):
                self.assertIsNotNone(f, f'<{el.tag}> has no fill (defaults to black)')
            if el.tag.split('}')[-1] in ('line',):
                self.assertTrue(s not in (None, 'none'), 'line without stroke')
            for child in el: walk(child, f, s)
        if not any(e.tag == SVG_NS+'style' for e in self.root.iter()):
            walk(self.root, None, None)


class FaviconLinks(unittest.TestCase):
    def test_all_expected_pages_present(self):
        self.assertTrue(EXPECTED_PAGES <= set(html_pages()))

    def test_one_icon_link_directly_after_stylesheet(self):
        for rel in html_pages():
            with self.subTest(page=rel):
                text = (ROOT/rel).read_text(encoding='utf-8')
                page = HeadTags(text)
                icons = [(a, h) for a, h in page.all_links if 'icon' in rel_tokens(a)]
                self.assertEqual(len(icons), 1, 'expected exactly one icon link')
                self.assertTrue(icons[0][1], 'icon link must be in <head>')
                idx = [i for i, (t, a) in enumerate(page.head)
                       if t == 'link' and 'stylesheet' in rel_tokens(a)]
                self.assertEqual(len(idx), 1)
                sheet = page.head[idx[0]][1]
                self.assertLess(idx[0]+1, len(page.head), 'nothing after stylesheet link')
                tag, icon = page.head[idx[0]+1]
                self.assertEqual(tag, 'link')
                self.assertEqual(rel_tokens(icon), ['icon'])
                prefix = sheet['href'][:-len('assets/site.css')]
                self.assertEqual(prefix, '../'*(rel.count('/')))
                self.assertEqual(icon.get('href'), prefix+'assets/favicon.svg')
                self.assertEqual(icon.get('type'), 'image/svg+xml')

    def test_head_tail_otherwise_unchanged(self):
        for rel in html_pages():
            with self.subTest(page=rel):
                text = (ROOT/rel).read_text(encoding='utf-8')
                stripped, tag = strip_icon(text)
                self.assertIsNotNone(stripped, 'icon link not directly after stylesheet link')
                self.assertRegex(stripped, STYLESHEET.pattern + r'\n</head>\n<body>')

    def test_no_other_changes_since_base(self):
        if git_base('index.html') is None:
            self.skipTest('git history for base commit unavailable')
        for rel in sorted(EXPECTED_PAGES):
            with self.subTest(page=rel):
                text = (ROOT/rel).read_text(encoding='utf-8')
                stripped, _ = strip_icon(without_later_items(text))
                self.assertEqual(stripped, git_base(rel))
        with self.subTest(file='assets/site.css'):
            css = (ROOT/'assets/site.css').read_text(encoding='utf-8')
            self.assertEqual(ws(without_later_items(css, css=True)),
                             ws(git_base('assets/site.css')))
        for rel in ('sitemap.xml', 'robots.txt'):
            with self.subTest(file=rel):
                self.assertEqual((ROOT/rel).read_text(encoding='utf-8'), git_base(rel))
        for rel in html_pages():
            self.assertIn(rel, EXPECTED_PAGES, f'unexpected new page {rel}')


if __name__ == '__main__':
    unittest.main()
