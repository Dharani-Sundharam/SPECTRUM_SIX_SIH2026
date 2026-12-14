"""
Convert paper/main.tex into an editable, IEEE-styled Word file (paper/Varunetra_paper.docx).

- Equations become native Word equations (LaTeX -> MathML -> OMML via Office's MML2OMML.XSL).
- Citations / figure / table / equation numbers are taken from main.aux and main.bbl,
  so run pdflatex + bibtex first.
- Figures use the PNG/JPG files in paper/figures (PDF plots are rasterised at 300 dpi);
  the TikZ block diagram is cropped from main.pdf.

Usage:  python tools/make_docx.py
"""
import os
import re
import sys

import fitz
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from latex2mathml.converter import convert as l2mml
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
PAPER = os.path.abspath(os.path.join(HERE, ".."))
FIG = os.path.join(PAPER, "figures")
BUILD = os.path.join(PAPER, "tools", "_docx_assets")
os.makedirs(BUILD, exist_ok=True)
OUT = os.path.join(PAPER, "Varunetra_paper.docx")

XSL = r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL"
_xslt = etree.XSLT(etree.parse(XSL))

COL_W = 3.5          # inches, IEEE two-column width on US Letter
FONT = "Times New Roman"

tex = open(os.path.join(PAPER, "main.tex"), encoding="utf-8").read()
aux = open(os.path.join(PAPER, "main.aux"), encoding="utf-8").read()
bbl = open(os.path.join(PAPER, "main.bbl"), encoding="utf-8").read()

LABELS = {m.group(1): m.group(2) for m in re.finditer(r"\\newlabel\{([^}]+)\}\{\{([^}]*)\}", aux)}
CITE = {k: i + 1 for i, k in enumerate(re.findall(r"\\bibitem\{([^}]+)\}", bbl))}


# ----------------------------------------------------------------------------- helpers
def braced(s, i):
    """s[i] == '{' -> (content, index after closing brace)."""
    assert s[i] == "{", s[i:i + 30]
    depth, j = 0, i
    while True:
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1


def unit(u):
    u = u.replace("\\micro\\second", "µs").replace("\\micro", "µ").replace("\\second", "s")
    u = u.replace("k\\ohm", "kΩ").replace("\\ohm", "Ω").replace("\\percent", "%")
    return u.replace("\\", "")


def expand_macros(s, in_math=False):
    """Replace siunitx / ref / cite macros with plain text."""
    out, i = [], 0
    while i < len(s):
        if s.startswith("\\SIrange", i):
            a, j = braced(s, i + 8); b, j = braced(s, j); u, j = braced(s, j)
            out.append(f"\\text{{{a}–{b} {unit(u)}}}" if in_math else f"{a}–{b}\u00a0{unit(u)}")
            i = j
        elif s.startswith("\\SI{", i):
            a, j = braced(s, i + 3); u, j = braced(s, j)
            if not in_math:
                a = a.replace("-", "−")
            uu = unit(u)
            sep = "" if uu == "%" else "\u00a0"
            out.append(f"{a}\\,\\text{{{uu}}}" if in_math else f"{a}{sep}{uu}")
            i = j
        elif s.startswith("\\si{", i):
            u, j = braced(s, i + 3)
            out.append(unit(u)); i = j
        elif s.startswith("\\num{", i):
            a, j = braced(s, i + 4)
            out.append(a); i = j
        elif s.startswith("\\cite{", i):
            a, j = braced(s, i + 5)
            out.append(", ".join(f"[{CITE[k.strip()]}]" for k in a.split(","))); i = j
        elif s.startswith("\\ref{", i):
            a, j = braced(s, i + 4)
            out.append(LABELS.get(a, "??")); i = j
        else:
            out.append(s[i]); i += 1
    return "".join(out)


def clean_text(s):
    s = re.sub(r"(?<!\\)%.*", "", s)                     # comments
    s = expand_macros(s)
    rep = [("~", "\u00a0"), ("---", "—"), ("--", "–"), ("``", "“"), ("''", "”"),
           ("\\ ", " "), ("\\,", "\u2009"), ("\\%", "%"), ("\\$", "$"), ("\\&", "&"),
           ("\\quad", "  "), ("{,}", ","), ("i.e.\\ ", "i.e. "), ("e.g.\\ ", "e.g. "),
           ("\\_", "_"), ("\\textbackslash", "\\")]
    for a, b in rep:
        s = s.replace(a, b)
    s = re.sub(r"\s+", " ", s)
    return s


def omml(latex):
    latex = expand_macros(latex, in_math=True)
    latex = latex.replace("\\tfrac", "\\frac").replace("\\big(", "(").replace("\\big)", ")")
    latex = latex.replace("\\!", "").replace("\\qquad", "\\;\\;\\;\\;")
    latex = re.sub(r"\\(left|right)(?![a-zA-Z])", "", latex)
    latex = re.sub(r"\\label\{[^}]*\}", "", latex)
    mml = l2mml(latex.strip())
    return _xslt(etree.fromstring(mml.encode())).getroot()


# ----------------------------------------------------------------------------- rich runs
def add_rich(par, s, size=10, bold=False, italic=False):
    """Add LaTeX-ish inline text (with $math$, \\emph, \\textit, \\texttt, \\textbf) to a paragraph."""
    s = re.sub(r"(?<!\\)%.*", "", s)
    i, buf = 0, []

    def flush():
        if buf:
            t = clean_text("".join(buf))
            if t:
                r = par.add_run(t)
                r.font.size = Pt(size); r.bold = bold; r.italic = italic
            buf.clear()

    while i < len(s):
        if s[i] == "$" and (i == 0 or s[i - 1] != "\\"):
            j = s.index("$", i + 1)
            flush()
            par._p.append(omml(s[i + 1:j]))
            i = j + 1
            continue
        m = re.match(r"\\(emph|textit|texttt|textbf)\{", s[i:])
        if m:
            flush()
            inner, j = braced(s, i + len(m.group(0)) - 1)
            kind = m.group(1)
            add_rich(par, inner, size=size, bold=bold or kind == "textbf",
                     italic=(not italic) if kind in ("emph", "textit") else italic)
            if kind == "texttt":
                par.runs[-1].font.name = "Courier New"
            i = j
            continue
        buf.append(s[i]); i += 1
    flush()


def para(doc, style="body", align=None):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(0); pf.space_after = Pt(0); pf.line_spacing = 1.0
    if style == "body":
        pf.first_line_indent = Inches(0.2)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if align is not None:
        p.alignment = align
    return p


# ----------------------------------------------------------------------------- figures
def png_of(fname):
    path = os.path.join(FIG, fname)
    if fname.lower().endswith(".pdf"):
        out = os.path.join(BUILD, fname[:-4] + ".png")
        d = fitz.open(path)
        d[0].get_pixmap(dpi=300).save(out)
        return out
    return path


def arch_png():
    """Crop the TikZ block diagram (Fig. 1) out of the compiled PDF."""
    d = fitz.open(os.path.join(PAPER, "main.pdf"))
    for page in d:
        hits = page.search_for("Fig. 1.")
        if hits:
            cap = hits[0]
            x0 = page.rect.width / 2 if cap.x0 > page.rect.width / 2 - 20 else 40
            x1 = x0 + page.rect.width / 2 - 40
            clip = fitz.Rect(x0, 50, x1, cap.y0 - 4)
            out = os.path.join(BUILD, "fig_arch.png")
            page.get_pixmap(dpi=300, clip=clip).save(out)
            return out
    raise RuntimeError("Fig. 1 not found in main.pdf")


def caption(doc, label_text, body, size=8):
    p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    p.paragraph_format.space_before = Pt(3); p.paragraph_format.space_after = Pt(8)
    r = p.add_run(label_text + " "); r.font.size = Pt(size)
    add_rich(p, body, size=size)


def no_borders(table):
    tbl = table._tbl
    tblPr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for b in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{b}"); e.set(qn("w:val"), "nil"); borders.append(e)
    tblPr.append(borders)


def figure(doc, block):
    lab = re.search(r"\\label\{([^}]+)\}", block).group(1)
    capm = re.search(r"\\caption\{", block)
    cap, _ = braced(block, capm.end() - 1)
    num = LABELS[lab]
    if "tikzpicture" in block:
        items = [(None, 1.0, arch_png())]
    else:
        items = []
        for m in re.finditer(r"\\subfloat\[(.*?)\]\{\\includegraphics\[width=([\d.]*)\\columnwidth\]\{([^}]+)\}\}", block):
            items.append((m.group(1), float(m.group(2) or 1), png_of(m.group(3))))
        if not items:
            m = re.search(r"\\includegraphics\[width=([\d.]*)\\columnwidth\]\{([^}]+)\}", block)
            items.append((None, float(m.group(1) or 1), png_of(m.group(2))))
    # group into rows whose widths sum to <= 1
    rows, cur, w = [], [], 0
    for it in items:
        if cur and w + it[1] > 1.001:
            rows.append(cur); cur, w = [], 0
        cur.append(it); w += it[1]
    rows.append(cur)
    letters = iter("abcdefgh")
    for row in rows:
        if len(row) == 1:
            sub, wf, img = row[0]
            p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.keep_with_next = True
            p.add_run().add_picture(img, width=Inches(COL_W * min(wf, 1.0)))
            if sub:
                sp = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
                sp.paragraph_format.keep_with_next = True
                r = sp.add_run(f"({next(letters)}) "); r.font.size = Pt(8)
                add_rich(sp, sub, size=8)
        else:
            t = doc.add_table(rows=2, cols=len(row))
            t.alignment = WD_TABLE_ALIGNMENT.CENTER
            no_borders(t)
            for c, (sub, wf, img) in enumerate(row):
                cw = COL_W / len(row)
                for rr in range(2):
                    t.cell(rr, c).width = Inches(cw)
                cp = t.cell(0, c).paragraphs[0]
                cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cp.add_run().add_picture(img, width=Inches(cw - 0.08))
                sp = t.cell(1, c).paragraphs[0]
                sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = sp.add_run(f"({next(letters)}) "); r.font.size = Pt(8)
                add_rich(sp, sub or "", size=8)
    caption(doc, f"Fig. {num}.", cap)


# ----------------------------------------------------------------------------- tables
def table_env(doc, block):
    lab = re.search(r"\\label\{([^}]+)\}", block).group(1)
    cap, _ = braced(block, re.search(r"\\caption\{", block).end() - 1)
    p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(f"TABLE {LABELS[lab]}"); r.font.size = Pt(8)
    p2 = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
    p2.paragraph_format.space_after = Pt(4)
    p2.paragraph_format.keep_with_next = True
    add_rich(p2, cap, size=8)
    for run in p2.runs:
        run.font.small_caps = True

    body = block[block.index("\\begin{tabular}"):block.index("\\end{tabular}")]
    _spec, _k = braced(body, body.index("{", body.index("{tabular}") + 9))
    body = body[_k:]       # drop column spec
    body = re.sub(r"\\(toprule|midrule|bottomrule)", "", body)
    body = re.sub(r"\\cmidrule\([^)]*\)\{[^}]*\}", "", body)
    footnotes, rows = [], []
    for raw in [x for x in body.split("\\\\")]:
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith("\\multicolumn{4}") and "footnotesize" in raw:
            inner, _ = braced(raw, raw.index("{", raw.index("@{}l@{}") + 7))
            footnotes.append(inner.replace("\\footnotesize", "").strip()); continue
        cells = []
        for c in re.split(r"(?<!\\)&", raw):
            c = c.strip()
            m = re.match(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{", c)
            if m:
                inner, _ = braced(c, m.end() - 1)
                cells.append((inner, int(m.group(1))))
            else:
                cells.append((c, 1))
        rows.append(cells)
    ncol = max(sum(span for _, span in r) for r in rows)
    t = doc.add_table(rows=len(rows), cols=ncol)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    no_borders(t)
    for ri, cells in enumerate(rows):
        ci = 0
        for text, span in cells:
            cell = t.cell(ri, ci)
            if span > 1:
                cell = cell.merge(t.cell(ri, ci + span - 1))
            cp = cell.paragraphs[0]
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER if ci > 0 or ncol > 4 else WD_ALIGN_PARAGRAPH.LEFT
            add_rich(cp, text, size=8)
            ci += span
    # top/bottom rules like booktabs
    for ri in (0, len(rows) - 1):
        for cell in t.rows[ri].cells:
            tcPr = cell._tc.get_or_add_tcPr()
            b = OxmlElement("w:tcBorders")
            e = OxmlElement("w:top" if ri == 0 else "w:bottom")
            e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "6")
            b.append(e); tcPr.append(b)
    for fn in footnotes:
        fp = para(doc, style="none")
        add_rich(fp, fn, size=7)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ----------------------------------------------------------------------------- algorithm
def algorithm(doc, block):
    lines = re.findall(r"\\(STATE|FOR|ENDFOR)[ \t]*(\{.*\}|.*)", block)
    n, indent = 0, 0
    for kind, rest in lines:
        n += 1
        if kind == "ENDFOR":
            indent -= 1; txt = "\\textbf{end for}"
        elif kind == "FOR":
            inner = rest.strip()[1:-1].replace("\\TO", "\\textbf{to}")
            txt = f"\\textbf{{for}} {inner} \\textbf{{do}}"
        else:
            txt = rest.strip()
        p = para(doc, style="none")
        p.paragraph_format.left_indent = Inches(0.15 * (indent + 1))
        r = p.add_run(f"{n}: "); r.font.size = Pt(7)
        add_rich(p, txt, size=9)
        if kind == "FOR":
            indent += 1


# ----------------------------------------------------------------------------- equations
EQN = [0]


def equation(doc, latex):
    EQN[0] += 1
    p = para(doc, style="none")
    p.paragraph_format.space_before = Pt(4); p.paragraph_format.space_after = Pt(4)
    ts = p.paragraph_format.tab_stops
    ts.add_tab_stop(Inches(COL_W / 2), WD_TAB_ALIGNMENT.CENTER)
    ts.add_tab_stop(Inches(COL_W - 0.02), WD_TAB_ALIGNMENT.RIGHT)
    p.add_run("\t")
    p._p.append(omml(latex))
    r = p.add_run(f"\t({EQN[0]})"); r.font.size = Pt(10)


# ----------------------------------------------------------------------------- body walker
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def heading(doc, text, level, numbered=True, state={"sec": 0, "sub": 0}):
    if level == 1:
        p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
        p.paragraph_format.space_before = Pt(8); p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True
        label = ""
        if numbered:
            label = ROMAN[state["sec"]] + ". "
            state["sec"] += 1; state["sub"] = 0
        r = p.add_run(label); r.font.size = Pt(10)
        add_rich(p, text, size=10)
        for run in p.runs:
            run.font.small_caps = True
    else:
        p = para(doc, style="none")
        p.paragraph_format.space_before = Pt(6); p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.keep_with_next = True
        r = p.add_run(chr(ord("A") + state["sub"]) + ". "); r.font.size = Pt(10); r.italic = True
        state["sub"] += 1
        add_rich(p, text, size=10, italic=True)


def text_block(doc, s, indent=True):
    """A run of body text that may contain inline equations / lists / algorithms."""
    pos = 0
    pat = re.compile(r"\\begin\{(equation|itemize|enumerate|algorithmic)\}(\[[^\]]*\])?(.*?)\\end\{\1\}", re.S)
    first = True
    for m in pat.finditer(s):
        pre = s[pos:m.start()].strip()
        if pre:
            p = para(doc)
            if not (indent and first):
                p.paragraph_format.first_line_indent = Inches(0 if not first else 0.2)
            add_rich(p, pre)
        kind, inner = m.group(1), m.group(3)
        if kind == "equation":
            equation(doc, inner)
        elif kind == "algorithmic":
            algorithm(doc, inner)
        else:
            items = [x.strip() for x in re.split(r"\\item", inner) if x.strip()]
            for k, it in enumerate(items):
                p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
                p.paragraph_format.left_indent = Inches(0.3)
                p.paragraph_format.first_line_indent = Inches(-0.18)
                mark = f"{k + 1})\t" if kind == "enumerate" else "•\t"
                p.paragraph_format.tab_stops.add_tab_stop(Inches(0.3))
                r = p.add_run(mark); r.font.size = Pt(10)
                add_rich(p, it)
        pos = m.end()
        first = False
    rest = s[pos:].strip()
    if rest:
        p = para(doc)
        if not first:
            p.paragraph_format.first_line_indent = Inches(0)
        add_rich(p, rest)


def references(doc):
    heading(doc, "References", 1, numbered=False)
    body = bbl[bbl.index("\\bibitem"):bbl.index("\\end{thebibliography}")]
    for ent in body.split("\\bibitem")[1:]:
        key, j = braced(ent, ent.index("{"))
        txt = ent[j:]
        txt = re.sub(r"\\hskip[^\\]*\\relax", " ", txt)
        txt = re.sub(r"\\BIBentry\w+", "", txt).replace("\\newblock", "")
        for _ in range(3):   # drop protective braces, keep macro arguments such as \emph{...}
            txt = re.sub(r"(?<![A-Za-z])\{([^{}\\]*)\}", r"\1", txt)
        p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        p.paragraph_format.left_indent = Inches(0.3)
        p.paragraph_format.first_line_indent = Inches(-0.3)
        p.paragraph_format.tab_stops.add_tab_stop(Inches(0.3))
        r = p.add_run(f"[{CITE[key]}]\t"); r.font.size = Pt(8)
        add_rich(p, txt.strip(), size=8)


# ----------------------------------------------------------------------------- build
def main():
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = FONT; st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.625)
    sec.top_margin, sec.bottom_margin = Inches(0.75), Inches(1.0)

    # ---- title
    title, _ = braced(tex, tex.index("\\title{") + 6)
    p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.CENTER)
    p.paragraph_format.space_after = Pt(12)
    r = p.add_run(clean_text(title)); r.font.size = Pt(24)

    # ---- authors (3-column borderless table)
    auth, _ = braced(tex, tex.index("\\author{") + 7)
    blocks = [b.strip() for b in auth.split("\\and")]
    t = doc.add_table(rows=1, cols=len(blocks))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    no_borders(t)
    for c, b in enumerate(blocks):
        name, _ = braced(b, b.index("\\IEEEauthorblockN{") + 17)
        aff, _ = braced(b, b.index("\\IEEEauthorblockA{") + 17)
        cp = t.cell(0, c).paragraphs[0]; cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = cp.add_run(clean_text(name)); r.font.size = Pt(11)
        for line in aff.split("\\\\"):
            lp = t.cell(0, c).add_paragraph(); lp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_rich(lp, line.strip(), size=9)
    doc.add_paragraph()

    # ---- switch to two columns
    new = doc.add_section(WD_SECTION.CONTINUOUS)
    cols = new._sectPr.xpath("./w:cols")
    c = cols[0] if cols else OxmlElement("w:cols")
    c.set(qn("w:num"), "2"); c.set(qn("w:space"), "360")
    if not cols:
        new._sectPr.append(c)

    # ---- abstract + keywords
    ab = tex[tex.index("\\begin{abstract}") + 16:tex.index("\\end{abstract}")]
    p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    r = p.add_run("Abstract—"); r.bold = True; r.italic = True; r.font.size = Pt(9)
    add_rich(p, ab.strip(), size=9, bold=True)
    kw = tex[tex.index("\\begin{IEEEkeywords}") + 20:tex.index("\\end{IEEEkeywords}")]
    p = para(doc, style="none", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    p.paragraph_format.space_before = Pt(4)
    r = p.add_run("Index Terms—"); r.bold = True; r.italic = True; r.font.size = Pt(9)
    add_rich(p, kw.strip(), size=9, bold=True)

    # ---- body
    body = tex[tex.index("\\end{IEEEkeywords}") + 18:tex.index("\\bibliographystyle")]
    body = "\n".join(l for l in body.split("\n") if not l.lstrip().startswith("%"))
    token = re.compile(r"\\section\*?\{|\\subsection\{|\\begin\{figure\}|\\begin\{table\}")
    pos = 0
    while True:
        m = token.search(body, pos)
        chunk = body[pos:m.start() if m else len(body)]
        for blk in re.split(r"\n\s*\n", chunk):
            blk = re.sub(r"\\label\{[^}]*\}", "", blk) if "\\begin{equation}" not in blk else blk
            if blk.strip():
                text_block(doc, blk.strip())
        if not m:
            break
        tok = m.group(0)
        if tok.startswith("\\section"):
            name, j = braced(body, m.end() - 1)
            heading(doc, name, 1, numbered=not tok.startswith("\\section*"))
            pos = j
        elif tok.startswith("\\subsection"):
            name, j = braced(body, m.end() - 1)
            heading(doc, name, 2)
            pos = j
        elif tok.startswith("\\begin{figure"):
            j = body.index("\\end{figure}", m.end())
            figure(doc, body[m.start():j])
            pos = j + len("\\end{figure}")
        else:
            j = body.index("\\end{table}", m.end())
            table_env(doc, body[m.start():j])
            pos = j + len("\\end{table}")

    references(doc)
    doc.save(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
