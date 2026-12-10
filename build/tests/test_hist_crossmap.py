"""별표22·별표24 조항 이동·분리 및 상위절 연혁 복수 매핑 데이터·UI를 검증한다."""
import copy
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import threading
import unittest

from playwright.sync_api import sync_playwright

from browser_support import browser_path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
from hist_crossmap_site import apply_hist_crossmap

CROSSMAP = ROOT / 'build' / 'hist_crossmap.json'
INDEX = ROOT / 'index.html'


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class HistoryCrossmapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads(CROSSMAP.read_text(encoding='utf-8'))
        html = INDEX.read_text(encoding='utf-8')
        m = re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', html, re.S)
        assert m, 'index.html data block missing'
        cls.site = json.loads(m.group(1).replace(r'<\/', '</'))

    def test_crossmap_parity_idempotency_and_curg(self):
        hmap = {'b22': self.site['hist'], 'b24': self.site['hist_es']}
        by_num = {
            'b22': {c['num']: c for c in self.site['b22']},
            'b24': {c['num']: c for c in self.site['b24']},
        }

        expected_blocks = 0
        for m in self.spec['mappings']:
            std, src, tgt = m['std'], m['src'], m['tgt']
            self.assertNotEqual(src, tgt)
            self.assertIn(tgt, by_num[std])
            self.assertTrue(by_num[std][tgt]['text'].strip(), f'Empty target {std}-{tgt}')
            tgt_h = hmap[std].get(tgt)
            self.assertIsNotNone(tgt_h, f'Missing target hist {std}-{tgt}')
            self.assertTrue(tgt_h.get('curg', '').strip(), f'Missing curg on {std}-{tgt}')
            for bi in m['bis']:
                expected_blocks += 1
                matched = [b for b in tgt_h['blocks'] if b.get('cross_from') == src and b.get('cross_bi') == bi]
                self.assertEqual(len(matched), 1, f'Expected 1 block for {std} {src}[{bi}]->{tgt}')
                self.assertEqual(matched[0]['g'], m['gists'][str(bi)])
                self.assertNotIn('scope', matched[0])

        actual_cross = sum(
            1
            for h in (self.site['hist'], self.site['hist_es'])
            for v in h.values()
            for b in v.get('blocks', [])
            if b.get('cross_from')
        )
        self.assertEqual(actual_cross, expected_blocks)

        # Idempotency check
        cloned = copy.deepcopy(self.site)
        apply_hist_crossmap(cloned)
        self.assertEqual(cloned['hist'], self.site['hist'])
        self.assertEqual(cloned['hist_es'], self.site['hist_es'])

    def test_key_domain_moved_provisions_present(self):
        hist = self.site['hist']
        hist_es = self.site['hist_es']

        # 17.2.8.7 바) <- 17.2.11.4 (비상운전등·비상용 표시등 4.1.2(7), 4.1.5(11))
        cx_87 = [b for b in hist['17.2.8.7']['blocks'] if b.get('cross_from') == '17.2.11.4']
        self.assertEqual(len(cx_87), 2)
        self.assertTrue(any('4.1.2(7)' in b['text'] and '비상운전등' in b['text'] for b in cx_87))

        # 17.2.8.1 <- 17.2.11.4 (승강장 비상용 표지)
        self.assertTrue(any(b.get('cross_from') == '17.2.11.4' for b in hist['17.2.8.1']['blocks']))

        # 17.2.8.8 <- 17.2.8.7 (4.1.2(8) 1차소방 지속압력)
        self.assertTrue(any(b.get('cross_from') == '17.2.8.7' for b in hist['17.2.8.8']['blocks']))

        # 17.1.5.4 (장애인용 10초 문열림) <- 17.1.1.1
        self.assertEqual(len([b for b in hist['17.1.5.4']['blocks'] if b.get('cross_from') == '17.1.1.1']), 2)

        # 9.6.1 <-> 9.6.2 2015 swap recovery
        self.assertTrue(any(b.get('cross_from') == '9.6.2' for b in hist['9.6.1']['blocks']))
        self.assertTrue(any(b.get('cross_from') == '9.6.1' for b in hist['9.6.2']['blocks']))

        # Cross-chapter moves
        self.assertTrue(any(b.get('cross_from') == '8.2.3.2' for b in hist['16.1.1.1']['blocks']))
        self.assertTrue(any(b.get('cross_from') == '6.6.7.1.1' for b in hist['9.8']['blocks']))
        self.assertTrue(any(b.get('cross_from') == '12.1.3' for b in hist['10.5.7.2']['blocks']))

        # b24 escalator: 5.3.5 <- 5.5.5.1 (4.3.2(11) 디딤판 상호간 틈새)
        self.assertEqual(len([b for b in hist_es['5.3.5']['blocks'] if b.get('cross_from') == '5.5.5.1']), 3)

    def test_published_page_crossmap_ui_search_and_popup(self):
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

                # 1) Search '비상운전등' -> 17.2.8.7 appears in results with 17.2.11.4 연계 pill
                page.locator('.srcbar .chip[data-src="b22"]').click()
                page.fill('#q', '비상운전등')
                page.locator('#q').press('Enter')
                page.wait_for_selector('#b22-17\\.2\\.8\\.7')
                card87 = page.locator('#b22-17\\.2\\.8\\.7')
                cx_pills = card87.locator('.hsum button.cx-pill[data-ref-ids="b22-17.2.11.4"]')
                self.assertEqual(cx_pills.count(), 2)
                self.assertIn('4.1.2(7)', card87.locator('.hsum').inner_text())

                # Open 적용 연혁 -> verify .hp.cross provenance note & full text + clickable source link
                card87.locator('button[data-hist="b22-17.2.8.7"]').click()
                self.assertEqual(card87.locator('.hist .hp.cross').count(), 2)
                self.assertIn('비상운전등이 점등', card87.locator('.hist').inner_text())
                card87.locator('.hist .hctx button[data-ref-ids="b22-17.2.11.4"]').first.click()
                page.wait_for_selector('.ref-window:not([hidden])')
                self.assertIn('17.2.11.4', page.locator('#ref-title').inner_text())
                page.locator('[data-ref-close]').click()

                # 2) Open 17.1.5.4 (previously 0 history) -> verify 17.1.1.1 연계 + non-empty 현행 + no mislinked old 16.1.2
                page.fill('#q', '10초 이상 문이 열린')
                page.locator('#q').press('Enter')
                page.wait_for_selector('#b22-17\\.1\\.5\\.4')
                card171 = page.locator('#b22-17\\.1\\.5\\.4')
                self.assertEqual(card171.locator('.hsum button.cx-pill[data-ref-ids="b22-17.1.1.1"]').count(), 2)
                self.assertTrue(card171.locator('.hsum li.cur .sg').inner_text().strip())
                # Ensure old clause number '16.1.2' inside cross summary gist was NOT mislinked to 2019 16.1.2
                self.assertEqual(card171.locator('.hsum li.cross .sg button.clause-ref').count(), 0)

                # Zero horizontal overflow on 390px and 320px
                for w in (390, 320):
                    page.set_viewport_size({'width': w, 'height': 844})
                    overflow = page.evaluate('document.documentElement.scrollWidth > document.documentElement.clientWidth')
                    self.assertFalse(overflow, f'Horizontal overflow at {w}px')

                self.assertEqual(errors, [])
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
