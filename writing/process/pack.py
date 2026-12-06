#!/usr/bin/env python3
"""Build a launch dump for one pipeline worker.

Prints a prompt prefix to stdout. The Orchestrator pastes that into the
worker, then may append one custom line.

Examples:
  python3 process/pack.py dreamer --chapter 5 --scene 2
  python3 process/pack.py prompter --chapter 5 --scene 2 --start 1 --count 3
  python3 process/pack.py merge --chapter 5
  python3 process/pack.py generator --chapter 5
  python3 process/pack.py stitch --chapter 5
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STORY = Path(__file__).resolve().parent.parent
PROCESS = STORY / "process"
COMPANION = STORY.parent / "images"


def chapter_dir(n: int) -> Path:
    return STORY / "chapters" / f"chapter-{n:03d}"


def chapter_prose(n: int) -> Path:
    return chapter_dir(n) / "chapter-prose-final.md"


def emit(title: str, text: str) -> None:
    print()
    print(f"===== {title} =====")
    print()
    print(text.rstrip())
    print()


def emit_file(path: Path, title: str | None = None) -> None:
    if not path.is_file():
        print(f"\n===== MISSING: {title or path} =====\n", file=sys.stderr)
        return
    try:
        rel = path.relative_to(STORY)
        label = str(rel)
    except ValueError:
        label = title or str(path)
    emit(label, path.read_text(encoding="utf-8"))


def emit_many(paths: list[Path]) -> None:
    for path in paths:
        emit_file(path)


def user_instruction_files(chapter: int | None) -> list[Path]:
    folder = STORY / "user-instructions"
    files = sorted(folder.glob("*.md"))
    if chapter is None:
        return files
    picked: list[Path] = []
    for path in files:
        found = re.findall(r"\d+", path.stem)
        if len(found) >= 2:
            lo, hi = int(found[0]), int(found[1])
            if lo <= chapter <= hi:
                picked.append(path)
        elif len(found) == 1 and int(found[0]) == chapter:
            picked.append(path)
    return picked or files


def truths_files() -> list[Path]:
    root = STORY / "truths-and-plans"
    return sorted(p for p in root.rglob("*.md") if p.is_file())


def companion_root_md() -> list[Path]:
    if not COMPANION.is_dir():
        return []
    return sorted(p for p in COMPANION.glob("*.md") if p.is_file())


def companion_difficult_poses() -> list[Path]:
    folder = COMPANION / "difficult-poses-and-prompts"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob("*.md") if p.is_file())


def process_files(*names: str) -> list[Path]:
    return [PROCESS / name for name in names]


def dream_path(chapter: int, scene: int) -> Path:
    return chapter_dir(chapter) / "images" / "dreams" / f"scene-{scene:03d}.json"


def registry_path(chapter: int) -> Path:
    return chapter_dir(chapter) / "images" / "registry.json"


def image_id(chapter: int, scene: int, index: int) -> str:
    return f"ch{chapter:03d}-s{scene:03d}-{index:02d}"


def load_dream(chapter: int, scene: int) -> list[str]:
    path = dream_path(chapter, scene)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
        raise SystemExit(f"Dream file must be a JSON array of strings: {path}")
    return data


def pack_writer(chapter: int) -> None:
    emit_many(process_files("writer.md", "shared-contracts.md"))
    emit_many(user_instruction_files(chapter))
    emit(
        "TASK",
        f"You are writing Chapter {chapter}.\n"
        f"Chapter folder: chapters/chapter-{chapter:03d}/\n"
        "The files above are already in this message. Follow writer.md. "
        "Go read the earlier chapters and anything else that file tells you to read.",
    )


def pack_prose_rescue(chapter: int) -> None:
    emit_many(
        process_files("prose-rescue.md")
        + [STORY / "AGENTS.md", STORY / "resources" / "common-llm-writer-mistakes.md"]
        + list((STORY / "resources" / "prose-samples").glob("*.md"))
    )
    emit_many(user_instruction_files(chapter))
    emit(
        "TASK",
        f"You are rescuing the prose for Chapter {chapter}.\n"
        f"Draft: chapters/chapter-{chapter:03d}/chapter-draft.md\n"
        "The files above are already in this message. Follow prose-rescue.md. "
        "Go read anything else that file tells you to read.",
    )


def pack_narrow1(chapter: int) -> None:
    emit_many(process_files("narrow-agent-1-overcompliance.md"))
    emit_file(chapter_prose(chapter))
    emit(
        "TASK",
        f"You are doing the overcompliance pass for Chapter {chapter}.\n"
        f"chapter-prose-final.md: chapters/chapter-{chapter:03d}/chapter-prose-final.md\n"
        "The files above are already in this message. Follow the role file.",
    )


def pack_narrow2(chapter: int) -> None:
    emit_many(process_files("narrow-agent-2-repetition.md"))
    for n in range(1, chapter + 1):
        emit_file(chapter_prose(n))
    emit(
        "TASK",
        f"You are doing the repetition pass for Chapter {chapter}.\n"
        f"chapter-prose-final.md: chapters/chapter-{chapter:03d}/chapter-prose-final.md\n"
        "The files above are already in this message. Follow the role file.",
    )


def pack_dreamer(chapter: int, scene: int) -> None:
    emit_many(process_files("dreamer.md"))
    emit_many(user_instruction_files(chapter))
    if chapter > 1:
        emit_file(chapter_prose(chapter - 1))
    emit_file(chapter_prose(chapter))
    for earlier in range(1, scene + 1):
        rec = chapter_dir(chapter) / "scenes" / f"scene-{earlier:03d}.md"
        draft = chapter_dir(chapter) / "drafts" / f"scene-{earlier:03d}.md"
        emit_file(rec)
        emit_file(draft)
    emit(
        "TASK",
        f"You are the Dreamer for Chapter {chapter}, Scene {scene}.\n"
        f"Write chapters/chapter-{chapter:03d}/images/dreams/scene-{scene:03d}.json\n"
        "Copy insert-after sentences exactly from the locked chapter-prose-final.md. "
        f"You own only scene {scene}. Ignore later scenes.\n"
        "The files above are already in this message. Follow dreamer.md.",
    )


def pack_prompter(chapter: int, scene: int, start: int, count: int) -> None:
    sentences = load_dream(chapter, scene)
    end = start + count - 1
    if start < 1 or count < 1 or count > 3 or end > len(sentences):
        raise SystemExit(
            f"Need 1-3 sentences inside the dream list "
            f"(len={len(sentences)}, start={start}, count={count})"
        )
    chunk = sentences[start - 1 : end]
    ids = [image_id(chapter, scene, i) for i in range(start, end + 1)]

    emit_many(process_files("prompter.md"))
    emit_many(companion_root_md())
    emit_many(companion_difficult_poses())
    emit_many(truths_files())
    fashion = STORY / "resources" / "2026-fashion.md"
    emit_file(fashion)
    if chapter > 1:
        emit_file(chapter_prose(chapter - 1))
    emit_file(chapter_prose(chapter))
    rows = [{"id": i, "insert_after": s} for i, s in zip(ids, chunk)]
    emit("YOUR INSERTS", json.dumps(rows, indent=2, ensure_ascii=False))
    emit(
        "TASK",
        f"You are writing prompts for Chapter {chapter}.\n"
        f"Image IDs: {', '.join(ids)}\n"
        "ALL photos must be KiraPop.\n"
        # One story-specific style line was removed here.
        "The files above are already in this message. Follow prompter.md. "
        "Go read anything else in the companion app that you still need, "
        "especially difficult-poses-and-prompts.",
    )


def merge_registry(chapter: int) -> None:
    n = scene_count(chapter)
    if n == 0:
        raise SystemExit(f"No scenes/scene-*.md files in chapter {chapter}")
    missing = [i for i in range(1, n + 1) if not dream_path(chapter, i).is_file()]
    if missing:
        raise SystemExit(f"Missing dream files for scenes: {missing}")
    prose = chapter_prose(chapter).read_text(encoding="utf-8")
    rows: list[dict] = []
    seen: dict[str, int] = {}
    for scene in range(1, n + 1):
        sentences = load_dream(chapter, scene)
        for i, sentence in enumerate(sentences, start=1):
            if sentence in seen:
                raise SystemExit(
                    f"Two pictures share this sentence (scenes {seen[sentence]} and {scene}): {sentence}"
                )
            if sentence not in prose:
                raise SystemExit(
                    f"Sentence not in locked chapter (scene {scene}): {sentence}"
                )
            seen[sentence] = scene
            rows.append(
                {
                    "id": image_id(chapter, scene, i),
                    "scene": scene,
                    "insert_after": sentence,
                }
            )
    out = registry_path(chapter)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out.relative_to(STORY)}")


def check_chapter(chapter: int) -> None:
    problems: list[str] = []
    n = scene_count(chapter)
    if n == 0:
        problems.append("no scenes/scene-*.md files")
    prose_path = chapter_prose(chapter)
    prose = prose_path.read_text(encoding="utf-8") if prose_path.is_file() else ""
    if not prose_path.is_file():
        problems.append("missing chapter-prose-final.md")
    for scene in range(1, n + 1):
        path = dream_path(chapter, scene)
        if not path.is_file():
            problems.append(f"missing {path.relative_to(STORY)}")
            continue
        try:
            sentences = load_dream(chapter, scene)
        except SystemExit as error:
            problems.append(str(error))
            continue
        for sentence in sentences:
            if prose and sentence not in prose:
                problems.append(f"scene {scene}: sentence not in locked chapter: {sentence}")
    missing_finals: list[str] = []
    reg = registry_path(chapter)
    if reg.is_file():
        rows = json.loads(reg.read_text(encoding="utf-8"))
        folder = chapter_dir(chapter) / "images"
        for row in rows:
            ident = row["id"]
            if not (folder / "prompts" / f"{ident}.txt").is_file():
                problems.append(f"missing prompts/{ident}.txt")
            if not (folder / "prompts" / f"{ident}.meta.json").is_file():
                problems.append(f"missing prompts/{ident}.meta.json")
            if not (folder / "final" / f"{ident}.jpg").is_file():
                missing_finals.append(f"missing final/{ident}.jpg")
    else:
        problems.append("no registry.json yet (run merge after the Dreamers)")
    if problems:
        print("NOT READY")
        for item in problems:
            print(f"- {item}")
        raise SystemExit(1)
    if missing_finals:
        print("PROMPTS READY")
        print("Final JPEGs are not all there yet. That is fine before the Generator.")
        return
    print("READY")


def pack_generator(chapter: int) -> None:
    emit_many(process_files("generator.md"))
    emit_file(COMPANION / "RUN.md", "RUN.md")
    emit_file(registry_path(chapter))
    prompt_dir = chapter_dir(chapter) / "images" / "prompts"
    if prompt_dir.is_dir():
        for path in sorted(prompt_dir.glob("*")):
            if path.suffix in {".txt", ".json"}:
                emit_file(path)
    emit(
        "TASK",
        f"You are running the pictures for Chapter {chapter}.\n"
        f"Chapter folder: chapters/chapter-{chapter:03d}/\n"
        "The files above are already in this message. Follow generator.md. "
        "Do not look at the pictures. Do not reroll for taste.",
    )


def run_stitch(chapter: int) -> None:
    import stitch

    stitch.run(chapter)


def scene_count(chapter: int) -> int:
    folder = chapter_dir(chapter) / "scenes"
    return len(sorted(folder.glob("scene-*.md")))


def list_scenes(chapter: int) -> None:
    n = scene_count(chapter)
    if n == 0:
        raise SystemExit(f"No scenes/scene-*.md files in chapter {chapter}")
    print(n)
    for i in range(1, n + 1):
        print(f"python3 process/pack.py dreamer --chapter {chapter} --scene {i}")


def list_prompter_groups(chapter: int) -> None:
    n = scene_count(chapter)
    if n == 0:
        raise SystemExit(f"No scenes/scene-*.md files in chapter {chapter}")
    for scene in range(1, n + 1):
        sentences = load_dream(chapter, scene)
        start = 1
        while start <= len(sentences):
            count = min(3, len(sentences) - start + 1)
            print(
                f"python3 process/pack.py prompter --chapter {chapter} "
                f"--scene {scene} --start {start} --count {count}"
            )
            start += count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "role",
        choices=[
            "writer",
            "prose-rescue",
            "narrow-1",
            "narrow-2",
            "dreamer",
            "prompter",
            "merge",
            "generator",
            "stitch",
            "scenes",
            "groups",
            "check",
        ],
    )
    parser.add_argument("--chapter", type=int, required=True)
    parser.add_argument("--scene", type=int)
    parser.add_argument("--start", type=int, default=1, help="1-based index into that scene's dream list")
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument(
        "--extra",
        action="append",
        default=[],
        help="Text to append after the dump. Repeat as needed.",
    )
    args = parser.parse_args()

    if args.role == "writer":
        pack_writer(args.chapter)
    elif args.role == "prose-rescue":
        pack_prose_rescue(args.chapter)
    elif args.role == "narrow-1":
        pack_narrow1(args.chapter)
    elif args.role == "narrow-2":
        pack_narrow2(args.chapter)
    elif args.role == "dreamer":
        if not args.scene:
            raise SystemExit("dreamer needs --scene")
        pack_dreamer(args.chapter, args.scene)
    elif args.role == "prompter":
        if not args.scene:
            raise SystemExit("prompter needs --scene")
        pack_prompter(args.chapter, args.scene, args.start, args.count)
    elif args.role == "merge":
        merge_registry(args.chapter)
    elif args.role == "generator":
        pack_generator(args.chapter)
    elif args.role == "stitch":
        run_stitch(args.chapter)
    elif args.role == "scenes":
        list_scenes(args.chapter)
    elif args.role == "groups":
        list_prompter_groups(args.chapter)
    elif args.role == "check":
        check_chapter(args.chapter)

    if args.extra and args.role not in {"merge", "scenes", "groups", "check", "stitch"}:
        emit("EXTRA", "\n\n".join(args.extra))


if __name__ == "__main__":
    main()
