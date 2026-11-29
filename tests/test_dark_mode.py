"""Acceptance tests for work item sdg-dark-mode (reader's dark color scheme)."""
from html.parser import HTMLParser
from pathlib import Path
import colorsys
import os
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CSS_PATH = ROOT/'assets/site.css'
BASE_COMMIT = '8d2b35f'
EXPECTED_PAGES = {
    'index.html', 'about/index.html', 'disclosure/index.html', 'privacy/index.html',
    'guides/five-minute-desk-reset/index.html', 'guides/label-desk-cables/index.html',
    'guides/monitor-stand-checks/index.html', 'guides/paper-trays/index.html',
    'guides/three-desk-zones/index.html', 'guides/wall-above-desk/index.html',
}
SKIP_DIRS = {'.git', '.github', '.harness', '.claude', 'tests', 'scripts'}
COLOR_SCHEME_META = re.compile(
    r'[ \t]*<meta\s+name="color-scheme"\s+content="light dark"\s*/?>[ \t]*\r?\n?')


# ---------------------------------------------------------------- helpers

def html_pages():
    out = []
    for p in sorted(ROOT.rglob('*.html')):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


def git_base(rel):
    try:
        r = subprocess.run(['git', '-C', str(ROOT), 'show', f'{BASE_COMMIT}:{rel}'],
                           capture_output=True, timeout=30,
                           env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode('utf-8') if r.returncode == 0 else None


class HeadTags(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.head = []
        self.metas = []  # (attrs, in_head)
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'head': self.in_head = True
        if tag == 'body': self.in_head = False
        if tag == 'meta': self.metas.append((a, self.in_head))
        if self.in_head and tag != 'head': self.head.append((tag, a))

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag == 'head': self.in_head = False


def strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def blocks(css):
    """Top-level `prelude { body }` blocks as (prelude, body, start, end)."""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find('{', i)
        if j < 0:
            break
        start = i
        # A top-level statement like @charset/@import ends with ';'.
        semi = css.rfind(';', i, j)
        if semi >= 0:
            start = semi + 1
        raw = css[start:j]
        start += len(raw) - len(raw.lstrip())
        depth, k = 1, j+1
        while k < n and depth:
            if css[k] == '{': depth += 1
            elif css[k] == '}': depth -= 1
            k += 1
        if depth:
            raise ValueError('unbalanced braces in CSS')
        out.append((raw.strip(), css[j+1:k-1], start, k))
        i = k
    return out


def declarations(body):
    out = []
    for decl in body.split(';'):
        if ':' in decl:
            k, v = decl.split(':', 1)
            v = re.sub(r'\s*!important\s*$', '', v.strip(), flags=re.I)
            out.append((k.strip().lower(), v.strip()))
    return out


def is_dark_media(prelude):
    p = prelude.lower()
    return (p.startswith('@media')
            and re.search(r'\(\s*prefers-color-scheme\s*:\s*dark\s*\)', p) is not None)


NAMED = {'white': (255, 255, 255), 'black': (0, 0, 0)}


def parse_color(value):
    """Return opaque (r, g, b) in 0..255, or None if not a recognised color."""
    v = value.strip().lower()
    if v in NAMED:
        return NAMED[v]
    m = re.fullmatch(r'#([0-9a-f]{3,8})', v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4): h = ''.join(c*2 for c in h)
        if len(h) not in (6, 8): return None
        if len(h) == 8 and h[6:] != 'ff': return None
        return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r'(rgba?|hsla?)\((.*)\)', v)
    if m:
        parts = [p for p in re.split(r'[\s,/]+', m.group(2).strip()) if p]
        if len(parts) == 4:
            a = parts.pop()
            a = float(a[:-1])/100 if a.endswith('%') else float(a)
            if a < 1: return None
        if len(parts) != 3: return None
        if m.group(1).startswith('rgb'):
            def ch(p):
                return float(p[:-1])*2.55 if p.endswith('%') else float(p)
            return tuple(max(0, min(255, round(ch(p)))) for p in parts)
        hue = float(parts[0].replace('deg', ''))/360 % 1
        s = float(parts[1].rstrip('%'))/100
        l = float(parts[2].rstrip('%'))/100
        r, g, b = colorsys.hls_to_rgb(hue, l, s)
        return tuple(round(c*255) for c in (r, g, b))
    return None


def luminance(rgb):
    def lin(c):
        c = c/255
        return c/12.92 if c <= 0.04045 else ((c+0.055)/1.055)**2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126*r + 0.7152*g + 0.0722*b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la+0.05)/(lb+0.05)


class Css:
    def __init__(self, text):
        self.text = text
        self.clean = strip_comments(text)
        self.blocks = blocks(self.clean)
        roots = [(i, b) for i, b in enumerate(self.blocks) if b[0] == ':root']
        if len(roots) != 1:
            raise AssertionError(f'expected one top-level :root rule, found {len(roots)}')
        self.root_index, root = roots[0]
        self.light = dict(declarations(root[1]))
        self.color_props = {k for k, v in self.light.items()
                            if k.startswith('--') and parse_color(v) is not None}
        self.dark_blocks = [(i, b) for i, b in enumerate(self.blocks) if is_dark_media(b[0])]

    def dark_rules(self):
        _, (_, body, _, _) = self.dark_blocks[0]
        return blocks(body)

    def dark(self):
        out = {}
        for sel, body, _, _ in self.dark_rules():
            if sel == ':root':
                out.update(dict(declarations(body)))
        return out

    def without_dark(self):
        """Original CSS text with the dark media block removed."""
        _, (_, _, start, end) = self.dark_blocks[0]
        return self.clean[:start] + self.clean[end:]


def norm_ws(text):
    text = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'\s*([{};,])\s*', r'\1', text)


# ---------------------------------------------------------------- CSS tests

class DarkStylesheet(unittest.TestCase):
    def setUp(self):
        self.css = Css(CSS_PATH.read_text(encoding='utf-8'))

    def test_light_palette_has_color_properties(self):
        # Sanity: the light palette is what the dark block must mirror.
        for prop in ('--paper', '--card', '--ink', '--ink-soft', '--link'):
            self.assertIn(prop, self.css.color_props)

    def test_exactly_one_top_level_dark_media_block(self):
        self.assertEqual(len(self.css.dark_blocks), 1,
                         'expected one top-level @media (prefers-color-scheme: dark) block')
        prelude = self.css.dark_blocks[0][1][0].lower()
        self.assertNotIn('print', prelude)
        self.assertNotRegex(prelude, r'\bnot\b')
        self.assertNotIn('light', prelude)

    def test_dark_block_after_root(self):
        self.assertEqual(len(self.css.dark_blocks), 1)
        self.assertGreater(self.css.dark_blocks[0][0], self.css.root_index,
                           'dark block must follow :root so it wins the cascade')

    def test_dark_block_only_overrides_root_color_properties(self):
        self.assertEqual(len(self.css.dark_blocks), 1)
        rules = self.css.dark_rules()
        self.assertTrue(rules, 'dark block is empty')
        allowed = self.css.color_props | {'color-scheme'}
        for sel, body, _, _ in rules:
            with self.subTest(selector=sel):
                self.assertEqual(sel, ':root', 'dark block may only restyle :root')
                for k, _ in declarations(body):
                    self.assertIn(k, allowed, f'unexpected declaration {k} in dark block')

    def test_every_color_property_overridden_with_opaque_color(self):
        self.assertEqual(len(self.css.dark_blocks), 1)
        dark = self.css.dark()
        for prop in sorted(self.css.color_props):
            with self.subTest(prop=prop):
                self.assertIn(prop, dark, f'{prop} not overridden in dark block')
                self.assertIsNotNone(parse_color(dark[prop]),
                                     f'{prop}: {dark[prop]!r} is not an opaque color')

    def test_dark_background_light_text(self):
        self.assertEqual(len(self.css.dark_blocks), 1)
        dark = self.css.dark()
        for bg in ('--paper', '--card'):
            with self.subTest(bg=bg):
                c = parse_color(dark.get(bg, ''))
                self.assertIsNotNone(c)
                self.assertLess(luminance(c), 0.1, f'{bg} is not a dark background')
        ink = parse_color(dark.get('--ink', ''))
        paper = parse_color(dark.get('--paper', ''))
        self.assertIsNotNone(ink)
        self.assertGreater(luminance(ink), luminance(paper), '--ink must be lighter than --paper')
        self.assertGreater(luminance(ink), 0.4, '--ink is not light text')

    def test_body_text_contrast(self):
        self.assertEqual(len(self.css.dark_blocks), 1)
        dark = self.css.dark()
        pairs = [('--ink', '--paper'), ('--ink', '--card'),
                 ('--ink-soft', '--paper'), ('--ink-soft', '--card'),
                 ('--link', '--paper'), ('--link', '--card')]
        for fg, bg in pairs:
            with self.subTest(fg=fg, bg=bg):
                f, b = parse_color(dark.get(fg, '')), parse_color(dark.get(bg, ''))
                self.assertIsNotNone(f); self.assertIsNotNone(b)
                ratio = contrast(f, b)
                self.assertGreaterEqual(ratio, 4.5, f'{fg} on {bg} is {ratio:.2f}:1')

    def test_rest_of_stylesheet_unchanged(self):
        base = git_base('assets/site.css')
        if base is None:
            self.skipTest('git history for base commit unavailable')
        self.assertEqual(len(self.css.dark_blocks), 1)
        self.assertEqual(norm_ws(self.css.without_dark()), norm_ws(strip_comments(base)),
                         'only the dark media block may be added to site.css')


# ---------------------------------------------------------------- HTML tests

class ColorSchemeMeta(unittest.TestCase):
    def test_all_expected_pages_present(self):
        self.assertEqual(set(html_pages()), EXPECTED_PAGES)

    def test_meta_directly_after_viewport(self):
        for rel in html_pages():
            with self.subTest(page=rel):
                page = HeadTags((ROOT/rel).read_text(encoding='utf-8'))
                schemes = [(a, h) for a, h in page.metas
                           if (a.get('name') or '').lower() == 'color-scheme']
                self.assertEqual(len(schemes), 1, 'expected exactly one color-scheme meta')
                self.assertTrue(schemes[0][1], 'color-scheme meta must be in <head>')
                self.assertEqual(schemes[0][0].get('content'), 'light dark')
                vp = [i for i, (t, a) in enumerate(page.head)
                      if t == 'meta' and (a.get('name') or '').lower() == 'viewport']
                self.assertEqual(len(vp), 1)
                self.assertLess(vp[0]+1, len(page.head))
                tag, attrs = page.head[vp[0]+1]
                self.assertEqual(tag, 'meta')
                self.assertEqual(attrs.get('name'), 'color-scheme',
                                 'color-scheme meta must directly follow the viewport meta')

    def test_no_other_page_changes(self):
        if git_base('index.html') is None:
            self.skipTest('git history for base commit unavailable')
        for rel in sorted(EXPECTED_PAGES):
            with self.subTest(page=rel):
                text = (ROOT/rel).read_text(encoding='utf-8')
                stripped, n = COLOR_SCHEME_META.subn('', text)
                self.assertEqual(n, 1)
                self.assertEqual(stripped, git_base(rel))

    def test_other_site_files_unchanged(self):
        if git_base('index.html') is None:
            self.skipTest('git history for base commit unavailable')
        for rel in ('sitemap.xml', 'robots.txt', 'assets/favicon.svg'):
            with self.subTest(file=rel):
                self.assertEqual((ROOT/rel).read_text(encoding='utf-8'), git_base(rel))


if __name__ == '__main__':
    unittest.main()
