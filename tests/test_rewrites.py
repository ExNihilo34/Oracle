"""oracle.rewrites: Auto doesn't ask about a file that is deleted and written again at once, and about every other it does."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from oracle import risks
from oracle.autopilot import Autopilot
from oracle.rewrites import without_rewrites

DOC = "<<'EOF'\nprint('new')\nEOF"

FINE = [
    f"rm -f main.py && cat > main.py {DOC}",
    f"rm main.py && cat > main.py {DOC}\nwc -l main.py",
    f"cd program && rm -f main.py && cat > main.py {DOC}\nwc -l main.py",
    f"cd program; rm -f ./main.py && cat > main.py {DOC}",
    "rm -f main.py && cat >main.py << \"PY\"\nx = 1\nPY",
    "rm -f main.py && cat > main.py <<PY && wc -l main.py\nx = 1\nPY",
    f"rm -f 'my notes.txt' && cat > \"my notes.txt\" {DOC}",
    "rm -f notes.txt && echo 'one line' > notes.txt",
    "rm -f notes.txt && printf '%s\\n' one two > notes.txt; ls",
    "rm -f a.py b.py && cat > a.py <<'A' && cat > b.py <<'B'\na = 1\nA\nb = 1\nB\nls -la",
    f"mkdir -p program/data && cd program\n# start again\nrm -f main.py && cat > main.py {DOC}",
    f"cat > other.py {DOC}\nrm -f main.py && cat > main.py {DOC}",
    f"ls -la 2>/dev/null; sleep 0.1; cat main.py | head -5; rm -f main.py && cat > main.py {DOC}\npython3 main.py 2>&1 | tail -3",
    f"echo 'starting again' && grep -c old main.py && rm -f main.py && cat > main.py {DOC}",
]

ASKS = [
    # other deletions
    "rm main.py", "rm -f main.py; ls", f"rm -f other.py && cat > main.py {DOC}", f"rm -f main.py other.py && cat > main.py {DOC}",
    f"rm -f main.py && cat > main.py {DOC}\nrm -f other.py", f"rm -f main.py && cat > main.py {DOC}\nrm -rf build",
    f"rm -f main.py && cat > main.py {DOC} && rm other.py", f"rm -f Main.py && cat > main.py {DOC}",
    f"cat > main.py {DOC}\nrm -f main.py", "rm -f a.py && cat > a.py <<'A' && rm -f b.py\nx\nA",
    # folders, wildcards, variables, other options
    f"rm -rf main.py && cat > main.py {DOC}", f"rm -r main.py && cat > main.py {DOC}", f"rm -f *.py && cat > main.py {DOC}",
    f"rm -f main.p? && cat > main.p? {DOC}", f"rm -f $F && cat > $F {DOC}", f"rm -f \"$F\" && cat > \"$F\" {DOC}",
    f"rm -f ~/main.py && cat > ~/main.py {DOC}", f"rm -f ../main.py && cat > ../main.py {DOC}", f"rm -f a/../../b && cat > a/../../b {DOC}",
    f"rm -f $(ls) && cat > main.py {DOC}", f"rm -f {{a,b}}.py && cat > a.py {DOC}", f"rm -f .bash_history && cat > .bash_history {DOC}",
    f"rm -f -- main.py && cat > main.py {DOC}", f"rm -fv main.py && cat > main.py {DOC}", f"rm -f -r main.py && cat > main.py {DOC}",
    # not right after, or not joined by &&
    f"rm -f main.py; cat > main.py {DOC}", f"rm -f main.py\ncat > main.py {DOC}", f"rm -f main.py || cat > main.py {DOC}",
    f"rm -f main.py & cat > main.py {DOC}", f"rm -f main.py && cd .. && cat > main.py {DOC}", f"rm -f main.py && ls && cat > main.py {DOC}",
    f"rm -f main.py && false && cat > main.py {DOC}", f"rm -f main.py && python3 make.py && cat > main.py {DOC}",
    # not written from the start, or not surely
    f"rm -f main.py && cat >> main.py {DOC}", "rm -f main.py && touch main.py", "rm -f main.py && cat other.py > main.py",
    "rm -f main.py && cp other.py main.py", "rm -f main.py && cat > main.py", "rm -f main.py && cat > main.py <<'EOF'\nnever ends",
    "rm -f main.py && echo $X > main.py", "rm -f main.py && echo `date` > main.py", "rm -f main.py && echo \"$(date)\" > main.py",
    f"rm -f main.py && cat > main.py.txt {DOC}", f"rm -f main.py && cat > src/main.py {DOC}",
    # something before it that could change what the words mean
    f"cat() {{ true; }}\nrm -f main.py && cat > main.py {DOC}", f"alias cat=true\nrm -f main.py && cat > main.py {DOC}",
    f"ls; eval x; rm -f main.py && cat > main.py {DOC}", f"echo $(x) && rm -f main.py && cat > main.py {DOC}",
    f"./setup && rm -f main.py && cat > main.py {DOC}", f"PATH=x:y; rm -f main.py && cat > main.py {DOC}",
    f"rm -f main.py | cat > main.py {DOC}", f"rm -f main.py && echo x | cat > main.py {DOC}", f"ls || rm -f main.py; cat > main.py {DOC}",
    f"source x.sh && rm -f main.py && cat > main.py {DOC}", f"if true; then rm -f main.py && cat > main.py {DOC}\nfi",
    f"sudo rm -f main.py && cat > main.py {DOC}", f"xargs rm -f main.py && cat > main.py {DOC}",
]


@pytest.mark.parametrize("line", FINE)
def test_a_file_that_is_written_again_at_once_is_not_asked_about(line: str, tmp_path: Path) -> None:
    assert risks.command(line, str(tmp_path)) == ""
    assert Autopilot(lambda: "auto").judge(risks.command(line, str(tmp_path)), ()).allow


@pytest.mark.parametrize("line", ASKS)
def test_every_other_deletion_is_asked_about(line: str, tmp_path: Path) -> None:
    risk = risks.command(line, str(tmp_path))
    assert risk and not Autopilot(lambda: "auto").judge(risk, ()).allow
    if "sudo" not in line:
        assert "delete" in (risk, risks._shell(line))


@pytest.mark.parametrize(("risk", "line"), [
    ("money", f"rm -f trading_bot.py && cat > trading_bot.py {DOC}"),
    ("money", f"rm -f LIVE_TRADING && cat > LIVE_TRADING {DOC}"),
    ("money", "rm -f go.py && cat > go.py <<'EOF'\nimport robin_stocks\nEOF"),
    ("listed", f"rm -f ledger.py && cat > ledger.py {DOC}"),
    ("secret", f"rm -f id_rsa && cat > id_rsa {DOC}"),
    ("system", f"rm -f /etc/hosts && cat > /etc/hosts {DOC}"),
])
def test_the_other_reasons_to_ask_stay(risk: str, line: str, tmp_path: Path) -> None:
    assert risks.command(line, str(tmp_path), listed=("ledger",)) == risk


def test_what_the_new_file_does_when_it_is_started_still_counts(tmp_path: Path) -> None:
    line = "rm -f go.py && cat > go.py <<'EOF'\nimport shutil\nshutil.rmtree('x')\nEOF\npython3 go.py"
    assert risks.command(line, str(tmp_path)) == "delete"


@pytest.mark.skipif(sys.platform == "win32", reason="needs bash")
@pytest.mark.parametrize("line", FINE)
def test_it_ends_as_it_would_without_the_deletion(line: str, tmp_path: Path) -> None:
    """Run both: the same files with the same text are there, and nothing else is missing."""
    ends = []
    for name, text in (("with", line), ("without", without_rewrites(line))):
        for folder in (tmp_path / name, tmp_path / name / "program"):
            folder.mkdir()
            for file in ("main.py", "a.py", "b.py", "other.py", "notes.txt", "my notes.txt", "kept.txt"):
                (folder / file).write_text("old", encoding="utf-8")
        subprocess.run(["bash", "-c", text], cwd=tmp_path / name, capture_output=True, timeout=20, check=True)
        ends.append({str(p.relative_to(tmp_path / name)): p.read_text(encoding="utf-8") for p in (tmp_path / name).rglob("*") if p.is_file()})
    assert ends[0] == ends[1] and "rm" not in without_rewrites(line).split()


def test_a_long_or_odd_command_is_read_quickly() -> None:
    begun = time.monotonic()
    for text in ("rm -f " + "a " * 50_000, "rm -f " + "a/" * 50_000, "echo " + "'a' " * 25_000, "cat > a <<'E'\n" + "x\n" * 50_000,
                 "rm -f a && " * 9_000, "rm -f 'a " + "b " * 50_000, "echo x > a; " * 8_000):
        without_rewrites(text)
    assert time.monotonic() - begun < 10
