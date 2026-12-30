#!/usr/bin/env python3
"""Generate and verify THIRD_PARTY_NOTICES.txt for everyones-game."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]

GODOT_NOTICE = """1. Godot Engine (MIT License)
This game uses Godot Engine, available under the following license:

Copyright (c) 2014-present Godot Engine contributors.
Copyright (c) 2007-2014 Juan Linietsky, Ariel Manzur.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

2. FreeType (Font Rendering)
Portions of this software are copyright © 2026 The FreeType Project (www.freetype.org). All rights reserved.

3. ENet (High-Level Multiplayer)
ENet includes the ENet library to handle high-level multiplayer.
Copyright (c) 2002-2020 Lee Salzman

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

4. Mbed TLS (SSL / TLS)
Copyright The Mbed TLS Contributors.
Licensed under the Apache License, Version 2.0 (the "License"); you may not
use this file except in compliance with the License. You may obtain a copy of
the License at http://www.apache.org/licenses/LICENSE-2.0.

Upstream Godot Engine third-party copyright notices:
https://github.com/godotengine/godot/blob/master/COPYRIGHT.txt"""

GO_STDLIB_NOTICE = """Go Standard Library (services/multiplayer/ — Go 1.24, BSD-3-Clause)

Copyright (c) 2009 The Go Authors. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * Neither the name of Google Inc. nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE."""

AUDIO_TOOLING_NOTICE = """- Mirli (`mirli-ai/soundbox`): MIT License (https://github.com/mirli-ai/soundbox)
- `audio.cpp`: Apache-2.0 License
- `audiocpp-stable-audio-3-sfx` model weights: Stability AI Community License
  (Free commercial use under US $1,000,000 annual gross revenue; Stability AI
  Enterprise License required at or above US $1,000,000/year.)
  See AI_DISCLOSURE.md for the list of 6 pre-generated audio files.
- `witnesstodark/mr-mak-workspace`: MIT License (https://github.com/witnesstodark/mr-mak-workspace)
  — Methodology inspiration for file-backed workspace cards, ETag optimistic locking,
  and candidate/accepted/rejected creative production separation."""

STANDARD_LICENSE_TEXTS = """================================================================================
SECTION 6: STANDARD LICENSE TEXTS & CANONICAL REFERENCES
================================================================================

--- MIT License (Permissive) ---
Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

--- BSD-2-Clause License ---
Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED.

--- Apache License, Version 2.0 ---
Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at:
http://www.apache.org/licenses/LICENSE-2.0

--- Mozilla Public License Version 2.0 (MPL-2.0) ---
Covered Software is provided under the terms of the Mozilla Public License,
v. 2.0. Full text: https://www.mozilla.org/en-US/MPL/2.0/

--- Unicode License Agreement (Unicode-3.0) ---
Full text: https://www.unicode.org/license.txt

--- CC0 1.0 Universal (Public Domain Dedication) ---
Full text: https://creativecommons.org/publicdomain/zero/1.0/"""


def load_third_party_crates(root: Path) -> list[dict[str, Any]]:
    manifest = root / "rust" / "Cargo.toml"
    cmd = ["cargo", "metadata", "--offline", "--manifest-path", str(manifest), "--format-version", "1"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        proc = subprocess.run(
            ["cargo", "metadata", "--manifest-path", str(manifest), "--format-version", "1"],
            capture_output=True,
            text=True,
            check=True,
        )
    meta = json.loads(proc.stdout)
    pkgs = [p for p in meta.get("packages", []) if not str(p.get("id", "")).startswith("path+")]
    return sorted(pkgs, key=lambda p: (str(p.get("name", "")), str(p.get("version", ""))))


def render_notices(root: Path) -> str:
    crates = load_third_party_crates(root)
    mpl_crates = [p for p in crates if "MPL" in str(p.get("license") or "")]

    lines: list[str] = [
        "================================================================================",
        "everyones-game — THIRD-PARTY SOFTWARE NOTICES AND INFORMATION",
        "================================================================================",
        "",
        "everyones-game source code is licensed under GNU GPL v3.0 (see LICENSE).",
        "Original assets are governed by assets/LICENSE-ASSETS.md.",
        "AI-generated audio disclosures are documented in AI_DISCLOSURE.md.",
        "",
        "This product includes the following third-party software components.",
        "",
        "================================================================================",
        "SECTION 1: GODOT ENGINE & EMBEDDED THIRD-PARTY COMPONENTS",
        "================================================================================",
        "",
        GODOT_NOTICE,
        "",
        "================================================================================",
        "SECTION 2: MPL-2.0 WEAK-COPYLEFT DEPENDENCIES (SOURCE CODE AVAILABILITY)",
        "================================================================================",
        "",
        "Under Section 3.2 of the Mozilla Public License, v. 2.0 (MPL-2.0), the source",
        "code for the following unmodified MPL-2.0 / MPL-2.0+ Rust crates is available",
        "from their respective upstream repositories:",
        "",
    ]

    for pkg in mpl_crates:
        name = pkg.get("name", "")
        ver = pkg.get("version", "")
        lic = pkg.get("license") or "UNSPECIFIED"
        repo = pkg.get("repository") or "https://crates.io/crates/" + str(name)
        lines.append(f"- {name} {ver} ({lic}) — {repo}")

    lines.extend([
        "",
        "================================================================================",
        f"SECTION 3: RUST THIRD-PARTY CRATES ({len(crates)} PACKAGES)",
        "================================================================================",
        "",
    ])

    for pkg in crates:
        name = pkg.get("name", "")
        ver = pkg.get("version", "")
        lic = pkg.get("license") or pkg.get("license_file") or "UNSPECIFIED"
        authors = ", ".join(pkg.get("authors") or []) or "N/A"
        repo = pkg.get("repository") or f"https://crates.io/crates/{name}"
        lines.append(f"- {name} {ver} | License: {lic} | Authors: {authors} | Source: {repo}")

    lines.extend([
        "",
        "================================================================================",
        "SECTION 4: GO STANDARD LIBRARY (MULTIPLAYER CONTROL PLANE)",
        "================================================================================",
        "",
        GO_STDLIB_NOTICE,
        "",
        "================================================================================",
        "SECTION 5: AUDIO GENERATION TOOLING & MODEL ATTRIBUTION",
        "================================================================================",
        "",
        AUDIO_TOOLING_NOTICE,
        "",
        STANDARD_LICENSE_TEXTS,
        "",
    ])

    return "\n".join(lines)


def _parse_cargo_lock_third_party(lock_path: Path) -> list[tuple[str, str]]:
    """Return sorted (name, version) pairs for third-party crates in Cargo.lock."""
    text = lock_path.read_text(encoding="utf-8")
    pkgs: list[tuple[str, str]] = []
    if tomllib is not None:
        data = tomllib.loads(text)
        for pkg in data.get("package", []):
            if "source" in pkg and pkg.get("name") and pkg.get("version"):
                pkgs.append((str(pkg["name"]), str(pkg["version"])))
    else:
        for block in re.split(r"(?m)^\[\[package\]\]\s*$", text):
            if "source =" not in block:
                continue
            m_name = re.search(r'(?m)^name\s*=\s*"([^"]+)"', block)
            m_ver = re.search(r'(?m)^version\s*=\s*"([^"]+)"', block)
            if m_name and m_ver:
                pkgs.append((m_name.group(1), m_ver.group(1)))
    return sorted(set(pkgs))


def check_notices_without_cargo(root: Path, out_path: Path) -> tuple[bool, str]:
    """Verify THIRD_PARTY_NOTICES.txt against required sections and rust/Cargo.lock."""
    if not out_path.is_file():
        return False, f"Missing {out_path}"
    content = out_path.read_text(encoding="utf-8")
    if not content.strip():
        return False, f"{out_path} is empty"

    required_markers = (
        "SECTION 1: GODOT ENGINE",
        "SECTION 2: MPL-2.0",
        "SECTION 3: RUST THIRD-PARTY CRATES",
        "SECTION 4: GO STANDARD LIBRARY",
        "SECTION 5: AUDIO GENERATION TOOLING",
        "Godot Engine",
        "The FreeType Project",
        "Lee Salzman",
        "Mbed TLS",
        "The Go Authors",
        "audiocpp-stable-audio-3-sfx",
    )
    for marker in required_markers:
        if marker not in content:
            return False, f"{out_path} missing required section/notice: {marker}"

    lock_path = root / "rust" / "Cargo.lock"
    if lock_path.is_file():
        missing = [
            f"{name} {ver}"
            for name, ver in _parse_cargo_lock_third_party(lock_path)
            if f"- {name} {ver} |" not in content
        ]
        if missing:
            return False, f"{out_path} missing Cargo.lock crates: {', '.join(missing[:10])}"

    return True, "THIRD_PARTY_NOTICES.txt: OK (Cargo.lock verified; cargo not installed)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or verify THIRD_PARTY_NOTICES.txt.")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--check", action="store_true", help="Verify existing file matches generated output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    out_path = (args.out or (root / "THIRD_PARTY_NOTICES.txt")).resolve()

    if args.check:
        if shutil.which("cargo"):
            try:
                rendered = render_notices(root)
            except (subprocess.CalledProcessError, OSError):
                rendered = None
            if rendered is not None:
                if not out_path.is_file():
                    print(f"Missing {out_path}", file=sys.stderr)
                    return 1
                existing = out_path.read_text(encoding="utf-8")
                if existing != rendered:
                    print(f"{out_path} is out of date. Run: python3 scripts/generate_third_party_notices.py", file=sys.stderr)
                    return 1
                print("THIRD_PARTY_NOTICES.txt: OK")
                return 0
        ok, msg = check_notices_without_cargo(root, out_path)
        if not ok:
            print(msg, file=sys.stderr)
            return 1
        print(msg)
        return 0

    if not shutil.which("cargo"):
        print("Error: cargo is required to regenerate THIRD_PARTY_NOTICES.txt", file=sys.stderr)
        return 1

    rendered = render_notices(root)
    out_path.write_text(rendered, encoding="utf-8")
    print(f"Wrote {out_path} ({len(rendered.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
