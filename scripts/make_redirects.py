#!/usr/bin/env python3
"""Turn _site into what dss99911.github.io serves: every page forwards to its new address.   make_redirects.py _site OUT
Files that are not pages (images, ads.txt, app-ads.txt, ownership files) stay, because other sites and stores read them there."""
import pathlib, shutil, sys
S, O = map(pathlib.Path, sys.argv[1:3]); NEW = 'https://jeonghyeon.kim/blog'
KEEP = ('eye-exercise/',)      # keeps its progress in this origin's localStorage
DROP = {'sitemap.xml', 'robots.txt', 'search.json'}
n = 0
for f in S.rglob('*'):
    if f.is_dir(): continue
    r = f.relative_to(S).as_posix(); out = O / r
    if r in DROP: continue
    out.parent.mkdir(parents=True, exist_ok=True)
    if f.suffix != '.html' or r.startswith(KEEP) or r.startswith('naver'): shutil.copy2(f, out); continue
    u = f'{NEW}/' if r == '404.html' else f'{NEW}/{r.removesuffix("index.html")}'
    # a page we do not know keeps its path: it may exist only at the new address
    js = f"location.replace('{NEW}'+location.pathname+location.search+location.hash)" if r == '404.html' else f"location.replace('{u}'+location.search+location.hash)"
    out.write_text(f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>옮긴 주소로 이동합니다</title><link rel="canonical" href="{u}"><meta http-equiv="refresh" content="0; url={u}"><script>{js}</script></head><body><p>이 글은 <a href="{u}">{u}</a> 로 옮겼습니다.</p></body></html>\n'); n += 1
(O / 'robots.txt').write_text('User-agent: *\nAllow: /\n')
print(n, 'pages forward to', NEW)
