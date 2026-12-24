"""M13: report folders for `ramseyer compare` (and, later, `ramseyer amend`): the page, the rows as JSON, and a
run log with the tool version and both inputs' hashes, so a comparison can be repeated."""
from __future__ import annotations

import hashlib
import json
import platform
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from ramseyer.billcompare import html as html_page
from ramseyer.billcompare.compare import Comparison, compare, normal_text, rebuild


def _version() -> str:
    try:
        return version("ramseyer")
    except PackageNotFoundError:
        return "dev"


def read(name: str, data: bytes) -> str:
    from ramseyer.analyze import read_draft
    return read_draft(name, data)[0]


def compare_files(old_name: str, old: bytes, new_name: str, new: bytes) -> tuple[Comparison, dict]:
    t0 = time.time()
    cmp = compare(read(old_name, old), read(new_name, new), Path(old_name).name, Path(new_name).name)
    meta = {"old": Path(old_name).name, "new": Path(new_name).name, "old_hash": hashlib.sha256(old).hexdigest(),
            "new_hash": hashlib.sha256(new).hexdigest(), "version": _version(),
            "generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "seconds": round(time.time() - t0, 2)}
    # The comparison must rebuild the second version exactly; if it ever does not, say so rather than show it.
    meta["lossless"] = rebuild(cmp) == normal_text(cmp.new_text)
    if not meta["lossless"]:
        raise ValueError("the comparison does not rebuild the second version exactly; not written (a bug: please "
                         "report it with both files)")
    return cmp, meta


def write(cmp: Comparison, meta: dict, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "compare.html": html_page.page(cmp, meta),
        "compare.json": json.dumps({**meta, "counts": cmp.counts(), "rows": [r.as_dict() for r in cmp.rows]},
                                   indent=1, ensure_ascii=False),
        "run.log": "\n".join([f"ramseyer {meta['version']}",
                              f"python {platform.python_version()} on {platform.platform()}",
                              f"generated {meta['generated']}",
                              f"old {meta['old']} sha256 {meta['old_hash']}",
                              f"new {meta['new']} sha256 {meta['new_hash']}",
                              f"seconds {meta['seconds']}", f"rebuilds the new version exactly: {meta['lossless']}",
                              "sections: " + ", ".join(f"{v} {k}" for k, v in sorted(cmp.counts().items()))]) + "\n",
    }
    out = []
    for name, body in files.items():
        (folder / name).write_text(body)
        out.append(folder / name)
    return out
