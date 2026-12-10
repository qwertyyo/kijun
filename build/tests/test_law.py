"""승강기 안전관리법령(법률·시행령·시행규칙) 데이터, 3단 연계 및 사이트 UI를 검증한다."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
import unittest

from playwright.sync_api import sync_playwright

from browser_support import browser_path

ROOT = Path(__file__).resolve().parents[2]
LAW_DATA = ROOT / 'build' / 'law_data.json'
INDEX = ROOT / 'index.html'


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class ElevatorSafetyLawTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = json.loads(LAW_DATA.read_text(encoding='utf-8'))
        html = INDEX.read_text(encoding='utf-8')
        m = re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', html, re.S)
        assert m, 'index.html data block missing'
        cls.site = json.loads(m.group(1).replace(r'<\/', '</'))

    def test_data_parity_zero_pua_and_assets_exist(self):
        self.assertEqual(self.site['law'], self.book['law'])
        self.assertEqual(self.site['law_meta'], self.book['meta'])

        html_leak_re = re.compile(r'(?:href=|src=|onclick=|#AJAX|/LSW/|return\s+false|/>|</?(?:a|img|div|span|p|input|label)\b)', re.I)
        by_tier = {'act': 0, 'decree': 0, 'rule': 0}
        byls = 0
        for e in self.book['law']:
            self.assertTrue(e['text'].strip(), f'Empty text on {e["id"]}')
            if e['kind'] == 'article':
                by_tier[e['tier']] += 1
            elif e['kind'] == 'byl':
                byls += 1
            for field in ('num', 'title', 'text', 'path', 'chapter'):
                val = e.get(field, '')
                self.assertIsNone(html_leak_re.search(val), f'HTML/JS artifact in {e["id"]}.{field}: {val[:120]!r}')
            for ch in e['title'] + e['text'] + e['path']:
                self.assertFalse(0xe000 <= ord(ch) <= 0xf8ff, f'PUA char in {e["id"]}')

        self.assertEqual(by_tier, {'act': 83, 'decree': 68, 'rule': 85})
        self.assertEqual(byls, 28)
        self.assertEqual(len(self.book['ref_assets']), 28)
        for key, asset in self.book['ref_assets'].items():
            self.assertIn(key, self.site['ref_assets'])
            for pg in asset['pages']:
                self.assertTrue((ROOT / 'fig' / pg['file']).exists(), f'Missing fig/{pg["file"]}')

    def test_three_tier_linkage_accuracy(self):
        by_id = {e['id']: e for e in self.book['law']}

        # 법 제32조(승강기의 안전검사) -> 시행규칙 제53~57조
        lk32 = by_id['law-act-32']['links']
        for rid in ('law-rule-53', 'law-rule-54', 'law-rule-55', 'law-rule-56', 'law-rule-57'):
            self.assertIn(rid, lk32.get('rule', []))

        # 법 제17조(승강기 안전인증) -> 영 제20조/제21조 + 규칙 제27~32조 (영 제18조 부품안전인증 면제 누수 금지)
        lk17 = by_id['law-act-17']['links']
        self.assertIn('law-decree-20', lk17.get('decree', []))
        self.assertNotIn('law-decree-18', lk17.get('decree', []))

        # 영 제18조(부품안전인증의 면제) -> 법 제12조, 별표 5 (법 제17조 누수 금지)
        lk_d18 = by_id['law-decree-18']['links']
        self.assertEqual(lk_d18.get('act'), ['law-act-12'])
        self.assertIn('law-decree-byl-5', lk_d18.get('byl', []))

        # 규칙 제2조(승강기의 종류) -> 법 제2조, 영 제3조, 별표 1 (완전 3단 체인)
        lk_r2 = by_id['law-rule-2']['links']
        self.assertIn('law-act-2', lk_r2.get('act', []))
        self.assertIn('law-decree-3', lk_r2.get('decree', []))
        self.assertIn('law-rule-byl-1', lk_r2.get('byl', []))

        # 영 제27조(보험의 종류 등) -> 법 제30조, 별표 6
        lk_d27 = by_id['law-decree-27']['links']
        self.assertEqual(lk_d27.get('act'), ['law-act-30'])
        self.assertIn('law-decree-byl-6', lk_d27.get('byl', []))

    def test_published_page_law_tab_3tier_panel_and_popups(self):
        handler = functools.partial(_QuietHandler, directory=str(ROOT))
        srv = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
                page = browser.new_page(viewport={'width': 390, 'height': 844})
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.route('https://**/*', lambda r: r.abort())
                page.goto(f'http://127.0.0.1:{port}/index.html', wait_until='load')
                page.wait_for_function('!!window.KIJUN')

                # 인용문 포함 버튼(#bgtog)이 완전히 제거되었는지 확인
                self.assertEqual(page.locator('#bgtog').count(), 0)

                # 320px 및 390px 모바일 폭에서 10개 탭 가로 넘침 0 확인
                for w in (390, 320):
                    page.set_viewport_size({'width': w, 'height': 844})
                    self.assertTrue(page.locator('.srcbar').evaluate('b => b.scrollWidth <= b.clientWidth'), f'Overflow at {w}px')
                page.set_viewport_size({'width': 390, 'height': 844})

                # 법령 탭 클릭 -> 3단 목차(법률·시행령·시행규칙) 확인
                chip = page.locator('.srcbar .chip[data-src="law"]')
                self.assertEqual(chip.count(), 1)
                chip.click()
                page.wait_for_selector('.toc h2.t-law')
                self.assertEqual(page.locator('.law-toc-tier').count(), 3)

                # 법률 제4장 열기 -> 제32조(승강기의 안전검사) 3단 연계 버튼 동작 확인
                page.locator('.tocitem[data-view="law"][data-key="act|제4장"]').click()
                page.wait_for_selector('#law-act-32')
                card32 = page.locator('#law-act-32')
                link_btn = card32.locator('button[data-law-links="law-act-32"]')
                self.assertEqual(link_btn.count(), 1)
                self.assertNotIn('3단', link_btn.inner_text())
                self.assertIn('시행규칙', link_btn.inner_text())
                link_btn.click()
                panel = card32.locator('.law-panel')
                self.assertTrue(panel.is_visible())
                self.assertIn('제54조', panel.inner_text())

                # 모두 펼치기 동작 확인
                panel.locator('[data-law-toggle-all]').click()
                open_count = panel.locator('details.law-rel-item[open]').count()
                self.assertGreaterEqual(open_count, 5)

                # 3단 연계 패널 내 팝업 버튼 클릭 -> 규칙 제54조 팝업 확인
                panel.locator('.law-rel-pop[data-ref-ids="law-rule-54"]').click()
                page.wait_for_selector('.ref-window:not([hidden])')
                self.assertIn('승강기 안전관리법 시행규칙', page.locator('#ref-title').inner_text())
                self.assertIn('제54조', page.locator('#ref-title').inner_text())

                # 규칙 제54조 팝업 안에서 '별표 1' 인라인 참조 클릭 -> 별표 1 이미지 팝업 확인
                byl_ref = page.locator('.ref-content button.clause-ref[data-ref-assets="law-rule-table-1"]').first
                self.assertEqual(byl_ref.count(), 1)
                byl_ref.click()
                self.assertIn('별표 1', page.locator('#ref-title').inner_text())
                imgs_ok = page.locator('.ref-content img').evaluate_all(
                    'async imgs => { for (const im of imgs) await im.decode(); return imgs.length === 2 && imgs.every(im => im.naturalWidth > 500); }'
                )
                self.assertTrue(imgs_ok)
                page.locator('[data-ref-close]').click()

                # 외부 법령(「산업표준화법」 제12조 등) 오연결 방지 확인: 규칙 제15조
                page.locator('.vnav.top [data-totoc]').click()
                page.wait_for_selector('.toc h2.t-law')
                page.locator('.tocitem[data-view="law"][data-key="rule|제3장"]').click()
                page.wait_for_selector('#law-rule-15')
                r15_refs = page.locator('#law-rule-15 .body button.clause-ref').evaluate_all(
                    'bs => bs.map(b => [b.textContent, b.dataset.refIds || b.dataset.refAssets])'
                )
                # 제12조는 산업표준화법이므로 연결되지 않아야 함, 법 제11조와 영 제5조는 정확히 연결되어야 함
                self.assertNotIn(['제12조', 'law-rule-12'], r15_refs)
                self.assertNotIn(['제12조', 'law-act-12'], r15_refs)
                self.assertIn(['제11조', 'law-act-11'], r15_refs)
                self.assertIn(['제5조', 'law-decree-5'], r15_refs)

                # 시행규칙 부칙 열기 -> 부칙 8 제목에 HTML/JS 누수 없이 깔끔하게 표시되는지 확인
                page.locator('.vnav.top [data-totoc]').click()
                page.wait_for_selector('.toc h2.t-law')
                page.locator('.tocitem[data-view="law"][data-key="rule|부칙"]').click()
                page.wait_for_selector('#law-rule-add-8')
                add8_title = page.locator('#law-rule-add-8 h2').inner_text().strip()
                self.assertEqual(add8_title, '행정안전부령 제545호, 2025. 1. 24.')

                self.assertEqual(errors, [])
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
