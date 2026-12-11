"""Rebuild the small public code-cell locator from a checkout of ai-tutor-rag-system."""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
revision = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
notebooks = {}
for path in sorted((root / "notebooks").rglob("*.ipynb")):
    cells = []
    for number, cell in enumerate(json.loads(path.read_text())["cells"], 1):
        if cell["cell_type"] != "code":
            continue
        code = "".join(cell["source"])
        try:
            tree = ast.parse("\n".join(line for line in code.splitlines()
                                        if not line.lstrip().startswith(("%", "!"))))
            symbols = sorted({name for node in ast.walk(tree) if isinstance(node, ast.Call)
                              for name in re.findall(r"\b[A-Za-z_]\w*", ast.unparse(node.func) if isinstance(node.func, (ast.Name, ast.Attribute)) else "")})
        except SyntaxError:
            symbols = sorted(set(re.findall(r"\b([A-Za-z_]\w{2,})\s*\(",
                                            "\n".join(line.split("#")[0] for line in code.splitlines()))))
        symbols = [s for s in symbols if any(c.isupper() for c in s) or "_" in s]
        if symbols:
            comments = [line.strip()[1:].strip()[:100] for line in code.splitlines() if line.strip().startswith("# ")]
            cells.append([number, symbols, comments[:16]])
    if cells:
        notebooks[str(path.relative_to(root))] = cells
dest = Path(__file__).resolve().parents[1] / "thinkific_tutor/course_resources/notebooks.json"
dest.write_text(json.dumps({"revision": revision, "notebooks": notebooks}, ensure_ascii=False, indent=1) + "\n")
