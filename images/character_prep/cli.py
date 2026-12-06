"""Command-line interface for the Character A reference-material workspace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from client.generate import parse_lora_argument

from .workspace import (
    add_image,
    claim_next,
    create_plan,
    decide,
    finalize_caption,
    initialize_workspace,
    release_claim,
    review_interactive,
    workspace_status,
)


DEFAULT_WORKSPACE = Path("datasets/character-a")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepare and review Character A reference images without training."
    )
    parser.add_argument(
        "--workspace", type=Path, default=DEFAULT_WORKSPACE, help="Workspace directory"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create folders and a character brief template")

    plan = subparsers.add_parser("plan", help="Build deterministic candidate prompts")
    plan.add_argument("--count", type=int, default=60)
    plan.add_argument("--seed", type=int, default=20260715)
    plan.add_argument(
        "--lora",
        action="append",
        default=[],
        type=parse_lora_argument,
        metavar="ALIAS[@STRENGTH]|file:PATH@STRENGTH",
    )
    plan.add_argument(
        "--defaults",
        choices=("standard", "none"),
        default="standard",
    )

    claim = subparsers.add_parser("claim", help="Claim one candidate for a worker")
    claim.add_argument("--worker", required=True)

    release = subparsers.add_parser("release", help="Release a worker claim")
    release.add_argument("candidate_id")
    release.add_argument("--worker")

    image = subparsers.add_parser("add-image", help="Attach one generated image")
    image.add_argument("candidate_id")
    image.add_argument("image", type=Path)
    image.add_argument("--job-id")
    image.add_argument("--worker")

    caption = subparsers.add_parser("caption", help="Finalize a factual caption")
    caption.add_argument("candidate_id")
    caption_input = caption.add_mutually_exclusive_group(required=True)
    caption_input.add_argument("--text")
    caption_input.add_argument("--file", type=Path)

    decision = subparsers.add_parser("decide", help="Set a review result")
    decision.add_argument("candidate_id")
    decision.add_argument("decision", choices=("approved", "rejected", "holdout"))

    subparsers.add_parser("review", help="Review all generated candidates in the terminal")

    subparsers.add_parser("status", help="Show workspace counts")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    workspace: Path = args.workspace
    try:
        if args.command == "init":
            path = initialize_workspace(workspace)
            print(f"Brief: {path}")
            print("Fill every TODO/REPLACE field before running plan.")
        elif args.command == "plan":
            ids = create_plan(
                workspace,
                count=args.count,
                plan_seed=args.seed,
                generation_config={
                    "defaults": args.defaults,
                    "loras": args.lora,
                },
            )
            print(f"Created {len(ids)} candidates under {workspace.resolve() / 'candidates'}")
        elif args.command == "claim":
            claim = claim_next(workspace, args.worker)
            if claim is None:
                print("No unclaimed candidates need an image.")
            else:
                print(json.dumps(claim, indent=2))
        elif args.command == "release":
            release_claim(workspace, args.candidate_id, worker=args.worker)
            print(f"Released {args.candidate_id}")
        elif args.command == "add-image":
            path = add_image(
                workspace,
                args.candidate_id,
                args.image,
                job_id=args.job_id,
                worker=args.worker,
            )
            print(f"Added {path}")
        elif args.command == "caption":
            text = args.text
            if args.file is not None:
                text = args.file.read_text(encoding="utf-8").strip()
            path = finalize_caption(workspace, args.candidate_id, text)
            print(f"Finalized {path}")
        elif args.command == "decide":
            path = decide(workspace, args.candidate_id, args.decision)
            print(f"Moved to {path}")
        elif args.command == "review":
            print(json.dumps(review_interactive(workspace), indent=2))
        elif args.command == "status":
            print(json.dumps(workspace_status(workspace), indent=2))
    except (OSError, ValueError) as error:
        print(f"Error: {error}")
        return 1
    return 0
