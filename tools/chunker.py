#!/usr/bin/env python3
"""
Scene-coherent chunker with Translation Memory (TM) and resume support.

Slices untranslated items from work/items.json into compact TSV chunks
(~350 lines each) and groups 2-3 chunks per subagent (~800-1050 lines)
to maximize implicit cache reuse while avoiding output truncation.
"""

import argparse
import json
from pathlib import Path


def escape_tsv(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")


def load_tm(tm_path: Path) -> dict:
    if tm_path.exists():
        return json.loads(tm_path.read_text(encoding="utf-8"))
    return {}


def load_existing_translated_ids(translated_dir: Path) -> set:
    done = set()
    if not translated_dir.exists():
        return done
    for p in sorted(translated_dir.glob("chunk_*.tsv")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#") or line.startswith("NEW_TERM\t"):
                continue
            parts = line.split("\t", 1)
            if len(parts) == 2 and parts[0].isdigit():
                done.add(int(parts[0]))
    return done


def main():
    parser = argparse.ArgumentParser(description="Create translation chunks with TM & resume support.")
    parser.add_argument("--game", required=True, help="Game slug under games/<slug>/")
    parser.add_argument("--chunk-size", type=int, default=350, help="Lines per chunk file (default: 350)")
    parser.add_argument("--chunks-per-agent", type=int, default=3, help="Chunks assigned per subagent (default: 3)")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    game_dir = repo_root / "games" / args.game
    work_dir = game_dir / "work"
    chunks_dir = work_dir / "chunks"
    translated_dir = work_dir / "translated"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    translated_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((work_dir / "items.json").read_text(encoding="utf-8"))
    tm = load_tm(game_dir / "tm.json")
    done_ids = load_existing_translated_ids(translated_dir)

    # Clear old chunk files before regenerating pending chunks
    for old in chunks_dir.glob("chunk_*.tsv"):
        old.unlink()

    pending = []
    tm_hits = 0
    already_done = 0
    auto_copied = 0

    for item in manifest["unique_items"]:
        if item.get("auto_copy"):
            auto_copied += 1
            continue
        if item["id"] in done_ids:
            already_done += 1
            continue
        if item["source"] in tm:
            tm_hits += 1
            continue
        pending.append(item)

    # Sort pending by file then original id to keep scene continuity
    pending.sort(key=lambda x: (x["file"], x["id"]))

    chunk_files = []
    chunk_idx = 0
    for i in range(0, len(pending), args.chunk_size):
        batch = pending[i : i + args.chunk_size]
        chunk_idx += 1
        fname = f"chunk_{chunk_idx:04d}.tsv"
        fpath = chunks_dir / fname
        lines = ["id\tspeaker\ttext"]
        for it in batch:
            lines.append(f"{it['id']}\t{escape_tsv(it['speaker'])}\t{escape_tsv(it['source'])}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
        chunk_files.append({
            "chunk": fname,
            "path": str(fpath),
            "out_path": str(translated_dir / fname),
            "count": len(batch),
            "files": sorted(set(it["file"] for it in batch)),
        })

    # Group chunks into subagent assignments (2-3 chunks per subagent)
    agent_groups = []
    for i in range(0, len(chunk_files), args.chunks_per_agent):
        grp = chunk_files[i : i + args.chunks_per_agent]
        agent_groups.append({
            "agent_index": len(agent_groups) + 1,
            "chunks": grp,
            "total_lines": sum(c["count"] for c in grp),
        })

    plan = {
        "game": args.game,
        "chunk_size": args.chunk_size,
        "chunks_per_agent": args.chunks_per_agent,
        "total_unique": len(manifest["unique_items"]),
        "auto_copied": auto_copied,
        "tm_hits": tm_hits,
        "already_done": already_done,
        "pending_items": len(pending),
        "total_chunks": len(chunk_files),
        "total_agents": len(agent_groups),
        "agent_groups": agent_groups,
    }
    (work_dir / "chunk_plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in plan.items() if k != "agent_groups"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
