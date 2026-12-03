"""경사형 휠체어리프트(별표 27) 연혁집 PDF와 사이트 반영 정합성을 검증한다."""
import functools
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
import unittest

from playwright.sync_api import sync_playwright
import pymupdf

from browser_support import browser_path

ROOT = Path(__file__).resolve().parents[2]
BOOK_DATA = ROOT / 'build' / 'iwhl_book_data.json'
BOOK_AUDIT = ROOT / 'build' / 'iwhl-book-audit.json'
BOOK_PDF = ROOT / 'download' / 'iwhl-history-v1.0.pdf'
INDEX = ROOT / 'index.html'


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class InclinedWheelchairLiftTests(unittest.TestCase):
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
            {'b27': self.book['b27'], 'hist_b27': self.book['hist_b27']},
            ensure_ascii=False,
            sort_keys=True,
        ).encode('utf-8')
        expected_sha = hashlib.sha256(canonical).hexdigest()
        self.assertEqual(self.audit['canonical_sha256'], expected_sha)
        doc = pymupdf.open(BOOK_PDF)
        try:
            self.assertIn(f'kijun-b27-canonical-sha256:{expected_sha}', doc.metadata.get('keywords', ''))
            self.assertEqual(len(doc), self.audit['pages'])
            self.assertGreater(len(doc), 60)
        finally:
            doc.close()
        self.assertEqual(self.site['b27'], self.book['b27'])
        self.assertEqual(self.site['hist_b27'], self.book['hist_b27'])

    def test_all_official_editions_and_key_revisions_present(self):
        hist = self.book['hist_b27']
        # 2019-32 -> 2022-18: exact 5 component safety certification marking clauses
        marking_clauses = ['5.3.1.9', '5.3.6.3', '5.4.1.9', '5.4.4.6', '5.5.10.8']
        for num in marking_clauses:
            self.assertIn(num, hist, f'Missing 2019->2022 revision on {num}')
            self.assertEqual(hist[num]['cur']['d'], '2022.03.02')
            self.assertTrue(any(b['from'] == '2019.04.04' for b in hist[num]['blocks']))

        # 2015-86 8.16 비상경보장치 & 각 승강장 관리자 비상통화장치 신설
        b5516 = {b['from']: b['text'] for b in hist['5.5.16.1.1']['blocks']}
        self.assertIn('2015.05.13', b5516)
        self.assertIn('2013.09.15', b5516)
        self.assertIn('2001.10.19', b5516)
        self.assertIn('비상경보장치', b5516['2015.05.13'])
        self.assertIn('각 승강장에서 관리자와 통화할 수 있는 비상통화장치', b5516['2015.05.13'])
        self.assertNotIn('각 승강장에서 관리자와 통화', b5516['2013.09.15'])

        # 2002.12.04 부칙 제2조② 1:4 램프 경사도 경과조치
        b5645 = {b['from']: b['text'] for b in hist['5.6.4.5.1']['blocks']}
        self.assertIn('2013.09.15', b5645)
        self.assertIn('2002.12.04', b5645)
        self.assertIn('2001.10.19', b5645)
        self.assertIn('1:4', b5645['2002.12.04'])

        # 2001.10.19 3.6 첨부1 & 9 m/min speed
        b517 = {b['from']: b['text'] for b in hist['5.1.7']['blocks']}
        self.assertIn('2001.10.19', b517)
        self.assertIn('9m/min', b517['2001.10.19'].replace(' ', ''))
        self.assertTrue(any('3.6' in b['text'] for b in hist['1']['blocks']))

        # Every hist_b27 entry MUST attach to a clause with non-empty current standard text
        by_num = {c['num']: c for c in self.book['b27']}
        empties = [n for n in hist if not by_num.get(n, {}).get('text', '').strip()]
        self.assertEqual(empties, [], f'Empty-body parent headings in hist_b27: {empties}')

    def test_zero_pua_and_all_asset_files_exist(self):
        for c in self.book['b27']:
            for ch in c['text'] + c['title']:
                self.assertFalse(0xe000 <= ord(ch) <= 0xf8ff, f'PUA char in {c["id"]}')
        self.assertEqual(len(self.book['ref_assets']), 15)
        for key, asset in self.book['ref_assets'].items():
            self.assertIn(key, self.site['ref_assets'])
            for pg in asset['pages']:
                self.assertTrue((ROOT / 'fig' / pg['file']).exists(), f'Missing fig/{pg["file"]}')

    def test_published_page_iwhl_tab_history_fail_and_refs(self):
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

                chip = page.locator('.srcbar .chip[data-src="b27"]')
                self.assertEqual(chip.count(), 1)
                chip.click()
                page.wait_for_selector('.toc h2.t-b27')
                toc_items = page.locator('.tocitem[data-view="b27"]')
                self.assertGreaterEqual(toc_items.count(), 14)

                # Open 5.5 전기설비 및 전기기구 -> check zero empty-body cards + 5.5.16.1.1 history expansion
                page.locator('.tocitem[data-view="b27"][data-key="5.5"]').click()
                page.wait_for_selector('#b27-5\\.5\\.16\\.1\\.1')
                empty_bodies = page.locator('.card.b27').evaluate_all(
                    "es => es.filter(c => !(c.querySelector('.body')?.innerText || '').trim()).map(c => c.id)"
                )
                self.assertEqual(empty_bodies, [], f'Cards missing current standard text: {empty_bodies}')

                card_alarm = page.locator('#b27-5\\.5\\.16\\.1\\.1')
                self.assertIn('비상경보장치', card_alarm.locator('.body').inner_text())
                card_alarm.locator('button.hbtn[data-hist="b27-5.5.16.1.1"]').click()
                hist_text = card_alarm.locator('.hist').inner_text()
                self.assertIn('2015년 5월 13일', hist_text)
                self.assertIn('2013년 9월 15일', hist_text)
                self.assertIn('2001년 10월 19일', hist_text)
                self.assertNotIn('미시행', hist_text)

                # Check 별표27 failure criteria auto-attached to b27 cards
                fail_boxes = page.locator('.card.b27 .fsum')
                self.assertGreater(fail_boxes.count(), 0)

                # Check internal cross-reference popup resolves inside b27
                ref_btn = page.locator('#b27-5\\.5\\.10\\.1 button.clause-ref').first
                self.assertEqual(ref_btn.count(), 1)
                ref_btn.click()
                page.wait_for_selector('.ref-content')
                self.assertIn('경사형 휠체어리프트', page.locator('#ref-title').inner_text())
                page.locator('[data-ref-close]').click()

                # Open 5.6 카 -> check 5.6.4.5.1 (2002.12.04 경과조치 + 2001.10.19)
                page.locator('.vnav.top [data-totoc]').click()
                page.wait_for_selector('.toc h2.t-b27')
                page.locator('.tocitem[data-view="b27"][data-key="5.6"]').click()
                page.wait_for_selector('#b27-5\\.6\\.4\\.5\\.1')
                card_ramp = page.locator('#b27-5\\.6\\.4\\.5\\.1')
                card_ramp.locator('button.hbtn[data-hist="b27-5.6.4.5.1"]').click()
                ramp_hist = card_ramp.locator('.hist').inner_text()
                self.assertIn('2002년 12월 4일', ramp_hist)
                self.assertIn('1:4', ramp_hist)
                self.assertNotIn('미시행', ramp_hist)

                self.assertEqual(errors, [])
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
