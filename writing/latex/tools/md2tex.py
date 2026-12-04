#!/usr/bin/env python3
"""Turn writing/thesis.md into the LaTeX chapter files of this template.

In plain words: the thesis text is written once, in ../../thesis.md (easy to
read on GitHub and easy to edit). This script copies it into LaTeX so the same
text can also be typeset as a proper PDF. Run it after every change to
thesis.md:

    python tools/md2tex.py          (from writing/latex/)

It only writes the generated files listed below; the hand-written parts of the
template (main.tex, thesis-setup.tex, the title page, the English abstract,
the acknowledgements) are never touched.

    generated/abstract-el.tex     the Greek abstract ("Περίληψη")
    generated/chNN.tex            one file per chapter, "## N. Title" in thesis.md
    generated/bibliography.tex    "## Βιβλιογραφία" as a thebibliography list
    generated/appendixA.tex       "## Παράρτημα Α: ..." as an appendix chapter

It understands exactly the Markdown that thesis.md uses: headings, paragraphs,
**bold**, *italic*, `code`, $math$, ```math blocks, ``` plain blocks,
```mermaid diagrams, pipe tables, - and 1. lists, and "> Με απλά λόγια" quote
boxes.

The UML diagrams are drawn twice, on purpose: as Mermaid in thesis.md, which
GitHub renders on the page, and as TikZ in figures/uml-*.tex, which typesets
in the thesis's own fonts with proper UML notation and needs no tool beyond
tectonic. A mermaid block names its TikZ twin on its first line,
"%% tikz: uml-pipeline", and that file is what goes into the PDF.

Inline math is also checked for what GitHub would get wrong: its Markdown
escapes run before the maths, so "\\," inside $...$ shows as a comma and
"\\{" loses its brace. Those fail the conversion (and with it the CI).
Captions written as "**Πίνακας 4.1.** text" / "**Σχήμα 4.1.** text" become real
LaTeX captions, and "Ενότητα 4.7", "Πίνακας 5.1", "Κεφάλαιο 3" become
clickable cross-references, so the numbers stay right if sections move.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LATEX_DIR = HERE.parent
SOURCE = LATEX_DIR.parent / "thesis.md"
OUT = LATEX_DIR / "generated"

# --------------------------------------------------------------------------
# Inline text
# --------------------------------------------------------------------------

_ESCAPES = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")


# Backslash + ASCII punctuation: a Markdown escape on GitHub, even inside $...$.
_GITHUB_UNSAFE_MATH = re.compile(r"\\[!-/:-@\[\\\]^_`{|}~]")


def check_inline_math(math: str) -> str:
    """Refuse inline math that GitHub would render differently from LaTeX."""
    if bad := _GITHUB_UNSAFE_MATH.search(math):
        raise SystemExit(
            f"thesis.md: inline math ${math}$ contains '{bad.group()}', which GitHub "
            "reads as a Markdown escape (\\, becomes ',', \\{ becomes '{'). Use "
            "\\lbrace / \\rbrace for braces and leave out thin spaces, or move "
            "the formula into a ```math block.")
    return math


def escape(text: str) -> str:
    """Escape LaTeX's special characters in plain text."""
    return _ESCAPE_RE.sub(lambda m: _ESCAPES[m.group()], text)


def code(text: str) -> str:
    """Inline code, with break points after _ . / so long names can wrap."""
    out = escape(text)
    out = re.sub(r"(\\_|\.|/)", r"\1\\allowbreak{}", out)
    return r"\code{" + out + "}"


# Words that introduce a cross-reference, mapped to the label prefix.
# Both accent positions: «Κεφάλαιο/Κεφάλαια» and the genitive «Κεφαλαίου/Κεφαλαίων».
_REF_WORDS = (("Ενότητ", "sec"), ("Κεφάλαι", "ch"), ("Κεφαλαί", "ch"), ("Πίνακ", "tab"), ("Σχήμ", "fig"))
_REF_RE = re.compile(
    r"(?P<word>(?:Ενότητ|Κεφάλαι|Κεφαλαί|Πίνακ|Σχήμ)\w*)\s+"
    r"(?P<a>\d+(?:\.\d+)?)(?:(?P<sep>\s+και\s+|–)(?P<b>\d+(?:\.\d+)?))?"
)


class Inline:  # pylint: disable=too-few-public-methods
    """Converts one line of Markdown inline syntax, knowing which labels exist."""

    def __init__(self, labels: set[str], bib: dict[int, str]):
        self.labels = labels
        self.bib = bib

    def _ref(self, prefix: str, number: str) -> str | None:
        label = f"{prefix}:{number}"
        return rf"\ref{{{label}}}" if label in self.labels else None

    def _refs(self, m: re.Match) -> str:
        word = m.group("word")
        prefix = next(p for w, p in _REF_WORDS if word.startswith(w))
        a = self._ref(prefix, m.group("a"))
        if a is None:
            return m.group()
        out = f"{word}~{a}"
        if m.group("b"):
            b = self._ref(prefix, m.group("b"))
            if b is None:
                return m.group()
            sep = "--" if m.group("sep") == "–" else m.group("sep")
            out += f"{sep}{b}"
        return out

    def __call__(self, text: str) -> str:
        stash: list[str] = []

        def keep(latex: str) -> str:
            stash.append(latex)
            return f"\x00{len(stash) - 1}\x00"

        # Pending-result placeholders: `[ΕΚΚΡΕΜΕΙ: ...]` -> a visible red box.
        text = re.sub(r"`\[ΕΚΚΡΕΜΕΙ:\s*(.+?)\]`",
                      lambda m: keep(r"\pending{" + escape(m.group(1)) + "}"), text)
        text = re.sub(r"`([^`]+)`", lambda m: keep(code(m.group(1))), text)
        text = re.sub(r"(?<!\\)\$([^$]+?)\$", lambda m: keep("$" + check_inline_math(m.group(1)) + "$"), text)
        text = re.sub(r"https?://[^\s)]+[^\s).,]",
                      lambda m: keep(r"\url{" + m.group() + "}"), text)
        # Numeric citations [n] or [n, m] that point at a bibliography entry.
        def cite(m: re.Match) -> str:
            nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
            if not all(n in self.bib for n in nums):
                return m.group()
            return keep(r"~\cite{" + ",".join(self.bib[n] for n in nums) + "}")
        text = re.sub(r"\s?\[(\d+(?:\s*,\s*\d+)*)\]", cite, text)

        text = escape(text)
        text = _REF_RE.sub(self._refs, text)
        text = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", text)
        text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\\emph{\1}", text)
        text = text.replace("✗", r"$\times$").replace("✓", r"{\ttfamily ✓}").replace("...", r"\dots{}")
        return re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], text)


# --------------------------------------------------------------------------
# Blocks
# --------------------------------------------------------------------------

def math_block(lines: list[str]) -> str:
    """A ```math block. Continuation lines starting with '=' are aligned on the
    '='; lines ending in \\quad / \\qquad are separate formulas, stacked."""
    lines = [l.rstrip() for l in lines if l.strip()]
    if len(lines) == 1 and len(lines[0]) > 160 and lines[0].count(r"\xrightarrow") >= 3:
        # A long chain of arrows (the pipeline overview) does not fit one line
        # of A4: break it before the middle arrow, first half left, rest right.
        parts = lines[0].split(r"\;\xrightarrow")
        mid = (len(parts) + 1) // 2
        first = r"\;\xrightarrow".join(parts[:mid])
        second = r"\;\xrightarrow" + r"\;\xrightarrow".join(parts[mid:])
        return "\\begin{multline*}\n" + first + " \\\\\n" + second + "\n\\end{multline*}"
    if len(lines) == 1:
        return "\\[\n" + lines[0] + "\n\\]"
    if all(l.lstrip().startswith("=") for l in lines[1:]):
        first = lines[0].replace("=", "&=", 1)
        rest = ["&" + l.strip() for l in lines[1:]]
        return "\\begin{align*}\n" + " \\\\\n".join([first, *rest]) + "\n\\end{align*}"
    rows = [re.sub(r",?\s*\\q?quad$", "", l.strip()) for l in lines]
    return "\\begin{gather*}\n" + " \\\\\n".join(rows) + "\n\\end{gather*}"


def table(rows: list[str], inline: Inline, caption: tuple[str, str] | None) -> str:
    """A pipe table as an xltabular: breaks across pages, long text columns wrap."""
    def cells(row: str) -> list[str]:
        # "\\|" is a literal pipe inside a cell, as on GitHub; only bare pipes split.
        parts = re.split(r"(?<!\\)\|", row.strip().strip("|"))
        return [c.strip().replace("\\|", "|") for c in parts]

    header, rule, *body = rows
    aligns = []
    for spec in cells(rule):
        aligns.append("r" if spec.endswith(":") and not spec.startswith(":") else "l")
    body_cells = [cells(r) for r in body]
    ncol = len(aligns)
    widths = [max([len(header and cells(header)[i])] + [len(r[i]) for r in body_cells if i < len(r)])
              for i in range(ncol)]
    # Columns with long text become X (wrapping) columns; the rest keep their size.
    colspec = "".join("X" if w > 28 and a == "l" else a for w, a in zip(widths, aligns))
    if "X" not in colspec:
        colspec = colspec[:-1] + "X" if colspec.endswith("l") else colspec
    head = r" & ".join(r"\textbf{" + inline(c) + "}" for c in cells(header)) + r" \\"
    out = [r"{\small\singlespacing\renewcommand{\arraystretch}{1.3}"]
    if caption:
        # \captionof before the table, not \caption inside it: xltabular sets
        # its body several times to find the column widths, and a caption
        # inside would create duplicate PDF link targets on every trial run.
        out += [rf"\captionof{{table}}{{{inline(caption[1])}}}\label{{tab:{caption[0]}}}",
                r"\nopagebreak"]
    out.append(rf"\begin{{xltabular}}{{\linewidth}}{{{colspec}}}")
    out += [r"\toprule", head, r"\midrule", r"\endfirsthead",
            r"\toprule", head, r"\midrule", r"\endhead",
            r"\bottomrule", r"\endlastfoot"]
    out += [" & ".join(inline(c) for c in r) + r" \\" for r in body_cells]
    out += [r"\end{xltabular}", "}"]
    return "\n".join(out)


def tikz_figure(lines: list[str]) -> str:
    """A ```mermaid block: its TikZ twin, named on the first line."""
    first = lines[0].strip() if lines else ""
    if not (m := re.match(r"%%\s*tikz:\s*(\S+)$", first)):
        raise SystemExit(f"thesis.md: a mermaid block must start with '%% tikz: <name>', not {first!r}")
    if not (LATEX_DIR / "figures" / f"{m.group(1)}.tex").is_file():
        raise SystemExit(f"thesis.md: figures/{m.group(1)}.tex does not exist")
    return ("\\begin{adjustbox}{max width=\\linewidth}\n\\input{figures/" + m.group(1) +
            "}\n\\end{adjustbox}")


def verbatim(lines: list[str]) -> str:
    return "\\begin{diagram}\n" + "\n".join(lines) + "\n\\end{diagram}"


def figure(body: str, number: str, text: str, inline: Inline) -> str:
    return ("\\begin{figure}[H]\n\\centering\n" + body +
            f"\n\\caption{{{inline(text)}}}\\label{{fig:{number}}}\n\\end{{figure}}")


def convert_body(lines: list[str], inline: Inline) -> str:  # pylint: disable=too-many-branches,too-many-statements
    """Convert the Markdown of one chapter (without its '## ' heading line).

    One pass over the lines, one branch per kind of block. Kept as a single
    loop on purpose: each branch is short, and the order of the checks is
    the whole grammar, readable top to bottom.
    """
    out: list[str] = []
    para: list[str] = []
    i = 0
    pending_table_caption: tuple[str, str] | None = None

    def flush_para():
        if para:
            out.append(inline(" ".join(s.strip() for s in para)))
            out.append("")
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped or stripped == "---":
            flush_para()
            i += 1
            continue

        if m := re.match(r"^###\s+(\d+\.\d+)\s+(.*)$", line):
            flush_para()
            out += [rf"\section{{{inline(m.group(2))}}}\label{{sec:{m.group(1)}}}", ""]
            i += 1
            continue
        if m := re.match(r"^####\s+(.*)$", line):
            flush_para()
            out += [rf"\subsection*{{{inline(m.group(1))}}}", ""]
            i += 1
            continue

        if m := re.match(r"^\*\*Πίνακας\s+(\d+\.\d+)\.\*\*\s*(.*)$", stripped):
            flush_para()
            pending_table_caption = (m.group(1), m.group(2))
            i += 1
            continue
        if m := re.match(r"^\*\*Σχήμα\s+(\d+\.\d+)\.\*\*\s*(.*)$", stripped):
            flush_para()
            # The caption follows its diagram in thesis.md: wrap the last block.
            while out and out[-1] == "":
                out.pop()
            out[-1] = figure(out[-1], m.group(1), m.group(2), inline)
            out.append("")
            i += 1
            continue

        if stripped.startswith("```"):
            flush_para()
            kind = stripped[3:].strip()
            j = i + 1
            block = []
            while not lines[j].strip().startswith("```"):
                block.append(lines[j])
                j += 1
            if kind == "math":
                # A display formula belongs to the sentence around it: no
                # paragraph break before or after (a blank line before \[
                # would add an empty line of space above the formula).
                while out and out[-1] == "":
                    out.pop()
                out.append(math_block(block))
            else:
                out += [tikz_figure(block) if kind == "mermaid" else verbatim(block), ""]
            i = j + 1
            continue

        if stripped.startswith("|"):
            flush_para()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out += [table(rows, inline, pending_table_caption), ""]
            pending_table_caption = None
            continue

        if stripped.startswith(">"):
            flush_para()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            text = " ".join(quote)
            text = re.sub(r"^\*\*Με απλά λόγια\.\*\*\s*", "", text)
            out += [r"\begin{plainwords}", inline(text), r"\end{plainwords}", ""]
            continue

        if re.match(r"^(-|\d+\.)\s", stripped):
            flush_para()
            env = "itemize" if stripped.startswith("-") else "enumerate"
            items: list[str] = []
            while i < len(lines) and lines[i].strip():
                s = lines[i].strip()
                if re.match(r"^(-|\d+\.)\s", s):
                    items.append(re.sub(r"^(-|\d+\.)\s+", "", s))
                else:
                    items[-1] += " " + s  # wrapped continuation of the item
                i += 1
            out.append(rf"\begin{{{env}}}")
            out += [r"  \item " + inline(it) for it in items]
            out += [rf"\end{{{env}}}", ""]
            continue

        para.append(line)
        i += 1

    flush_para()
    return "\n".join(out).rstrip() + "\n"


# --------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------

BIB_KEYS = {
    1: "scheirer1998", 2: "gouyon2006", 3: "cheng2001", 4: "tzanetakis2001dwt",
    5: "tzanetakis2001genre", 6: "lerch2012", 7: "mallat2009", 8: "jehan2005",
    9: "marsyas", 10: "smith-hilbert", 11: "virtanen2020", 12: "macleod",
    13: "nakarada", 14: "ellis2007", 15: "mcfee2015", 16: "davies2009",
    17: "gouyon2003", 18: "klapuri2006", 19: "hunter2007", 20: "wcag21",
    21: "pyinstaller", 22: "fowler2006", 23: "humble2010", 24: "github-actions",
    25: "lerdahl1983", 26: "london2012", 27: "fraisse1982", 28: "vannoorden1999",
    29: "mckinney2006", 30: "repp2005", 31: "large1999", 32: "zwicker2007",
    33: "bello2005", 34: "kong2020", 35: "gemmeke2017", 36: "gouyon2004",
    37: "krebs2013", 38: "tzanetakis2002",
}

HEADER = "% GENERATED by tools/md2tex.py from writing/thesis.md -- do not edit by hand.\n"


def split_sections(md: str) -> list[tuple[str, list[str]]]:
    """Split on '## ' headings: [(heading, body lines), ...]."""
    parts: list[tuple[str, list[str]]] = []
    for line in md.splitlines():
        if line.startswith("## "):
            parts.append((line[3:].strip(), []))
        elif parts:
            parts[-1][1].append(line)
    return parts


def collect_labels(md: str) -> set[str]:
    labels = {f"sec:{n}" for n in re.findall(r"^###\s+(\d+\.\d+)\s", md, re.M)}
    labels |= {f"ch:{n}" for n in re.findall(r"^##\s+(\d+)\.\s", md, re.M)}
    labels |= {f"tab:{n}" for n in re.findall(r"^\*\*Πίνακας\s+(\d+\.\d+)\.\*\*", md, re.M)}
    labels |= {f"fig:{n}" for n in re.findall(r"^\*\*Σχήμα\s+(\d+\.\d+)\.\*\*", md, re.M)}
    return labels


def bibliography(lines: list[str], inline: Inline) -> str:
    items = []
    for line in lines:
        if m := re.match(r"^(\d+)\.\s+(.*)$", line.strip()):
            n = int(m.group(1))
            items.append(rf"\bibitem{{{BIB_KEYS[n]}}} {inline(m.group(2))}")
    return ("\\begin{thebibliography}{99}\n" + "\n\n".join(items) +
            "\n\\end{thebibliography}\n")


def main() -> int:
    """Regenerate every file in generated/ from thesis.md."""
    md = SOURCE.read_text(encoding="utf-8")
    labels = collect_labels(md)
    inline = Inline(labels, dict(BIB_KEYS))
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.tex"):
        old.unlink()

    written = []
    for heading, body in split_sections(md):
        if heading.startswith("Περίληψη"):
            name, tex = "abstract-el.tex", convert_body(body, inline)
        elif m := re.match(r"^(\d+)\.\s+(.*)$", heading):
            n = int(m.group(1))
            name = f"ch{n:02d}.tex"
            tex = (rf"\chapter{{{inline(m.group(2))}}}\label{{ch:{n}}}" + "\n\n" +
                   convert_body(body, inline))
        elif heading.startswith("Βιβλιογραφία"):
            name, tex = "bibliography.tex", bibliography(body, inline)
        elif m := re.match(r"^Παράρτημα\s+(\S+):\s*(.*)$", heading):
            name = "appendixA.tex"
            tex = rf"\chapter{{{inline(m.group(2))}}}\label{{app:A}}" + "\n\n" + convert_body(body, inline)
        else:
            continue  # the Markdown table of contents
        (OUT / name).write_text(HEADER + tex, encoding="utf-8")
        written.append(name)

    print("wrote", ", ".join(written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
