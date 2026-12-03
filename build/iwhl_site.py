"""Load the canonical inclined wheelchair lift history book (b27) into the site build.

Called by build.py during full builds, and also runnable directly (`python3 -X utf8 build/iwhl_site.py`)
to deterministically rebuild index.html + release.json from existing index.html DATA + template.html +
iwhl_book_data.json while preserving b22/b23/b24/b26/std/fail/alt intact.
"""
import hashlib
import json
from pathlib import Path
import re
from shutil import copy2

BUILD = Path(__file__).resolve().parent
ROOT = BUILD.parent


def apply_iwhl(data):
    book = json.loads((BUILD / 'iwhl_book_data.json').read_text(encoding='utf-8'))
    data['b27'] = book['b27']
    data['hist_b27'] = book['hist_b27']
    data.setdefault('ref_assets', {}).update(book['ref_assets'])
    (BUILD / 'fig').mkdir(parents=True, exist_ok=True)
    for src_img in (ROOT / 'fig').glob('iwhl-*.webp'):
        copy2(src_img, BUILD / 'fig' / src_img.name)
    return data


def rebuild_site_preserving_existing():
    """Rebuild index.html and release.json from current index.html DATA + updated template.html + iwhl_book_data.json."""
    cur_html = (ROOT / 'index.html').read_text(encoding='utf-8')
    m = re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', cur_html, re.S)
    if not m:
        raise RuntimeError('index.html에서 <script id="data"> 블록을 찾을 수 없습니다.')
    data = json.loads(m.group(1).replace(r'<\/', '</'))
    for k in [k for k, v in list(data.get('ref_assets', {}).items()) if v.get('src') == 'b27']:
        del data['ref_assets'][k]
    apply_iwhl(data)

    template = (BUILD / 'template.html').read_text(encoding='utf-8')
    serialized = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', r'<\/')
    release = hashlib.sha256((template + serialized).encode('utf-8')).hexdigest()[:16]

    (BUILD / 'app_pkg').mkdir(parents=True, exist_ok=True)
    (BUILD / 'app_pkg' / 'release.json').write_text(json.dumps({'version': release}), encoding='utf-8')
    body = template.replace('__BUILD__', release).replace('__DATA__', serialized)
    (BUILD / 'kijun.html').write_text(body, encoding='utf-8')
    full = (
        '<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        '<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}img{max-width:100%}[hidden]{display:none!important}</style>\n'
        '</head>\n<body>\n' + body + '\n</body>\n</html>\n'
    )
    (BUILD / 'app_pkg' / 'kijun.html').write_text(full, encoding='utf-8')

    published = full.replace(
        '<meta charset="utf-8">',
        '<meta charset="utf-8">\n<title>검사기준 통합검색</title>\n<meta name="robots" content="noindex">',
        1,
    )
    (ROOT / 'index.html').write_text(published, encoding='utf-8', newline='\n')
    copy2(BUILD / 'app_pkg' / 'release.json', ROOT / 'release.json')
    pua = sum(1 for c in data['b27'] for ch in c['text'] + c['title'] if 0xe000 <= ord(ch) <= 0xf8ff)
    print(json.dumps({
        'release': release,
        'b22': len(data['b22']),
        'b23': len(data['b23']),
        'b24': len(data['b24']),
        'b26': len(data['b26']),
        'b27': len(data['b27']),
        'hist_b27': len(data['hist_b27']),
        'b27_assets': sum(1 for v in data['ref_assets'].values() if v.get('src') == 'b27'),
        'b27_pua': pua,
    }, ensure_ascii=False))


if __name__ == '__main__':
    rebuild_site_preserving_existing()
