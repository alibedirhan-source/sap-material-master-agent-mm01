import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_matrix_doc_is_generated_from_code():
    result = subprocess.run([sys.executable, "scripts/gen_matrix_doc.py", "--check"],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
