#!/usr/bin/env python3
"""Fail the build when a page in _site points at a file that does not exist.   check_site.py [_site] [/blog]
Other parts of the domain (/games/, /llm-lab/, ...) are served from elsewhere, so they are listed, not checked."""
import html, pathlib, re, sys, urllib.parse
D = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '_site'); BASE = sys.argv[2] if len(sys.argv) > 2 else '/blog'
HOST = 'https://jeonghyeon.kim'; ELSEWHERE = ('/games/', '/llm-lab/')
bad = set()
for f in D.rglob('*.html'):
    if f.is_relative_to(D / 'eye-exercise'): continue
    t = re.sub(r'<(script|pre|code)\b.*?</\1>', '', f.read_text(errors='replace'), flags=re.S)
    for a in re.findall(r'\b(?:href|src)="([^"]+)"', t):
        a = html.unescape(a)
        if a.startswith(HOST): a = a[len(HOST):] or '/'
        if not a.startswith('/') or a.startswith('//') or a.startswith(ELSEWHERE): continue
        p = urllib.parse.unquote(re.split(r'[?#]', a)[0])
        if p != BASE and not p.startswith(BASE + '/'): bad.add((a, str(f.relative_to(D)))); continue
        x = D / p[len(BASE):].strip('/')
        if not (x.is_file() or (x / 'index.html').is_file() or x.with_suffix('.html').is_file()): bad.add((a, str(f.relative_to(D))))
for a, f in sorted(bad): print(f'broken link: {a}   in {f}')
print(f'{len(list(D.rglob("*.html")))} pages, {len(bad)} broken links'); sys.exit(bool(bad))
