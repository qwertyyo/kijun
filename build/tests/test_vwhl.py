"""수직형 휠체어리프트(별표 26) 연혁집 PDF와 사이트 반영 정합성을 검증한다."""
import hashlib
import json
from pathlib import Path
import re
import unittest

import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import threading

from playwright.sync_api import sync_playwright
import pymupdf

from browser_support import browser_path

ROOT = Path(__file__).resolve().parents[2]
BOOK_DATA = ROOT / 'build' / 'vwhl_book_data.json'
BOOK_AUDIT = ROOT / 'build' / 'vwhl-book-audit.json'
BOOK_PDF = ROOT / 'download' / 'vwhl-history-v1.0.pdf'
INDEX = ROOT / 'index.html'


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class VerticalWheelchairLiftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = json.loads(BOOK_DATA.read_text(encoding='utf-8'))
        cls.audit = json.loads(BOOK_AUDIT.read_text(encoding='utf-8'))
        html = INDEX.read_text(encoding='utf-8')
        m = re.search(r'<script[^>]*id="data"[^>]*>(.*?)</script>', html, re.S)
        assert m, 'index.html data block missing'
        cls.site = json.loads(m.group(1).replace(r'<\/', '</'))

    def test_pdf_and_site_share_exact_canonical_hash(self):
        canonical = json.dumps(
            {'b26': self.book['b26'], 'hist_b26': self.book['hist_b26']},
            ensure_ascii=False,
            sort_keys=True,
        ).encode('utf-8')
        expected_sha = hashlib.sha256(canonical).hexdigest()
        self.assertEqual(self.audit['canonical_sha256'], expected_sha)
        doc = pymupdf.open(BOOK_PDF)
        try:
            self.assertIn(f'kijun-b26-canonical-sha256:{expected_sha}', doc.metadata.get('keywords', ''))
            self.assertEqual(len(doc), self.audit['pages'])
            self.assertGreater(len(doc), 80)
        finally:
            doc.close()
        self.assertEqual(self.site['b26'], self.book['b26'])
        self.assertEqual(self.site['hist_b26'], self.book['hist_b26'])

    def test_all_official_editions_and_key_revisions_present(self):
        hist = self.book['hist_b26']
        marking_clauses = [
            '5.3.1.7', '5.3.2.4', '5.4.1.9', '5.4.5.4.6',
            '5.4.10.12.4', '5.4.10.13.3', '5.5.10.3.4', '5.5.12.3.3', '5.8.5.11',
        ]
        for num in marking_clauses:
            self.assertIn(num, hist, f'Missing 2019->2022 revision on {num}')
            self.assertEqual(hist[num]['cur']['d'], '2022.03.02')
            self.assertTrue(any(b['from'] == '2019.04.04' for b in hist[num]['blocks']))

        b554 = {b['from']: b['text'] for b in hist['5.5.4']['blocks']}
        self.assertIn('2015.05.13', b554)
        self.assertIn('2013.09.15', b554)
        self.assertIn('2 lx', b554['2015.05.13'])
        self.assertIn('1W', b554['2013.09.15'])

        b565 = {b['from']: b['text'] for b in hist['5.6.5']['blocks']}
        self.assertIn('2015.05.13', b565)
        self.assertIn('2013.09.15', b565)
        self.assertIn('2001.10.19', b565)
        self.assertNotIn('강화유리', b565['2015.05.13'])
        self.assertIn('강화유리', b565['2013.09.15'])

        b546 = {b['from']: b['text'] for b in hist['5.4.6.2.2.2.1']['blocks']}
        self.assertIn('40HRC', b546['2004.12.01'])
        self.assertNotIn('40HRC', b546['2001.10.19'])
        self.assertTrue(any('3.8' in b['text'] for b in hist['1']['blocks']))

        # Every hist_b26 entry MUST attach to a clause with non-empty current standard text
        by_num = {c['num']: c for c in self.book['b26']}
        empties = [n for n in hist if not by_num.get(n, {}).get('text', '').strip()]
        self.assertEqual(empties, [], f'Empty-body parent headings in hist_b26: {empties}')

    def test_zero_pua_and_all_asset_files_exist(self):
        for c in self.book['b26']:
            for ch in c['text'] + c['title']:
                self.assertFalse(0xe000 <= ord(ch) <= 0xf8ff, f'PUA char in {c["id"]}')
        for key, asset in self.book['ref_assets'].items():
            self.assertIn(key, self.site['ref_assets'])
            for pg in asset['pages']:
                self.assertTrue((ROOT / 'fig' / pg['file']).exists(), f'Missing fig/{pg["file"]}')

    def test_published_page_vwhl_tab_history_fail_and_refs(self):
        handler = functools.partial(_QuietHandler, directory=str(ROOT))
        srv = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
                page = browser.new_page(viewport={'width': 900, 'height': 900})
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.goto(f'http://127.0.0.1:{port}/index.html', wait_until='load')

                chip = page.locator('.srcbar .chip[data-src="b26"]')
                self.assertEqual(chip.count(), 1)
                chip.click()
                page.wait_for_selector('.toc h2.t-b26')
                toc_items = page.locator('.tocitem[data-view="b26"]')
                self.assertGreaterEqual(toc_items.count(), 15)

                # Open 5.4 구동기와 구동시스템 -> verify ZERO empty-body cards and 5.4.5.2.2 has full current text + history
                page.locator('.tocitem[data-view="b26"][data-key="5.4"]').click()
                page.wait_for_selector('#b26-5\\.4\\.5\\.2\\.2')
                self.assertEqual(page.locator('#b26-5\\.4\\.5').count(), 0)
                empty_bodies = page.locator('.card.b26').evaluate_all(
                    "es => es.filter(c => !(c.querySelector('.body')?.innerText || '').trim()).map(c => c.id)"
                )
                self.assertEqual(empty_bodies, [], f'Cards missing current standard text: {empty_bodies}')
                card_rope = page.locator('#b26-5\\.4\\.5\\.2\\.2')
                self.assertIn('6 ㎜', card_rope.locator('.body').inner_text())
                card_rope.locator('button.hbtn[data-hist="b26-5.4.5.2.2"]').click()
                self.assertIn('7.4.1', card_rope.locator('.hist').inner_text())

                # Back to TOC -> Open 5.5 전기설비 및 전기기구 -> check 5.5.4 history expansion (zero 미시행 bug!)
                page.locator('.vnav.top [data-totoc]').click()
                page.wait_for_selector('.toc h2.t-b26')
                page.locator('.tocitem[data-view="b26"][data-key="5.5"]').click()
                page.wait_for_selector('#b26-5\\.5\\.4')
                card_554 = page.locator('#b26-5\\.5\\.4')
                card_554.locator('button.hbtn[data-hist="b26-5.5.4"]').click()
                hist_text = card_554.locator('.hist').inner_text()
                self.assertIn('2015년 5월 13일', hist_text)
                self.assertIn('2013년 9월 15일', hist_text)
                self.assertNotIn('미시행', hist_text)

                # Check 별표26 failure criteria auto-attached to b26 cards
                fail_boxes = page.locator('.card.b26 .fsum')
                self.assertGreater(fail_boxes.count(), 0)

                # Check internal cross-reference popup (표 6 or clause ref) resolves inside b26
                ref_btn = page.locator('#b26-5\\.5\\.10\\.1\\.1 button.clause-ref').first
                self.assertEqual(ref_btn.count(), 1)
                ref_btn.click()
                page.wait_for_selector('.ref-content')
                self.assertIn('수직형 휠체어리프트', page.locator('#ref-title').inner_text())

                self.assertEqual(errors, [])
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
