#!/usr/bin/env python3
"""Mechanical safety for a long-running choice novel.

This tool deliberately knows nothing about writers, reviewers, prompts, or
creative gates.  It records reader choices, freezes exact chapter bytes, builds
the book, and uses Git as the publication ledger.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, NamedTuple
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
CHOICE_MARKER = re.compile(r"(?m)^## Choices\s*$")
CHOICE_LABEL = re.compile(r"(?m)^([A-Z])\.\s+\S")
CHAPTER_HEADING = re.compile(r"\A# Chapter\s+([1-9]\d*)\b")
DURABLE_DIRS = (
    "CANON",
    "MEMORY",
    "PLAN",
    "PRODUCTION/choices",
    "WORK/editorial",
    "WORK/intent-declarations",
)
DURABLE_FILES = (
    "WORK/story-so-far.md",
    "WORK/now.md",
    "WORK/author-baton.md",
    "WORK/movement-compass.md",
    "WORK/recent-patterns.md",
    "WORK/quarantine.md",
    "WORK/feedback/inbox.md",
    "PUBLISH/metadata.txt",
    "PRODUCTION/publication-policy.json",
)
FREEZE_CHAPTER = re.compile(r"^(advance|replace)-(\d+)\.md$")
FREEZE_TOOL_FILES = {
    "publish-choice.md",
    "publish-choice.sha256",
    "reader-action",
    "expected-tree",
    "image-bundle.json",
    "image-bundle.sha256",
}
FROZEN_IMAGE_ASSET = re.compile(r"^image-(0[1-9]|[1-9]\d*)\.(jpe?g|png|webp)$", re.IGNORECASE)
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
IMAGE_MANIFEST_NAME = "manifest.json"
PUBLICATION_POLICY_NAME = "publication-policy.json"
GIT_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
CHOICE_RECORD_NAME = re.compile(r"^(\d+)\.md$")
INTENT_DECLARATION_NAME = re.compile(
    r"^chapter-([1-9]\d*)-([a-z0-9][a-z0-9-]*)\.md$"
)


class VNError(RuntimeError):
    pass


def git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd or ROOT, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if check and result.returncode:
        raise VNError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def git_bytes(*args: str, cwd: Path | None = None, check: bool = True) -> bytes:
    result = subprocess.run(
        ["git", *args], cwd=cwd or ROOT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if check and result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise VNError(message or f"git {' '.join(args)} failed")
    return result.stdout


def git_input(
    *args: str,
    input_data: bytes,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd or ROOT, env=env, input=input_data,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise VNError(message or f"git {' '.join(args)} failed")
    return result.stdout.decode("ascii").strip()


def git_with_index(index: Path, *args: str) -> str:
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = str(index)
    result = subprocess.run(
        ["git", *args], cwd=ROOT, env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        raise VNError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def git_succeeds(*args: str, cwd: Path | None = None) -> bool:
    return subprocess.run(
        ["git", *args], cwd=cwd or ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    ).returncode == 0


def story_path(raw: str) -> Path:
    story = Path(raw).expanduser().resolve()
    if not story.is_dir():
        raise VNError(f"Story directory does not exist: {story}")
    try:
        story.relative_to(ROOT)
    except ValueError as exc:
        raise VNError("Story directory must be inside this Git repository") from exc
    return story


def repo_rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError as exc:
        raise VNError(f"Path is outside this Git repository: {path}") from exc


@contextmanager
def story_lock(story: Path):
    path = story / "PRODUCTION" / ".lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_bytes_atomic(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    os.close(fd)
    temp = Path(raw)
    try:
        temp.write_bytes(value)
        temp.chmod(mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class ImageItem(NamedTuple):
    file: str
    sha256: str
    alt: str
    process_route: str
    reader_visible_moment: str
    epub_media_type: str
    operator: str
    judge: str
    paragraph: int
    paragraph_sha256: str
    value: bytes


class ImageBundle(NamedTuple):
    chapter: int
    candidate_id: str
    images: tuple[ImageItem, ...]


def parse_publication_policy_bytes(value: bytes) -> tuple[int, int]:
    data = read_json_bytes(value, "Publication policy")
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "images"}
        or type(data.get("version")) is not int
        or data.get("version") != 1
    ):
        raise VNError("Publication policy must use version 1 and contain only its image policy")
    images = data["images"]
    if not isinstance(images, dict) or set(images) != {"required_from_chapter", "exact_count"}:
        raise VNError("Publication image policy has an invalid shape")
    first, count = images["required_from_chapter"], images["exact_count"]
    if type(first) is not int or first < 1 or type(count) is not int or count < 1:
        raise VNError("Publication image policy values must be positive integers")
    return first, count


def publication_policy(story: Path) -> tuple[int, int] | None:
    """Return (first required chapter, exact image count), if configured."""
    path = story / "PRODUCTION" / PUBLICATION_POLICY_NAME
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise VNError("Publication policy must be a regular file")
    return parse_publication_policy_bytes(read_regular_file_exact(path, "Publication policy"))


def required_image_count(story: Path, chapter: int) -> int | None:
    policy = publication_policy(story)
    if policy is None or chapter < policy[0]:
        return None
    return policy[1]


def chapter_image_dir(story: Path, chapter: int) -> Path:
    return story / "STORY" / "images" / f"chapter-{chapter:02d}"


def chapter_image_manifest(story: Path, chapter: int) -> Path:
    return chapter_image_dir(story, chapter) / IMAGE_MANIFEST_NAME


def safe_image_file(raw: Any, chapter: int) -> str:
    if not isinstance(raw, str) or not raw or raw.strip() != raw or "\x00" in raw:
        raise VNError("Each image destination must be a non-empty chapter-local filename")
    if "/" in raw or "\\" in raw or raw in {".", "..", IMAGE_MANIFEST_NAME}:
        raise VNError("Each image destination must be a safe file directly inside its chapter directory")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", raw):
        raise VNError("Image destinations may contain only letters, numbers, dots, dashes, and underscores")
    suffix = Path(raw).suffix.lower()
    if suffix not in ALLOWED_IMAGE_EXTENSIONS:
        raise VNError("Image destinations must use .jpg, .jpeg, .png, or .webp")
    return raw


def prose_paragraphs(value: bytes, chapter: int) -> list[bytes]:
    """Number blank-line-delimited blocks after the chapter heading, starting at 1."""
    validate_chapter_bytes(value, chapter)
    blocks = re.split(rb"\r?\n[ \t]*\r?\n", value.strip())
    if not blocks:
        return []
    return [block.strip() for block in blocks[1:] if block.strip()]


def durable_manifest_bytes(bundle: ImageBundle) -> bytes:
    data = {
        "version": 1,
        "chapter": bundle.chapter,
        "candidate_id": bundle.candidate_id,
        "images": [
            {
                "file": item.file,
                "sha256": item.sha256,
                "alt": item.alt,
                "process_route": item.process_route,
                "reader_visible_moment": item.reader_visible_moment,
                "epub": {"media_type": item.epub_media_type},
                "responsible": {
                    "operator": item.operator,
                    "judge": item.judge,
                },
                "placement": {
                    "paragraph": item.paragraph,
                    "paragraph_sha256": item.paragraph_sha256,
                },
            }
            for item in bundle.images
        ],
    }
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def frozen_manifest_bytes(bundle: ImageBundle) -> bytes:
    data = json.loads(durable_manifest_bytes(bundle))
    for index, (record, item) in enumerate(zip(data["images"], bundle.images), 1):
        record["snapshot"] = f"image-{index:02d}{Path(item.file).suffix.lower()}"
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def validate_manifest_data(
    data: Any,
    *,
    chapter: int,
    candidate_id: str,
    prose: bytes,
    asset_loader: Callable[[dict[str, Any], int], bytes],
    expected_count: int | None,
    frozen: bool,
) -> ImageBundle:
    required_top = {"version", "chapter", "candidate_id", "images"}
    if (
        not isinstance(data, dict)
        or set(data) != required_top
        or type(data.get("version")) is not int
        or data.get("version") != 1
    ):
        raise VNError("Image manifest must be a version 1 object with the exact required fields")
    if type(data.get("chapter")) is not int or data.get("chapter") != chapter:
        raise VNError(f"Image manifest chapter must be {chapter}")
    if data.get("candidate_id") != candidate_id:
        raise VNError("Image manifest Candidate ID does not match the exact frozen prose")
    records = data.get("images")
    if not isinstance(records, list) or not records:
        raise VNError("Image manifest must contain a non-empty image list")
    if expected_count is not None and len(records) != expected_count:
        raise VNError(f"Chapter {chapter} requires exactly {expected_count} images")
    paragraphs = prose_paragraphs(prose, chapter)
    items: list[ImageItem] = []
    files: set[str] = set()
    hashes: set[str] = set()
    placements: set[int] = set()
    for index, record in enumerate(records, 1):
        required = {
            "file", "sha256", "alt", "process_route", "reader_visible_moment",
            "epub", "responsible", "placement",
        }
        if frozen:
            required.add("snapshot")
        if not isinstance(record, dict) or set(record) != required:
            raise VNError(f"Image {index} has unexpected or missing manifest fields")
        file = safe_image_file(record.get("file"), chapter)
        if file in files:
            raise VNError("Image destinations must be unique")
        files.add(file)
        digest = record.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise VNError(f"Image {index} has an invalid SHA-256")
        if digest in hashes:
            raise VNError("All image assets must be unique")
        hashes.add(digest)
        alt = record.get("alt")
        if not isinstance(alt, str) or not alt.strip() or "\x00" in alt or "\n" in alt or "\r" in alt:
            raise VNError("Every image needs non-empty one-line spoiler-safe alt text")
        process_route = record.get("process_route")
        if process_route not in {"gpt-sfw", "grok-nsfw"}:
            raise VNError("Every image needs a valid process route: gpt-sfw or grok-nsfw")
        moment = record.get("reader_visible_moment")
        if not isinstance(moment, str) or not moment.strip() or "\x00" in moment or "\n" in moment or "\r" in moment:
            raise VNError("Every image needs a non-empty one-line reader-visible moment")
        epub = record.get("epub")
        expected_media = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
        }[Path(file).suffix.lower()]
        if not isinstance(epub, dict) or set(epub) != {"media_type"} or epub.get("media_type") != expected_media:
            raise VNError(f"Image {index} EPUB media type does not match its destination")
        responsible = record.get("responsible")
        if not isinstance(responsible, dict) or set(responsible) != {"operator", "judge"}:
            raise VNError(f"Image {index} needs exact operator and judge fields")
        operator, judge = responsible.get("operator"), responsible.get("judge")
        if any(
            not isinstance(value, str) or not value.strip() or "\x00" in value or "\n" in value or "\r" in value
            for value in (operator, judge)
        ):
            raise VNError(f"Image {index} operator and judge must be non-empty one-line names")
        placement = record.get("placement")
        if not isinstance(placement, dict) or set(placement) != {"paragraph", "paragraph_sha256"}:
            raise VNError(f"Image {index} has an invalid placement")
        paragraph = placement.get("paragraph")
        paragraph_digest = placement.get("paragraph_sha256")
        if type(paragraph) is not int or paragraph < 1 or paragraph > len(paragraphs):
            raise VNError(f"Image {index} points to an invalid paragraph number")
        if paragraph in placements:
            raise VNError("Each image must use a unique paragraph placement")
        placements.add(paragraph)
        actual_paragraph_digest = sha256_bytes(paragraphs[paragraph - 1])
        if paragraph_digest != actual_paragraph_digest:
            raise VNError(f"Image {index} paragraph SHA-256 does not match the frozen prose")
        value = asset_loader(record, index)
        if not value or sha256_bytes(value) != digest:
            raise VNError(f"Image {index} asset hash does not match its manifest")
        items.append(ImageItem(
            file,
            digest,
            alt.strip(),
            process_route,
            moment.strip(),
            expected_media,
            operator.strip(),
            judge.strip(),
            paragraph,
            paragraph_digest,
            value,
        ))
    return ImageBundle(chapter, candidate_id, tuple(items))


def read_json_bytes(value: bytes, label: str) -> Any:
    try:
        return json.loads(value.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VNError(f"{label} is not valid UTF-8 JSON") from exc


def ref_bytes(ref: str, rel: str) -> bytes | None:
    if not git_succeeds("cat-file", "-e", f"{ref}:{rel}"):
        return None
    return git_bytes("show", f"{ref}:{rel}")


def tree_entry(ref: str, rel: str) -> tuple[str, str] | None:
    raw = git("ls-tree", ref, "--", rel)
    if not raw:
        return None
    metadata, separator, path = raw.partition("\t")
    parts = metadata.split()
    if not separator or path != rel or len(parts) != 3 or parts[1] != "blob":
        raise VNError(f"Unexpected Git tree entry for {rel}")
    return parts[0], parts[2]


def index_entry(rel: str) -> tuple[str, str] | None:
    lines = git("ls-files", "--stage", "--", rel).splitlines()
    if not lines:
        return None
    if len(lines) != 1:
        raise VNError(f"Git index has a conflict for {rel}")
    metadata, separator, path = lines[0].partition("\t")
    parts = metadata.split()
    if not separator or path != rel or len(parts) != 3 or parts[2] != "0":
        raise VNError(f"Git index has a conflict for {rel}")
    return parts[0], parts[1]


def worktree_bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def exact_content_commit(
    entries: dict[Path, bytes],
    message: str,
    *,
    marker_directory: Path | None = None,
    pre_ref_check: Callable[[], None] | None = None,
    expected_parent: str | None = None,
) -> tuple[str, str, str]:
    """Commit caller-provided bytes without consulting the main index or worktree."""
    parent = git("rev-parse", "HEAD")
    if expected_parent is not None and parent != expected_parent:
        raise VNError("Publication base changed before the exact release tree was prepared")
    with tempfile.TemporaryDirectory(prefix="vn-index-") as raw_temp:
        index = Path(raw_temp) / "index"
        git_with_index(index, "read-tree", parent)
        for path, value in entries.items():
            rel = repo_rel(path)
            blob = git_input("hash-object", "-w", "--stdin", input_data=value)
            git_with_index(index, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
        tree = git_with_index(index, "write-tree")
    if not GIT_OID.fullmatch(tree):
        raise VNError("Git did not produce a valid publication tree")
    commit = git_input(
        "commit-tree", tree, "-p", parent,
        input_data=(message.rstrip() + "\n").encode("utf-8"),
    )
    if marker_directory is not None:
        expected_tree = marker_directory / "expected-tree"
        if expected_tree.is_file():
            prior = expected_tree.read_text(encoding="ascii").splitlines()
            if len(prior) != 3 or not all(GIT_OID.fullmatch(item) for item in prior):
                raise VNError("Publication recovery identity is invalid")
            _, prior_parent, prior_commit = prior
            if prior_parent != parent and git_succeeds("merge-base", "--is-ancestor", prior_commit, parent):
                raise VNError("Publication base changed after the exact release tree was prepared")
        write_bytes_atomic(
            expected_tree,
            (tree + "\n" + parent + "\n" + commit + "\n").encode("ascii"),
        )
    if pre_ref_check is not None:
        pre_ref_check()
    git("update-ref", "HEAD", commit, parent)
    return commit, tree, parent


def sync_exact_paths(
    entries: dict[Path, bytes], parent: str, commit: str, *, allow_commit_state: bool
) -> None:
    """Bring only controller-owned paths to a plumbing commit, preserving other index state."""
    rels = [repo_rel(path) for path in entries]
    for path, value in entries.items():
        rel = repo_rel(path)
        old_value = ref_bytes(parent, rel)
        allowed_values = {old_value}
        if allow_commit_state:
            allowed_values.add(value)
        if worktree_bytes(path) not in allowed_values:
            raise VNError(f"Publication-owned path changed during recovery: {rel}")
        old_entry = tree_entry(parent, rel)
        allowed_entries = {old_entry}
        if allow_commit_state:
            allowed_entries.add(tree_entry(commit, rel))
        if index_entry(rel) not in allowed_entries:
            raise VNError(f"Publication-owned index entry changed during recovery: {rel}")
    git("reset", "-q", commit, "--", *rels)
    for path, value in entries.items():
        write_bytes_atomic(path, value)
    for path, value in entries.items():
        if path.read_bytes() != value:
            raise VNError(f"Publication-owned path changed while it was being installed: {repo_rel(path)}")


def chapter_name(number: int) -> str:
    return f"{number:02d}.md"


def chapter_path(story: Path, number: int) -> Path:
    return story / "STORY" / "chapters" / chapter_name(number)


def chapter_numbers(story: Path) -> list[int]:
    directory = story / "STORY" / "chapters"
    if not directory.is_dir():
        return []
    result: list[int] = []
    for path in directory.glob("*.md"):
        if not path.stem.isdigit():
            continue
        number = int(path.stem)
        if number < 1 or path.name != chapter_name(number):
            raise VNError(f"Invalid chapter filename: {path.name}; expected {chapter_name(number)}")
        result.append(number)
    result.sort()
    if len(result) != len(set(result)):
        raise VNError("Duplicate numeric chapter filenames")
    expected = list(range(1, len(result) + 1))
    if result != expected:
        raise VNError(f"Chapter numbering is not contiguous: found {result}, expected {expected}")
    return result


def latest_chapter(story: Path) -> int:
    numbers = chapter_numbers(story)
    return numbers[-1] if numbers else 0


def pending_choice_path(story: Path) -> Path:
    return story / "PRODUCTION" / "pending-choice.md"


def pending_choice_bytes(story: Path) -> bytes:
    path = pending_choice_path(story)
    return path.read_bytes() if path.is_file() else b""


def choice_labels(value: bytes) -> list[str]:
    if not value.strip():
        return []
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VNError("Pending choice must be UTF-8 text") from exc
    labels = CHOICE_LABEL.findall(text)
    if not labels:
        raise VNError("Non-empty pending choice has no labeled options")
    if len(labels) != len(set(labels)):
        raise VNError("Pending choice contains duplicate labels")
    return labels


def choice_record_path(story: Path, chapter: int) -> Path:
    return story / "PRODUCTION" / "choices" / f"{chapter:03d}.md"


def committed_clean(path: Path) -> bool:
    rel = repo_rel(path)
    return (
        path.is_file()
        and git_succeeds("cat-file", "-e", f"HEAD:{rel}")
        and git_succeeds("diff", "--quiet", "HEAD", "--", rel)
    )


def legacy_choice_record_is_canonical(text: str, chapter: int) -> bool:
    """Validate the committed receipt format used before controller receipts."""
    if not text.startswith(f"# Chapter {chapter} choice receipt\n\n"):
        return False
    presented, separator, accepted = text.partition("\n## Accepted\n\n")
    if not separator or "\n## Presented\n\n" not in presented:
        return False
    labels = re.findall(r"(?m)^- \*\*([A-Z])\.\*\* \S", presented)
    if not labels or len(labels) != len(set(labels)):
        return False
    kind_match = re.search(r"(?m)^- Kind: (labeled|freeform)$", accepted)
    answer_match = re.search(r"(?m)^- Exact response: `([^`\n]+)`$", accepted)
    if not kind_match or not answer_match:
        return False
    kind, answer = kind_match.group(1), answer_match.group(1)
    if kind == "labeled":
        return len(answer) == 1 and answer in labels
    return bool(answer.strip()) and len(answer) <= 2000 and "\x00" not in answer


def choice_record_is_authoritative(
    story: Path, chapter: int, *, require_live_menu: bool = True
) -> bool:
    """Accept only a canonical receipt committed at HEAD.

    Historical receipts validate against their embedded presented menu. The
    receipt for the currently pending menu must additionally match that live,
    committed menu byte for byte.
    """
    record = choice_record_path(story, chapter)
    if not committed_clean(record):
        return False
    history = [
        item
        for item in git("log", "--format=%H", "--", repo_rel(record)).splitlines()
        if item
    ]
    if len(history) != 1:
        return False
    if require_live_menu and not committed_clean(pending_choice_path(story)):
        return False
    try:
        text = record.read_text(encoding="utf-8")
        if text.startswith(f"# Chapter {chapter} choice receipt\n\n"):
            return not require_live_menu and legacy_choice_record_is_canonical(text, chapter)
        heading = f"# Reader choice after Chapter {chapter}\n\n"
        if not text.startswith(heading):
            return False
        metadata, separator, rest = text.partition("\n## Reader answer\n\n")
        if not separator:
            return False
        answer, separator, recorded_menu = rest.rpartition("\n\n## Presented menu\n\n")
        if not separator:
            return False
        kind_match = re.search(r"(?m)^- \*\*Kind:\*\* (labeled|freeform)$", metadata)
        if not kind_match:
            return False
        kind = kind_match.group(1)
        menu = recorded_menu.encode("utf-8")
        if require_live_menu:
            live_menu = pending_choice_bytes(story)
            if menu != live_menu.rstrip() + b"\n":
                return False
        labels = choice_labels(menu)
        if kind == "labeled":
            selected = re.search(r"(?m)^- \*\*Selected:\*\* ([A-Z])$", metadata)
            if not selected or answer != selected.group(1) or answer not in labels:
                return False
        else:
            if not answer.strip() or len(answer) > 2000:
                return False
        return record.read_bytes() == choice_record_bytes(chapter, kind, answer, menu)
    except (UnicodeDecodeError, VNError):
        return False


def choice_receipt_errors(story: Path) -> list[str]:
    """Validate every committed reader-choice receipt, not only the latest."""
    directory = story / "PRODUCTION" / "choices"
    if not directory.exists():
        return []
    if not directory.is_dir() or directory.is_symlink():
        return ["Reader choice receipt directory is invalid"]
    errors: list[str] = []
    latest = latest_chapter(story)
    for path in sorted(directory.iterdir()):
        if path.name == "README.md":
            continue
        match = CHOICE_RECORD_NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            errors.append(f"Invalid reader choice receipt path: {repo_rel(path)}")
            continue
        chapter = int(match.group(1))
        if chapter < 1 or path.name != f"{chapter:03d}.md" or chapter > latest:
            errors.append(f"Invalid reader choice receipt path: {repo_rel(path)}")
            continue
        if not choice_record_is_authoritative(story, chapter, require_live_menu=False):
            errors.append(f"Invalid reader choice receipt: {repo_rel(path)}")
    return errors


def parse_metadata_bytes(value: bytes) -> tuple[str, str]:
    values = {"TITLE": "Untitled", "AUTHOR": "Anonymous"}
    pattern = re.compile(r"^(TITLE|AUTHOR)=(.*)$")
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VNError("Publication metadata must be UTF-8 text") from exc
    for raw in text.splitlines():
        match = pattern.match(raw.strip())
        if not match:
            continue
        key, encoded = match.groups()
        try:
            parts = shlex.split(encoded, posix=True)
        except ValueError as exc:
            raise VNError(f"Invalid metadata assignment for {key}") from exc
        if len(parts) != 1:
            raise VNError(f"Metadata {key} must contain one quoted value")
        values[key] = parts[0]
    return values["TITLE"], values["AUTHOR"]


def parse_metadata(path: Path) -> tuple[str, str]:
    if not path.is_file():
        return "Untitled", "Anonymous"
    return parse_metadata_bytes(path.read_bytes())


def external_epub(story: Path) -> Path:
    directory = Path(os.environ.get("VN_EPUB_DIR", "~/Documents/vn-novels")).expanduser()
    return directory / f"{story.name}.epub"


def published_paths_dirty(story: Path) -> list[str]:
    directory = story / "STORY" / "chapters"
    output = git("status", "--porcelain", "--untracked-files=all", "--", repo_rel(directory))
    return [line for line in output.splitlines() if line]


def publication_owned_dirty(story: Path, chapter: int) -> list[str]:
    paths = [
        chapter_path(story, chapter),
        chapter_image_dir(story, chapter),
        story / "STORY" / "full.md",
        story / "PUBLISH" / "book.epub",
        pending_choice_path(story),
    ]
    output = git(
        "status", "--porcelain", "--untracked-files=all", "--",
        *(repo_rel(path) for path in paths),
    )
    return [line for line in output.splitlines() if line]


def dirty_choice_receipt_paths(story: Path) -> list[str]:
    directory = story / "PRODUCTION" / "choices"
    output = git("status", "--porcelain", "--untracked-files=all", "--", repo_rel(directory))
    return [line for line in output.splitlines() if line]


def doctor_errors(story: Path) -> list[str]:
    errors: list[str] = []
    if not (ROOT / ".git").exists():
        return ["repository is not initialized with Git"]
    try:
        numbers = chapter_numbers(story)
    except VNError as exc:
        return [str(exc)]
    for number in numbers:
        path = chapter_path(story, number)
        try:
            validate_chapter_bytes(path.read_bytes(), number)
        except VNError as exc:
            errors.append(f"invalid locked chapter {path.name}: {exc}")
    errors.extend(f"published chapter has uncommitted changes: {line}" for line in published_paths_dirty(story))
    pending = pending_choice_bytes(story)
    try:
        labels = choice_labels(pending)
    except VNError as exc:
        errors.append(str(exc))
        labels = []
    latest = numbers[-1] if numbers else 0
    if labels and latest == 0:
        errors.append("a pending choice requires a published chapter")
    errors.extend(
        f"reader choice receipt has uncommitted changes: {line}"
        for line in dirty_choice_receipt_paths(story)
    )
    errors.extend(choice_receipt_errors(story))
    live_receipt = choice_record_path(story, latest) if latest else None
    if (
        live_receipt
        and live_receipt.exists()
        and not choice_record_is_authoritative(
            story,
            latest,
            require_live_menu=bool(pending.strip()),
        )
    ):
        errors.append(f"latest choice receipt is not valid and committed: {live_receipt.name}")
    full = story / "STORY" / "full.md"
    epub = story / "PUBLISH" / "book.epub"
    if numbers and not full.is_file():
        errors.append("STORY/full.md is missing")
    elif numbers:
        try:
            expected_full = assemble_full(story)
            if full.read_bytes() != expected_full:
                errors.append("STORY/full.md does not match the locked chapters")
        except VNError as exc:
            errors.append(str(exc))
    if numbers and not epub.is_file():
        errors.append("PUBLISH/book.epub is missing")
    return errors


def freeze_dir(story: Path) -> Path:
    return story / "PRODUCTION" / "frozen"


def legacy_freeze_dir(story: Path) -> Path:
    """Return the pre-rename scratch path so interrupted releases still resume."""
    return story / "PRODUCTION" / "approved"


def freeze_dirs(story: Path) -> tuple[Path, Path]:
    return freeze_dir(story), legacy_freeze_dir(story)


def recognized_freeze_file(path: Path) -> bool:
    if path.name in FREEZE_TOOL_FILES:
        return True
    if FREEZE_CHAPTER.fullmatch(path.name):
        return True
    if path.suffix == ".sha256" and FREEZE_CHAPTER.fullmatch(path.with_suffix(".md").name):
        return True
    if FROZEN_IMAGE_ASSET.fullmatch(path.name):
        return True
    return False


def validate_freeze_directories(story: Path) -> None:
    for directory in freeze_dirs(story):
        if directory.is_symlink():
            raise VNError(f"Freeze path must not be a symlink: {directory}")
        if not directory.exists():
            continue
        if not directory.is_dir():
            raise VNError(f"Freeze path is not a directory: {repo_rel(directory)}")
        unknown = [
            path for path in directory.iterdir()
            if path.is_symlink() or not path.is_file() or not recognized_freeze_file(path)
        ]
        if unknown:
            names = ", ".join(path.name for path in sorted(unknown))
            raise VNError(f"Freeze directory contains unknown files; move them before continuing: {names}")


def clear_freeze_directories(story: Path) -> None:
    validate_freeze_directories(story)
    for directory in freeze_dirs(story):
        if not directory.is_dir():
            continue
        for path in list(directory.iterdir()):
            if not recognized_freeze_file(path):
                raise VNError(f"Freeze directory changed while it was being cleared: {path.name}")
            path.unlink()
        try:
            directory.rmdir()
        except OSError as exc:
            raise VNError(f"Freeze directory changed while it was being cleared: {repo_rel(directory)}") from exc


def freeze_records(story: Path) -> list[tuple[str, int, Path, Path]]:
    validate_freeze_directories(story)
    result: list[tuple[str, int, Path, Path]] = []
    for directory in freeze_dirs(story):
        if not directory.is_dir():
            continue
        for path in directory.glob("*.md"):
            match = FREEZE_CHAPTER.fullmatch(path.name)
            if match:
                mode, raw_number = match.groups()
                result.append((mode, int(raw_number), path, path.with_suffix(".sha256")))
    return sorted(result, key=lambda item: item[2].name)


def current_freeze(story: Path) -> tuple[str, int, Path, str] | None:
    records = freeze_records(story)
    if not records:
        return None
    if len(records) != 1:
        raise VNError("Multiple frozen chapters exist; freeze one chapter again")
    mode, number, path, digest_path = records[0]
    if not digest_path.is_file():
        raise VNError("Frozen chapter checksum is missing")
    digest = digest_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or sha256(path) != digest:
        raise VNError("Frozen chapter bytes changed")
    return mode, number, path, digest


def path_has_symlink(path: Path) -> bool:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def read_regular_file_exact(path: Path, label: str) -> bytes:
    if path_has_symlink(path):
        raise VNError(f"{label} must not be a symlink or pass through one")
    try:
        before = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise VNError(f"{label} does not exist") from exc
    if not stat.S_ISREG(before.st_mode):
        raise VNError(f"{label} must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
        try:
            chunks: list[bytes] = []
            while True:
                chunk = os.read(descriptor, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
            value = b"".join(chunks)
            after = os.fstat(descriptor)
        finally:
            os.close(descriptor)
    except OSError as exc:
        raise VNError(f"{label} could not be read safely") from exc
    identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if identity_before != identity_after:
        raise VNError(f"{label} changed while it was being read")
    return value


def frozen_image_bundle(story: Path, frozen_path: Path, digest: str) -> ImageBundle | None:
    directory = frozen_path.parent
    manifest_path = directory / "image-bundle.json"
    digest_path = directory / "image-bundle.sha256"
    if not manifest_path.exists() and not digest_path.exists():
        return None
    if not manifest_path.is_file() or manifest_path.is_symlink() or not digest_path.is_file() or digest_path.is_symlink():
        raise VNError("Frozen image bundle is incomplete")
    manifest_value = manifest_path.read_bytes()
    manifest_digest = digest_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", manifest_digest) or sha256_bytes(manifest_value) != manifest_digest:
        raise VNError("Frozen image bundle manifest changed")
    data = read_json_bytes(manifest_value, "Frozen image bundle manifest")
    freeze_match = FREEZE_CHAPTER.fullmatch(frozen_path.name)
    if not freeze_match:
        raise VNError("Frozen chapter filename is invalid")
    chapter = int(freeze_match.group(2))

    def loader(record: dict[str, Any], index: int) -> bytes:
        snapshot = record.get("snapshot")
        expected = f"image-{index:02d}{Path(record.get('file', '')).suffix.lower()}"
        if snapshot != expected or not FROZEN_IMAGE_ASSET.fullmatch(expected):
            raise VNError(f"Image {index} has an invalid frozen snapshot path")
        path = directory / expected
        return read_regular_file_exact(path, f"Frozen image {index}")

    return validate_manifest_data(
        data,
        chapter=chapter,
        candidate_id=digest,
        prose=frozen_path.read_bytes(),
        asset_loader=loader,
        expected_count=required_image_count(story, chapter),
        frozen=True,
    )


def cmd_bind_images(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    source_manifest = Path(args.manifest).expanduser().absolute()
    with story_lock(story):
        freeze = current_freeze(story)
        if not freeze:
            raise VNError("Freeze the exact chapter prose before binding images")
        _, chapter, frozen_path, digest = freeze
        if expected_release_ids(frozen_path.parent) is not None:
            raise VNError("Publication already started; finish or refreeze before binding images")
        manifest_value = read_regular_file_exact(source_manifest, "Image placement manifest")
        data = read_json_bytes(manifest_value, "Image placement manifest")
        if not isinstance(data, dict):
            raise VNError("Image placement manifest must be a JSON object")
        manifest_parent = source_manifest.parent

        sources: dict[int, str] = {}

        def loader(record: dict[str, Any], index: int) -> bytes:
            source = sources.get(index)
            if not isinstance(source, str) or not source.strip() or "\x00" in source:
                raise VNError(f"Image {index} needs a source path")
            raw = Path(source).expanduser()
            path = raw if raw.is_absolute() else manifest_parent / raw
            if path.suffix.lower() != Path(record.get("file", "")).suffix.lower():
                raise VNError(f"Image {index} source and destination extensions must match")
            return read_regular_file_exact(path.absolute(), f"Image {index} source")

        # Input uses destination/source; the frozen durable form uses file/snapshot.
        records = data.get("images")
        if isinstance(records, list):
            normalized = []
            for index, record in enumerate(records, 1):
                if not isinstance(record, dict):
                    normalized.append(record)
                    continue
                record = dict(record)
                if "destination" not in record or "file" in record:
                    raise VNError("Each input image needs one destination field")
                source = record.pop("source", None)
                if not isinstance(source, str):
                    raise VNError(f"Image {index} needs a source path")
                sources[index] = source
                record["file"] = record.pop("destination")
                normalized.append(record)
            data = dict(data)
            data["images"] = normalized
        bundle = validate_manifest_data(
            data,
            chapter=chapter,
            candidate_id=digest,
            prose=frozen_path.read_bytes(),
            asset_loader=loader,
            expected_count=required_image_count(story, chapter),
            frozen=False,
        )
        durable_directory = chapter_image_dir(story, chapter)
        if durable_directory.exists() and (
            durable_directory.is_symlink()
            or not durable_directory.is_dir()
            or (
                not chapter_image_manifest(story, chapter).is_file()
                and any(durable_directory.iterdir())
            )
            or (freeze[0] == "advance" and any(durable_directory.iterdir()))
        ):
            raise VNError(
                "The new chapter's durable image directory already contains unowned work"
            )
        if freeze[0] == "replace" and chapter_image_manifest(story, chapter).is_file():
            prior = load_durable_image_bundle(
                story,
                chapter,
                chapter_path(story, chapter).read_bytes(),
            )
            if prior is not None and {item.file for item in prior.images} != {item.file for item in bundle.images}:
                raise VNError(
                    "A replacement image bundle must reuse the chapter's canonical asset filenames"
                )
        frozen_value = frozen_manifest_bytes(bundle)
        directory = frozen_path.parent
        for path in list(directory.iterdir()):
            if path.name in {"image-bundle.json", "image-bundle.sha256"} or FROZEN_IMAGE_ASSET.fullmatch(path.name):
                path.unlink()
        for index, item in enumerate(bundle.images, 1):
            snapshot = directory / f"image-{index:02d}{Path(item.file).suffix.lower()}"
            write_bytes_atomic(snapshot, item.value)
        write_bytes_atomic(directory / "image-bundle.json", frozen_value)
        write_bytes_atomic(
            directory / "image-bundle.sha256",
            (sha256_bytes(frozen_value) + "\n").encode("ascii"),
        )


def frozen_publication_intent(directory: Path) -> tuple[bytes, bool]:
    choice = directory / "publish-choice.md"
    digest_path = directory / "publish-choice.sha256"
    action_path = directory / "reader-action"
    if not choice.is_file() or not digest_path.is_file() or not action_path.is_file():
        raise VNError("Frozen publication intent is incomplete; freeze the chapter again")
    value = choice.read_bytes()
    digest = digest_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or sha256_bytes(value) != digest:
        raise VNError("Frozen publication choice changed")
    if value.strip():
        choice_labels(value)
    action = action_path.read_text(encoding="ascii").strip()
    if action not in {"deliver", "hold"}:
        raise VNError("Frozen reader action is invalid")
    return value, action == "deliver"


def expected_release_ids(directory: Path) -> tuple[str, str, str] | None:
    tree_path = directory / "expected-tree"
    if not tree_path.exists():
        return None
    if not tree_path.is_file():
        raise VNError("Publication recovery identity is invalid")
    values = tree_path.read_text(encoding="ascii").splitlines()
    if len(values) != 3 or not all(GIT_OID.fullmatch(item) for item in values):
        raise VNError("Publication recovery identity is invalid")
    return values[0], values[1], values[2]


def status_data(story: Path) -> dict[str, Any]:
    errors = doctor_errors(story)
    latest = latest_chapter(story)
    pending = pending_choice_bytes(story)
    try:
        labels = choice_labels(pending)
    except VNError:
        labels = []
    record = choice_record_path(story, latest)
    choice_recorded = (
        choice_record_is_authoritative(
            story,
            latest,
            require_live_menu=bool(pending.strip()),
        )
        if latest else False
    )
    try:
        freeze = current_freeze(story)
    except VNError as exc:
        freeze = None
        errors.append(str(exc))
    if freeze:
        mechanical_state = "frozen"
    elif labels and not choice_recorded:
        mechanical_state = "await_choice"
    else:
        mechanical_state = "idle"
    local = story / "PUBLISH" / "book.epub"
    external = external_epub(story)
    status = {
        "story": story.name,
        "published_chapter": latest,
        "next_chapter": latest + 1,
        "mechanical_state": mechanical_state,
        "pending_choice_labels": labels,
        "choice_recorded": choice_recorded,
        "freeze": ({"mode": freeze[0], "chapter": freeze[1]} if freeze else None),
        "local_epub": str(local),
        "external_epub": str(external),
    }
    if errors:
        status["mechanical_blockers"] = list(dict.fromkeys(errors))
    return status


def cmd_doctor(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    errors = doctor_errors(story)
    if errors:
        print(json.dumps({"mechanically_ok": False, "errors": errors}, indent=2))
        raise SystemExit(1)


def cmd_status(args: argparse.Namespace) -> None:
    print(json.dumps(status_data(story_path(args.story)), indent=2))


def choice_record_bytes(chapter: int, kind: str, answer: str, menu: bytes) -> bytes:
    menu_text = menu.decode("utf-8")
    text = (
        f"# Reader choice after Chapter {chapter}\n\n"
        f"- **Kind:** {kind}\n"
        + (f"- **Selected:** {answer}\n" if kind == "labeled" else "")
        + "\n## Reader answer\n\n"
        + answer
        + "\n\n## Presented menu\n\n"
        + menu_text.rstrip()
        + "\n"
    )
    return text.encode("utf-8")


def cmd_choose(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    with story_lock(story):
        if any(directory.is_dir() and any(directory.iterdir()) for directory in freeze_dirs(story)):
            raise VNError("Finish or replace the active chapter freeze before recording a choice")
        latest = latest_chapter(story)
        menu = pending_choice_bytes(story)
        labels = choice_labels(menu)
        if not latest or not labels:
            raise VNError("No reader choice is waiting")
        if not committed_clean(pending_choice_path(story)):
            raise VNError("Pending choice must match its committed published version")
        provided = sum(
            value is not None
            for value in (args.label, args.freeform, args.freeform_file)
        )
        if provided != 1:
            raise VNError("Pass exactly one of --label, --freeform, or --freeform-file")
        if args.label is not None:
            label = args.label.upper()
            if label not in labels:
                raise VNError(f"Invalid choice {label}; expected one of {labels}")
            kind, answer = "labeled", label
        else:
            kind = "freeform"
            if args.freeform_file is not None:
                source = Path(args.freeform_file).expanduser().resolve()
                if not source.is_file():
                    raise VNError(f"Freeform file does not exist: {source}")
                try:
                    answer = source.read_text(encoding="utf-8")
                except UnicodeDecodeError as exc:
                    raise VNError("Freeform answer must be UTF-8 text") from exc
            else:
                answer = args.freeform
            if not answer or not answer.strip():
                raise VNError("Freeform answer must not be empty")
            if "\x00" in answer or len(answer) > 2000:
                raise VNError("Freeform answer must be plain text of at most 2000 characters")
        record = choice_record_path(story, latest)
        value = choice_record_bytes(latest, kind, answer, menu)
        rel = repo_rel(record)
        head_value = ref_bytes("HEAD", rel)
        if head_value is not None:
            if head_value != value:
                raise VNError("A different reader choice is already recorded")
            if committed_clean(record):
                return
            subject = f"story({story.name}): record choice after chapter {latest:02d}"
            if git("show", "-s", "--format=%s", "HEAD") != subject:
                raise VNError("Committed reader choice and live receipt disagree")
            parent = git("rev-parse", "HEAD^")
            changed = set(
                filter(None, git("diff-tree", "--no-commit-id", "--name-only", "-r", parent, "HEAD").splitlines())
            )
            if changed != {rel}:
                raise VNError("Committed reader choice changed paths outside its receipt")
            sync_exact_paths({record: value}, parent, git("rev-parse", "HEAD"), allow_commit_state=True)
            return
        dirty = git("status", "--porcelain", "--untracked-files=all", "--", rel)
        if dirty:
            raise VNError("Choice receipt path already contains uncommitted work")
        commit, _, parent = exact_content_commit(
            {record: value},
            f"story({story.name}): record choice after chapter {latest:02d}",
        )
        sync_exact_paths({record: value}, parent, commit, allow_commit_state=False)


def validate_chapter_bytes(value: bytes, expected_number: int) -> None:
    if not value.strip():
        raise VNError("Frozen chapter is empty")
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VNError("Frozen chapter must be UTF-8 text") from exc
    if CHOICE_MARKER.search(text):
        raise VNError("Frozen prose contains a choice footer")
    heading = CHAPTER_HEADING.match(text)
    if not heading:
        raise VNError(f"Chapter must begin with '# Chapter {expected_number}'")
    if int(heading.group(1)) != expected_number:
        raise VNError(
            f"Chapter heading says {heading.group(1)}; expected Chapter {expected_number}"
        )


def cmd_freeze(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    source = Path(args.chapter).expanduser().resolve()
    if not source.is_file():
        raise VNError(f"Chapter file does not exist: {source}")
    value = source.read_bytes()
    with story_lock(story):
        chapter_dirt = published_paths_dirty(story)
        if chapter_dirt:
            raise VNError("Published chapter paths contain uncommitted work")
        latest = latest_chapter(story)
        next_choice = getattr(args, "next_choice", None)
        no_choice = bool(getattr(args, "no_choice", False))
        hold_reader = bool(getattr(args, "hold_reader", False))
        intent_count = sum((next_choice is not None, no_choice, hold_reader))
        if args.replace is not None:
            if intent_count:
                raise VNError("Replacement freeze preserves the committed menu and takes no reader-intent flag")
            if args.replace < 1 or args.replace > latest:
                raise VNError("--replace must name an existing published chapter")
            mode, number = "replace", args.replace
            if value == chapter_path(story, number).read_bytes():
                raise VNError("Replacement chapter is unchanged")
            pending = ref_bytes("HEAD", repo_rel(pending_choice_path(story))) or b""
            if pending.strip():
                choice_labels(pending)
            deliver = True
        else:
            if intent_count != 1:
                raise VNError("Advance freeze requires exactly one of --hold-reader, --next-choice, or --no-choice")
            mode, number = "advance", latest + 1
            menu = pending_choice_bytes(story)
            if menu.strip():
                choice_labels(menu)
                if not choice_record_is_authoritative(story, latest):
                    raise VNError("Record the waiting reader choice before freezing the next chapter")
            if next_choice is not None:
                choice_source = Path(next_choice).expanduser().resolve()
                if not choice_source.is_file():
                    raise VNError(f"Next-choice file does not exist: {choice_source}")
                pending = choice_source.read_bytes()
                choice_labels(pending)
            else:
                pending = b""
            deliver = not hold_reader
        dirty_owned = publication_owned_dirty(story, number)
        if dirty_owned:
            details = "\n".join(dirty_owned)
            raise VNError("Publication-owned paths are dirty; resolve them before freezing:\n" + details)
        validate_chapter_bytes(value, number)
        clear_freeze_directories(story)
        directory = freeze_dir(story)
        directory.mkdir(parents=True, exist_ok=True)
        frozen = directory / f"{mode}-{number}.md"
        write_bytes_atomic(frozen, value)
        write_bytes_atomic(frozen.with_suffix(".sha256"), (sha256_bytes(value) + "\n").encode("ascii"))
        write_bytes_atomic(directory / "publish-choice.md", pending)
        write_bytes_atomic(
            directory / "publish-choice.sha256",
            (sha256_bytes(pending) + "\n").encode("ascii"),
        )
        write_bytes_atomic(directory / "reader-action", b"deliver\n" if deliver else b"hold\n")


def load_durable_image_bundle(story: Path, chapter: int, prose: bytes) -> ImageBundle | None:
    manifest = chapter_image_manifest(story, chapter)
    required = required_image_count(story, chapter)
    if not manifest.exists():
        if required is not None:
            raise VNError(f"Chapter {chapter} is missing its required image manifest")
        return None
    manifest_value = read_regular_file_exact(manifest, f"Chapter {chapter} image manifest")
    data = read_json_bytes(manifest_value, f"Chapter {chapter} image manifest")
    directory = manifest.parent

    def loader(record: dict[str, Any], index: int) -> bytes:
        file = safe_image_file(record.get("file"), chapter)
        return read_regular_file_exact(directory / file, f"Chapter {chapter} image {index}")

    bundle = validate_manifest_data(
        data,
        chapter=chapter,
        candidate_id=sha256_bytes(prose),
        prose=prose,
        asset_loader=loader,
        expected_count=required,
        frozen=False,
    )
    expected = {IMAGE_MANIFEST_NAME, *(item.file for item in bundle.images)}
    if manifest.parent.is_symlink() or not manifest.parent.is_dir():
        raise VNError(f"Chapter {chapter} image directory is invalid")
    actual = {path.name for path in manifest.parent.iterdir()}
    if actual != expected or any(path.is_symlink() or not path.is_file() for path in manifest.parent.iterdir()):
        raise VNError(f"Chapter {chapter} image directory contains unowned or invalid assets")
    return bundle


def markdown_alt(value: str) -> str:
    return value.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def inject_image_markdown(value: bytes, bundle: ImageBundle | None) -> bytes:
    if bundle is None:
        return value
    parts = re.split(rb"(\r?\n[ \t]*\r?\n)", value.rstrip())
    placements = {item.paragraph: item for item in bundle.images}
    paragraph = 0
    output: list[bytes] = []
    for index, part in enumerate(parts):
        output.append(part)
        if index % 2 or index == 0 or not part.strip():
            continue
        paragraph += 1
        item = placements.get(paragraph)
        if item is None:
            continue
        path = f"images/chapter-{bundle.chapter:02d}/{item.file}"
        output.append(f"\n\n![{markdown_alt(item.alt)}]({path})".encode("utf-8"))
    if paragraph < max(placements, default=0):
        raise VNError("Image placement could not be applied to the frozen prose")
    return b"".join(output) + b"\n"


def bundles_for_publication(
    story: Path,
    replacement: tuple[int, bytes] | None = None,
    replacement_bundle: ImageBundle | None = None,
    base_ref: str | None = None,
) -> dict[int, ImageBundle]:
    latest = latest_chapter(story)
    final = max(latest, replacement[0] if replacement else 0)
    prior_bundles = bundles_at_ref(story, base_ref)[1] if base_ref is not None else None
    result: dict[int, ImageBundle] = {}
    for number in range(1, final + 1):
        if replacement and replacement[0] == number:
            bundle = replacement_bundle
            if bundle is None and (
                required_image_count(story, number) is not None
                or chapter_image_manifest(story, number).exists()
            ):
                raise VNError(f"Chapter {number} requires a frozen image bundle")
            if bundle is not None and bundle.candidate_id != sha256_bytes(replacement[1]):
                raise VNError("Replacement image bundle does not match the frozen prose")
        else:
            if prior_bundles is not None:
                bundle = prior_bundles.get(number)
            else:
                prose = chapter_path(story, number).read_bytes()
                bundle = load_durable_image_bundle(story, number, prose)
        if bundle is not None:
            result[number] = bundle
    return result


def reader_inputs_for_publication(
    story: Path,
    replacement: tuple[int, bytes] | None,
    pending: bytes,
) -> dict[int, tuple[bytes, bytes]]:
    latest = latest_chapter(story)
    final = max(latest, replacement[0] if replacement else 0)
    result: dict[int, tuple[bytes, bytes]] = {}
    for number in range(1, final + 1):
        if replacement and replacement[0] == number:
            prose = replacement[1]
        else:
            prose = chapter_path(story, number).read_bytes()
        result[number] = (prose, pending if number == final else b"")
    return result


def reader_inputs_at_ref(
    story: Path,
    ref: str,
    chapters: list[int],
    pending: bytes,
) -> dict[int, tuple[bytes, bytes]]:
    result: dict[int, tuple[bytes, bytes]] = {}
    final = chapters[-1] if chapters else 0
    for number in chapters:
        prose = ref_bytes(ref, repo_rel(chapter_path(story, number)))
        if prose is None:
            raise VNError(f"Publication tree is missing {chapter_name(number)}")
        result[number] = (prose, pending if number == final else b"")
    return result


def assemble_full(
    story: Path,
    replacement: tuple[int, bytes] | None = None,
    replacement_bundle: ImageBundle | None = None,
    bundles: dict[int, ImageBundle] | None = None,
) -> bytes:
    title, author = parse_metadata(story / "PUBLISH" / "metadata.txt")
    latest = latest_chapter(story)
    final = max(latest, replacement[0] if replacement else 0)
    if bundles is None:
        bundles = bundles_for_publication(story, replacement, replacement_bundle)
    pieces = [f"# {title}\n\n*{author}*\n\n".encode("utf-8")]
    for number in range(1, final + 1):
        if replacement and replacement[0] == number:
            value = replacement[1]
        else:
            path = chapter_path(story, number)
            if not path.is_file():
                raise VNError(f"Missing chapter {chapter_name(number)}")
            value = path.read_bytes()
        validate_chapter_bytes(value, number)
        pieces.append(inject_image_markdown(value, bundles.get(number)).rstrip() + b"\n\n")
    return b"".join(pieces)


def assemble_full_at_ref(story: Path, ref: str) -> bytes:
    metadata_rel = repo_rel(story / "PUBLISH" / "metadata.txt")
    metadata = ref_bytes(ref, metadata_rel) or b""
    title, author = parse_metadata_bytes(metadata)
    numbers, bundles = bundles_at_ref(story, ref)
    pieces = [f"# {title}\n\n*{author}*\n\n".encode("utf-8")]
    for number in numbers:
        value = ref_bytes(ref, repo_rel(chapter_path(story, number)))
        if value is None:
            raise VNError(f"Publication tree is missing {chapter_name(number)}")
        validate_chapter_bytes(value, number)
        pieces.append(inject_image_markdown(value, bundles.get(number)).rstrip() + b"\n\n")
    return b"".join(pieces)


def run_converter(command: list[str]) -> None:
    result = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
    )
    if result.returncode:
        raise VNError(result.stderr.strip() or "ebook-convert failed")


def xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def zip_href(base: str, href: str) -> str:
    split = urlsplit(href)
    if split.scheme or split.netloc or split.query:
        raise VNError("EPUB contains an unsafe external or query-bearing reference")
    decoded = unquote(split.path)
    if not decoded or decoded.startswith("/") or "\\" in decoded:
        raise VNError("EPUB contains an unsafe empty or absolute reference")
    joined = posixpath.normpath(posixpath.join(base, decoded))
    if joined == ".." or joined.startswith("../"):
        raise VNError("EPUB contains a path outside its package")
    return joined


def parse_zip_xml(archive: zipfile.ZipFile, name: str, label: str) -> ET.Element:
    try:
        return ET.fromstring(archive.read(name))
    except KeyError as exc:
        raise VNError(f"EPUB is missing {label}") from exc
    except ET.ParseError as exc:
        raise VNError(f"EPUB has malformed {label}") from exc


def normalize_visible_text(value: str) -> str:
    return " ".join(html.unescape(value).split())


def markdown_block_text(value: bytes) -> str:
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VNError("Expected reader text is not UTF-8") from exc
    lines: list[str] = []
    in_fence = False
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"^(```|~~~)", line):
            in_fence = not in_fence
            continue
        if re.fullmatch(r"(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,}", line):
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^(?:>\s*)+", "", line)
        line = re.sub(r"^(?:[-+*]|\d+[.)])\s+", "", line)
        lines.append(line)
    text = " ".join(lines)
    text = re.sub(r"!\[(?:\\.|[^\]])*\]\([^\n)]+\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^\n)]+\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(?<!\\)[*_~`]", "", text)
    text = re.sub(r"\\([\\`*{}\[\]()#+.!_>~-])", r"\1", text)
    return normalize_visible_text(text)


def append_reader_token(tokens: list[tuple[str, str]], kind: str, value: str) -> None:
    if not value:
        return
    if kind == "text" and tokens and tokens[-1][0] == "text":
        tokens[-1] = ("text", normalize_visible_text(tokens[-1][1] + " " + value))
    else:
        tokens.append((kind, value))


def expected_reader_tokens(
    prose: bytes,
    chapter: int,
    bundle: ImageBundle | None,
    menu: bytes = b"",
) -> list[tuple[str, str]]:
    validate_chapter_bytes(prose, chapter)
    blocks = [block.strip() for block in re.split(rb"\r?\n[ \t]*\r?\n", prose.strip()) if block.strip()]
    placements = {item.paragraph: item for item in bundle.images} if bundle else {}
    tokens: list[tuple[str, str]] = []
    for index, block in enumerate(blocks):
        append_reader_token(tokens, "text", markdown_block_text(block))
        if index > 0 and index in placements:
            append_reader_token(tokens, "image", placements[index].sha256)
    if menu.strip():
        for block in re.split(rb"\r?\n[ \t]*\r?\n", menu.strip()):
            append_reader_token(tokens, "text", markdown_block_text(block))
    return tokens


def xhtml_body_tokens(
    root: ET.Element,
    *,
    document: str,
    package_images: dict[str, str],
    cover_ids: set[str],
    archive: zipfile.ZipFile,
    expected_alt: dict[str, str],
) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    bodies = [element for element in root.iter() if xml_local(element.tag) == "body"]
    if len(bodies) != 1:
        raise VNError(f"EPUB spine document {document} must contain one body")
    tokens: list[tuple[str, str]] = []
    image_hashes: list[str] = []
    cover_targets: list[str] = []
    base = posixpath.dirname(document)

    def image_reference(element: ET.Element, parent: ET.Element) -> tuple[str, str]:
        local = xml_local(element.tag)
        if local == "img":
            return element.get("src", ""), element.get("alt", "")
        hrefs = [
            value
            for value in (
                element.get("href"),
                element.get("{http://www.w3.org/1999/xlink}href"),
            )
            if value
        ]
        if len(set(hrefs)) != 1:
            raise VNError("EPUB SVG image must name one coherent href target")
        titles = [
            normalize_visible_text("".join(child.itertext()))
            for child in parent
            if xml_local(child.tag) in {"title", "desc"}
            and normalize_visible_text("".join(child.itertext()))
        ]
        alt = element.get("alt") or element.get("aria-label") or parent.get("aria-label") or " ".join(titles)
        return hrefs[0], alt

    def walk(element: ET.Element, *, inside_svg: bool = False) -> None:
        element_local = xml_local(element.tag)
        suppress_svg_text = inside_svg and element_local in {"title", "desc"}
        if element.text and not suppress_svg_text:
            append_reader_token(tokens, "text", normalize_visible_text(element.text))
        for child in element:
            local = xml_local(child.tag)
            if local in {"img", "image"}:
                raw_target, alt = image_reference(child, element)
                target = zip_href(base, raw_target)
                if target not in package_images:
                    raise VNError("EPUB prose points to an image outside the OPF manifest")
                item_id = package_images[target]
                if item_id in cover_ids:
                    cover_targets.append(target)
                else:
                    digest = sha256_bytes(archive.read(target))
                    if digest not in expected_alt or alt != expected_alt[digest]:
                        raise VNError("EPUB image reference or alt text does not match its chapter manifest")
                    append_reader_token(tokens, "image", digest)
                    image_hashes.append(digest)
            elif local not in {"script", "style"}:
                walk(child, inside_svg=inside_svg or element_local == "svg" or local == "svg")
            if child.tail:
                append_reader_token(tokens, "text", normalize_visible_text(child.tail))
    walk(bodies[0])
    return tokens, image_hashes, cover_targets


def validate_epub(
    path: Path,
    expected_chapters: list[int],
    bundles: dict[int, ImageBundle],
    reader_inputs: dict[int, tuple[bytes, bytes]],
) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise VNError("EPUB ZIP checksum validation failed")
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise VNError("EPUB ZIP contains duplicate paths")
            for name in names:
                if not name or name.startswith("/") or "\\" in name:
                    raise VNError("EPUB ZIP contains an unsafe path")
                normalized = posixpath.normpath(name.rstrip("/"))
                if normalized == ".." or normalized.startswith("../"):
                    raise VNError("EPUB ZIP contains an unsafe path")
            try:
                if archive.read("mimetype") != b"application/epub+zip":
                    raise VNError("EPUB mimetype is invalid")
            except KeyError as exc:
                raise VNError("EPUB is missing its mimetype") from exc
            container = parse_zip_xml(archive, "META-INF/container.xml", "container.xml")
            roots = [item for item in container.iter() if xml_local(item.tag) == "rootfile"]
            if len(roots) != 1:
                raise VNError("EPUB must name exactly one OPF package")
            opf_name = zip_href("", roots[0].get("full-path", ""))
            opf = parse_zip_xml(archive, opf_name, "OPF package")
            opf_dir = posixpath.dirname(opf_name)
            manifest_nodes = [item for item in opf.iter() if xml_local(item.tag) == "manifest"]
            spine_nodes = [item for item in opf.iter() if xml_local(item.tag) == "spine"]
            if len(manifest_nodes) != 1 or len(spine_nodes) != 1:
                raise VNError("EPUB OPF must contain one manifest and one spine")
            manifest: dict[str, tuple[str, str, str]] = {}
            for item in manifest_nodes[0]:
                if xml_local(item.tag) != "item":
                    continue
                item_id, href, media = item.get("id", ""), item.get("href", ""), item.get("media-type", "")
                if not item_id or item_id in manifest or not media:
                    raise VNError("EPUB OPF manifest has an invalid item")
                target = zip_href(opf_dir, href)
                if target not in names:
                    raise VNError("EPUB OPF manifest points to a missing asset")
                manifest[item_id] = (target, media, item.get("properties", ""))
            spine: list[str] = []
            for item in spine_nodes[0]:
                if xml_local(item.tag) != "itemref":
                    continue
                item_id = item.get("idref", "")
                if item_id not in manifest or manifest[item_id][1] != "application/xhtml+xml":
                    raise VNError("EPUB spine points to a missing or non-XHTML item")
                spine.append(manifest[item_id][0])
            if not spine:
                raise VNError("EPUB spine is empty")
            meta_covers = [
                element.get("content", "")
                for element in opf.iter()
                if xml_local(element.tag) == "meta" and element.get("name") == "cover"
            ]
            property_covers = [
                item_id for item_id, (_, _, properties) in manifest.items()
                if "cover-image" in properties.split()
            ]
            if len(meta_covers) > 1 or len(property_covers) > 1:
                raise VNError("EPUB declares more than one cover")
            cover_ids = set(meta_covers + property_covers)
            if "" in cover_ids or len(cover_ids) > 1:
                raise VNError("EPUB cover declarations do not name one coherent asset")
            package_images = {
                target: item_id
                for item_id, (target, media, _) in manifest.items()
                if media.startswith("image/")
            }
            if cover_ids:
                cover_id = next(iter(cover_ids))
                if cover_id not in manifest or not manifest[cover_id][1].startswith("image/"):
                    raise VNError("EPUB cover declaration does not name an image asset")
            noncover = {target for target, item_id in package_images.items() if item_id not in cover_ids}
            expected_items = [item for chapter in sorted(bundles) for item in bundles[chapter].images]
            expected_hashes = {item.sha256 for item in expected_items}
            if len(expected_hashes) != len(expected_items):
                raise VNError("Publication image assets are not globally unique")
            actual_by_hash: dict[str, str] = {}
            for target in noncover:
                digest = sha256_bytes(archive.read(target))
                if digest in actual_by_hash:
                    raise VNError("EPUB contains duplicate non-cover image assets")
                actual_by_hash[digest] = target
            if set(actual_by_hash) != expected_hashes:
                raise VNError("EPUB non-cover image assets do not exactly match the chapter manifests")
            expected_alt = {item.sha256: item.alt for item in expected_items}
            expected_media = {item.sha256: item.epub_media_type for item in expected_items}
            for digest, target in actual_by_hash.items():
                item_id = package_images[target]
                if manifest[item_id][1] != expected_media[digest]:
                    raise VNError("EPUB image media type does not match its durable manifest")

            chapter_order: list[int] = []
            chapter_docs: dict[int, str] = {}
            chapter_tokens: dict[int, list[tuple[str, str]]] = {number: [] for number in expected_chapters}
            chapter_images: dict[int, list[str]] = {number: [] for number in expected_chapters}
            cover_targets: list[str] = []
            current_chapter: int | None = None
            for document in spine:
                root = parse_zip_xml(archive, document, f"spine document {document}")
                document_chapters: list[int] = []
                for element in root.iter():
                    if xml_local(element.tag) != "h1":
                        continue
                    match = re.match(r"Chapter\s+([1-9]\d*)\b", "".join(element.itertext()).strip())
                    if match:
                        document_chapters.append(int(match.group(1)))
                if len(document_chapters) > 1:
                    raise VNError("EPUB places multiple chapter headings in one spine document")
                if document_chapters:
                    current_chapter = document_chapters[0]
                    if current_chapter in chapter_docs:
                        raise VNError("EPUB repeats a chapter heading")
                    chapter_order.append(current_chapter)
                    chapter_docs[current_chapter] = document
                tokens, image_hashes, covers = xhtml_body_tokens(
                    root,
                    document=document,
                    package_images=package_images,
                    cover_ids=cover_ids,
                    archive=archive,
                    expected_alt=expected_alt,
                )
                cover_targets.extend(covers)
                if current_chapter in chapter_tokens:
                    for kind, value in tokens:
                        append_reader_token(chapter_tokens[current_chapter], kind, value)
                    chapter_images[current_chapter].extend(image_hashes)
            if chapter_order != expected_chapters:
                raise VNError(f"EPUB spine chapter order is {chapter_order}; expected {expected_chapters}")
            if cover_ids:
                cover_target = manifest[next(iter(cover_ids))][0]
                if cover_targets != [cover_target]:
                    raise VNError("EPUB cover is missing, duplicated, or used outside its single cover position")
            elif cover_targets:
                raise VNError("EPUB references a cover that is not coherently declared")

            referenced_hashes = [digest for number in expected_chapters for digest in chapter_images[number]]
            if sorted(referenced_hashes) != sorted(expected_hashes):
                raise VNError("EPUB does not reference each manifest-owned image exactly once")
            for number in expected_chapters:
                if number not in reader_inputs:
                    raise VNError(f"Missing expected reader input for Chapter {number}")
                prose, menu = reader_inputs[number]
                expected_sequence = [
                    item.sha256 for item in sorted(
                        bundles.get(number, ImageBundle(number, "", ())).images,
                        key=lambda item: item.paragraph,
                    )
                ]
                if chapter_images[number] != expected_sequence:
                    raise VNError(f"EPUB Chapter {number} image order or paragraph placement is wrong")
                expected_tokens = expected_reader_tokens(prose, number, bundles.get(number), menu)
                if chapter_tokens[number] != expected_tokens:
                    raise VNError(f"EPUB reader-visible content differs from exact Chapter {number} input")

            toc_id = spine_nodes[0].get("toc", "")
            toc_pairs: list[tuple[int, str]] = []
            if toc_id:
                if toc_id not in manifest:
                    raise VNError("EPUB spine names a missing TOC")
                toc_name = manifest[toc_id][0]
                toc_root = parse_zip_xml(archive, toc_name, "TOC")
                toc_base = posixpath.dirname(toc_name)
                for point in (item for item in toc_root.iter() if xml_local(item.tag) == "navPoint"):
                    labels = [
                        item
                        for child in point
                        if xml_local(child.tag) == "navLabel"
                        for item in child.iter()
                        if xml_local(item.tag) == "text"
                    ]
                    contents = [item for item in point if xml_local(item.tag) == "content"]
                    if len(contents) != 1:
                        raise VNError("EPUB NCX entry does not name exactly one target")
                    target = zip_href(toc_base, contents[0].get("src", ""))
                    if target not in names:
                        raise VNError("EPUB NCX points to a missing target")
                    label = "".join(labels[0].itertext()).strip() if labels else ""
                    match = re.match(r"Chapter\s+([1-9]\d*)\b", label)
                    if match:
                        toc_pairs.append((int(match.group(1)), target))
            else:
                nav_items = [value for value in manifest.values() if "nav" in value[2].split()]
                if len(nav_items) != 1:
                    raise VNError("EPUB has no single readable TOC")
                nav_name = nav_items[0][0]
                nav_root = parse_zip_xml(archive, nav_name, "navigation document")
                nav_base = posixpath.dirname(nav_name)
                for element in (item for item in nav_root.iter() if xml_local(item.tag) == "a"):
                    target = zip_href(nav_base, element.get("href", ""))
                    if target not in names:
                        raise VNError("EPUB navigation document points to a missing target")
                    match = re.match(r"Chapter\s+([1-9]\d*)\b", "".join(element.itertext()).strip())
                    if match:
                        toc_pairs.append((int(match.group(1)), target))
            expected_toc = [(number, chapter_docs[number]) for number in expected_chapters]
            if toc_pairs != expected_toc:
                raise VNError(f"EPUB TOC labels or targets do not match the chapter spine: {toc_pairs}")
            for name in names:
                if Path(name).suffix.lower() in ALLOWED_IMAGE_EXTENSIONS and name not in package_images:
                    raise VNError("EPUB contains an unowned raster image")
    except zipfile.BadZipFile as exc:
        raise VNError("EPUB is not a valid ZIP archive") from exc


def build_publication(
    story: Path,
    output: Path,
    replacement: tuple[int, bytes] | None,
    pending: bytes,
    converter_runner: Callable[[list[str]], None] | None = None,
    converter: str | None = None,
    replacement_bundle: ImageBundle | None = None,
    base_ref: str | None = None,
) -> tuple[Path, Path, Path]:
    bundles = bundles_for_publication(story, replacement, replacement_bundle, base_ref)
    full_value = assemble_full(story, replacement, replacement_bundle, bundles)
    full = output / "full.md"
    build_input = output / "book-input.md"
    epub = output / "book.epub"
    output.mkdir(parents=True, exist_ok=True)
    full.write_bytes(full_value)
    build_input.write_bytes(full_value + (b"\n" + pending.rstrip() + b"\n" if pending.strip() else b""))
    for chapter, bundle in bundles.items():
        destination = output / "images" / f"chapter-{chapter:02d}"
        destination.mkdir(parents=True, exist_ok=True)
        for item in bundle.images:
            write_bytes_atomic(destination / item.file, item.value)
    title, author = parse_metadata(story / "PUBLISH" / "metadata.txt")
    executable = converter or shutil.which("ebook-convert")
    if not executable:
        raise VNError("ebook-convert not found; install Calibre")
    (converter_runner or run_converter)([
        executable, str(build_input), str(epub),
        "--title", title, "--authors", author, "--language", "en",
        "--chapter", "//h:h1", "--chapter-mark", "pagebreak",
    ])
    if not epub.is_file() or epub.stat().st_size == 0:
        raise VNError("ebook-convert did not create a non-empty EPUB")
    final = max(latest_chapter(story), replacement[0] if replacement else 0)
    chapters = list(range(1, final + 1))
    validate_epub(
        epub,
        chapters,
        bundles,
        reader_inputs_for_publication(story, replacement, pending),
    )
    return full, epub, build_input


def dirty_durable_paths(story: Path) -> list[str]:
    pathspecs = [repo_rel(story / name) for name in (*DURABLE_DIRS, *DURABLE_FILES)]
    output = git("status", "--porcelain", "--untracked-files=all", "--", *pathspecs)
    return [line for line in output.splitlines() if line]


def dirty_release_guard_paths(story: Path) -> list[str]:
    """Return dirty authority paths that must also block publication recovery."""
    pathspecs = [
        repo_rel(story / "PRODUCTION" / "choices"),
        repo_rel(story / "WORK" / "intent-declarations"),
    ]
    output = git("status", "--porcelain", "--untracked-files=all", "--", *pathspecs)
    return [line for line in output.splitlines() if line]


def intent_declaration_errors(story: Path, frozen_chapter: int) -> list[str]:
    """Validate immutable declaration files and block the chapter they govern."""
    directory = story / "WORK" / "intent-declarations"
    if not directory.exists():
        return []
    if not directory.is_dir() or directory.is_symlink():
        return ["Intent declaration directory is invalid"]
    errors: list[str] = []
    for path in sorted(directory.iterdir()):
        match = INTENT_DECLARATION_NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            errors.append(f"Invalid intent declaration path: {repo_rel(path)}")
            continue
        rel = repo_rel(path)
        if not committed_clean(path):
            errors.append(f"Intent declaration is not committed and clean: {rel}")
            continue
        history = [item for item in git("log", "--format=%H", "--", rel).splitlines() if item]
        if len(history) != 1:
            errors.append(f"Intent declaration is not immutable: {rel}")
            continue
        if int(match.group(1)) == frozen_chapter:
            errors.append(
                f"Active intent declaration must be retired before publishing Chapter "
                f"{frozen_chapter}: {rel}"
            )
    return errors


def publish_commit_paths(story: Path, chapter: int) -> set[str]:
    result = {
        repo_rel(chapter_path(story, chapter)),
        repo_rel(story / "STORY" / "full.md"),
        repo_rel(story / "PUBLISH" / "book.epub"),
        repo_rel(pending_choice_path(story)),
    }
    manifest = chapter_image_manifest(story, chapter)
    if manifest.is_file() and not manifest.is_symlink():
        result.add(repo_rel(manifest))
        try:
            data = read_json_bytes(manifest.read_bytes(), f"Chapter {chapter} image manifest")
            for record in data.get("images", []) if isinstance(data, dict) else []:
                if isinstance(record, dict):
                    result.add(repo_rel(manifest.parent / safe_image_file(record.get("file"), chapter)))
        except VNError:
            pass
    return result


def bundle_release_entries(story: Path, bundle: ImageBundle) -> dict[Path, bytes]:
    directory = chapter_image_dir(story, bundle.chapter)
    result = {directory / IMAGE_MANIFEST_NAME: durable_manifest_bytes(bundle)}
    result.update({directory / item.file: item.value for item in bundle.images})
    return result


def image_paths_at_ref(story: Path, chapter: int, ref: str) -> list[Path]:
    manifest = chapter_image_manifest(story, chapter)
    value = ref_bytes(ref, repo_rel(manifest))
    if value is None:
        return []
    data = read_json_bytes(value, f"Chapter {chapter} image manifest")
    if not isinstance(data, dict) or not isinstance(data.get("images"), list):
        raise VNError(f"Chapter {chapter} image manifest is invalid")
    result = [manifest]
    for record in data["images"]:
        if not isinstance(record, dict):
            raise VNError(f"Chapter {chapter} image manifest is invalid")
        result.append(manifest.parent / safe_image_file(record.get("file"), chapter))
    return result


def bundles_at_ref(story: Path, ref: str) -> tuple[list[int], dict[int, ImageBundle]]:
    directory_rel = repo_rel(story / "STORY" / "chapters")
    names = git("ls-tree", "-r", "--name-only", ref, "--", directory_rel).splitlines()
    numbers = sorted(
        int(Path(name).stem)
        for name in names
        if Path(name).suffix == ".md" and Path(name).stem.isdigit()
    )
    if numbers != list(range(1, len(numbers) + 1)):
        raise VNError("Publication tree has non-contiguous chapters")
    policy_value = ref_bytes(ref, repo_rel(story / "PRODUCTION" / PUBLICATION_POLICY_NAME))
    policy = parse_publication_policy_bytes(policy_value) if policy_value is not None else None
    bundles: dict[int, ImageBundle] = {}
    for number in numbers:
        prose = ref_bytes(ref, repo_rel(chapter_path(story, number)))
        if prose is None:
            raise VNError(f"Publication tree is missing {chapter_name(number)}")
        manifest_value = ref_bytes(ref, repo_rel(chapter_image_manifest(story, number)))
        required = policy[1] if policy and number >= policy[0] else None
        if manifest_value is None:
            if required is not None:
                raise VNError(f"Publication tree is missing Chapter {number}'s image manifest")
            continue
        data = read_json_bytes(manifest_value, f"Chapter {number} image manifest")

        def loader(record: dict[str, Any], index: int, *, number: int = number) -> bytes:
            file = safe_image_file(record.get("file"), number)
            asset = ref_bytes(ref, repo_rel(chapter_image_dir(story, number) / file))
            if asset is None:
                raise VNError(f"Publication tree is missing Chapter {number} image {index}")
            return asset

        bundles[number] = validate_manifest_data(
            data,
            chapter=number,
            candidate_id=sha256_bytes(prose),
            prose=prose,
            asset_loader=loader,
            expected_count=required,
            frozen=False,
        )
        directory_rel = repo_rel(chapter_image_dir(story, number))
        actual = set(git("ls-tree", "-r", "--name-only", ref, "--", directory_rel).splitlines())
        expected = {repo_rel(path) for path in image_paths_at_ref(story, number, ref)}
        if actual != expected:
            raise VNError(f"Publication tree contains unowned Chapter {number} image assets")
    return numbers, bundles


def release_entries_at_ref(story: Path, number: int, ref: str) -> dict[Path, bytes]:
    result: dict[Path, bytes] = {}
    for path in (
        chapter_path(story, number),
        story / "STORY" / "full.md",
        story / "PUBLISH" / "book.epub",
        pending_choice_path(story),
    ):
        value = ref_bytes(ref, repo_rel(path))
        if value is None:
            raise VNError(f"Publication commit is missing {repo_rel(path)}")
        result[path] = value
    for path in image_paths_at_ref(story, number, ref):
        value = ref_bytes(ref, repo_rel(path))
        if value is None:
            raise VNError(f"Publication commit is missing {repo_rel(path)}")
        result[path] = value
    return result


def recoverable_publication(
    story: Path, mode: str, number: int, frozen_path: Path, digest: str, pending: bytes
) -> tuple[str, str, dict[Path, bytes]] | None:
    identity = expected_release_ids(frozen_path.parent)
    if identity is None:
        return None
    expected_tree, expected_parent, expected_commit = identity
    head = git("rev-parse", "HEAD")
    if head == expected_parent:
        return None
    if head != expected_commit:
        if git_succeeds("merge-base", "--is-ancestor", expected_commit, head):
            raise VNError("HEAD advanced after the exact publication commit")
        return None
    head_tree = git("show", "-s", "--format=%T", head)
    if head_tree != expected_tree:
        raise VNError("HEAD changed after the exact publication tree was prepared")
    if git("rev-parse", f"{head}^") != expected_parent:
        raise VNError("Publication commit has the wrong parent")
    expected_subject = (
        f"story({story.name}): publish chapter {number:02d}"
        if mode == "advance"
        else f"story({story.name}): revise chapter {number:02d}"
    )
    if git("show", "-s", "--format=%s", head) != expected_subject:
        raise VNError("Publication commit has the wrong subject")
    allowed = {
        repo_rel(chapter_path(story, number)),
        repo_rel(story / "STORY" / "full.md"),
        repo_rel(story / "PUBLISH" / "book.epub"),
        repo_rel(pending_choice_path(story)),
    }
    allowed.update(repo_rel(path) for path in image_paths_at_ref(story, number, expected_tree))
    allowed.update(repo_rel(path) for path in image_paths_at_ref(story, number, expected_parent))
    actual_changed = set(
        filter(None, git("diff-tree", "--no-commit-id", "--name-only", "-r", expected_parent, head).splitlines())
    )
    expected_changed = {
        rel for rel in allowed if tree_entry(expected_parent, rel) != tree_entry(expected_tree, rel)
    }
    if actual_changed != expected_changed or not actual_changed.issubset(allowed):
        raise VNError("Publication recovery commit changed the wrong paths")
    entries = release_entries_at_ref(story, number, head)
    if sha256_bytes(entries[chapter_path(story, number)]) != digest:
        raise VNError("Publication recovery chapter differs from the frozen prose")
    if entries[pending_choice_path(story)] != pending:
        raise VNError("Publication recovery menu differs from the frozen intent")
    if entries[story / "STORY" / "full.md"] != assemble_full_at_ref(story, expected_tree):
        raise VNError("Publication recovery manuscript is not assembled from its chapters")
    if not entries[story / "PUBLISH" / "book.epub"]:
        raise VNError("Publication recovery EPUB is empty")
    chapters, bundles = bundles_at_ref(story, expected_tree)
    with tempfile.TemporaryDirectory(prefix="vn-epub-recovery-") as raw_temp:
        recovery_epub = Path(raw_temp) / "book.epub"
        recovery_epub.write_bytes(entries[story / "PUBLISH" / "book.epub"])
        validate_epub(
            recovery_epub,
            chapters,
            bundles,
            reader_inputs_at_ref(story, expected_tree, chapters, pending),
        )
    return head, expected_parent, entries


def finish_publication(story: Path, commit: str, *, deliver: bool) -> Path | None:
    validate_freeze_directories(story)
    reader_path: Path | None = None
    if deliver:
        epub_rel = repo_rel(story / "PUBLISH" / "book.epub")
        epub = git_bytes("show", f"{commit}:{epub_rel}")
        reader_path = external_epub(story)
        write_bytes_atomic(reader_path, epub)
        if reader_path.read_bytes() != epub:
            raise VNError("External reader EPUB does not match the committed publication")
    clear_freeze_directories(story)
    return reader_path


def cmd_publish(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    with story_lock(story):
        freeze = current_freeze(story)
        if not freeze:
            raise VNError("No frozen chapter is waiting")
        mode, number, frozen_path, digest = freeze
        frozen = frozen_path.read_bytes()
        image_bundle = frozen_image_bundle(story, frozen_path, digest)
        if (
            required_image_count(story, number) is not None
            or (mode == "replace" and chapter_image_manifest(story, number).exists())
        ) and image_bundle is None:
            raise VNError(
                f"Chapter {number} requires a frozen image bundle; run vn bind-images first"
            )
        pending, deliver = frozen_publication_intent(frozen_path.parent)
        dirty_guards = dirty_release_guard_paths(story)
        if dirty_guards:
            details = "\n".join(dirty_guards)
            raise VNError(
                "Durable story state is dirty; commit or resolve it before publishing:\n"
                + details
            )
        receipt_errors = choice_receipt_errors(story)
        if receipt_errors:
            raise VNError("Reader choice receipts are invalid:\n" + "\n".join(receipt_errors))
        declaration_errors = intent_declaration_errors(story, number)
        if declaration_errors:
            raise VNError("Intent declarations block publication:\n" + "\n".join(declaration_errors))
        recovered = recoverable_publication(story, mode, number, frozen_path, digest, pending)
        if recovered:
            commit, parent, entries = recovered
            sync_exact_paths(entries, parent, commit, allow_commit_state=True)
            reader_path = finish_publication(story, commit, deliver=deliver)
            if reader_path is not None:
                print(reader_path)
            return
        dirty_durable = dirty_durable_paths(story)
        if dirty_durable:
            details = "\n".join(dirty_durable)
            raise VNError(
                "Durable story state is dirty; commit or resolve it before publishing:\n"
                + details
            )
        latest = latest_chapter(story)
        if mode == "advance":
            if latest not in {number - 1, number}:
                raise VNError("Frozen chapter no longer follows the published story")
            if latest == number and sha256(chapter_path(story, number)) != digest:
                raise VNError("An interrupted publication contains different chapter prose")
            prior = number - 1
            prior_menu = pending_choice_bytes(story)
            # Before live installation, a menu belongs to the prior chapter. After
            # an interruption it may already be the new menu; the immutable choice
            # record still proves intake either way.
            if latest == prior and prior_menu.strip():
                choice_labels(prior_menu)
                if not choice_record_is_authoritative(story, prior):
                    raise VNError("The prior chapter's reader choice was not recorded")
        else:
            if number < 1 or number > latest or not chapter_path(story, number).is_file():
                raise VNError("A revision may replace only an existing published chapter")
        if published_paths_dirty(story):
            raise VNError("Published chapters have uncommitted changes; repair them before publishing")
        dirty_owned = publication_owned_dirty(story, number)
        if dirty_owned:
            details = "\n".join(dirty_owned)
            raise VNError("Publication-owned paths are dirty; resolve them before publishing:\n" + details)
        publication_parent = git("rev-parse", "HEAD")
        with tempfile.TemporaryDirectory(prefix="vn-publish-") as raw_temp:
            temp = Path(raw_temp)
            full, epub, _ = build_publication(
                story,
                temp,
                (number, frozen),
                pending,
                replacement_bundle=image_bundle,
                base_ref=publication_parent,
            )
            entries = {
                chapter_path(story, number): frozen,
                story / "STORY" / "full.md": full.read_bytes(),
                story / "PUBLISH" / "book.epub": epub.read_bytes(),
                pending_choice_path(story): pending,
            }
            if image_bundle is not None:
                entries.update(bundle_release_entries(story, image_bundle))

        def pre_ref_check() -> None:
            changed_durable = dirty_durable_paths(story)
            if changed_durable:
                raise VNError(
                    "Durable story state changed during publication; commit or resolve it before retrying:\n"
                    + "\n".join(changed_durable)
                )
            changed_receipts = choice_receipt_errors(story)
            if changed_receipts:
                raise VNError(
                    "Reader choice receipts changed during publication:\n"
                    + "\n".join(changed_receipts)
                )
            changed_declarations = intent_declaration_errors(story, number)
            if changed_declarations:
                raise VNError(
                    "Intent declarations changed during publication:\n"
                    + "\n".join(changed_declarations)
                )
            if frozen_image_bundle(story, frozen_path, digest) != image_bundle:
                raise VNError("Frozen image bundle changed during publication")
            if published_paths_dirty(story) or publication_owned_dirty(story, number):
                raise VNError("Publication-owned paths changed while the exact release tree was prepared")

        message = (
            f"story({story.name}): publish chapter {number:02d}"
            if mode == "advance"
            else f"story({story.name}): revise chapter {number:02d}"
        )
        commit, _, parent = exact_content_commit(
            entries,
            message,
            marker_directory=frozen_path.parent,
            pre_ref_check=pre_ref_check,
            expected_parent=publication_parent,
        )
        sync_exact_paths(entries, parent, commit, allow_commit_state=False)
        reader_path = finish_publication(story, commit, deliver=deliver)
        if reader_path is not None:
            print(reader_path)


def cmd_preview(args: argparse.Namespace) -> None:
    story = story_path(args.story)
    output = Path(args.output_dir).expanduser().resolve()
    try:
        output.relative_to(story)
    except ValueError:
        pass
    else:
        raise VNError("Preview output directory must be outside the story pack")
    pending = pending_choice_bytes(story)
    if pending.strip():
        choice_labels(pending)
    with tempfile.TemporaryDirectory(prefix="vn-preview-") as raw_temp:
        temp = Path(raw_temp)
        full, epub, _ = build_publication(story, temp, None, pending)
        write_bytes_atomic(output / "full.md", full.read_bytes())
        write_bytes_atomic(output / "book.epub", epub.read_bytes())


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="vn")
    subs = root.add_subparsers(dest="command", required=True)
    for name, func in (("doctor", cmd_doctor), ("status", cmd_status)):
        sub = subs.add_parser(name)
        sub.add_argument("story")
        sub.set_defaults(func=func)
    sub = subs.add_parser("choose")
    sub.add_argument("story")
    group = sub.add_mutually_exclusive_group(required=True)
    group.add_argument("--label")
    group.add_argument("--freeform")
    group.add_argument("--freeform-file")
    sub.set_defaults(func=cmd_choose)
    sub = subs.add_parser("freeze")
    sub.add_argument("story")
    sub.add_argument("--chapter", required=True)
    sub.add_argument("--replace", type=int)
    intent = sub.add_mutually_exclusive_group()
    intent.add_argument("--hold-reader", action="store_true")
    intent.add_argument("--next-choice")
    intent.add_argument("--no-choice", action="store_true")
    sub.set_defaults(func=cmd_freeze)
    sub = subs.add_parser("bind-images")
    sub.add_argument("story")
    sub.add_argument("--manifest", required=True)
    sub.set_defaults(func=cmd_bind_images)
    sub = subs.add_parser("publish")
    sub.add_argument("story")
    sub.set_defaults(func=cmd_publish)
    sub = subs.add_parser("preview")
    sub.add_argument("story")
    sub.add_argument("--output-dir", required=True)
    sub.set_defaults(func=cmd_preview)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        args.func(args)
    except VNError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
