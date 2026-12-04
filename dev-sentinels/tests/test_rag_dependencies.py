from app.rag.chunker import CodeChunker
from app.rag.dependencies import DependencyAnalyzer
from app.rag.models import LoadedFile


def test_dependency_analyzer_detects_incompatible_signature_change():
    files = [
        LoadedFile(
            path="app/pricing.py",
            language="python",
            size_bytes=120,
            content=(
                "def calculate_discount(price: float, rate: float, vip: bool) -> float:\n"
                "    return price * (1.0 - rate)\n"
            ),
        ),
        LoadedFile(
            path="app/checkout.py",
            language="python",
            size_bytes=120,
            content=(
                "from app.pricing import calculate_discount\n\n"
                "def process_order(total: float) -> float:\n"
                "    return calculate_discount(total, 0.1)\n"
            ),
        ),
        LoadedFile(
            path="tests/test_pricing.py",
            language="python",
            size_bytes=120,
            content=(
                "from app.pricing import calculate_discount\n\n"
                "def test_discount():\n"
                "    assert calculate_discount(100.0, 0.2, False) == 80.0\n"
            ),
        ),
    ]
    diff = (
        "diff --git a/app/pricing.py b/app/pricing.py\n"
        "--- a/app/pricing.py\n"
        "+++ b/app/pricing.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def calculate_discount(price: float, rate: float) -> float:\n"
        "+def calculate_discount(price: float, rate: float, vip: bool) -> float:\n"
        "     return price * (1.0 - rate)\n"
    )

    chunks = CodeChunker().chunk_files(files)
    report = DependencyAnalyzer().analyze(files, chunks, diff)

    mismatches = [f for f in report.findings if f.kind == "signature_mismatch"]
    assert len(mismatches) == 1
    assert mismatches[0].confidence == "confirmed"
    assert mismatches[0].source_file == "app/checkout.py"
    assert mismatches[0].source_line == 4
    assert "requires at least 3" in mismatches[0].summary
    assert any("tests/test_pricing.py" in t for t in report.related_tests)


def test_dependency_analyzer_detects_renamed_or_removed_symbol():
    files = [
        LoadedFile(
            path="app/auth.py",
            language="python",
            size_bytes=80,
            content="def verify_session(token: str) -> bool:\n    return bool(token)\n",
        ),
        LoadedFile(
            path="app/routes.py",
            language="python",
            size_bytes=100,
            content=(
                "from app.auth import verify_token\n\n"
                "def endpoint(tok: str) -> bool:\n"
                "    return verify_token(tok)\n"
            ),
        ),
    ]
    diff = (
        "diff --git a/app/auth.py b/app/auth.py\n"
        "--- a/app/auth.py\n"
        "+++ b/app/auth.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def verify_token(token: str) -> bool:\n"
        "+def verify_session(token: str) -> bool:\n"
        "     return bool(token)\n"
    )

    chunks = CodeChunker().chunk_files(files)
    report = DependencyAnalyzer().analyze(files, chunks, diff)

    removed_refs = [f for f in report.findings if f.kind == "renamed_or_removed_reference"]
    assert len(removed_refs) == 1
    assert removed_refs[0].confidence == "confirmed"
    assert removed_refs[0].symbol == "verify_token"
    assert removed_refs[0].source_file == "app/routes.py"


def test_dependency_analyzer_marks_ambiguous_references_as_heuristic():
    files = [
        LoadedFile(
            path="app/a.py",
            language="python",
            size_bytes=60,
            content="def compute(x: int) -> int:\n    return x + 1\n",
        ),
        LoadedFile(
            path="app/b.py",
            language="python",
            size_bytes=60,
            content="def compute(x: int) -> int:\n    return x * 2\n",
        ),
        LoadedFile(
            path="app/caller.py",
            language="python",
            size_bytes=80,
            content="def run(fn_owner):\n    return compute(5)\n",
        ),
    ]
    diff = (
        "diff --git a/app/a.py b/app/a.py\n"
        "--- a/app/a.py\n"
        "+++ b/app/a.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def compute(x: int) -> int:\n"
        "+def compute(x: int, y: int) -> int:\n"
        "     return x + 1\n"
    )

    chunks = CodeChunker().chunk_files(files)
    report = DependencyAnalyzer().analyze(files, chunks, diff)

    ambiguous = [f for f in report.findings if f.kind == "ambiguous_reference"]
    assert len(ambiguous) == 1
    assert ambiguous[0].confidence == "heuristic"
    assert ambiguous[0].source_file == "app/caller.py"


def test_dependency_analyzer_skips_shadowed_and_disjoint_aliased_calls():
    files = [
        LoadedFile(
            path="app/pricing.py",
            language="python",
            size_bytes=80,
            content="def calc(x: int, y: int) -> int:\n    return x + y\n",
        ),
        LoadedFile(
            path="app/local_shadow.py",
            language="python",
            size_bytes=80,
            content="def calc(x: int) -> int:\n    return x\n\ndef run():\n    return calc(1)\n",
        ),
        LoadedFile(
            path="app/disjoint_alias.py",
            language="python",
            size_bytes=90,
            content="from app.other import helper as calc\n\ndef run():\n    return calc(1)\n",
        ),
    ]
    diff = (
        "diff --git a/app/pricing.py b/app/pricing.py\n"
        "--- a/app/pricing.py\n"
        "+++ b/app/pricing.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def calc(x: int) -> int:\n"
        "+def calc(x: int, y: int) -> int:\n"
        "     return x\n"
    )
    chunks = CodeChunker().chunk_files(files)
    report = DependencyAnalyzer().analyze(files, chunks, diff)
    assert report.findings == []
