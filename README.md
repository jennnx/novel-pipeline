# novel-pipeline

A multi-agent pipeline that writes a long illustrated novel one chapter at a time and publishes it as an EPUB. I built and ran it alone in July and August 2026.

The repository holds the code, role prompts and design notes. The story content and generated outputs are not included: no chapters, character files, plot plans, images, datasets or model weights. Where a prompt or doc had story-specific text, that text was cut or replaced with a bracketed placeholder, and the file says so in its first lines. Everything else is the code and text as I used it.

## What it does

An orchestrator agent runs the book. It never writes prose. For each chapter it starts fresh worker agents, hands each one exactly the files its role needs, checks their output mechanically, and moves the chapter to the next stage.

The writing half:

1. **Chapter Writer.** One agent owns a chapter from the first read to the final edit. It first reads every published chapter in order and writes `thoughts.md`, a reader's reaction to the book so far. It then reads the world files, the state ledger and the agreed plot direction, plans the chapter as scene records, and writes one scene at a time. After each scene it stops and writes a structured thought report. The orchestrator resumes the same agent for the next scene, so one mind carries the whole chapter.
2. **Self-check against samples.** At the end, the Writer compares its chapter to two good and two bad prose samples and must answer with one of two fixed sentences. If it says its draft is closer to the bad ones, a separate **Prose Rescue** agent rewrites the chapter, and the original Writer decides what to keep.
3. **Narrow agents.** Two single-purpose editors run in order on the finished chapter. Each looks for one kind of model habit (for example, the narrator repeating an old fact just to prove it remembers) and edits in place. After them the chapter is locked.

The illustration half starts as soon as a chapter is locked, while the next chapter's Writer is already working:

4. **Dreamer.** One per scene. It picks the sentences a picture should follow and copies them exactly from the locked prose.
5. **Prompter.** One per group of up to three pictures. It writes the image prompt and a small JSON file naming the checkpoint and LoRA stack.
6. **Generator.** One per chapter. It runs every prompt through the image client on a rented GPU, saves the PNG, and writes a reduced JPEG for the book. It does not look at the pictures or reroll for taste.
7. **Stitch.** A script, not an agent. It inserts each picture after its sentence, checks that the result still matches the locked prose word for word, rebuilds the EPUB with pandoc, and validates the file.

Chapters publish strictly in order. Only one Generator runs at a time because there was one pod.

## How context carries forward

Models forget, so the pipeline keeps memory in files and gives each role only what it needs:

- **Published chapters** are the canon for what happened. Every Writer reads all of them before writing.
- **`truths-and-plans/`** is the world encyclopedia: stable rules and one file per recurring character. It does not track live plot. [`writing/truths-and-plans/AGENTS.md`](writing/truths-and-plans/AGENTS.md) explains the rules, including the "visual lock" a recurring character needs so pictures stay consistent.
- **`Ledger.md`** holds exact mechanical state (counters, inventory, and so on) after the latest chapter. Only the Writer updates it, after the prose is final.
- **`user-instructions/`** holds the plot direction agreed with me for a band of chapters. Writers must follow it and own everything below it.
- **Launch dumps.** [`writing/process/pack.py`](writing/process/pack.py) builds each worker's first message from these files, so the orchestrator does not improvise prompts or coach workers.

The reasoning behind these choices is in [`writing/resources/ai-strengths-weaknesses.md`](writing/resources/ai-strengths-weaknesses.md): what models did reliably and unreliably in this project, and what the system had to do for them.

## Layout

```text
writing/                      the story workspace the orchestrator runs in
  Process.md                  the orchestrator's complete instructions
  process/                    one role guide per agent, plus pack.py and stitch.py
  resources/                  shared writing guidance (sample prose not included)
  truths-and-plans/AGENTS.md  rules for the world and character files
  chapters/                   per-chapter work (empty here)
  user-instructions/          agreed plot direction (empty here)
images/                       the image side
  client/                     ComfyUI client for a RunPod GPU, plus blind-review scoring
  config/                     checkpoints, sampler defaults, LoRA catalog (placeholder entries)
  play.py                     interactive terminal app for single generations
  character_prep/             dataset preparation for character LoRAs
  training/                   Musubi Tuner workspace for character LoRA training
  evaluation/                 blind review tooling and the image-fix holdout result
  RUN.md, PROMPTING.md, ...   the guides the Prompter and Generator read
history/2026-07-release-tool/ the earlier July publishing tool and its tests
```

## The image side

`images/client/generate.py` makes one 1024x1536 image per call. It resolves an ordered LoRA stack against `config/lora_catalog.json`, builds a ComfyUI workflow (`workflow_builder.py`), opens an SSH tunnel to the pod if needed (`pod_access.py`), submits the job and polls until the PNG is ready (`direct_comfy.py`). The base models were two Krea 2 based checkpoints, run at 8 steps, CFG 1, Euler Ancestral with the beta scheduler. To spread a chapter across several pods, each call can be pinned with `--ssh USER@HOST:PORT` and its own `--tunnel-port`.

```bash
cd images
python3 client/generate.py --pod --prompt-file /tmp/scene.txt --lora character-a --dry-run
```

`--dry-run` prints the resolved settings and LoRA stack without contacting a pod. Pod settings come from `images/.env` (see `.env.example`).

**Character LoRAs.** Recurring characters had their own identity LoRA so they looked the same across chapters. `character_prep/` builds a reference-image plan from a character brief, varies framing, pose, lighting and setting deterministically, and moves each candidate through claim, caption and approve, reject or holdout. `training/` is the on-pod workspace for Musubi Tuner (pinned to one commit) on Krea 2 Raw: a preflight that fingerprints the image and caption set and refuses changed data, a 50-step dry run, a VRAM guard so training cannot collide with a loaded ComfyUI model, resumable 1,600-step runs saved every 200 steps, and a finalize step that rechecks everything before linking the kept checkpoints into the model library. Character names in these scripts were replaced with `character-a`.

**Evaluation.** Choices between checkpoints, LoRA steps and prompt styles were made by blind review. `evaluation/make_blind_review.sh` renames candidates to hashed blind IDs and writes a separate key, `client/blind_score_aggregator.py` and `client/stage2_score_aggregator.py` validate rubric scores and aggregate them per configuration, and `client/build_blinded_taste_gallery.py` builds a shuffled one-image-at-a-time gallery. [`evaluation/qwen-edit-findings.md`](images/evaluation/qwen-edit-findings.md) records one such test: whether an image-editing model could fix failed images. On a 15-image holdout, scored blind as 90 candidates, it fixed simple local problems but never fixed complex hands or multi-person contact, so it was dropped from the pipeline.

## How it was run

I ran the orchestrator as a coding agent session (Claude, GPT or Grok) opened in `writing/`, with `Process.md` as its instructions. It started workers with the harness's built-in subagent tool and ran the mechanical commands itself:

```bash
cd writing
python3 process/pack.py writer --chapter 5      # first message for a new Writer
python3 process/pack.py scenes --chapter 5      # one Dreamer command per scene
python3 process/pack.py merge --chapter 5       # build images/registry.json from the Dreamers
python3 process/pack.py groups --chapter 5      # one Prompter command per group of three
python3 process/pack.py check --chapter 5       # PROMPTS READY / READY / NOT READY
python3 process/pack.py generator --chapter 5 --extra 'POD SSH: <line>'
python3 process/pack.py stitch --chapter 5      # PUBLISHED or NOT STITCHED
```

Writers and Prose Rescue used the orchestrator's own model family, with Grok for some chapters. Image jobs ran on RunPod GPU pods with ComfyUI on a network volume. I set the plot direction for each band of chapters with the orchestrator before a run, and read the published EPUB as it grew.

Requirements: Python 3.11, `requests` and `Pillow` (`images/client/requirements.txt`), pandoc for the EPUB, and SSH access to a GPU pod running ComfyUI for real generations.

## History

The first version, in July, was more machinery. `history/2026-07-release-tool/bin/vnctl.py` is its publishing tool: it records reader choices, freezes exact chapter bytes, binds images to a specific release, builds and validates the EPUB, and uses Git as the publication ledger. It has its own test suite (`python3 -m unittest discover -s tests` from that folder). The release tests need Calibre's `ebook-convert` on the path; without it, 36 of the 68 tests pass and the rest stop at the missing converter. In August I replaced most of that machinery with the smaller agent process above and two short scripts, `pack.py` and `stitch.py`. The July tool is kept because it shows that step.

## Not included

- All story text: chapters, drafts, scene records, thought reports, prose samples, the ledger, world and character files, and plot direction.
- All generated images, the EPUB, training datasets, review galleries and model weights.
- The image side's character recipes, LoRA selection guide and pose notes, and the per-experiment scripts and prompt packs, which were tied to the story's content.
- `.env` files and any pod addresses or keys.
