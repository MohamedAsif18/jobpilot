#!/usr/bin/env bash
set -euo pipefail
if [ -s pdfjs/pdf.min.mjs ] && [ -s pdfjs/pdf.worker.min.mjs ] && [ -s pdfjs/LICENSE ] && grep -qx "6.5.438 legacy" pdfjs/jobpilot-build.txt 2>/dev/null; then
  exit 0
fi
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fsSL --retry 2 --connect-timeout 10 --max-time 90 'https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-6.5.438.tgz' -o "$archive"
python3 - "$archive" <<'PY'
import base64, hashlib, pathlib, sys, tarfile
p=pathlib.Path(sys.argv[1])
expect="vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA=="
if base64.b64encode(hashlib.sha512(p.read_bytes()).digest()).decode()!=expect:
    raise SystemExit("Official PDF.js archive integrity mismatch; not publishing it.")
d=pathlib.Path("pdfjs")
d.mkdir(exist_ok=True)
with tarfile.open(p,"r:gz") as t:
    for member in t.getmembers():
        name=pathlib.PurePosixPath(member.name)
        if member.name in ("package/legacy/build/pdf.min.mjs","package/legacy/build/pdf.worker.min.mjs","package/LICENSE"):
            relative=pathlib.Path(name.name)
        elif member.isfile() and len(name.parts)==3 and tuple(name.parts[:2]) in (("package","cmaps"),("package","standard_fonts")) and name.name not in (".",".."):
            relative=pathlib.Path(*name.parts[1:])
        else:
            continue
        dest=d/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(t.extractfile(member).read())
for required in ("pdf.min.mjs","pdf.worker.min.mjs","LICENSE"):
    if not (d/required).stat().st_size:
        raise SystemExit("Incomplete PDF.js package.")
(d/"jobpilot-build.txt").write_text("6.5.438 legacy\n",encoding="utf-8")
print("Pinned official PDF.js 6.5.438 legacy builds, license, and text support assets verified.")
PY
