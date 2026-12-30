"""Read syft's list of an image, write down the licence of every package, and fail on one we may not ship.

    python scripts/licence_report.py <image name> <sbom.json, syft's own format> <list to write>

Three rules, because an image has three kinds of content (docs/adr/0008-language-and-licence.md):
  npm and Python packages   a licence from ALLOWED, or an entry with a reason in EXCEPTIONS
  libraries inside a wheel  a known licence in BUNDLED; a wheel's own licence field does not mention them
  Debian and Alpine         anything but NEVER, since every Linux image contains GPL programs such as its shell;
                            those run next to our code and are not part of it
A package without a licence fails unless KNOWN names it, and an exception that is no longer needed fails too.
"""
from __future__ import annotations

import collections
import json
import re
import sys

ALLOWED = {"0BSD", "Apache-2.0", "BlueOak-1.0.0", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "ISC", "MIT", "MIT-CMU",
           "PSF-2.0", "Zlib"}
# What packages write instead of the SPDX name.
ALIASES = {
    "Apache 2.0": "Apache-2.0", "Apache License 2.0": "Apache-2.0", "Apache License, Version 2.0": "Apache-2.0",
    "ISC License": "ISC", "MIT License": "MIT",
    "BSD-3-Clause, Apache-2.0, dependency licenses": "BSD-3-Clause AND Apache-2.0",     # pypdfium2, with PDFium
}
# Licences that reach a service used over the network, or forbid commercial use.
NEVER = re.compile(r"AGPL|SSPL|BUSL|Elastic|Commons-Clause|PolyForm|[-_ ]NC\b|Non-?Commercial", re.I)
OURS = {"agrimate-backend", "frontend"}
# last part of the image name: {package: reason}
EXCEPTIONS = {
    "ml": {
        "certifi": "MPL-2.0: only a changed copy of its own files must be published, and we change none",
        "tqdm": "MPL-2.0 for part of it: the same",
    },
}
# Packages that syft lists without a readable licence. Read in the images on 24 Dec 2026.
KNOWN = {
    "node": "MIT", "python": "PSF-2.0", "postgresql": "PostgreSQL",
    "ffmpeg": "LGPL-2.1-or-later",                      # its own answer in the image, avutil_license(): no GPL parts
    ".postgresql-rundeps": "none: a list of other packages, no files",
    "gcc-14-base": "GPL-3.0-or-later WITH GCC-exception-3.1", "libgcc-s1": "GPL-3.0-or-later WITH GCC-exception-3.1",
    "libstdc++6": "GPL-3.0-or-later WITH GCC-exception-3.1",
    "libcrypt1": "LGPL-2.1-or-later", "debian-archive-keyring": "GPL-2.0-or-later",
}
# Libraries that wheels carry in <package>.libs/. The LGPL ones are separate files that can be replaced, as it asks.
BUNDLED = {
    "aom": "BSD-2-Clause", "avif": "BSD-2-Clause", "dav1d": "BSD-2-Clause", "vpx": "BSD-3-Clause",
    "avcodec": "LGPL-2.1-or-later", "avformat": "LGPL-2.1-or-later", "avutil": "LGPL-2.1-or-later",
    "swresample": "LGPL-2.1-or-later", "swscale": "LGPL-2.1-or-later",
    "geos": "LGPL-2.1-only", "geos_c": "LGPL-2.1-only",
    "gfortran": "GPL-3.0-or-later WITH GCC-exception-3.1", "quadmath": "LGPL-2.1-or-later",
    "openblasp": "BSD-3-Clause", "scipy_openblas64_": "BSD-3-Clause",
    "Xau": "MIT", "xcb": "MIT", "brotlicommon": "MIT", "brotlidec": "MIT", "lcms2": "MIT",
    "freetype": "FTL", "harfbuzz": "MIT-Modern-Variant", "jpeg": "IJG AND BSD-3-Clause", "lzma": "public domain",
    "openjp2": "BSD-2-Clause", "png16": "libpng-2.0", "tiff": "libtiff", "zstd": "BSD-3-Clause",
    "sharpyuv": "BSD-3-Clause", "webp": "BSD-3-Clause", "webpdemux": "BSD-3-Clause", "webpmux": "BSD-3-Clause",
}
APP, SYSTEM = {"npm", "python"}, {"deb", "apk"}


def allowed(expression: str) -> bool:
    """True when an SPDX expression can be met with ALLOWED alone. One with brackets needs an alias."""
    return any(all(name.strip() in ALLOWED for name in choice.split(" AND "))
               for choice in ALIASES.get(expression, expression).split(" OR "))


def bundled(package: dict) -> list[str]:
    """Names of the libraries in a wheel's .libs folder: libavcodec-1a2b3c4d.so.62 is avcodec."""
    files = [f["path"] for f in (package.get("metadata") or {}).get("files") or [] if ".libs/" in f["path"]]
    return sorted({re.sub(r"^lib|(-|\.so).*$", "", path.rsplit("/", 1)[1]) for path in files})


def report(image: str, sbom: dict) -> tuple[list[str], list[str], bool]:
    """Lines to print, the full list, and whether the image passes."""
    exceptions = EXCEPTIONS.get(image.rsplit("-", 1)[-1], {})
    failures, used, counts, full = set(), set(), collections.Counter(), set()
    for package in sbom["artifacts"]:
        name, kind = package["name"], package["type"]
        found = sorted({entry.get("spdxExpression") or entry["value"] for entry in package.get("licenses") or []})
        readable = [value for value in found if not value.startswith("sha256:")]
        if not readable:
            readable = [KNOWN[name]] if name in KNOWN else ["ours, see LICENSE"] if name in OURS else []
        full.add(f"{kind:7} {name} {package.get('version') or '-'}: {'; '.join(readable) or 'UNKNOWN'}")
        counts[kind] += 1
        what = f"{name}: {'; '.join(readable)}"
        if not readable:
            failures.add(f"{name} ({kind}) has no licence that can be read")
        elif any(NEVER.search(value) for value in readable):
            failures.add(what)
        elif kind in APP and name not in OURS and not all(allowed(value) for value in readable):
            if name in exceptions:
                used.add(name)
            else:
                failures.add(what)
        elif kind not in APP | SYSTEM and name not in KNOWN:
            failures.add(f"{name}: there is no rule for a package of the kind {kind}")
        for library in bundled(package):
            full.add(f"library {library} (inside {name}): {BUNDLED.get(library, 'UNKNOWN')}")
            if library not in BUNDLED:
                failures.add(f"{library}, a library inside {name}, is not in BUNDLED")
    if not counts:
        failures.add("no packages found, so nothing was checked")
    failures |= {f"the exception for {name} is no longer needed, delete it" for name in exceptions.keys() - used}
    lines = ["  " + ", ".join(f"{kind} {number}" for kind, number in sorted(counts.items()))]
    lines += [f"  accepted: {name}, {exceptions[name]}" for name in sorted(used)]
    lines += [f"  NOT ALLOWED  {failure}" for failure in sorted(failures)]
    return lines, sorted(full), not failures


def main(argv: list[str]) -> int:
    image, source, target = argv
    with open(source, encoding="utf-8") as f:
        lines, full, ok = report(image, json.load(f))
    with open(target, "w", encoding="utf-8") as f:
        f.write("\n".join(full) + "\n")
    print(f"{'PASS' if ok else 'FAIL'}  {image}: licences, full list in {target}")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
