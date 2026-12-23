"""Revalidate distributed glyphs against the reference paths and bridge checks."""
from acceptance import HERE, staging
from glyphs import gates
from prepare_glyphs import WorkingLibrary
from collections import Counter
import json

def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work:
        lib = WorkingLibrary(work)
        errors = {}
        passed = Counter()
        for variant, entries in lib.entries.items():
            for c in entries:
                try:
                    result, glyph = gates(lib, variant, c, lib.original_ops(variant, c))
                    if result["passed"]:
                        passed[variant] += 1
                    else:
                        errors[variant + c] = result["errors"]
                except Exception as exc:
                    errors[variant + c] = repr(exc)
        print(json.dumps({"passed": passed, "errors": errors}, ensure_ascii=False))
        assert passed and not errors

if __name__ == "__main__":
    main()
