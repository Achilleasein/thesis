#!/usr/bin/env python3
"""One command for everything in the project: the GUI, analysis, evaluation,
tests, lint and the thesis PDF.

In plain words: you never have to think about which Python to use. This script
creates (or reuses) the project's own Python environment in .venv/, installs
the libraries into it when requirements.txt has changed, and then runs what
you asked for with that Python. Works the same on Windows, macOS and Linux,
from any folder; the only prerequisite is a system Python (>= 3.10) with Tk.

Usage:
    python3 run.py                      open the GUI (the default)
    python3 run.py analyse song.mp3     tempo/beats/meter of one or more files
                                        (add --matlab for the MATLAB port)
    python3 run.py evaluate             accuracy on the 22-track set
                                        (add --detector matlab|librosa)
    python3 run.py test                 the test suite (pytest)
    python3 run.py lint                 pylint, exactly as CI runs it
    python3 run.py thesis               writing/thesis.md -> LaTeX -> PDF
    python3 run.py all                  test + lint + evaluate + thesis, then a summary

    python3 run.py --recreate ...       rebuild .venv/ first
    python3 run.py --skip-install ...   do not check/install dependencies
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
IMPL_DIR = REPO_ROOT / "code" / "python_implementation"
GUI_ENTRY = IMPL_DIR / "GUI" / "rhythm_detector_gui.py"
REQUIREMENTS = REPO_ROOT / "requirements.txt"
VENV_DIR = REPO_ROOT / ".venv"
MIN_PYTHON = (3, 10)
# Records which requirements.txt was last installed, so dependencies are only
# reinstalled when that file changes instead of on every start.
INSTALL_STAMP = VENV_DIR / ".requirements.sha256"
LATEX_DIR = REPO_ROOT / "writing" / "latex"


# --- small ASCII-only logging helpers (avoid unicode/ANSI for Windows consoles) ---
def info(msg: str) -> None:
    print(f"[ run.py ] {msg}")


def warn(msg: str) -> None:
    print(f"[ warn  ] {msg}")


def error(msg: str) -> None:
    print(f"[ error ] {msg}", file=sys.stderr)


def venv_python(venv_dir: Path) -> Path:
    """Return the path to the Python executable inside a virtual environment."""
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def check_python_version() -> None:
    if sys.version_info < MIN_PYTHON:
        error(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required, "
            f"but this is {platform.python_version()}."
        )
        sys.exit(1)
    info(f"Using {platform.python_implementation()} {platform.python_version()} on {platform.system()}")


def tkinter_install_hint() -> str:
    """Best-effort, platform-specific instructions for installing Tk."""
    system = platform.system()
    if system == "Windows":
        return ("Reinstall Python from python.org and keep the "
                "'tcl/tk and IDLE' feature enabled.")
    if system == "Darwin":
        return ("Install a Tk-enabled Python, e.g. 'brew install python-tk' "
                "or use the python.org installer.")
    # Linux: look at the distro id to pick the right package manager.
    distro = ""
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        fields = {}
        for line in os_release.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                fields[key] = value.strip().strip('"')
        distro = f"{fields.get('ID', '')} {fields.get('ID_LIKE', '')}".lower()

    if any(d in distro for d in ("debian", "ubuntu")):
        return "sudo apt install python3-tk"
    if any(d in distro for d in ("fedora", "rhel", "centos")):
        return "sudo dnf install python3-tkinter"
    if "arch" in distro:
        return "sudo pacman -S tk"
    if any(d in distro for d in ("suse", "opensuse")):
        return "sudo zypper install python3-tk"
    return "Install your distribution's Tk package for Python (e.g. python3-tk / python3-tkinter)."


def check_tkinter(python_exe: Path) -> None:
    """Abort with platform-specific install advice if the venv has no Tk bindings."""
    result = subprocess.run(
        [str(python_exe), "-c", "import tkinter"],
        capture_output=True,
        text=True,
        check=False,  # a non-zero exit IS the signal we are testing for
    )
    if result.returncode != 0:
        error("Tkinter is not available for this Python installation.")
        error("The GUI cannot start without it. To fix:")
        error(f"    {tkinter_install_hint()}")
        sys.exit(1)
    info("Tkinter is available")


def ensure_venv(recreate: bool) -> Path:
    """Create or reuse the local venv, returning the path to its interpreter."""
    if recreate and VENV_DIR.exists():
        info("Removing existing virtual environment...")
        shutil.rmtree(VENV_DIR)

    if not VENV_DIR.exists():
        info(f"Creating virtual environment at {VENV_DIR}")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])
    else:
        info("Reusing existing virtual environment")

    py = venv_python(VENV_DIR)
    if not py.exists():
        error(f"Virtual environment looks broken: {py} not found. "
              f"Try: python run.py --recreate")
        sys.exit(1)
    return py


def install_deps(python_exe: Path) -> None:
    """Install requirements.txt into the venv, unless this exact file already was."""
    if not REQUIREMENTS.is_file():
        error(f"requirements.txt not found at {REQUIREMENTS}")
        sys.exit(1)
    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    if INSTALL_STAMP.is_file() and INSTALL_STAMP.read_text(encoding="utf-8").strip() == digest:
        info("Dependencies up to date")
        return
    info("Upgrading pip...")
    subprocess.check_call([str(python_exe), "-m", "pip", "install", "--upgrade", "pip", "--quiet"])
    info("Installing dependencies (this may take a minute)...")
    subprocess.check_call([str(python_exe), "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    INSTALL_STAMP.write_text(digest, encoding="utf-8")
    info("Dependencies installed")


def ensure_tool(python_exe: Path, module: str, package: str) -> None:
    """Install a development tool (pytest, pylint) into the venv on first use."""
    probe = subprocess.run([str(python_exe), "-c", f"import {module}"],
                           capture_output=True, check=False)
    if probe.returncode != 0:
        info(f"Installing {package}...")
        subprocess.check_call([str(python_exe), "-m", "pip", "install", package, "--quiet"])


def launch_gui(python_exe: Path) -> int:
    if not GUI_ENTRY.is_file():
        error(f"GUI entry point not found at {GUI_ENTRY}")
        sys.exit(1)
    info("Starting Rhythm Detector GUI...")
    # Run from the implementation directory so the GUI's sibling imports resolve,
    # matching how the application expects to be launched.
    return subprocess.call([str(python_exe), str(GUI_ENTRY)], cwd=str(IMPL_DIR))


# --- the commands ---------------------------------------------------------
# Each takes the venv's Python and any extra arguments, and returns an exit code.

def cmd_gui(py: Path, _extra: list[str]) -> int:
    """Open the window."""
    check_tkinter(py)
    return launch_gui(py)


def cmd_analyse(py: Path, extra: list[str]) -> int:
    """rhythm_detection.py on the given files (paths relative to where you are)."""
    if not [a for a in extra if not a.startswith("-")]:
        error("Give at least one audio file, e.g.: python3 run.py analyse song.mp3")
        return 2
    files = [a if a.startswith("-") else str(Path(a).resolve()) for a in extra]
    return subprocess.call([str(py), "rhythm_detection.py", *files], cwd=str(IMPL_DIR))


def cmd_evaluate(py: Path, extra: list[str]) -> int:
    """evaluate.py: Accuracy1/Accuracy2 on music_files/eval/."""
    if "librosa" in extra:
        ensure_tool(py, "librosa", "librosa")
    return subprocess.call([str(py), "evaluate.py", *extra], cwd=str(IMPL_DIR))


def cmd_test(py: Path, extra: list[str]) -> int:
    """The whole test suite."""
    ensure_tool(py, "pytest", "pytest")
    return subprocess.call([str(py), "-m", "pytest", "-q", *extra], cwd=str(REPO_ROOT))


def cmd_lint(py: Path, _extra: list[str]) -> int:
    """pylint over every .py file, like the CI job (fails on any message)."""
    ensure_tool(py, "pylint", "pylint")
    # Tracked files plus new ones not yet committed (but not ignored ones), so a
    # new module is checked before it reaches CI, where it will be tracked.
    files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.py"],
                           cwd=str(REPO_ROOT),
                           capture_output=True, text=True, check=True).stdout.split()
    return subprocess.call([str(py), "-m", "pylint", *files], cwd=str(REPO_ROOT))


def cmd_thesis(py: Path, _extra: list[str]) -> int:
    """Regenerate the LaTeX chapters from thesis.md and typeset main.pdf."""
    status = subprocess.call([str(py), str(LATEX_DIR / "tools" / "md2tex.py")])
    if status:
        return status
    for engine in (["tectonic", "-X", "compile", "main.tex"],
                   ["latexmk", "-xelatex", "-interaction=nonstopmode", "main.tex"]):
        if shutil.which(engine[0]):
            info(f"Typesetting with {engine[0]}...")
            status = subprocess.call(engine, cwd=str(LATEX_DIR))
            if status == 0:
                info(f"PDF: {LATEX_DIR / 'main.pdf'}")
            return status
    warn("No LaTeX engine found: the chapters were regenerated but no PDF was made.")
    warn("Install one with 'brew install tectonic' (macOS), or download the PDF")
    warn("from the 'Thesis PDF' run in the GitHub Actions tab.")
    return 1


def cmd_all(py: Path, _extra: list[str]) -> int:
    """Every check, one after another, then a pass/fail summary."""
    results = []
    for name, command in (("test", cmd_test), ("lint", cmd_lint),
                          ("evaluate", cmd_evaluate), ("thesis", cmd_thesis)):
        info(f"===== {name} =====")
        results.append((name, command(py, [])))
    info("===== summary =====")
    for name, status in results:
        info(f"{name:<9} {'OK' if status == 0 else f'FAILED (exit {status})'}")
    return max(status for _, status in results)


COMMANDS = {
    "gui": cmd_gui, "analyse": cmd_analyse, "evaluate": cmd_evaluate,
    "test": cmd_test, "lint": cmd_lint, "thesis": cmd_thesis, "all": cmd_all,
}
ALIASES = {"analyze": "analyse", "eval": "evaluate", "tests": "test", "pdf": "thesis"}


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Global flags, the command (default: gui), and the arguments passed on to it."""
    parser = argparse.ArgumentParser(
        description="Run the Rhythm Detector project: " + ", ".join(COMMANDS) + ".",
        epilog="Anything after the command is passed on to it, e.g. "
               "'run.py analyse --matlab song.mp3' or 'run.py evaluate --detector librosa'.")
    parser.add_argument("--recreate", action="store_true",
                        help="Delete and rebuild the virtual environment.")
    parser.add_argument("--skip-install", action="store_true",
                        help="Do not check or install dependencies.")
    parser.add_argument("command", nargs="?", default="gui",
                        choices=[*COMMANDS, *ALIASES], help="What to run (default: gui).")
    parser.add_argument("extra", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    args.command = ALIASES.get(args.command, args.command)
    return args, args.extra


def main() -> int:
    """Parse arguments, prepare the environment and run the chosen command."""
    args, extra = parse_args(sys.argv[1:])
    check_python_version()
    python_exe = ensure_venv(recreate=args.recreate)
    if not args.skip_install:
        install_deps(python_exe)
    return COMMANDS[args.command](python_exe, extra)


if __name__ == "__main__":
    raise SystemExit(main())
