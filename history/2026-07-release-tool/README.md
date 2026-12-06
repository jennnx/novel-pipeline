# July 2026 release tool

This is the publishing tool from the first version of the pipeline, as it stood on 2026-07-18, before it was retired in favor of `writing/process/stitch.py`.

In July the novel was a choice novel: each chapter ended with options, and the reader's pick decided what came next. `bin/vnctl.py` was the mechanical side of that. It knew nothing about writers, reviewers or prompts. Its commands:

- `choose` records the reader's choice exactly.
- `freeze` locks the exact bytes of a finished chapter before release.
- `bind-images` binds a chapter's illustrations to that frozen release through a hashed manifest.
- `publish` installs the frozen chapter, builds the EPUB, validates its structure, copies it to the reader's folder, and commits the result, using Git as the publication ledger. An interrupted release can be rerun and recovers without a second commit.
- `preview` builds a book into a given folder without publishing. `status` and `doctor` report the story's state and mechanical problems.

`bin/vn` is a thin wrapper and `bin/build-epub.sh` builds a preview.

Run the tests from this folder:

```bash
python3 -m unittest discover -s tests
```

They build throwaway Git repositories in a temp folder. The release tests need Calibre's `ebook-convert` on the path.
