"""md2tex: the rules that keep thesis.md and the PDF showing the same thing."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "writing" / "latex" / "tools"))

# pylint: disable=wrong-import-position
import md2tex


def convert(md: str) -> str:
    return md2tex.convert_body(md.splitlines(), md2tex.Inline(set(), {}))


@pytest.mark.parametrize("math", [r"a\,b", r"N \in \{2, 3\}", r"x \; y", r"a \\ b"])
def test_inline_math_github_would_mangle_is_refused(math):
    """GitHub turns \\, into a comma and drops \\{ braces inside $...$: fail early."""
    with pytest.raises(SystemExit, match="Markdown escape"):
        convert(f"Το σύνολο ${math}$ εδώ.")


def test_github_safe_inline_math_passes_through():
    out = convert(r"Για $N \in \lbrace 2, 3 \rbrace$ και $0{,}04\theta$.")
    assert r"$N \in \lbrace 2, 3 \rbrace$" in out
    assert r"$0{,}04\theta$" in out


def test_display_math_stays_in_its_paragraph():
    """No blank line around \\[ ... \\]: a paragraph break there adds an empty gap."""
    out = convert("Η ενέργεια είναι\n\n```math\nE = mc^2\n```\n\nόπου $m$ η μάζα.")
    assert "Η ενέργεια είναι\n\\[\nE = mc^2\n\\]\nόπου $m$ η μάζα." in out


def test_mermaid_block_becomes_its_tikz_twin():
    out = convert("```mermaid\n%% tikz: uml-pipeline\nflowchart TD\n  a --> b\n```")
    assert r"\input{figures/uml-pipeline}" in out
    assert "flowchart" not in out


def test_mermaid_block_without_a_twin_is_refused():
    with pytest.raises(SystemExit, match="tikz"):
        convert("```mermaid\nflowchart TD\n  a --> b\n```")
    with pytest.raises(SystemExit, match="does not exist"):
        convert("```mermaid\n%% tikz: uml-nonexistent\nflowchart TD\n```")


def test_every_mermaid_diagram_in_the_thesis_has_a_tikz_file():
    text = (REPO / "writing" / "thesis.md").read_text(encoding="utf-8")
    names = [line.split(":", 1)[1].strip() for line in text.splitlines()
             if line.strip().startswith("%% tikz:")]
    assert len(names) == 6
    for name in names:
        assert (REPO / "writing" / "latex" / "figures" / f"{name}.tex").is_file(), name
