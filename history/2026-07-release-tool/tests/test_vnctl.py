from __future__ import annotations

import argparse
import html
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "vnctl.py"
SPEC = importlib.util.spec_from_file_location("vnctl", MODULE_PATH)
assert SPEC and SPEC.loader
vn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vn)


MENU = b"---\n## Choices\nA. Take the left path.\nB. Take the right path.\n---\n"


class NovelToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.old_root = vn.ROOT
        self.old_epub_dir = os.environ.get("VN_EPUB_DIR")
        vn.ROOT = self.root
        self.external_dir = self.root / "reader"
        os.environ["VN_EPUB_DIR"] = str(self.external_dir)
        subprocess.run(["git", "init", "-b", "main"], cwd=self.root, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.root, check=True)
        self.story = self.root / "stories" / "sample"
        (self.story / "STORY" / "chapters").mkdir(parents=True)
        (self.story / "PUBLISH").mkdir(parents=True)
        (self.story / "PRODUCTION").mkdir(parents=True)
        (self.story / "CANON").mkdir(parents=True)
        (self.story / "PLAN").mkdir(parents=True)
        (self.story / "WORK").mkdir(parents=True)
        (self.story / "PUBLISH" / "metadata.txt").write_text(
            'TITLE="Sample Novel"\nAUTHOR="Tester"\n', encoding="utf-8"
        )
        (self.story / "STORY" / "chapters" / "01.md").write_text(
            "# Chapter 1 — One\n\nThe first chapter.\n", encoding="utf-8"
        )
        (self.story / "STORY" / "full.md").write_bytes(vn.assemble_full(self.story))
        (self.story / "PUBLISH" / "book.epub").write_bytes(b"old epub")
        (self.story / "PRODUCTION" / "pending-choice.md").write_bytes(MENU)
        (self.story / "CANON" / "current.md").write_text("Current.\n", encoding="utf-8")
        (self.story / "PLAN" / "future.md").write_text("Future.\n", encoding="utf-8")
        (self.story / "WORK" / "story-so-far.md").write_text("One chapter.\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=self.root, check=True, stdout=subprocess.DEVNULL)

    def tearDown(self) -> None:
        vn.ROOT = self.old_root
        if self.old_epub_dir is None:
            os.environ.pop("VN_EPUB_DIR", None)
        else:
            os.environ["VN_EPUB_DIR"] = self.old_epub_dir
        self.temp.cleanup()

    def ns(self, **values):
        return argparse.Namespace(**values)

    def choose(self, label="A", freeform=None, freeform_file=None) -> None:
        with redirect_stdout(StringIO()):
            vn.cmd_choose(self.ns(
                story=str(self.story), label=label if freeform is None and freeform_file is None else None,
                freeform=freeform, freeform_file=freeform_file,
            ))

    def freeze(
        self,
        text="# Chapter 2 — Two\n\nThe second chapter.\n",
        replace=None,
        *,
        next_choice=None,
        no_choice=None,
        hold_reader=False,
    ) -> Path:
        source = self.root / "draft.md"
        source.write_text(text, encoding="utf-8")
        if no_choice is None:
            no_choice = replace is None and next_choice is None and not hold_reader
        with redirect_stdout(StringIO()):
            vn.cmd_freeze(self.ns(
                story=str(self.story), chapter=str(source), replace=replace,
                next_choice=str(next_choice) if next_choice else None,
                no_choice=no_choice, hold_reader=hold_reader,
            ))
        return source

    @staticmethod
    def fake_converter(command: list[str]) -> None:
        source = Path(command[1])
        target = Path(command[2])
        text = source.read_text(encoding="utf-8")
        heading_matches = list(re.finditer(r"(?m)^# (.+)$", text))
        sections = [
            (match.group(1), text[match.start():heading_matches[index + 1].start() if index + 1 < len(heading_matches) else len(text)])
            for index, match in enumerate(heading_matches)
        ]
        chapter_sections = [item for item in sections if re.match(r"Chapter\s+[1-9]\d*\b", item[0])]
        chapters = [heading for heading, _ in chapter_sections]
        image_records = re.findall(r"!\[([^\n\]]*)\]\(([^\n)]+)\)", text)

        def render(section: str) -> str:
            values = []
            for block in re.split(r"\n[ \t]*\n", section.strip()):
                image_match = re.fullmatch(r"!\[([^\n\]]*)\]\(([^\n)]+)\)", block.strip())
                if image_match:
                    alt, raw_path = image_match.groups()
                    values.append(
                        f'<p><img src="{html.escape(Path(raw_path).name)}" alt="{html.escape(alt)}"/></p>'
                    )
                    continue
                visible = vn.markdown_block_text(block.encode())
                if not visible:
                    values.append("<hr/>")
                elif block.startswith("# "):
                    values.append(f"<h1>{html.escape(visible)}</h1>")
                elif block.startswith("## "):
                    values.append(f"<h2>{html.escape(visible)}</h2>")
                else:
                    values.append(f"<p>{html.escape(visible)}</p>")
            return "".join(values)

        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr(
                "META-INF/container.xml",
                '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                'version="1.0"><rootfiles><rootfile full-path="content.opf" '
                'media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            archive.writestr("cover.jpg", b"test cover")
            spine_items = []
            manifest_items = [
                '<item id="cover" href="cover.jpg" media-type="image/jpeg"/>',
                '<item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            ]
            archive.writestr(
                "title.xhtml",
                '<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Sample Novel</h1>'
                '<svg xmlns="http://www.w3.org/2000/svg" '
                'xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="cover.jpg"/></svg>'
                '</body></html>',
            )
            spine_items.append('<itemref idref="title"/>')
            for index, (chapter, section) in enumerate(chapter_sections, 1):
                name = f"chapter-{index:02d}.xhtml"
                archive.writestr(
                    name,
                    f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{render(section)}</body></html>',
                )
                manifest_items.append(
                    f'<item id="c{index}" href="{name}" media-type="application/xhtml+xml"/>'
                )
                spine_items.append(f'<itemref idref="c{index}"/>')
            seen_images = set()
            for image_index, (_, raw_path) in enumerate(image_records, 1):
                image_path = source.parent / raw_path
                name = image_path.name
                if name in seen_images:
                    continue
                seen_images.add(name)
                archive.write(image_path, name)
                media = {".png": "image/png", ".webp": "image/webp"}.get(image_path.suffix.lower(), "image/jpeg")
                manifest_items.append(
                    f'<item id="i{image_index}" href="{html.escape(name)}" media-type="{media}"/>'
                )
            archive.writestr(
                "content.opf",
                '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                '<metadata><meta name="cover" content="cover"/></metadata><manifest>'
                + "".join(manifest_items)
                + '</manifest><spine toc="ncx">'
                + "".join(spine_items)
                + "</spine></package>",
            )
            nav = "".join(
                f'<navPoint id="n{index}"><navLabel><text>{html.escape(chapter)}</text></navLabel>'
                f'<content src="chapter-{index:02d}.xhtml"/></navPoint>'
                for index, chapter in enumerate(chapters, 1)
            )
            archive.writestr(
                "toc.ncx",
                '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>' + nav + "</navMap></ncx>",
            )

    @staticmethod
    def epub_text(path: Path) -> str:
        with zipfile.ZipFile(path) as archive:
            return "\n".join(
                archive.read(name).decode("utf-8", errors="ignore")
                for name in archive.namelist()
                if not name.endswith("/")
            )

    @staticmethod
    def rewrite_epub(path: Path, replacements=None, additions=None, removals=None) -> None:
        replacements = replacements or {}
        additions = additions or {}
        removals = set(removals or ())
        with zipfile.ZipFile(path) as archive:
            values = {
                name: archive.read(name)
                for name in archive.namelist()
                if name not in removals and not name.endswith("/")
            }
        values.update({name: value.encode() if isinstance(value, str) else value for name, value in replacements.items()})
        values.update({name: value.encode() if isinstance(value, str) else value for name, value in additions.items()})
        with zipfile.ZipFile(path, "w") as archive:
            for name, value in values.items():
                archive.writestr(
                    name,
                    value,
                    compress_type=zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED,
                )

    def publish(self) -> None:
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))

    def enable_image_policy(self, first=2, count=5) -> None:
        path = self.story / "PRODUCTION" / "publication-policy.json"
        path.write_text(json.dumps({
            "version": 1,
            "images": {"required_from_chapter": first, "exact_count": count},
        }), encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(path))
        vn.git("commit", "-m", "add publication policy")

    @staticmethod
    def illustrated_chapter(number=2, marker="") -> str:
        return (
            f"# Chapter {number} — Illustrated\n\n"
            + "\n\n".join(f"Paragraph {index} {marker}" for index in range(1, 7))
            + "\n"
        )

    def make_image_manifest(self, *, mutate=None) -> Path:
        freeze = vn.current_freeze(self.story)
        assert freeze
        chapter, prose, digest = freeze[1], freeze[2].read_bytes(), freeze[3]
        paragraphs = vn.prose_paragraphs(prose, chapter)
        directory = self.root / "generated-images"
        directory.mkdir(exist_ok=True)
        images = []
        for index in range(1, 6):
            asset = directory / f"source-{index}.jpg"
            asset.write_bytes(f"unique chapter {chapter} image {index}".encode())
            images.append({
                "source": str(asset),
                "destination": f"chapter-{chapter:02d}-{index:02d}.jpg",
                "sha256": vn.sha256(asset),
                "alt": f"Spoiler-safe scene {index}",
                "process_route": "gpt-sfw",
                "reader_visible_moment": f"Reader-visible moment {index}",
                "epub": {"media_type": "image/jpeg"},
                "responsible": {"operator": "Image Operator", "judge": "Image Judge"},
                "placement": {
                    "paragraph": index,
                    "paragraph_sha256": vn.sha256_bytes(paragraphs[index - 1]),
                },
            })
        data = {"version": 1, "chapter": chapter, "candidate_id": digest, "images": images}
        if mutate:
            mutate(data, directory)
        path = self.root / "image-manifest.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def bind_images(self, manifest: Path | None = None) -> Path:
        manifest = manifest or self.make_image_manifest()
        vn.cmd_bind_images(self.ns(story=str(self.story), manifest=str(manifest)))
        return manifest

    def test_doctor_and_status_derive_state_without_json_control_files(self) -> None:
        (self.story / "PRODUCTION" / "state.json").write_text("not json", encoding="utf-8")
        (self.story / "PRODUCTION" / "config.json").write_text("not json", encoding="utf-8")
        self.assertEqual(vn.doctor_errors(self.story), [])
        status = vn.status_data(self.story)
        self.assertEqual(status["published_chapter"], 1)
        self.assertEqual(status["next_chapter"], 2)
        self.assertEqual(status["mechanical_state"], "await_choice")
        self.assertNotIn("phase", status)
        self.assertNotIn("external_epub_matches_local", status)
        self.assertNotIn("external_current", status)
        self.assertNotIn("mechanical_blockers", status)
        self.choose()
        self.assertEqual(vn.status_data(self.story)["mechanical_state"], "idle")

    def test_choose_is_silent_on_success(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            vn.cmd_choose(self.ns(
                story=str(self.story), label="A", freeform=None, freeform_file=None,
            ))
        self.assertEqual(output.getvalue(), "")

    def test_doctor_is_silent_on_success_and_reports_only_mechanical_failure(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            vn.cmd_doctor(self.ns(story=str(self.story)))
        self.assertEqual(output.getvalue(), "")

        (self.story / "STORY" / "full.md").write_text("stale", encoding="utf-8")
        output = StringIO()
        with self.assertRaises(SystemExit), redirect_stdout(output):
            vn.cmd_doctor(self.ns(story=str(self.story)))
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["mechanically_ok"], False)
        self.assertNotIn("ok", payload)
        self.assertIn("STORY/full.md does not match the locked chapters", payload["errors"])

    def test_consumed_empty_menu_accepts_immutable_historical_receipt(self) -> None:
        self.choose("A")
        receipt = vn.choice_record_path(self.story, 1)
        vn.pending_choice_path(self.story).write_bytes(b"")
        vn.git("add", "--", vn.repo_rel(vn.pending_choice_path(self.story)))
        vn.git("commit", "-m", "consume chapter 1 menu")

        self.assertTrue(vn.choice_record_is_authoritative(self.story, 1, require_live_menu=False))
        self.assertTrue(vn.status_data(self.story)["choice_recorded"])
        self.assertFalse(any(receipt.name in error for error in vn.doctor_errors(self.story)))

        vn.pending_choice_path(self.story).write_bytes(MENU.replace(b"left", b"up"))
        vn.git("add", "--", vn.repo_rel(vn.pending_choice_path(self.story)))
        vn.git("commit", "-m", "present a different live menu")
        self.assertFalse(vn.status_data(self.story)["choice_recorded"])
        self.assertTrue(any(receipt.name in error for error in vn.doctor_errors(self.story)))

    def test_chapters_must_be_contiguous_and_use_minimum_two_digit_names(self) -> None:
        (self.story / "STORY" / "chapters" / "03.md").write_text("# Chapter 3 — Three\n", encoding="utf-8")
        with self.assertRaisesRegex(vn.VNError, "not contiguous"):
            vn.chapter_numbers(self.story)
        (self.story / "STORY" / "chapters" / "03.md").unlink()
        (self.story / "STORY" / "chapters" / "1.md").write_text("# Wrong\n", encoding="utf-8")
        with self.assertRaisesRegex(vn.VNError, "Invalid chapter filename"):
            vn.chapter_numbers(self.story)

    def test_choose_records_label_and_commits_only_choice_file(self) -> None:
        before = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.root, check=True, text=True, stdout=subprocess.PIPE
        ).stdout.strip()
        self.choose("B")
        record = vn.choice_record_path(self.story, 1)
        text = record.read_text(encoding="utf-8")
        self.assertIn("**Selected:** B", text)
        self.assertIn(MENU.decode(), text)
        head = vn.git("rev-parse", "HEAD")
        self.assertNotEqual(head, before)
        changed = vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", head).splitlines()
        self.assertEqual(changed, [vn.repo_rel(record)])

    def test_choose_exact_commit_preserves_unrelated_staged_work(self) -> None:
        unrelated = self.root / "staged.md"
        unrelated.write_text("staged", encoding="utf-8")
        vn.git("add", "--", "staged.md")
        vn.cmd_choose(self.ns(story=str(self.story), label="A", freeform=None, freeform_file=None))
        changed = vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertEqual(changed, [vn.repo_rel(vn.choice_record_path(self.story, 1))])
        self.assertEqual(vn.git("show", ":staged.md"), "staged")
        self.assertIn("staged.md", vn.git("diff", "--cached", "--name-only"))
        self.assertTrue(vn.status_data(self.story)["choice_recorded"])

    def test_choose_ref_update_race_cannot_mix_concurrent_staged_canon(self) -> None:
        canon = self.story / "CANON" / "current.md"
        canon_rel = vn.repo_rel(canon)
        real_git = vn.git
        injected = False

        def stage_at_ref_update(*args, **kwargs):
            nonlocal injected
            if args and args[0] == "update-ref" and not injected:
                injected = True
                canon.write_text("Concurrent canon.\n", encoding="utf-8")
                real_git("add", "--", canon_rel)
            return real_git(*args, **kwargs)

        with patch.object(vn, "git", side_effect=stage_at_ref_update):
            vn.cmd_choose(self.ns(
                story=str(self.story), label="A", freeform=None, freeform_file=None,
            ))
        changed = vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertEqual(changed, [vn.repo_rel(vn.choice_record_path(self.story, 1))])
        self.assertEqual(vn.git("show", f"HEAD:{canon_rel}"), "Current.")
        self.assertEqual(vn.git("show", f":{canon_rel}"), "Concurrent canon.")

    def test_choose_rejects_an_uncommitted_menu_change(self) -> None:
        vn.pending_choice_path(self.story).write_bytes(
            b"## Choices\nA. An uncommitted option.\nB. Another option.\n"
        )
        with self.assertRaisesRegex(vn.VNError, "committed published version"):
            vn.cmd_choose(self.ns(story=str(self.story), label="A", freeform=None, freeform_file=None))
        self.assertFalse(vn.choice_record_path(self.story, 1).exists())

    def test_untracked_or_tampered_receipt_cannot_authorize_a_chapter(self) -> None:
        record = vn.choice_record_path(self.story, 1)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(vn.choice_record_bytes(1, "labeled", "A", MENU))
        self.assertFalse(vn.status_data(self.story)["choice_recorded"])
        with self.assertRaisesRegex(vn.VNError, "Record the waiting reader choice"):
            self.freeze()
        record.unlink()
        self.choose("A")
        record.write_text(record.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
        self.assertFalse(vn.status_data(self.story)["choice_recorded"])
        with self.assertRaisesRegex(vn.VNError, "Record the waiting reader choice"):
            self.freeze()

    def test_choose_preserves_freeform_text_and_is_idempotent(self) -> None:
        answer = "Ask her directly.\nKeep the second sentence exactly."
        self.choose(label=None, freeform=answer)
        first = vn.git("rev-parse", "HEAD")
        self.assertIn(answer, vn.choice_record_path(self.story, 1).read_text(encoding="utf-8"))
        self.assertTrue(vn.choice_record_is_authoritative(self.story, 1))
        self.choose(label=None, freeform=answer)
        self.assertEqual(vn.git("rev-parse", "HEAD"), first)

    def test_choose_accepts_exact_freeform_file_and_rejects_bad_label(self) -> None:
        source = self.root / "answer.txt"
        source.write_text("Line one.\n\nLine three.", encoding="utf-8")
        self.choose(label=None, freeform_file=str(source))
        self.assertIn("Line one.\n\nLine three.", vn.choice_record_path(self.story, 1).read_text())
        other = self.root / "other"
        other.mkdir()
        # The bad-label assertion needs a fresh waiting story.
        vn.choice_record_path(self.story, 1).unlink()
        vn.git("restore", "--staged", "--", vn.repo_rel(vn.choice_record_path(self.story, 1)))
        with self.assertRaisesRegex(vn.VNError, "Invalid choice"):
            vn.cmd_choose(self.ns(story=str(self.story), label="Z", freeform=None, freeform_file=None))

    def test_freeze_requires_choice_for_advance_and_snapshots_exact_bytes(self) -> None:
        with self.assertRaisesRegex(vn.VNError, "Record the waiting reader choice"):
            self.freeze()
        self.choose()
        source = self.freeze()
        freeze = vn.current_freeze(self.story)
        assert freeze
        self.assertEqual(freeze[2].parent, vn.freeze_dir(self.story))
        status = vn.status_data(self.story)
        self.assertEqual(status["mechanical_state"], "frozen")
        self.assertEqual(status["freeze"], {"mode": "advance", "chapter": 2})
        self.assertNotIn("approval", status)
        frozen_bytes = freeze[2].read_bytes()
        source.write_text("# Chapter 2 — Two\n\nChanged after review.\n", encoding="utf-8")
        self.assertEqual(freeze[2].read_bytes(), frozen_bytes)

    def test_legacy_approved_scratch_resumes_as_a_freeze(self) -> None:
        self.choose()
        self.freeze()
        vn.freeze_dir(self.story).rename(vn.legacy_freeze_dir(self.story))

        freeze = vn.current_freeze(self.story)
        assert freeze
        self.assertEqual(freeze[2].parent, vn.legacy_freeze_dir(self.story))
        self.assertEqual(vn.status_data(self.story)["mechanical_state"], "frozen")

        self.publish()
        self.assertIn("second chapter", vn.chapter_path(self.story, 2).read_text())
        self.assertFalse(vn.freeze_dir(self.story).exists())
        self.assertFalse(vn.legacy_freeze_dir(self.story).exists())

    def test_legacy_scratch_preserves_interrupted_publication_intent(self) -> None:
        self.choose()
        next_choice = self.root / "next-choice.md"
        next_choice.write_bytes(b"## Choices\nA. Continue.\nB. Stop.\n")
        self.freeze(next_choice=next_choice)
        with patch.object(vn, "run_converter", side_effect=vn.VNError("convert failed")):
            with self.assertRaisesRegex(vn.VNError, "convert failed"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        vn.freeze_dir(self.story).rename(vn.legacy_freeze_dir(self.story))

        self.publish()
        self.assertEqual(vn.pending_choice_bytes(self.story), next_choice.read_bytes())
        self.assertFalse(vn.legacy_freeze_dir(self.story).exists())

    def test_cli_uses_freeze_command_name(self) -> None:
        args = vn.parser().parse_args([
            "freeze", str(self.story), "--chapter", str(self.root / "draft.md"), "--hold-reader",
        ])
        self.assertIs(args.func, vn.cmd_freeze)
        self.assertTrue(args.hold_reader)
        publish = vn.parser().parse_args(["publish", str(self.story)])
        self.assertIs(publish.func, vn.cmd_publish)
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            vn.parser().parse_args(["publish", str(self.story), "--no-choice"])

    def test_advance_freeze_requires_one_intent_and_is_silent(self) -> None:
        self.choose()
        draft = self.root / "draft.md"
        draft.write_text("# Chapter 2 — Two\n\nText.\n", encoding="utf-8")
        with self.assertRaisesRegex(vn.VNError, "requires exactly one"):
            vn.cmd_freeze(self.ns(
                story=str(self.story), chapter=str(draft), replace=None,
                next_choice=None, no_choice=False, hold_reader=False,
            ))
        output = StringIO()
        with redirect_stdout(output):
            vn.cmd_freeze(self.ns(
                story=str(self.story), chapter=str(draft), replace=None,
                next_choice=None, no_choice=True, hold_reader=False,
            ))
        self.assertEqual(output.getvalue(), "")

    def test_freeze_tamper_is_detected(self) -> None:
        self.choose()
        self.freeze()
        freeze = vn.current_freeze(self.story)
        assert freeze
        freeze[2].write_text("tampered", encoding="utf-8")
        with self.assertRaisesRegex(vn.VNError, "bytes changed"):
            vn.current_freeze(self.story)

    def test_freeze_rejects_choice_footer_and_nonexistent_revision(self) -> None:
        self.choose()
        with self.assertRaisesRegex(vn.VNError, "choice footer"):
            self.freeze("# Chapter 2 — Two\n\nText.\n\n## Choices\nA. No.\n")
        with self.assertRaisesRegex(vn.VNError, "published chapter"):
            self.freeze("# Chapter 1 — One\n\nRevision.\n", replace=0)
        with self.assertRaisesRegex(vn.VNError, "published chapter"):
            self.freeze("# Chapter 3 — Three\n\nRevision.\n", replace=3)
        with self.assertRaisesRegex(vn.VNError, "unchanged"):
            self.freeze("# Chapter 1 — One\n\nThe first chapter.\n", replace=1)

    def test_freeze_and_doctor_enforce_chapter_heading_number(self) -> None:
        self.choose()
        with self.assertRaisesRegex(vn.VNError, "must begin"):
            self.freeze("# Two\n\nText.\n")
        with self.assertRaisesRegex(vn.VNError, "expected Chapter 2"):
            self.freeze("# Chapter 20 — Wrong\n\nText.\n")

        chapter = self.story / "STORY" / "chapters" / "01.md"
        chapter.write_text("# Chapter 9 — Wrong\n\nText.\n", encoding="utf-8")
        self.assertTrue(any("expected Chapter 1" in item for item in vn.doctor_errors(self.story)))

    def test_historical_prose_repair_rebuilds_book_and_preserves_latest_choice(self) -> None:
        self.choose()
        next_choice = self.root / "next-choice.md"
        next_choice.write_bytes(b"## Choices\nA. Stay.\nB. Leave.\n")
        self.freeze(next_choice=next_choice)
        self.publish()
        original_second = vn.chapter_path(self.story, 2).read_bytes()

        self.freeze("# Chapter 1 — One\n\nThe repaired first chapter.\n", replace=1)
        self.publish()

        self.assertIn("repaired", vn.chapter_path(self.story, 1).read_text())
        self.assertEqual(vn.chapter_path(self.story, 2).read_bytes(), original_second)
        self.assertEqual(vn.pending_choice_bytes(self.story), next_choice.read_bytes())
        self.assertIn("repaired", (self.story / "STORY" / "full.md").read_text())

    def test_publish_uses_frozen_snapshot_and_separates_next_choice(self) -> None:
        self.choose()
        next_choice = self.root / "next-choice.md"
        next_choice.write_bytes(b"## Choices\nA. Stay.\nB. Leave.\n")
        source = self.freeze(next_choice=next_choice)
        freeze = vn.current_freeze(self.story)
        assert freeze
        expected = freeze[2].read_bytes()
        source.write_text("# Chapter 2 — Two\n\nUnreviewed mutation.\n", encoding="utf-8")
        next_choice.write_bytes(b"## Choices\nA. Mutated later.\nB. Ignored.\n")
        self.publish()
        self.assertEqual(vn.chapter_path(self.story, 2).read_bytes(), expected)
        full = (self.story / "STORY" / "full.md").read_text(encoding="utf-8")
        epub = self.epub_text(self.story / "PUBLISH" / "book.epub")
        self.assertNotIn("A. Stay.", full)
        self.assertIn("A. Stay.", epub)
        self.assertEqual(
            vn.pending_choice_path(self.story).read_bytes(),
            b"## Choices\nA. Stay.\nB. Leave.\n",
        )

    def test_publish_without_next_choice_clears_pending_and_records_commit(self) -> None:
        self.choose()
        self.freeze()
        self.publish()
        self.assertEqual(vn.pending_choice_bytes(self.story), b"")
        self.assertEqual(vn.git("show", "-s", "--format=%s"), "story(sample): publish chapter 02")
        self.assertEqual(
            (self.story / "PUBLISH" / "book.epub").read_bytes(),
            (self.external_dir / "sample.epub").read_bytes(),
        )

    def test_hold_reader_is_silent_and_a_later_delivery_catches_up(self) -> None:
        self.external_dir.mkdir(parents=True)
        reader = self.external_dir / "sample.epub"
        reader.write_bytes(b"reader stays here")
        self.choose()
        self.freeze(hold_reader=True)
        output = StringIO()
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(reader.read_bytes(), b"reader stays here")
        self.assertNotEqual(reader.read_bytes(), (self.story / "PUBLISH" / "book.epub").read_bytes())
        self.assertFalse(any("external" in error.lower() for error in vn.doctor_errors(self.story)))

        self.freeze("# Chapter 3 — Three\n\nThe third chapter.\n")
        output = StringIO()
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(output.getvalue().strip(), str(reader))
        self.assertEqual(reader.read_bytes(), (self.story / "PUBLISH" / "book.epub").read_bytes())

    def test_converter_failure_changes_no_live_publication_files(self) -> None:
        self.choose()
        self.freeze()
        before = {
            "chapter": vn.chapter_path(self.story, 2).exists(),
            "full": (self.story / "STORY" / "full.md").read_bytes(),
            "epub": (self.story / "PUBLISH" / "book.epub").read_bytes(),
            "choice": vn.pending_choice_bytes(self.story),
        }
        with patch.object(vn, "run_converter", side_effect=vn.VNError("convert failed")):
            with self.assertRaisesRegex(vn.VNError, "convert failed"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.chapter_path(self.story, 2).exists(), before["chapter"])
        self.assertEqual((self.story / "STORY" / "full.md").read_bytes(), before["full"])
        self.assertEqual((self.story / "PUBLISH" / "book.epub").read_bytes(), before["epub"])
        self.assertEqual(vn.pending_choice_bytes(self.story), before["choice"])

    def test_publish_preserves_unrelated_staged_work(self) -> None:
        self.choose()
        self.freeze()
        unrelated = self.root / "notes.md"
        unrelated.write_text("staged", encoding="utf-8")
        vn.git("add", "--", "notes.md")
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("show", ":notes.md"), "staged")
        self.assertIn("notes.md", vn.git("diff", "--cached", "--name-only"))
        changed = set(vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertEqual(changed, vn.publish_commit_paths(self.story, 2))

    def test_build_publication_excludes_unowned_stale_story_images(self) -> None:
        image = self.story / "STORY" / "images" / "chapter-01" / "scene.jpg"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"image bytes")
        output = self.root / "build"

        def converter(command: list[str]) -> None:
            source = Path(command[1])
            copied = source.parent / "images" / "chapter-01" / "scene.jpg"
            self.assertFalse(copied.exists())
            self.fake_converter(command)

        vn.build_publication(
            self.story,
            output,
            None,
            b"",
            converter_runner=converter,
            converter="ebook-convert",
        )
        self.assertFalse((output / "images" / "chapter-01" / "scene.jpg").exists())

    def test_unowned_future_story_images_do_not_enter_or_block_publication(self) -> None:
        self.choose()
        image = self.story / "STORY" / "images" / "scene.jpg"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"untracked image")

        self.freeze()
        self.publish()
        self.assertNotIn(b"untracked image", (self.story / "PUBLISH" / "book.epub").read_bytes())

    def test_story_policy_does_not_require_images_before_its_start_chapter(self) -> None:
        self.choose()
        self.enable_image_policy(first=6, count=5)
        self.freeze()
        self.publish()
        self.assertTrue(vn.chapter_path(self.story, 2).is_file())
        self.assertFalse(vn.chapter_image_manifest(self.story, 2).exists())

    def test_required_image_bundle_binds_and_publishes_exact_five_assets(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        manifest = self.bind_images()
        source_values = [Path(item["source"]).read_bytes() for item in json.loads(manifest.read_text())["images"]]
        stale = self.story / "STORY" / "images" / "chapter-99" / "stale.jpg"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"must never ship")

        self.publish()

        chapter = vn.chapter_path(self.story, 2)
        self.assertEqual(chapter.read_text(), self.illustrated_chapter())
        durable = json.loads(vn.chapter_image_manifest(self.story, 2).read_text())
        self.assertEqual(len(durable["images"]), 5)
        self.assertTrue(all("source" not in item and "snapshot" not in item for item in durable["images"]))
        self.assertTrue(all(
            item["process_route"] == "gpt-sfw"
            and item["reader_visible_moment"]
            and item["epub"] == {"media_type": "image/jpeg"}
            and item["responsible"] == {"operator": "Image Operator", "judge": "Image Judge"}
            for item in durable["images"]
        ))
        for item, expected in zip(durable["images"], source_values):
            self.assertEqual((vn.chapter_image_dir(self.story, 2) / item["file"]).read_bytes(), expected)
        full = (self.story / "STORY" / "full.md").read_text()
        self.assertEqual(full.count("![Spoiler-safe scene"), 5)
        self.assertNotIn(b"must never ship", (self.story / "PUBLISH" / "book.epub").read_bytes())
        changed = set(vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertEqual(changed, vn.publish_commit_paths(self.story, 2))
        self.assertEqual(len(changed), 10)  # chapter/full/EPUB/menu + manifest + five assets

    def test_required_policy_blocks_publish_until_images_are_bound(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "run vn bind-images"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        converter.assert_not_called()
        self.assertIsNotNone(vn.current_freeze(self.story))

    def test_bind_images_rejects_manifest_and_asset_failures_without_partial_bundle(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())

        def wrong_count(data, _):
            data["images"].pop()

        def duplicate(data, _):
            data["images"][1]["source"] = data["images"][0]["source"]
            data["images"][1]["sha256"] = data["images"][0]["sha256"]

        def missing(data, _):
            data["images"][0]["source"] = "missing.jpg"

        def wrong_hash(data, _):
            data["images"][0]["sha256"] = "0" * 64

        def unsafe_path(data, _):
            data["images"][0]["destination"] = "../outside.jpg"

        def wrong_extension(data, _):
            data["images"][0]["destination"] = "scene.svg"

        def symlink(data, directory):
            link = directory / "linked.jpg"
            link.symlink_to(Path(data["images"][0]["source"]))
            data["images"][0]["source"] = str(link)

        def empty_alt(data, _):
            data["images"][0]["alt"] = "   "

        def bad_placement(data, _):
            data["images"][0]["placement"]["paragraph_sha256"] = "f" * 64

        def stale_candidate(data, _):
            data["candidate_id"] = "a" * 64

        def bad_route(data, _):
            data["images"][0]["process_route"] = "unknown"

        def missing_moment(data, _):
            data["images"][0]["reader_visible_moment"] = ""

        def bad_epub_metadata(data, _):
            data["images"][0]["epub"]["media_type"] = "image/png"

        def missing_responsible(data, _):
            data["images"][0]["responsible"]["judge"] = ""

        cases = [
            (wrong_count, "exactly 5"),
            (duplicate, "unique"),
            (missing, "does not exist"),
            (wrong_hash, "hash does not match"),
            (unsafe_path, "safe file"),
            (wrong_extension, "jpg"),
            (symlink, "symlink"),
            (empty_alt, "alt text"),
            (bad_placement, "paragraph SHA-256"),
            (stale_candidate, "Candidate ID"),
            (bad_route, "process route"),
            (missing_moment, "reader-visible moment"),
            (bad_epub_metadata, "EPUB media type"),
            (missing_responsible, "operator and judge"),
        ]
        for mutation, message in cases:
            with self.subTest(case=mutation.__name__):
                path = self.make_image_manifest(mutate=mutation)
                with self.assertRaisesRegex(vn.VNError, message):
                    self.bind_images(path)
                self.assertFalse((vn.freeze_dir(self.story) / "image-bundle.json").exists())

    def test_refreeze_invalidates_bound_images_and_post_bind_sources_are_immutable(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter(marker="first"))
        manifest = self.bind_images()
        bound = vn.frozen_image_bundle(self.story, vn.current_freeze(self.story)[2], vn.current_freeze(self.story)[3])
        assert bound
        Path(json.loads(manifest.read_text())["images"][0]["source"]).write_bytes(b"changed after bind")
        self.assertEqual(bound.images[0].value, b"unique chapter 2 image 1")

        self.freeze(self.illustrated_chapter(marker="second"))
        directory = vn.freeze_dir(self.story)
        self.assertFalse((directory / "image-bundle.json").exists())
        self.assertFalse(any(vn.FROZEN_IMAGE_ASSET.fullmatch(path.name) for path in directory.iterdir()))
        with self.assertRaisesRegex(vn.VNError, "bind-images"):
            self.publish()

    def test_frozen_image_mutation_is_refused_before_converter(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        self.bind_images()
        (vn.freeze_dir(self.story) / "image-01.jpg").write_bytes(b"tampered")
        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "hash does not match"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        converter.assert_not_called()

    def test_image_bundle_mutation_during_conversion_aborts_before_commit(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        self.bind_images()
        before = vn.git("rev-parse", "HEAD")

        def mutating_converter(command):
            self.fake_converter(command)
            (vn.freeze_dir(self.story) / "image-02.jpg").write_bytes(b"concurrent mutation")

        with patch.object(vn, "run_converter", side_effect=mutating_converter):
            with self.assertRaisesRegex(vn.VNError, "hash does not match"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("rev-parse", "HEAD"), before)
        self.assertFalse(vn.chapter_path(self.story, 2).exists())

    def test_real_calibre_svg_cover_and_epub3_svg_chapter_images_are_owned(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        self.bind_images()
        freeze = vn.current_freeze(self.story)
        assert freeze
        bundle = vn.frozen_image_bundle(self.story, freeze[2], freeze[3])
        assert bundle

        def svg_converter(command):
            self.fake_converter(command)
            epub = Path(command[2])
            with zipfile.ZipFile(epub) as archive:
                chapter = archive.read("chapter-02.xhtml").decode()
            chapter = re.sub(
                r'<img src="([^"]+)" alt="([^"]*)"/>',
                r'<svg xmlns="http://www.w3.org/2000/svg"><title>\2</title><image href="\1"/></svg>',
                chapter,
            )
            self.rewrite_epub(epub, replacements={"chapter-02.xhtml": chapter})

        vn.build_publication(
            self.story,
            self.root / "svg-epub",
            (2, freeze[2].read_bytes()),
            b"",
            converter_runner=svg_converter,
            converter="ebook-convert",
            replacement_bundle=bundle,
        )

        def unsafe_svg_converter(command):
            svg_converter(command)
            epub = Path(command[2])
            with zipfile.ZipFile(epub) as archive:
                chapter = archive.read("chapter-02.xhtml").decode()
            chapter = chapter.replace('href="chapter-02-01.jpg"', 'href="../outside.jpg"')
            self.rewrite_epub(epub, replacements={"chapter-02.xhtml": chapter})

        with self.assertRaisesRegex(vn.VNError, "outside its package"):
            vn.build_publication(
                self.story,
                self.root / "unsafe-svg-epub",
                (2, freeze[2].read_bytes()),
                b"",
                converter_runner=unsafe_svg_converter,
                converter="ebook-convert",
                replacement_bundle=bundle,
            )

    def test_epub_validation_rejects_malformed_zip_toc_missing_and_extra_assets(self) -> None:
        self.choose()
        self.enable_image_policy()
        next_choice = self.root / "next-choice.md"
        next_choice.write_bytes(MENU)
        self.freeze(self.illustrated_chapter(), next_choice=next_choice)
        self.bind_images()
        freeze = vn.current_freeze(self.story)
        assert freeze
        bundle = vn.frozen_image_bundle(self.story, freeze[2], freeze[3])
        assert bundle

        def malformed(command):
            Path(command[2]).write_bytes(b"not a zip")

        def wrong_toc(command):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                toc = archive.read("toc.ncx").decode()
            toc = toc.replace("Chapter 2", "Chapter 9")
            self.rewrite_epub(Path(command[2]), replacements={"toc.ncx": toc})

        def missing_asset(command):
            self.fake_converter(command)
            self.rewrite_epub(Path(command[2]), removals={"chapter-02-01.jpg"})

        def extra_asset(command):
            self.fake_converter(command)
            self.rewrite_epub(Path(command[2]), additions={"unowned.png": b"extra"})

        def rewrite_chapter(command, transform):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                chapter = archive.read("chapter-02.xhtml").decode()
            self.rewrite_epub(
                Path(command[2]),
                replacements={"chapter-02.xhtml": transform(chapter)},
            )

        def dropped_text(command):
            rewrite_chapter(command, lambda value: value.replace("<p>Paragraph 3</p>", ""))

        def changed_text(command):
            rewrite_chapter(command, lambda value: value.replace("Paragraph 3", "Changed paragraph"))

        def dropped_menu(command):
            rewrite_chapter(command, lambda value: value.replace("Take the left path.", ""))

        def changed_menu(command):
            rewrite_chapter(command, lambda value: value.replace("Take the left path.", "Choose nothing."))

        def reordered_images(command):
            def reorder(value):
                first = re.search(r'<p><img src="chapter-02-01\.jpg"[^>]*/></p>', value).group(0)
                second = re.search(r'<p><img src="chapter-02-02\.jpg"[^>]*/></p>', value).group(0)
                return value.replace(first, "IMAGE_SWAP", 1).replace(second, first, 1).replace("IMAGE_SWAP", second, 1)
            rewrite_chapter(command, reorder)

        def moved_image(command):
            def move(value):
                image = re.search(r'<p><img src="chapter-02-01\.jpg"[^>]*/></p>', value).group(0)
                paragraph = "<p>Paragraph 2</p>"
                return value.replace(image, "MOVE_IMAGE", 1).replace(paragraph, image, 1).replace("MOVE_IMAGE", paragraph, 1)
            rewrite_chapter(command, move)

        def wrong_toc_target(command):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                toc = archive.read("toc.ncx").decode()
            toc = toc.replace('src="chapter-02.xhtml"', 'src="chapter-01.xhtml"')
            self.rewrite_epub(Path(command[2]), replacements={"toc.ncx": toc})

        def dangling_toc_target(command):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                toc = archive.read("toc.ncx").decode()
            toc = toc.replace('src="chapter-02.xhtml"', 'src="missing.xhtml"')
            self.rewrite_epub(Path(command[2]), replacements={"toc.ncx": toc})

        def epub3_nav(command, second_target):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                opf = archive.read("content.opf").decode()
            opf = opf.replace('<spine toc="ncx">', "<spine>").replace(
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
                '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            )
            nav = (
                '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol>'
                '<li><a href="chapter-01.xhtml">Chapter 1 — One</a></li>'
                f'<li><a href="{second_target}">Chapter 2 — Illustrated</a></li>'
                '</ol></nav></body></html>'
            )
            self.rewrite_epub(
                Path(command[2]),
                replacements={"content.opf": opf},
                additions={"nav.xhtml": nav},
            )

        def wrong_nav_target(command):
            epub3_nav(command, "chapter-01.xhtml")

        def dangling_nav_target(command):
            epub3_nav(command, "missing.xhtml")

        def multiple_covers(command):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                opf = archive.read("content.opf").decode()
            opf = opf.replace(
                '<meta name="cover" content="cover"/>',
                '<meta name="cover" content="cover"/><meta name="cover" content="cover"/>',
            )
            self.rewrite_epub(Path(command[2]), replacements={"content.opf": opf})

        def disguised_extra_cover(command):
            self.fake_converter(command)
            with zipfile.ZipFile(command[2]) as archive:
                opf = archive.read("content.opf").decode()
            opf = opf.replace(
                "</manifest>",
                '<item id="cover2" href="cover2.jpg" media-type="image/jpeg" properties="cover-image"/></manifest>',
            )
            self.rewrite_epub(
                Path(command[2]),
                replacements={"content.opf": opf},
                additions={"cover2.jpg": b"second cover"},
            )

        cases = [
            (malformed, "valid ZIP"),
            (wrong_toc, "TOC labels or targets"),
            (missing_asset, "missing asset"),
            (extra_asset, "unowned raster"),
            (dropped_text, "reader-visible content differs"),
            (changed_text, "reader-visible content differs"),
            (dropped_menu, "reader-visible content differs"),
            (changed_menu, "reader-visible content differs"),
            (reordered_images, "image order or paragraph placement"),
            (moved_image, "reader-visible content differs"),
            (wrong_toc_target, "TOC labels or targets"),
            (dangling_toc_target, "missing target"),
            (wrong_nav_target, "TOC labels or targets"),
            (dangling_nav_target, "missing target"),
            (multiple_covers, "more than one cover"),
            (disguised_extra_cover, "coherent asset"),
        ]
        for index, (converter, message) in enumerate(cases, 1):
            with self.subTest(case=message), self.assertRaisesRegex(vn.VNError, message):
                vn.build_publication(
                    self.story,
                    self.root / f"bad-epub-{index}",
                    (2, freeze[2].read_bytes()),
                    MENU,
                    converter_runner=converter,
                    converter="ebook-convert",
                    replacement_bundle=bundle,
                )

    def test_image_release_recovers_after_external_copy_failure_without_second_commit(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter())
        self.bind_images()
        real_write = vn.write_bytes_atomic
        failed = False

        def fail_external(path, value):
            nonlocal failed
            if path == vn.external_epub(self.story) and not failed:
                failed = True
                raise vn.VNError("external write failed")
            return real_write(path, value)

        with patch.object(vn, "run_converter", side_effect=self.fake_converter), patch.object(vn, "write_bytes_atomic", side_effect=fail_external):
            with self.assertRaisesRegex(vn.VNError, "external write failed"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        commit = vn.git("rev-parse", "HEAD")
        self.assertTrue(vn.chapter_image_manifest(self.story, 2).exists())
        self.assertTrue(vn.freeze_dir(self.story).exists())

        with redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("rev-parse", "HEAD"), commit)
        self.assertEqual(
            vn.external_epub(self.story).read_bytes(),
            (self.story / "PUBLISH" / "book.epub").read_bytes(),
        )
        self.assertFalse(vn.freeze_dir(self.story).exists())

    def test_prior_manifest_owned_images_are_reassembled_with_the_next_chapter(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter(2))
        self.bind_images()
        self.publish()
        chapter_two_assets = {
            item["file"]: (vn.chapter_image_dir(self.story, 2) / item["file"]).read_bytes()
            for item in json.loads(vn.chapter_image_manifest(self.story, 2).read_text())["images"]
        }

        self.freeze(self.illustrated_chapter(3))
        self.bind_images()
        self.publish()

        self.assertEqual((self.story / "STORY" / "full.md").read_text().count("![Spoiler-safe scene"), 10)
        for file, value in chapter_two_assets.items():
            self.assertEqual((vn.chapter_image_dir(self.story, 2) / file).read_bytes(), value)
        with zipfile.ZipFile(self.story / "PUBLISH" / "book.epub") as archive:
            noncover = [
                name for name in archive.namelist()
                if Path(name).suffix.lower() in vn.ALLOWED_IMAGE_EXTENSIONS and name != "cover.jpg"
            ]
        self.assertEqual(len(noncover), 10)

    def test_dirty_prior_manifest_and_asset_cannot_affect_next_release(self) -> None:
        self.choose()
        self.enable_image_policy()
        self.freeze(self.illustrated_chapter(2))
        self.bind_images()
        self.publish()
        prior_manifest = vn.chapter_image_manifest(self.story, 2)
        committed_manifest = prior_manifest.read_bytes()
        prior_data = json.loads(committed_manifest)
        prior_asset = prior_manifest.parent / prior_data["images"][0]["file"]
        committed_asset = prior_asset.read_bytes()
        dirty_data = json.loads(committed_manifest)
        dirty_data["images"][0]["alt"] = "DIRTY PRIOR MANIFEST MUST NOT LEAK"
        prior_manifest.write_text(json.dumps(dirty_data), encoding="utf-8")
        prior_asset.write_bytes(b"DIRTY PRIOR ASSET MUST NOT LEAK")

        self.freeze(self.illustrated_chapter(3))
        self.bind_images()
        self.publish()

        self.assertEqual(vn.git_bytes("show", f"HEAD:{vn.repo_rel(prior_manifest)}"), committed_manifest)
        self.assertEqual(vn.git_bytes("show", f"HEAD:{vn.repo_rel(prior_asset)}"), committed_asset)
        committed_full = vn.git_bytes("show", f"HEAD:{vn.repo_rel(self.story / 'STORY' / 'full.md')}")
        self.assertNotIn(b"DIRTY PRIOR", committed_full)
        changed = set(vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertNotIn(vn.repo_rel(prior_manifest), changed)
        self.assertNotIn(vn.repo_rel(prior_asset), changed)
        self.assertIn(vn.repo_rel(prior_manifest), vn.git("status", "--porcelain", "--", vn.repo_rel(prior_manifest)))
        self.assertIn(vn.repo_rel(prior_asset), vn.git("status", "--porcelain", "--", vn.repo_rel(prior_asset)))

    def test_freeze_refuses_dirty_publication_owned_paths_without_touching_them(self) -> None:
        self.choose()
        cases = {
            self.story / "STORY" / "full.md": b"manual full edit\n",
            self.story / "PUBLISH" / "book.epub": b"manual epub edit\n",
            vn.pending_choice_path(self.story): b"## Choices\nA. Tampered.\nB. Changed.\n",
        }
        for path, changed in cases.items():
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(changed)
                before = vn.git("rev-parse", "HEAD")
                with self.assertRaises(vn.VNError):
                    self.freeze()
                self.assertEqual(path.read_bytes(), changed)
                self.assertEqual(vn.git("rev-parse", "HEAD"), before)
                self.assertFalse(vn.freeze_dir(self.story).exists())
                path.write_bytes(original)

        chapter = vn.chapter_path(self.story, 1)
        original = chapter.read_bytes()
        chapter.write_text("# Chapter 1 — One\n\nSeparately staged repair.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(chapter))
        with self.assertRaisesRegex(vn.VNError, "Published chapter paths"):
            self.freeze("# Chapter 1 — One\n\nFrozen repair.\n", replace=1)
        self.assertIn("Separately staged repair", chapter.read_text())
        self.assertIn(vn.repo_rel(chapter), vn.git("diff", "--cached", "--name-only"))
        vn.git("reset", "-q", "HEAD", "--", vn.repo_rel(chapter))
        chapter.write_bytes(original)

    def test_dirty_durable_detection_covers_all_change_kinds_and_paths(self) -> None:
        canon = self.story / "CANON" / "current.md"
        canon.write_text("Staged canon.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(canon))

        plan = self.story / "PLAN" / "future.md"
        plan.unlink()
        memory = self.story / "MEMORY" / "state.md"
        memory.parent.mkdir(parents=True)
        memory.write_text("Untracked memory.\n", encoding="utf-8")
        editorial = self.story / "WORK" / "editorial" / "letter.md"
        editorial.parent.mkdir(parents=True)
        editorial.write_text("Untracked letter.\n", encoding="utf-8")

        expected = [canon, plan, memory, editorial]
        for name in vn.DURABLE_FILES:
            path = self.story / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"Dirty {name}.\n", encoding="utf-8")
            expected.append(path)

        dirty = "\n".join(vn.dirty_durable_paths(self.story))
        for path in expected:
            self.assertIn(vn.repo_rel(path), dirty)

    def test_world_codex_and_compass_are_durable_but_current_slice_is_temporary(self) -> None:
        codex = self.story / "PLAN" / "SEALED" / "WORLD" / "campus.md"
        codex.parent.mkdir(parents=True)
        codex.write_text("Adopted world.\n", encoding="utf-8")
        compass = self.story / "WORK" / "movement-compass.md"
        compass.write_text("Current movement.\n", encoding="utf-8")
        world_slice = self.story / "WORK" / "world" / "current" / "slice.md"
        world_slice.parent.mkdir(parents=True)
        world_slice.write_text("Temporary retrieval.\n", encoding="utf-8")

        dirty = "\n".join(vn.dirty_durable_paths(self.story))
        self.assertIn(vn.repo_rel(codex), dirty)
        self.assertIn(vn.repo_rel(compass), dirty)
        self.assertNotIn(vn.repo_rel(world_slice), dirty)

    def test_sealed_world_canary_does_not_enter_reader_publication(self) -> None:
        canary = "SEALED-WORLD-CANARY"
        codex = self.story / "PLAN" / "SEALED" / "WORLD" / "campus.md"
        codex.parent.mkdir(parents=True)
        codex.write_text(f"{canary}\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(codex))
        vn.git("commit", "-m", "add sealed world")

        self.choose()
        self.freeze()
        self.publish()

        self.assertNotIn(canary, (self.story / "STORY" / "full.md").read_text(encoding="utf-8"))
        self.assertNotIn(canary.encode(), (self.story / "PUBLISH" / "book.epub").read_bytes())

    def test_intent_declaration_directory_tracks_all_dirty_change_kinds(self) -> None:
        directory = self.story / "WORK" / "intent-declarations"
        directory.mkdir(parents=True)
        modified = directory / "chapter-4-modified.md"
        deleted = directory / "chapter-5-deleted.md"
        modified.write_text("Original declaration.\n", encoding="utf-8")
        deleted.write_text("Original declaration.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(modified), vn.repo_rel(deleted))
        vn.git("commit", "-m", "add intent declarations")

        modified.write_text("Changed declaration.\n", encoding="utf-8")
        deleted.unlink()
        untracked = directory / "chapter-2-untracked.md"
        staged = directory / "chapter-3-staged.md"
        untracked.write_text("Untracked declaration.\n", encoding="utf-8")
        staged.write_text("Staged declaration.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(staged))

        dirty = "\n".join(vn.dirty_durable_paths(self.story))
        for path in (untracked, staged, modified, deleted):
            self.assertIn(vn.repo_rel(path), dirty)

    def test_committed_active_intent_declaration_blocks_publish_and_preserves_freeze(self) -> None:
        self.choose()
        self.freeze()
        freeze = vn.current_freeze(self.story)
        assert freeze
        frozen_bytes = freeze[2].read_bytes()
        declaration = self.story / "WORK" / "intent-declarations" / "chapter-2-withholding.md"
        declaration.parent.mkdir(parents=True)
        declaration.write_text("Intent declared before prose.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(declaration))
        vn.git("commit", "-m", "declare chapter 2 intent")

        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "Active intent declaration"):
                vn.cmd_publish(self.ns(story=str(self.story)))
            converter.assert_not_called()

        current = vn.current_freeze(self.story)
        assert current
        self.assertEqual(current[2].read_bytes(), frozen_bytes)
        self.assertFalse(vn.chapter_path(self.story, 2).exists())

    def test_committed_intent_declaration_deletion_allows_publish(self) -> None:
        self.choose()
        self.freeze()
        declaration = self.story / "WORK" / "intent-declarations" / "chapter-2-withholding.md"
        declaration.parent.mkdir(parents=True)
        declaration.write_text("Intent declared before prose.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(declaration))
        vn.git("commit", "-m", "declare chapter 2 intent")
        declaration.unlink()
        vn.git("add", "-u", "--", vn.repo_rel(declaration))
        vn.git("commit", "-m", "retire chapter 2 intent")

        self.publish()

        self.assertTrue(vn.chapter_path(self.story, 2).is_file())
        self.assertFalse(vn.freeze_dir(self.story).exists())

    def test_committed_intent_declaration_cannot_be_modified_in_place(self) -> None:
        self.choose()
        self.freeze()
        declaration = self.story / "WORK" / "intent-declarations" / "chapter-3-later.md"
        declaration.parent.mkdir(parents=True)
        declaration.write_text("First committed declaration.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(declaration))
        vn.git("commit", "-m", "declare later intent")
        declaration.write_text("Retroactively changed declaration.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(declaration))
        vn.git("commit", "-m", "change later intent")

        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "not immutable"):
                vn.cmd_publish(self.ns(story=str(self.story)))
            converter.assert_not_called()
        self.assertTrue(vn.freeze_dir(self.story).is_dir())

    def test_dirty_old_choice_receipt_blocks_publish_and_preserves_freeze(self) -> None:
        self.choose()
        next_choice = self.root / "chapter-2-choice.md"
        next_choice.write_bytes(MENU)
        self.freeze(next_choice=next_choice)
        self.publish()
        self.choose()
        self.freeze("# Chapter 3 — Three\n\nThe third chapter.\n")
        freeze = vn.current_freeze(self.story)
        assert freeze
        frozen_bytes = freeze[2].read_bytes()

        old_receipt = vn.choice_record_path(self.story, 1)
        old_receipt.write_text(old_receipt.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(old_receipt))
        self.assertTrue(
            any("reader choice receipt has uncommitted changes" in error for error in vn.doctor_errors(self.story))
        )

        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "Durable story state is dirty"):
                vn.cmd_publish(self.ns(story=str(self.story)))
            converter.assert_not_called()
        current = vn.current_freeze(self.story)
        assert current
        self.assertEqual(current[2].read_bytes(), frozen_bytes)

    def test_committed_invalid_old_choice_receipt_blocks_publish(self) -> None:
        self.choose()
        next_choice = self.root / "chapter-2-choice.md"
        next_choice.write_bytes(MENU)
        self.freeze(next_choice=next_choice)
        self.publish()
        self.choose()
        self.freeze("# Chapter 3 — Three\n\nThe third chapter.\n")

        old_receipt = vn.choice_record_path(self.story, 1)
        old_receipt.write_text(old_receipt.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(old_receipt))
        vn.git("commit", "-m", "tamper with old receipt")

        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "Reader choice receipts are invalid"):
                vn.cmd_publish(self.ns(story=str(self.story)))
            converter.assert_not_called()
        self.assertTrue(vn.freeze_dir(self.story).is_dir())

    def test_publish_refuses_dirty_durable_state_without_mutating_publication(self) -> None:
        self.choose()
        self.freeze()
        canon = self.story / "CANON" / "current.md"
        canon.write_text("Updated.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(canon))
        freeze = vn.current_freeze(self.story)
        assert freeze
        before = {
            "head": vn.git("rev-parse", "HEAD"),
            "full": (self.story / "STORY" / "full.md").read_bytes(),
            "epub": (self.story / "PUBLISH" / "book.epub").read_bytes(),
            "choice": vn.pending_choice_bytes(self.story),
            "freeze": freeze[2].read_bytes(),
        }

        with patch.object(vn, "run_converter") as converter:
            with self.assertRaisesRegex(vn.VNError, "Durable story state is dirty"):
                vn.cmd_publish(self.ns(story=str(self.story)))
            converter.assert_not_called()

        self.assertEqual(vn.git("rev-parse", "HEAD"), before["head"])
        self.assertFalse(vn.chapter_path(self.story, 2).exists())
        self.assertEqual((self.story / "STORY" / "full.md").read_bytes(), before["full"])
        self.assertEqual((self.story / "PUBLISH" / "book.epub").read_bytes(), before["epub"])
        self.assertEqual(vn.pending_choice_bytes(self.story), before["choice"])
        current_freeze = vn.current_freeze(self.story)
        assert current_freeze
        self.assertEqual(current_freeze[2].read_bytes(), before["freeze"])
        self.assertEqual(canon.read_text(encoding="utf-8"), "Updated.\n")
        self.assertIn(vn.repo_rel(canon), vn.git("diff", "--cached", "--name-only"))
        self.assertTrue((freeze[2].parent / "publish-choice.md").exists())
        self.assertFalse((freeze[2].parent / "expected-tree").exists())

    def test_publish_commit_is_exactly_mechanical_and_leaves_scratch_untracked(self) -> None:
        self.choose()
        next_choice = self.root / "next-choice.md"
        next_choice.write_bytes(b"## Choices\nA. Continue.\nB. Stop.\n")
        self.freeze(next_choice=next_choice)
        scratch = self.story / "WORK" / "scratch.md"
        scratch.write_text("Do not commit.\n", encoding="utf-8")

        output = StringIO()
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))

        self.assertEqual(output.getvalue().strip(), str(self.external_dir / "sample.epub"))
        changed = set(vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertEqual(changed, vn.publish_commit_paths(self.story, 2))
        self.assertIn(f"?? {vn.repo_rel(scratch)}", vn.git("status", "--porcelain", "--", vn.repo_rel(scratch)))

    def test_concurrent_staged_canon_cannot_enter_publication_commit(self) -> None:
        self.choose()
        self.freeze()
        canon = self.story / "CANON" / "current.md"
        canon_rel = vn.repo_rel(canon)
        real_git = vn.git
        injected = False

        def stage_canon_at_ref_update(*args, **kwargs):
            nonlocal injected
            if args and args[0] == "update-ref" and not injected:
                injected = True
                identity = (vn.freeze_dir(self.story) / "expected-tree").read_text().splitlines()
                self.assertEqual(identity, [real_git("show", "-s", "--format=%T", args[2]), args[3], args[2]])
                canon.write_text("Concurrent durable edit.\n", encoding="utf-8")
                real_git("add", "--", canon_rel)
            return real_git(*args, **kwargs)

        output = StringIO()
        with (
            patch.object(vn, "run_converter", side_effect=self.fake_converter),
            patch.object(vn, "git", side_effect=stage_canon_at_ref_update),
            redirect_stdout(output),
        ):
            vn.cmd_publish(self.ns(story=str(self.story)))

        expected = {
            vn.repo_rel(vn.chapter_path(self.story, 2)),
            vn.repo_rel(self.story / "STORY" / "full.md"),
            vn.repo_rel(self.story / "PUBLISH" / "book.epub"),
            vn.repo_rel(vn.pending_choice_path(self.story)),
        }
        changed = set(vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertEqual(changed, expected)
        self.assertNotIn(canon_rel, changed)
        self.assertEqual(vn.git("show", f"HEAD:{canon_rel}"), "Current.")
        self.assertEqual(vn.git("show", f":{canon_rel}"), "Concurrent durable edit.")
        self.assertIn(canon_rel, vn.git("diff", "--cached", "--name-only"))
        self.assertEqual(canon.read_text(encoding="utf-8"), "Concurrent durable edit.\n")
        self.assertEqual(output.getvalue().strip(), str(self.external_dir / "sample.epub"))

    def test_concurrent_chapter_worktree_edit_is_not_committed_or_overwritten(self) -> None:
        self.choose()
        self.freeze()
        target = vn.chapter_path(self.story, 2)
        target_rel = vn.repo_rel(target)
        real_git = vn.git
        injected = False

        def edit_at_ref_update(*args, **kwargs):
            nonlocal injected
            if args and args[0] == "update-ref" and not injected:
                injected = True
                target.write_text("# Chapter 2 — Two\n\nConcurrent human repair.\n", encoding="utf-8")
            return real_git(*args, **kwargs)

        with (
            patch.object(vn, "run_converter", side_effect=self.fake_converter),
            patch.object(vn, "git", side_effect=edit_at_ref_update),
        ):
            with self.assertRaisesRegex(vn.VNError, "changed during recovery"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        commit = real_git("rev-parse", "HEAD")
        self.assertIn("The second chapter", real_git("show", f"{commit}:{target_rel}"))
        self.assertIn("Concurrent human repair", target.read_text())
        self.assertTrue(vn.freeze_dir(self.story).is_dir())
        with self.assertRaisesRegex(vn.VNError, "changed during recovery"):
            vn.cmd_publish(self.ns(story=str(self.story)))

        target.write_bytes(vn.git_bytes("show", f"HEAD:{target_rel}"))
        with redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(real_git("rev-parse", "HEAD"), commit)
        self.assertFalse(vn.freeze_dir(self.story).exists())

    def test_reconciliation_is_a_separate_child_of_publication(self) -> None:
        self.choose()
        self.freeze()
        self.publish()
        publication = vn.git("rev-parse", "HEAD")

        canon = self.story / "CANON" / "current.md"
        memory = self.story / "WORK" / "story-so-far.md"
        canon.write_text("Reconciled canon.\n", encoding="utf-8")
        memory.write_text("Reconciled memory.\n", encoding="utf-8")
        vn.git("add", "--", vn.repo_rel(canon), vn.repo_rel(memory))
        vn.git("commit", "-m", "story(sample): reconcile movement 01-02")

        self.assertEqual(vn.git("rev-parse", "HEAD^"), publication)
        publication_changed = set(
            vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", publication).splitlines()
        )
        self.assertEqual(publication_changed, vn.publish_commit_paths(self.story, 2))
        reconciliation_changed = set(
            vn.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        )
        self.assertEqual(reconciliation_changed, {vn.repo_rel(canon), vn.repo_rel(memory)})

    def test_interrupted_commit_is_rerunnable(self) -> None:
        self.choose()
        next_choice = self.root / "next.md"
        next_choice.write_bytes(b"## Choices\nA. Continue.\nB. Stop.\n")
        self.freeze(next_choice=next_choice)
        real_git = vn.git
        failed = False

        def fail_ref_update(*args, **kwargs):
            nonlocal failed
            if args and args[0] == "update-ref" and not failed:
                failed = True
                raise vn.VNError("forced ref failure")
            return real_git(*args, **kwargs)

        with patch.object(vn, "run_converter", side_effect=self.fake_converter), patch.object(vn, "git", side_effect=fail_ref_update):
            with self.assertRaisesRegex(vn.VNError, "forced ref failure"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertFalse(vn.git("diff", "--cached", "--name-only"))
        self.assertFalse(vn.chapter_path(self.story, 2).exists())
        self.assertTrue((vn.freeze_dir(self.story) / "expected-tree").is_file())
        # The retry need not repeat CLI state; the tool froze the intended menu
        # before changing any live publication file.
        self.publish()
        self.assertEqual(vn.git("show", "-s", "--format=%s"), "story(sample): publish chapter 02")
        self.assertEqual(vn.pending_choice_bytes(self.story), next_choice.read_bytes())

    def test_pre_ref_abort_can_rebase_after_durable_reconciliation(self) -> None:
        self.choose()
        self.freeze()
        canon = self.story / "CANON" / "current.md"
        canon_rel = vn.repo_rel(canon)
        real_dirty = vn.dirty_durable_paths
        calls = 0

        def change_during_build(story):
            nonlocal calls
            calls += 1
            if calls == 2:
                canon.write_text("Reconciled after build started.\n", encoding="utf-8")
            return real_dirty(story)

        with (
            patch.object(vn, "run_converter", side_effect=self.fake_converter),
            patch.object(vn, "dirty_durable_paths", side_effect=change_during_build),
        ):
            with self.assertRaisesRegex(vn.VNError, "changed during publication"):
                vn.cmd_publish(self.ns(story=str(self.story)))
        marker = vn.freeze_dir(self.story) / "expected-tree"
        _, old_parent, old_commit = marker.read_text(encoding="ascii").splitlines()
        self.assertEqual(vn.git("rev-parse", "HEAD"), old_parent)
        self.assertFalse(vn.git_succeeds("merge-base", "--is-ancestor", old_commit, "HEAD"))

        vn.git("add", "--", canon_rel)
        vn.git("commit", "-m", "story(sample): reconcile after pre-ref abort")
        reconciliation = vn.git("rev-parse", "HEAD")
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("rev-parse", "HEAD^"), reconciliation)
        self.assertFalse(marker.exists())

    def test_post_ref_crash_recovers_exact_tree_before_live_install(self) -> None:
        self.choose()
        self.freeze()
        real_sync = vn.sync_exact_paths
        calls = 0

        def interrupt(entries, parent, commit, *, allow_commit_state):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise KeyboardInterrupt("after ref")
            return real_sync(entries, parent, commit, allow_commit_state=allow_commit_state)

        with (
            patch.object(vn, "run_converter", side_effect=self.fake_converter),
            patch.object(vn, "sync_exact_paths", side_effect=interrupt),
        ):
            with self.assertRaises(KeyboardInterrupt):
                vn.cmd_publish(self.ns(story=str(self.story)))
        commit = vn.git("rev-parse", "HEAD")
        self.assertFalse(vn.chapter_path(self.story, 2).exists())
        self.assertTrue((vn.freeze_dir(self.story) / "expected-tree").is_file())

        output = StringIO()
        with patch.object(vn, "sync_exact_paths", side_effect=interrupt), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("rev-parse", "HEAD"), commit)
        self.assertIn("The second chapter", vn.chapter_path(self.story, 2).read_text())
        self.assertEqual(output.getvalue().strip(), str(self.external_dir / "sample.epub"))

    def test_subject_and_chapter_alone_never_trigger_recovery(self) -> None:
        self.choose()
        self.freeze()
        freeze = vn.current_freeze(self.story)
        assert freeze
        target = vn.chapter_path(self.story, 2)
        target.write_bytes(freeze[2].read_bytes())
        vn.git("add", "--", vn.repo_rel(target))
        vn.git("commit", "-m", "story(sample): publish chapter 02")
        partial = vn.git("rev-parse", "HEAD")
        self.assertFalse((vn.freeze_dir(self.story) / "expected-tree").exists())

        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(StringIO()):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertNotEqual(vn.git("rev-parse", "HEAD"), partial)
        self.assertEqual(vn.git("rev-parse", "HEAD^"), partial)
        self.assertIn("The second chapter", (self.story / "STORY" / "full.md").read_text())

    def test_postcommit_external_failure_recovers_without_second_commit(self) -> None:
        self.choose()
        self.freeze()
        real_finish = vn.finish_publication
        calls = 0

        def interrupt(story, commit, *, deliver):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise KeyboardInterrupt("after commit")
            return real_finish(story, commit, deliver=deliver)

        with patch.object(vn, "run_converter", side_effect=self.fake_converter), patch.object(vn, "finish_publication", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                vn.cmd_publish(self.ns(story=str(self.story)))
        commit = vn.git("rev-parse", "HEAD")
        canon = self.story / "CANON" / "current.md"
        canon.write_text("Dirty after publication commit.\n", encoding="utf-8")
        output = StringIO()
        with patch.object(vn, "finish_publication", side_effect=interrupt), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.git("rev-parse", "HEAD"), commit)
        self.assertEqual(output.getvalue().strip(), str(self.external_dir / "sample.epub"))
        self.assertEqual(canon.read_text(encoding="utf-8"), "Dirty after publication commit.\n")
        self.assertIn(vn.repo_rel(canon), "\n".join(vn.dirty_durable_paths(self.story)))
        self.assertEqual((self.external_dir / "sample.epub").read_bytes(), (self.story / "PUBLISH" / "book.epub").read_bytes())

    def test_recovery_refuses_a_tree_identity_that_does_not_match_head(self) -> None:
        self.choose()
        self.freeze()

        def interrupt(story, commit, *, deliver):
            raise KeyboardInterrupt("before reader copy")

        with (
            patch.object(vn, "run_converter", side_effect=self.fake_converter),
            patch.object(vn, "finish_publication", side_effect=interrupt),
        ):
            with self.assertRaises(KeyboardInterrupt):
                vn.cmd_publish(self.ns(story=str(self.story)))
        marker = vn.freeze_dir(self.story) / "expected-tree"
        _, parent, commit = marker.read_text(encoding="ascii").splitlines()
        wrong_tree = vn.git("show", "-s", "--format=%T", parent)
        marker.write_text(f"{wrong_tree}\n{parent}\n{commit}\n", encoding="ascii")
        with self.assertRaisesRegex(vn.VNError, "HEAD changed"):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertTrue(marker.is_file())
        self.assertFalse((self.external_dir / "sample.epub").exists())

    def test_revision_preserves_pending_choice_and_history(self) -> None:
        original = vn.git("rev-parse", "HEAD")
        original_pending = vn.pending_choice_bytes(self.story)
        self.freeze("# Chapter 1 — One\n\nA better first chapter.\n", replace=1)
        self.publish()
        self.assertEqual(vn.pending_choice_bytes(self.story), original_pending)
        self.assertEqual(vn.git("rev-parse", "HEAD^"), original)
        self.assertEqual(vn.git("show", "-s", "--format=%s"), "story(sample): revise chapter 01")
        self.assertIn("better first chapter", vn.chapter_path(self.story, 1).read_text())

    def test_replacement_freeze_refuses_reader_intent_and_preserves_menu(self) -> None:
        replacement = self.root / "replacement-choice.md"
        replacement.write_bytes(b"## Choices\nA. New one.\nB. New two.\n")
        with self.assertRaisesRegex(vn.VNError, "takes no reader-intent flag"):
            self.freeze(
                "# Chapter 1 — One\n\nRevision one.\n",
                replace=1,
                next_choice=replacement,
            )
        with self.assertRaisesRegex(vn.VNError, "takes no reader-intent flag"):
            self.freeze(
                "# Chapter 1 — One\n\nRevision one.\n",
                replace=1,
                no_choice=True,
            )
        original = vn.pending_choice_bytes(self.story)
        self.freeze("# Chapter 1 — One\n\nRevision one.\n", replace=1)
        output = StringIO()
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(output):
            vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(vn.pending_choice_bytes(self.story), original)
        self.assertEqual(output.getvalue().strip(), str(self.external_dir / "sample.epub"))

    def test_answered_menu_tamper_is_refused_before_replacement_publish(self) -> None:
        self.choose("A")
        self.freeze("# Chapter 1 — One\n\nRevision.\n", replace=1)
        pending = vn.pending_choice_path(self.story)
        pending.write_bytes(b"## Choices\nA. Rewritten.\nB. Tampered.\n")
        before = vn.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(vn.VNError, "Publication-owned paths are dirty"):
            with patch.object(vn, "run_converter") as converter:
                vn.cmd_publish(self.ns(story=str(self.story)))
        converter.assert_not_called()
        self.assertEqual(vn.git("rev-parse", "HEAD"), before)
        self.assertTrue(vn.freeze_dir(self.story).is_dir())

    def test_replacement_freeze_blocks_late_choice_and_unknown_scratch_is_never_deleted(self) -> None:
        self.freeze("# Chapter 1 — One\n\nRevision.\n", replace=1)
        with self.assertRaisesRegex(vn.VNError, "active chapter freeze"):
            vn.cmd_choose(self.ns(story=str(self.story), label="A", freeform=None, freeform_file=None))
        unknown = vn.freeze_dir(self.story) / "author-note.txt"
        unknown.write_text("keep me\n", encoding="utf-8")
        with self.assertRaisesRegex(vn.VNError, "unknown files"):
            with patch.object(vn, "run_converter", side_effect=self.fake_converter):
                vn.cmd_publish(self.ns(story=str(self.story)))
        self.assertEqual(unknown.read_text(encoding="utf-8"), "keep me\n")
        with self.assertRaisesRegex(vn.VNError, "unknown files"):
            self.freeze("# Chapter 1 — One\n\nA different revision.\n", replace=1)
        self.assertEqual(unknown.read_text(encoding="utf-8"), "keep me\n")

    def test_preview_writes_only_requested_output(self) -> None:
        output = self.root / "preview"
        before = vn.git("status", "--porcelain", "--", vn.repo_rel(self.story))
        stdout = StringIO()
        with patch.object(vn, "run_converter", side_effect=self.fake_converter), redirect_stdout(stdout):
            vn.cmd_preview(self.ns(story=str(self.story), output_dir=str(output)))
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue((output / "full.md").is_file())
        self.assertTrue((output / "book.epub").is_file())
        self.assertIn("Take the left path", self.epub_text(output / "book.epub"))
        self.assertEqual(vn.git("status", "--porcelain", "--", vn.repo_rel(self.story)), before)

    def test_locked_chapter_edit_and_choice_footer_are_doctor_errors(self) -> None:
        chapter = vn.chapter_path(self.story, 1)
        chapter.write_text("# Chapter 1 — One\n\nChanged.\n\n## Choices\nA. Bad.\n", encoding="utf-8")
        errors = vn.doctor_errors(self.story)
        self.assertTrue(any("choice footer" in item for item in errors))
        self.assertTrue(any("uncommitted changes" in item for item in errors))

    def test_doctor_detects_stale_full_but_allows_intentionally_held_reader_copy(self) -> None:
        full = self.story / "STORY" / "full.md"
        full.write_text("stale", encoding="utf-8")
        external = self.external_dir / "sample.epub"
        external.parent.mkdir(parents=True, exist_ok=True)
        external.write_bytes(b"different")
        errors = vn.doctor_errors(self.story)
        self.assertIn("STORY/full.md does not match the locked chapters", errors)
        self.assertFalse(any("external EPUB" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
