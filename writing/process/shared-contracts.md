# Shared File Contracts

> Story-specific passages in this file were removed or replaced with bracketed placeholders.

## Story structure

```text
writing/
├── AGENTS.md
├── Process.md
├── Ledger.md
├── truths-and-plans/
│   ├── AGENTS.md
│   ├── taste.md
│   ├── [six story-specific world files, names removed]
│   ├── characters/
│   └── future/
├── user-instructions/
│   └── ch1-ch4.md
├── process/
│   ├── shared-contracts.md
│   ├── writer.md
│   ├── prose-rescue.md
│   ├── narrow-agent-1-overcompliance.md
│   ├── narrow-agent-2-repetition.md
│   ├── dreamer.md
│   ├── prompter.md
│   ├── generator.md
│   ├── stitch.py
│   └── pack.py
├── chapters/
│   ├── chapter-001/
│   │   ├── thoughts.md
│   │   ├── thoughts/
│   │   │   ├── scene-001.md
│   │   │   └── ...
│   │   ├── scenes/
│   │   │   ├── scene-001.md
│   │   │   └── ...
│   │   ├── drafts/
│   │   │   ├── scene-001.md
│   │   │   └── ...
│   │   ├── chapter-draft.md
│   │   ├── prose-rescue-notes.md
│   │   ├── chapter-prose-rescue.md
│   │   ├── chapter-prose-final.md
│   │   ├── images/
│   │   │   ├── dreams/
│   │   │   ├── registry.json
│   │   │   ├── prompts/
│   │   │   ├── working/
│   │   │   └── final/
│   │   └── chapter-final.md
│   └── ...
└── novel.epub
```

## What each file means

`truths-and-plans/` is the world encyclopedia. It holds stable approved world rules, society facts, and character files. It does not track live chapter progress. The published story is the canon for what has already happened. [`truths-and-plans/AGENTS.md`](../truths-and-plans/AGENTS.md) explains how to use the folder.

`truths-and-plans/characters/` is the source of truth for each person's look, background, motivation, skills, and standing relationships. Major people get their own file. Small repeating people go in `minor-characters.md`.

`truths-and-plans/future/` holds rough later plot ideas. World and character files link out to it.

A file under `user-instructions/` is the plot direction Jay and the Orchestrator agreed on for a run of chapters. The name `chN-chM.md` is the chapter band it covers.

`Ledger.md` is the exact mechanical state after the latest finalized chapter.

`thoughts.md` lives in the chapter folder being written. It is the Writer's reader notes from the book so far.

A file under `thoughts/` is the after-scene thought report. The Writer writes it after that scene's draft, then stops and waits. The Orchestrator checks that the file exists and is a real size. The Orchestrator does not read it.

A file under `scenes/` is the Writer's scene plan. It uses the template in [`writer.md`](writer.md).

A file under `drafts/` is the novel prose for that scene.

`chapter-draft.md` combines the scene drafts in reading order.

`prose-rescue-notes.md` is working notes from a prose-rescue run. The Writer does not write this file.

`chapter-prose-rescue.md` is a full-chapter rewrite produced only when the Writer reports that its draft is closer to the bad prose samples. It is not the published chapter.

`chapter-prose-final.md` is the finished chapter prose, with no image links. After the last narrow agent, it is the locked record of what happened.

`images/dreams/scene-00N.json` is the Dreamer's list for one scene: a JSON array of insert-after sentences copied from the locked chapter.

`images/registry.json` is the merged chapter list. Each row has an id, a scene number, and the insert-after sentence.

`images/prompts/` holds the Prompter's `.txt` prompts and `.meta.json` LoRA files. `images/working/` holds generation output. `images/final/` holds the reduced JPEGs used in the book.

`chapter-final.md` is the reading copy: the locked prose plus image links. No alt text. The stitch command writes it.

`novel.epub` is the published book at:

```text
writing/novel.epub
```
