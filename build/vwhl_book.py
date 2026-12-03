"""사이트와 동일한 단일 원본(vwhl_book_data.json)으로 수직형 휠체어리프트 안전기준 연혁집 PDF를 생성한다.

기존 엘리베이터·에스컬레이터 연혁집(build/hist_src/hist.pdf)의 시각 구조(표지 → 활용 안내·개정이력 →
목차 → 현행 별표 26 조문 + 조문 아래 '➥ 적용 연혁' 파란색/초록색 변경 표시 + 하단 점선)를 따르며,
오직 개정되는 공식 안전기준 고시 원문(2001.10.19.~2022.3.2.)만 수록한다.
"""
import argparse
from functools import lru_cache
import hashlib
from html import escape
import io
import json
import os
from pathlib import Path
import re

from PIL import Image as PILImage
import pymupdf
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image,
    LongTable,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
FIG_RE = re.compile(r'\x10([^|\x11]+)\|(\d+)\|(\d+)(?:\x0e([^\x11]*))?\x11')

# Color palette matching build/hist_src/hist.pdf (KOELSA 엘리베이터 연혁집)
COL_INK = colors.HexColor('#111111')
COL_MUTED = colors.HexColor('#555555')
COL_HIST_BLUE = colors.HexColor('#1638b8')
COL_HIST_HEAD = colors.HexColor('#0d2fa8')
COL_HIST_GREEN = '#007a3d'
COL_HIST_RED = '#c62828'
COL_HEAD_BG = colors.HexColor('#e4e7ef')
COL_BANNER_BG = colors.HexColor('#dff6f6')
COL_BANNER_LINE = colors.HexColor('#88b8b8')
COL_DOT = colors.HexColor('#7c879e')
COL_RULE = colors.HexColor('#c8cdd8')


class DottedRule(Flowable):
    def __init__(self, width=470, color=COL_DOT):
        super().__init__()
        self.width = width
        self.height = 6
        self.color = color

    def draw(self):
        self.canv.saveState()
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(0.6)
        self.canv.setDash(1.2, 2.0)
        self.canv.line(0, 3, self.width, 3)
        self.canv.restoreState()


class BookDoc(BaseDocTemplate):
    def beforeDocument(self):
        self.clause_pages = {}
        self._toc_seq = 0

    def afterFlowable(self, flow):
        if hasattr(flow, 'clause'):
            self.clause_pages[flow.clause] = self.page
        title = getattr(flow, 'toc_title', None)
        level = getattr(flow, 'toc_level', 0)
        if title:
            self._toc_seq += 1
            key = f'sec-{self._toc_seq}'
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, level=level)
            self.notify('TOCEntry', (level, markup(title), self.page, key))


def register_fonts():
    linux_nanum = Path('/usr/share/fonts/truetype/nanum')
    linux_dejavu = Path('/usr/share/fonts/truetype/dejavu')
    win_dir = Path(os.environ.get('KIJUN_FONT_DIR', 'C:/Windows/Fonts'))

    if (linux_nanum / 'NanumMyeongjo.ttf').exists():
        pdfmetrics.registerFont(TTFont('BookBody', str(linux_nanum / 'NanumMyeongjo.ttf')))
        pdfmetrics.registerFont(TTFont('BookBodyBold', str(linux_nanum / 'NanumMyeongjoBold.ttf')))
        pdfmetrics.registerFont(TTFont('BookSans', str(linux_nanum / 'NanumBarunGothic.ttf')))
        pdfmetrics.registerFont(TTFont('BookBold', str(linux_nanum / 'NanumBarunGothicBold.ttf')))
        pdfmetrics.registerFont(TTFont('BookSymbols', str(linux_dejavu / 'DejaVuSans.ttf')))
    else:
        pdfmetrics.registerFont(TTFont('BookBody', str(win_dir / 'batang.ttc'), subfontIndex=0))
        pdfmetrics.registerFont(TTFont('BookBodyBold', str(win_dir / 'malgunbd.ttf')))
        pdfmetrics.registerFont(TTFont('BookSans', str(win_dir / 'malgun.ttf')))
        pdfmetrics.registerFont(TTFont('BookBold', str(win_dir / 'malgunbd.ttf')))
        pdfmetrics.registerFont(TTFont('BookSymbols', str(win_dir / 'seguisym.ttf')))

    pdfmetrics.registerFontFamily('BookBody', normal='BookBody', bold='BookBodyBold')
    pdfmetrics.registerFontFamily('BookSans', normal='BookSans', bold='BookBold')


@lru_cache(maxsize=1)
def font_support():
    names = ('BookBody', 'BookBodyBold', 'BookSans', 'BookBold', 'BookSymbols')
    maps = {name: set(pdfmetrics.getFont(name).face.charToGlyph.keys()) for name in names}
    common = maps['BookBody'] & maps['BookBodyBold'] & maps['BookSans'] & maps['BookBold']
    return maps, common


def markup(text):
    """Ensure every Unicode glyph (Roman numerals, SI units, arrows, symbols) renders cleanly with zero tofu."""
    maps, common = font_support()
    out = []
    for ch in text:
        esc = escape(ch)
        if ord(ch) in common or ch.isspace():
            out.append(esc)
        else:
            font = next((n for n in ('BookSans', 'BookBody', 'BookSymbols', 'BookBold') if ord(ch) in maps[n]), None)
            if font is None:
                # Normalize rare Korean middle dot variants or dashes safely if truly absent
                fallback = {'‧': '·', 'ㆍ': '·', '―': '-', '─': '-', '∼': '~', 'Ω': 'Ω'}.get(ch)
                if fallback:
                    out.append(markup(fallback))
                    continue
                raise ValueError(f'PDF 글꼴에 없는 문자: {ch!r} (U+{ord(ch):04X})')
            out.append(f'<font name="{font}">{esc}</font>')
    return ''.join(out)


def hist_rich_text(text):
    """Render history block text with green (\\x01..\\x02) and red (\\x03..\\x04) inline markers."""
    # Strip any non-color control chars first
    cleaned = re.sub(r'[\x05-\x08\x0e-\x11]', '', text)
    parts = re.split(r'(\x01.*?\x02|\x03.*?\x04)', cleaned, flags=re.S)
    out = []
    for part in parts:
        if not part:
            continue
        if part.startswith('\x01') and part.endswith('\x02'):
            inner = markup(part[1:-1]).replace('\n', '<br/>')
            out.append(f'<font color="{COL_HIST_GREEN}"><b>{inner}</b></font>')
        elif part.startswith('\x03') and part.endswith('\x04'):
            inner = markup(part[1:-1]).replace('\n', '<br/>')
            out.append(f'<font color="{COL_HIST_RED}"><b>{inner}</b></font>')
        else:
            out.append(markup(part).replace('\n', '<br/>'))
    return ''.join(out)


def body_rich_text(text):
    plain = re.sub(r'[\x01-\x08\x0e-\x11]', '', text)
    return markup(plain).replace('\n', '<br/>')


def image_flow(filename, width, height, max_width=462, max_height=630):
    path = ROOT / 'fig' / filename
    if not path.exists():
        path = BASE / 'fig' / filename
    bitmap = PILImage.open(path).convert('RGB')
    stream = io.BytesIO()
    bitmap.save(stream, 'PNG')
    stream.seek(0)
    # Render at natural ~0.42pt per px (since cropped at 180 dpi -> 72/180 = 0.40) capped to frame
    scale = min(0.42, max_width / width, max_height / height)
    return Image(stream, width=width * scale, height=height * scale, hAlign='CENTER')


def render_contents(text, style, max_width=462, max_height=630):
    items = []
    pos = 0
    for m in FIG_RE.finditer(text):
        before = text[pos:m.start()].strip()
        if before:
            for para in before.split('\n'):
                if para.strip():
                    items.append(Paragraph(body_rich_text(para.strip()), style))
                else:
                    items.append(Spacer(1, 3))
        fname, w, h, _ = m.groups()
        items.append(Spacer(1, 3))
        items.append(image_flow(fname, int(w), int(h), max_width, max_height))
        items.append(Spacer(1, 5))
        pos = m.end()
    tail = text[pos:].strip()
    if tail:
        for para in tail.split('\n'):
            if para.strip():
                items.append(Paragraph(body_rich_text(para.strip()), style))
            else:
                items.append(Spacer(1, 3))
    return items


def history_block_flows(block, styles):
    """Build a KOELSA-style history block: shaded blue arrow header + blue sans body + green diffs + bottom dotted rule."""
    # Header strip: "➥  <head>" left-shaded, optional muted source/scope right
    head_html = f'<font color="#0d2fa8"><b>{markup("➥  " + block["head"])}</b></font>'
    src_parts = []
    if block.get('scope'):
        src_parts.append(f'상위 조항 {block["scope"]}')
    if block.get('source'):
        src_parts.append(block['source'])
    src = ' · '.join(src_parts)
    head_row = [
        Paragraph(head_html, styles['hist_head']),
        Paragraph(markup(src), styles['hist_src']) if src else Paragraph('', styles['hist_src']),
    ]
    rows = [head_row]
    for para in block['text'].split('\n'):
        if para.strip():
            rows.append([Paragraph(hist_rich_text(para.strip()), styles['hist_body']), ''])
        else:
            rows.append([Spacer(1, 3), ''])

    table = LongTable(rows, colWidths=[290, 174], repeatRows=1, hAlign='LEFT', splitByRow=1)
    style_cmds = [
        ('BACKGROUND', (0, 0), (0, 0), COL_HEAD_BG),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#f4f6fa')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (0, 0), 6),
        ('RIGHTPADDING', (0, 0), (0, 0), 6),
        ('LEFTPADDING', (1, 0), (1, 0), 6),
        ('RIGHTPADDING', (1, 0), (1, 0), 4),
        ('TOPPADDING', (0, 0), (-1, 0), 3),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 3),
        ('LEFTPADDING', (0, 1), (-1, -1), 10),
        ('RIGHTPADDING', (0, 1), (-1, -1), 4),
        ('TOPPADDING', (0, 1), (-1, -1), 1.5),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 1.5),
        ('LINEBELOW', (0, 0), (-1, 0), 0.5, COL_DOT),
    ]
    for r_idx in range(1, len(rows)):
        style_cmds.append(('SPAN', (0, r_idx), (1, r_idx)))
    if len(rows) > 1:
        style_cmds.append(('NOSPLIT', (0, 0), (-1, 1)))
    table.setStyle(TableStyle(style_cmds))
    return [Spacer(1, 3), table, DottedRule(464), Spacer(1, 5)]


def build_book(output):
    register_fonts()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    data = json.loads((BASE / 'vwhl_book_data.json').read_text(encoding='utf-8'))
    meta = data['meta']
    entries = data['b26']
    hist = data['hist_b26']

    styles = {
        'cover_top': ParagraphStyle('cover_top', fontName='BookSans', fontSize=12, leading=18, alignment=TA_CENTER, textColor=COL_MUTED),
        'cover_title': ParagraphStyle('cover_title', fontName='BookBold', fontSize=28, leading=40, alignment=TA_CENTER, textColor=COL_INK),
        'cover_sub': ParagraphStyle('cover_sub', fontName='BookSans', fontSize=14, leading=22, alignment=TA_CENTER, textColor=COL_HIST_HEAD),
        'cover_box': ParagraphStyle('cover_box', fontName='BookSans', fontSize=9.2, leading=15, textColor=COL_INK, wordWrap='CJK'),
        'banner': ParagraphStyle('banner', fontName='BookBold', fontSize=16, leading=24, alignment=TA_CENTER, textColor=COL_INK),
        'guide_h': ParagraphStyle('guide_h', fontName='BookBold', fontSize=11, leading=18, spaceBefore=10, spaceAfter=4, textColor=COL_INK),
        'guide_p': ParagraphStyle('guide_p', fontName='BookSans', fontSize=9.2, leading=15, leftIndent=12, spaceAfter=4, wordWrap='CJK', textColor=COL_INK),
        'tbl_hd': ParagraphStyle('tbl_hd', fontName='BookBold', fontSize=8.2, leading=12, alignment=TA_CENTER, textColor=COL_INK),
        'tbl_cell': ParagraphStyle('tbl_cell', fontName='BookSans', fontSize=8.0, leading=11.5, wordWrap='CJK', textColor=COL_INK),
        'doc_head': ParagraphStyle('doc_head', fontName='BookBold', fontSize=15, leading=22, alignment=TA_CENTER, spaceAfter=4, textColor=COL_INK),
        'doc_sub': ParagraphStyle('doc_sub', fontName='BookSans', fontSize=10, leading=15, alignment=TA_CENTER, spaceAfter=14, textColor=COL_MUTED),
        'chapter': ParagraphStyle('chapter', fontName='BookBold', fontSize=13, leading=20, spaceBefore=12, spaceAfter=6, keepWithNext=True, wordWrap='CJK', textColor=COL_INK),
        'sec_head': ParagraphStyle('sec_head', fontName='BookBodyBold', fontSize=10.8, leading=16, spaceBefore=8, spaceAfter=3, keepWithNext=True, wordWrap='CJK', textColor=COL_INK),
        'clause_head': ParagraphStyle('clause_head', fontName='BookBodyBold', fontSize=10.2, leading=15.5, spaceBefore=6, spaceAfter=2, keepWithNext=True, wordWrap='CJK', textColor=COL_INK),
        'body': ParagraphStyle('body', fontName='BookBody', fontSize=9.8, leading=15.5, leftIndent=8, spaceAfter=2.5, wordWrap='CJK', textColor=COL_INK),
        'cur_tag': ParagraphStyle('cur_tag', fontName='BookSans', fontSize=8.0, leading=12, leftIndent=8, spaceAfter=2, textColor=colors.HexColor('#00695c'), wordWrap='CJK'),
        'hist_head': ParagraphStyle('hist_head', fontName='BookBold', fontSize=8.3, leading=12.5, wordWrap='CJK', textColor=COL_HIST_HEAD),
        'hist_src': ParagraphStyle('hist_src', fontName='BookSans', fontSize=7.3, leading=11, alignment=2, wordWrap='CJK', textColor=COL_MUTED),
        'hist_body': ParagraphStyle('hist_body', fontName='BookSans', fontSize=8.2, leading=12.8, wordWrap='CJK', textColor=COL_HIST_BLUE),
    }

    width, height = A4
    doc = BookDoc(
        str(output),
        pagesize=A4,
        leftMargin=65,
        rightMargin=65,
        topMargin=58,
        bottomMargin=50,
        title='수직형 휠체어리프트 안전기준 연혁집 v1.0',
        author='',
        subject='행정안전부고시 제2022-18호 [별표 26] 수직형 휠체어리프트 안전기준 제·개정 연혁 (2001~2022)',
    )
    frame = Frame(65, 50, width - 130, height - 108, id='body', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    def on_page(canvas, document):
        if document.page == 1:
            return
        canvas.saveState()
        canvas.setFont('BookSans', 7.8)
        canvas.setFillColor(COL_MUTED)
        canvas.drawString(65, height - 34, '[별표 26] 수직형 휠체어리프트 안전기준 연혁집')
        canvas.drawRightString(width - 65, height - 34, 'KC 2050-55 : 2022 기준')
        canvas.setStrokeColor(COL_RULE)
        canvas.setLineWidth(0.5)
        canvas.line(65, height - 40, width - 65, height - 40)
        canvas.drawCentredString(width / 2, 26, str(document.page))
        canvas.restoreState()

    doc.addPageTemplates(PageTemplate(id='book', frames=frame, onPage=on_page))

    story = []

    # -----------------------------------------------------------------------
    # Page 1: Cover (표지)
    # -----------------------------------------------------------------------
    story.append(Spacer(1, 72))
    story.append(Paragraph(markup('[승강기안전부품 안전기준 및 승강기 안전기준] 별표 26'), styles['cover_top']))
    story.append(Spacer(1, 16))
    story.append(Paragraph(markup('승강기 안전기준 연혁집') + '<br/>' + markup('수직형 휠체어리프트'), styles['cover_title']))
    story.append(Spacer(1, 14))
    story.append(Paragraph(markup('KC 2050-55 : 2022 현행 기준 · v1.0'), styles['cover_sub']))
    story.append(Spacer(1, 56))

    cover_note_html = (
        markup('◆ 본 연혁집은 수직형 휠체어리프트 안전검사 시 관련 고시 내용에 따라 종전 안전기준을 '
               '적용할 경우 건축허가일 또는 시행일별 기준 원문을 확인하기 위한 자료입니다.')
        + '<br/><br/>'
        + markup('◆ 관련: 「승강기 설치검사 및 안전검사에 관한 운영규정」 <제2022-16호, 2022.03.02.> '
                 '제2조(판정기준의 경과조치) 제1항')
        + '<br/>'
        + markup('“이 고시 시행 전에 종전의 「승강기 안전검사기준」을 적용하여 검사를 받고 사용 중이거나 '
                 '건축허가가 진행 중인 승강기에 대해 설치검사 또는 안전검사를 하는 경우의 판정기준은 '
                 '종전의 검사기준을 적용할 수 있다.”')
    )
    cover_note = Table([[Paragraph(cover_note_html, styles['cover_box'])]], colWidths=[464])
    cover_note.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f6f8fc')),
        ('BOX', (0, 0), (-1, -1), 0.7, COL_RULE),
        ('LEFTPADDING', (0, 0), (-1, -1), 14),
        ('RIGHTPADDING', (0, 0), (-1, -1), 14),
        ('TOPPADDING', (0, 0), (-1, -1), 12),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
    ]))
    story.append(cover_note)
    story.append(Spacer(1, 120))
    story.append(Paragraph(markup('수록 범위: 2001. 10. 19. 최초 시행 ~ 2022. 3. 2. 현행 (개정 안전기준 고시 원문 기준)'), styles['cover_top']))
    story.append(PageBreak())

    # -----------------------------------------------------------------------
    # Page 2: 안전기준 연혁집 활용 안내 + 제·개정 이력표
    # -----------------------------------------------------------------------
    banner = Table([[Paragraph(markup('안전기준 연혁집 활용 안내'), styles['banner'])]], colWidths=[464])
    banner.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COL_BANNER_BG),
        ('BOX', (0, 0), (-1, -1), 0.8, COL_BANNER_LINE),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(banner)
    story.append(Spacer(1, 10))

    story.append(Paragraph(markup('□ 일반사항'), styles['guide_h']))
    story.append(Paragraph(markup(
        '○ 이 연혁집은 「승강기안전부품 안전기준 및 승강기 안전기준」 [별표 26] 수직형 휠체어리프트 '
        '안전기준의 연도별 개정 변천 과정을 쉽게 확인할 수 있도록 공식 고시 원문만으로 정리한 자료입니다.'
    ), styles['guide_p']))
    story.append(Paragraph(markup(
        '○ 본 자료는 이해를 돕기 위한 참고용이며, 내용 해석과 현장 적용 시에는 반드시 국가법령정보센터에 '
        '고시된 「승강기안전부품 안전기준 및 승강기 안전기준」 [별표 26], 종전 「승강기 검사기준」 [별표 6] '
        '및 구 「승강기검사기준」 [3.7 첨부 2, 3.8] 고시 원문을 대조하여 확인하시기 바랍니다.'
    ), styles['guide_p']))

    story.append(Paragraph(markup('□ 연혁집 활용 안내 (표기 범례)'), styles['guide_h']))
    story.append(Paragraph(
        markup('○ 현행 조문은 바탕 계열(검정색)으로, 해당 조문에 대응하는 종전 기준은 바로 아래 ')
        + f'<font color="#0d2fa8"><b>{markup("➥ 적용 시점")}</b></font>'
        + markup(' 회색 표제와 파란색 고딕체로 배치하였습니다.'),
        styles['guide_p'],
    ))
    story.append(Paragraph(
        markup('○ 개정으로 직전 기준에서 변경된 핵심 문구는 ')
        + f'<font color="{COL_HIST_GREEN}"><b>{markup("초록색")}</b></font>'
        + markup('으로 표시하였습니다. (전면 개편 또는 문장 전체 수정 시에는 별도 색상을 구분하지 않습니다.)'),
        styles['guide_p'],
    ))
    story.append(Paragraph(markup('○ 일부 과거 기준의 용어나 표현(예: 플랫폼, 제동기, 도어, 화이널리미트스위치 등)은 당시 고시 원문을 그대로 유지하였습니다.'), styles['guide_p']))
    story.append(Paragraph(markup('○ 2001. 10. 19. 시행 구 「승강기검사기준」 [첨부 2](승강행정 4m 이하)는 2013. 9. 15. [별표 6]의 모태가 되므로, 실질적 기술 요건 변경 조항 및 2002·2004년 개정 조항, 2013. 9. 15. 삭제된 3.8(승강행정 4m 초과 12m 이하) 조항을 해당 현행 조문 아래에 수록하였습니다.'), styles['guide_p']))

    story.append(Paragraph(markup('□ 수록 고시 및 제·개정 이력'), styles['guide_h']))
    ed_rows = [[
        Paragraph(markup('시행일'), styles['tbl_hd']),
        Paragraph(markup('고시명 / 번호'), styles['tbl_hd']),
        Paragraph(markup('구분'), styles['tbl_hd']),
        Paragraph(markup('수록 기준 및 주요 개정 내용'), styles['tbl_hd']),
    ]]
    for ed in meta['editions']:
        ed_rows.append([
            Paragraph(markup(ed['date']), styles['tbl_cell']),
            Paragraph(markup(ed['notice']), styles['tbl_cell']),
            Paragraph(markup(ed['type']), styles['tbl_cell']),
            Paragraph(markup(f'{ed["ref"]} — {ed["note"]}'), styles['tbl_cell']),
        ])
    ed_tbl = Table(ed_rows, colWidths=[56, 118, 56, 234], hAlign='LEFT')
    ed_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), COL_HEAD_BG),
        ('GRID', (0, 0), (-1, -1), 0.4, COL_RULE),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(ed_tbl)
    story.append(PageBreak())

    # -----------------------------------------------------------------------
    # Page 3: 목차 (CONTENTS)
    # -----------------------------------------------------------------------
    toc = TableOfContents()
    toc.dotsMinLevel = 0
    toc.levelStyles = [
        ParagraphStyle('toc0', fontName='BookBold', fontSize=9.8, leading=18, leftIndent=0, rightIndent=22, wordWrap='CJK'),
        ParagraphStyle('toc1', fontName='BookSans', fontSize=9.0, leading=15.5, leftIndent=16, rightIndent=22, wordWrap='CJK'),
    ]
    story.append(Paragraph(markup('목  차'), styles['doc_head']))
    story.append(Spacer(1, 8))
    story.append(toc)
    story.append(PageBreak())

    # -----------------------------------------------------------------------
    # Main Body: 현행 [별표 26] 전 조문 + 조문별 연혁 블록
    # -----------------------------------------------------------------------
    story.append(Paragraph(markup('[별표 26] 수직형 휠체어리프트 안전기준(제4조제5호 관련)'), styles['doc_head']))
    story.append(Paragraph(markup('KC 2050-55 : 2022  (행정안전부고시 제2022-18호, 2022. 3. 2. 시행)'), styles['doc_sub']))

    used_images = []
    for entry in entries:
        num = entry['num']
        title = entry['title']
        is_chapter = '.' not in num
        is_major_sec = num.count('.') == 1 and num.split('.')[0] == '5' and bool(title)

        if is_chapter and num not in ('1', '2', '4'):
            if story and not isinstance(story[-1], PageBreak):
                story.append(PageBreak())

        prefix = f'부속서 {num}' if num in ('Ⅰ', 'Ⅱ', 'Ⅲ', 'Ⅳ') else num
        head_label = f'{prefix}  {title}'.strip() if title else prefix

        if is_chapter:
            p = Paragraph(markup(head_label), styles['chapter'])
            p.toc_title = head_label
            p.toc_level = 0
        elif is_major_sec:
            p = Paragraph(markup(head_label), styles['sec_head'])
            p.toc_title = head_label
            p.toc_level = 1
        elif title:
            p = Paragraph(markup(head_label), styles['clause_head'])
        else:
            # Inline-body clause without separate heading title: merge num + first paragraph cleanly!
            p = None

        if p is not None:
            p.clause = num
            story.append(p)

        text = entry['text']
        if text:
            if p is None:
                # Prepend clause number in bold to first line of text
                first_nl = text.find('\n')
                if first_nl == -1:
                    first_line, rest = text, ''
                else:
                    first_line, rest = text[:first_nl], text[first_nl + 1:]
                first_p = Paragraph(f'<b>{markup(num)}</b>  {body_rich_text(first_line)}', styles['body'])
                first_p.clause = num
                story.append(first_p)
                if rest.strip():
                    story.extend(render_contents(rest, styles['body']))
            else:
                story.extend(render_contents(text, styles['body']))
            used_images.extend(m[0] for m in FIG_RE.findall(text))

        # Attach history blocks right beneath this clause
        h = hist.get(num)
        if h and h.get('blocks'):
            # Show explicit current effective date tag when revised in 2022-18 (or non-default)
            cur_obj = h.get('cur')
            cur_label = cur_obj.get('raw', '') if isinstance(cur_obj, dict) else (cur_obj or '')
            if '2022년 3월 2일' in cur_label:
                story.append(Paragraph(markup(f'<{cur_label}>'), styles['cur_tag']))
            for block in h['blocks']:
                story.extend(history_block_flows(block, styles))

    doc.multiBuild(story)

    # Stamp canonical SHA-256 into PDF metadata for automated parity verification
    canonical = json.dumps({'b26': entries, 'hist_b26': hist}, ensure_ascii=False, sort_keys=True).encode('utf-8')
    canonical_sha = hashlib.sha256(canonical).hexdigest()

    pdf = pymupdf.open(output)
    md = pdf.metadata
    md['keywords'] = f'kijun-b26-canonical-sha256:{canonical_sha}'
    pdf.set_metadata(md)
    tmp = output.with_name(output.stem + '.tmp.pdf')
    pdf.save(tmp, garbage=4, deflate=True)
    pages = len(pdf)
    pdf.close()
    tmp.replace(output)

    report = {
        'version': meta['version'],
        'output': str(output.relative_to(ROOT)),
        'pages': pages,
        'clauses': len(entries),
        'clauses_with_history': len(hist),
        'history_blocks': sum(len(v['blocks']) for v in hist.values()),
        'images': len(used_images),
        'canonical_sha256': canonical_sha,
        'pdf_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
        'clause_pages': doc.clause_pages,
    }
    (BASE / 'vwhl-book-audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = {k: v for k, v in report.items() if k != 'clause_pages'}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=str(ROOT / 'download' / 'vwhl-history-v1.0.pdf'))
    args = parser.parse_args()
    build_book(args.output)
