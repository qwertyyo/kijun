"""Apply canonical cross-clause history multi-mappings (build/hist_crossmap.json) to b22/b24 histories.

Called by build.py during full builds (after build_context_asset_links), and also runnable directly
(`python3 -X utf8 build/hist_crossmap_site.py`) to idempotently rebuild index.html + release.json
from existing index.html DATA + template.html + hist_crossmap.json.
"""
import copy
import hashlib
import json
from pathlib import Path
import re
from shutil import copy2

BUILD = Path(__file__).resolve().parent
ROOT = BUILD.parent


def apply_hist_crossmap(data):
    """Idempotently attach verified moved/split historical blocks to target clauses in hist / hist_es."""
    spec = json.loads((BUILD / 'hist_crossmap.json').read_text(encoding='utf-8'))
    hkeys = {'b22': 'hist', 'b24': 'hist_es'}

    # 1. Strip any previously applied cross-mapped blocks so repeated runs are 100% idempotent
    for std, hkey in hkeys.items():
        hist = data.get(hkey, {})
        for num in list(hist.keys()):
            entry = hist[num]
            orig_blocks = [b for b in entry.get('blocks', []) if not b.get('cross_from')]
            if entry.get('cross_created') and not orig_blocks:
                del hist[num]
            else:
                entry['blocks'] = orig_blocks
                if entry.pop('cross_curg', None):
                    entry.pop('curg', None)

    # 2. Snapshot pristine source blocks before mutating any target list
    snapshots = {
        std: {num: copy.deepcopy(entry.get('blocks', [])) for num, entry in data.get(hkey, {}).items()}
        for std, hkey in hkeys.items()
    }

    target_curg = spec.get('target_curg', {})
    added_blocks = 0
    touched_targets = {'b22': set(), 'b24': set()}

    # 3. Apply each verified cross-clause mapping
    for m in spec['mappings']:
        std = m['std']
        hkey = hkeys[std]
        hist = data.setdefault(hkey, {})
        src = m['src']
        tgt = m['tgt']
        src_blocks = snapshots[std].get(src)
        if not src_blocks:
            raise KeyError(f'Missing source history {std}-{src}')

        if tgt not in hist:
            hist[tgt] = {'cur': None, 'blocks': [], 'cross_created': True}
        tgt_entry = hist[tgt]
        if not tgt_entry.get('curg'):
            curg_key = f'{std}-{tgt}'
            if curg_key in target_curg:
                tgt_entry['curg'] = target_curg[curg_key]
                tgt_entry['cross_curg'] = True

        for bi in m['bis']:
            blk = copy.deepcopy(src_blocks[bi])
            blk.pop('scope', None)
            blk['cross_from'] = src
            blk['cross_bi'] = bi
            blk['cross_ref'] = m.get('old_ref', '')
            if m.get('tgt_part'):
                blk['cross_part'] = m['tgt_part']
            blk['cross_reason'] = m['reason']
            blk['g'] = m['gists'][str(bi)]
            tgt_entry['blocks'].append(blk)
            added_blocks += 1

        touched_targets[std].add(tgt)

    return {
        'mappings': len(spec['mappings']),
        'added_blocks': added_blocks,
        'b22_targets': len(touched_targets['b22']),
        'b24_targets': len(touched_targets['b24']),
    }


def rebuild_site_preserving_existing():
    """Rebuild index.html and release.json from current index.html DATA + template.html + hist_crossmap.json."""
    cur_html = (ROOT / 'index.html').read_text(encoding='utf-8')
    m = re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', cur_html, re.S)
    if not m:
        raise RuntimeError('index.html에서 <script id="data"> 블록을 찾을 수 없습니다.')
    data = json.loads(m.group(1).replace(r'<\/', '</'))
    stats = apply_hist_crossmap(data)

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
    print(json.dumps({
        'release': release,
        **stats,
        'hist_total': len(data['hist']),
        'hist_es_total': len(data['hist_es']),
    }, ensure_ascii=False))


if __name__ == '__main__':
    rebuild_site_preserving_existing()
