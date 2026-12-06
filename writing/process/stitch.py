#!/usr/bin/env python3
"""Insert pictures for one chapter and publish the book.

From the writing/ folder:

  python3 process/pack.py stitch --chapter 11
  python3 process/stitch.py --chapter 11

Finds that chapter's locked prose, registry, and final JPEGs from --chapter.
Writes chapter-final.md, rebuilds novel.epub, and copies it to Documents.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import zipfile
from pathlib import Path

STORY = Path(__file__).resolve().parent.parent
REPO_EPUB = STORY / "novel.epub"
DOCS_EPUB = Path.home() / "Documents" / "vn-novels" / "novel.epub"
TITLE = "Untitled Novel"
IMAGE_LINE = re.compile(r"^!\[[^\]]*\]\([^)]+\)$")


def chapter_dir(n: int) -> Path:
    return STORY / "chapters" / f"chapter-{n:03d}"


def chapter_prose(n: int) -> Path:
    return chapter_dir(n) / "chapter-prose-final.md"


def chapter_final(n: int) -> Path:
    return chapter_dir(n) / "chapter-final.md"


def registry_path(n: int) -> Path:
    return chapter_dir(n) / "images" / "registry.json"


def fail(problems: list[str]) -> None:
    print("NOT STITCHED")
    for item in problems:
        print(f"- {item}")
    raise SystemExit(1)


def load_registry(chapter: int) -> list[dict]:
    path = registry_path(chapter)
    if not path.is_file():
        fail([f"missing {path.relative_to(STORY)}"])
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        fail([f"{path.relative_to(STORY)} must be a non-empty JSON list"])
    rows: list[dict] = []
    for i, row in enumerate(data):
        if not isinstance(row, dict) or "id" not in row or "insert_after" not in row:
            fail([f"{path.relative_to(STORY)} row {i} needs id and insert_after"])
        rows.append(row)
    return rows


def occurrences(prose: str, sentence: str) -> list[int]:
    found: list[int] = []
    start = 0
    while True:
        i = prose.find(sentence, start)
        if i < 0:
            return found
        found.append(i)
        start = i + 1


def locate_inserts(prose: str, rows: list[dict]) -> tuple[list[tuple[int, str]], list[str]]:
    inserts: list[tuple[int, str]] = []
    problems: list[str] = []
    used: set[int] = set()
    for row in rows:
        ident = row["id"]
        sentence = row["insert_after"]
        hits = occurrences(prose, sentence)
        if not hits:
            problems.append(f"{ident}: sentence not in locked chapter: {sentence}")
            continue
        if len(hits) > 1:
            # TODO: pick the match that belongs to this row's scene number
            problems.append(
                f"{ident}: sentence appears {len(hits)} times: {sentence}"
            )
            continue
        at = hits[0]
        if at in used:
            problems.append(f"{ident}: two pictures land on the same spot")
            continue
        used.add(at)
        inserts.append((at + len(sentence), ident))
    return inserts, problems


def stitch_prose(prose: str, inserts: list[tuple[int, str]]) -> str:
    out: list[str] = []
    last = 0
    for end, ident in sorted(inserts):
        out.append(prose[last:end])
        rest = prose[end:]
        image = f"![](images/final/{ident}.jpg)"
        if rest.startswith(" "):
            rest = rest.lstrip(" ")
            out.append(f"\n\n{image}\n\n")
            last = end + (len(prose[end:]) - len(rest))
        elif rest.startswith("\n"):
            out.append(f"\n\n{image}")
            last = end
        else:
            out.append(f"\n\n{image}\n\n")
            last = end
    out.append(prose[last:])
    return "".join(out)


def stripped_matches_prose(final_text: str, prose: str) -> bool:
    kept = [line for line in final_text.splitlines() if not IMAGE_LINE.match(line.strip())]
    stripped = "\n".join(kept)
    compact = re.sub(r"\s+", " ", stripped).strip()
    return compact == re.sub(r"\s+", " ", prose).strip()


def collect_inputs(chapter: int) -> tuple[str, list[dict], list[str]]:
    problems: list[str] = []
    prose_path = chapter_prose(chapter)
    if not prose_path.is_file():
        problems.append(f"missing {prose_path.relative_to(STORY)}")
        prose = ""
    else:
        prose = prose_path.read_text(encoding="utf-8")
        if not prose.strip():
            problems.append(f"{prose_path.relative_to(STORY)} is empty")
    for earlier in range(1, chapter):
        path = chapter_final(earlier)
        if not path.is_file():
            problems.append(
                f"chapter {earlier} is not published yet "
                f"(missing {path.relative_to(STORY)})"
            )
    if problems and not prose:
        return prose, [], problems
    try:
        rows = load_registry(chapter)
    except SystemExit:
        raise
    folder = chapter_dir(chapter) / "images" / "final"
    for row in rows:
        ident = row["id"]
        jpeg = folder / f"{ident}.jpg"
        if not jpeg.is_file():
            problems.append(f"missing {jpeg.relative_to(STORY)}")
        elif jpeg.stat().st_size == 0:
            problems.append(f"empty {jpeg.relative_to(STORY)}")
    return prose, rows, problems


def published_chapters() -> list[int]:
    found: list[int] = []
    n = 1
    while chapter_final(n).is_file():
        found.append(n)
        n += 1
    return found


def build_epub(chapters: list[int], dest: Path) -> None:
    if not chapters:
        fail(["no chapter-final.md files to build"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "pandoc",
        "-f", "markdown-implicit_figures",
        "--metadata", f"title={TITLE}",
        "--toc",
        "--split-level=1",
    ]
    for n in chapters:
        cmd.extend(["--resource-path", str(chapter_dir(n))])
    for n in chapters:
        cmd.append(str(chapter_final(n)))
    cmd.extend(["-o", str(dest)])
    result = subprocess.run(cmd, cwd=STORY, capture_output=True, text=True)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "pandoc failed").strip()
        fail([f"pandoc failed: {err}"])


def validate_epub(path: Path) -> list[str]:
    problems: list[str] = []
    if path.is_symlink():
        problems.append(f"{path} is a symlink")
    if not path.is_file():
        problems.append(f"missing {path}")
        return problems
    if path.stat().st_size == 0:
        problems.append(f"{path} is empty")
    if not zipfile.is_zipfile(path):
        problems.append(f"{path} is not a valid EPUB zip")
        return problems
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        if not names or names[0] != "mimetype":
            problems.append(f"{path} does not start with mimetype")
        elif zf.read("mimetype") != b"application/epub+zip":
            problems.append(f"{path} has a bad mimetype")
        if "EPUB/content.opf" not in names:
            problems.append(f"{path} is missing EPUB/content.opf")
    return problems


def publish_copies() -> None:
    data = REPO_EPUB.read_bytes()
    DOCS_EPUB.parent.mkdir(parents=True, exist_ok=True)
    if DOCS_EPUB.exists() or DOCS_EPUB.is_symlink():
        DOCS_EPUB.unlink()
    DOCS_EPUB.write_bytes(data)
    problems = validate_epub(REPO_EPUB) + validate_epub(DOCS_EPUB)
    if REPO_EPUB.read_bytes() != DOCS_EPUB.read_bytes():
        problems.append("the two EPUB copies are not byte-for-byte identical")
    if problems:
        fail(problems)


def run(chapter: int) -> None:
    if chapter < 1:
        fail(["--chapter must be 1 or higher"])
    prose, rows, problems = collect_inputs(chapter)
    if problems:
        fail(problems)
    inserts, locate_problems = locate_inserts(prose, rows)
    if locate_problems:
        fail(locate_problems)
    final_text = stitch_prose(prose, inserts)
    if not stripped_matches_prose(final_text, prose):
        fail(["stitched chapter no longer matches the locked prose"])
    out = chapter_final(chapter)
    out.write_text(final_text, encoding="utf-8")
    chapters = published_chapters()
    if chapter not in chapters:
        fail([f"wrote {out.relative_to(STORY)} but it is not in chapter order"])
    build_epub(chapters, REPO_EPUB)
    publish_copies()
    print("PUBLISHED")
    print(f"- wrote {out.relative_to(STORY)} ({len(rows)} pictures)")
    print(f"- {REPO_EPUB} ({len(chapters)} chapters)")
    print(f"- {DOCS_EPUB}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chapter", type=int, required=True)
    args = parser.parse_args()
    run(args.chapter)


if __name__ == "__main__":
    main()
