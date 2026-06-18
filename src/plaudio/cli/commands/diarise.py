"""`plaudio diarise AUDIO [TRANSCRIPT] [--out DIR] [--num-speakers N] ...`

Runs pyannote diarisation and merges the speaker turns onto the Whisper
transcript, writing `<stem>.plaud.json` in plaud shape
(`speaker`/`start_time`/`end_time`/`content`). This is the bridge between
`transcribe` (ASR only) and `match` / `label` / `db` (which need speaker
clusters per segment).

Pipeline: transcribe → **diarise** → match (auto voice-bank) → label (interactive
playback for any SPEAKER_NN / Unknown left) → db ingest.
"""
from __future__ import annotations
import argparse
import json
import pathlib
import sys
from collections import defaultdict

from plaudio.core.diarise import diarise
from plaudio.core.merge import assign_speakers

DEFAULT_TOKEN = "~/.huggingface/token"


def cmd_diarise(args: argparse.Namespace) -> int:
    audio = pathlib.Path(args.audio).expanduser()
    if not audio.exists():
        print(f"audio not found: {audio}", file=sys.stderr)
        return 2

    if args.transcript:
        tpath = pathlib.Path(args.transcript).expanduser()
    else:
        base = pathlib.Path(args.out).expanduser() if args.out else audio.parent
        tpath = base / f"{audio.stem}.json"
    if not tpath.exists():
        print(f"transcript not found: {tpath} — run `plaudio transcribe` first", file=sys.stderr)
        return 2

    tf = pathlib.Path(args.hf_token_file).expanduser()
    if not tf.exists():
        print(f"HF token not found at {tf} (pyannote/speaker-diarization-3.1 is gated)", file=sys.stderr)
        return 2
    hf_token = tf.read_text().strip()

    data = json.loads(tpath.read_text())
    asr = data.get("segments", [])
    if not asr:
        print("no segments in transcript json", file=sys.stderr)
        return 2

    print(f"diarising {audio.name} ({len(asr)} ASR segments)...")
    try:
        res = diarise(
            audio,
            hf_token=hf_token,
            num_speakers=args.num_speakers,
            min_speakers=args.min_speakers,
            max_speakers=args.max_speakers,
        )
    except Exception as e:
        print(f"diarisation failed: {e}", file=sys.stderr)
        return 1

    segs = assign_speakers(asr, res.turns)
    out = {k: v for k, v in data.items() if k != "segments"}
    out["segments"] = segs

    out_dir = pathlib.Path(args.out).expanduser() if args.out else tpath.parent
    out_path = out_dir / f"{audio.stem}.plaud.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2))

    durs: dict[str, float] = defaultdict(float)
    for s in segs:
        durs[s["speaker"]] += (s["end_time"] - s["start_time"]) / 1000.0
    n_spk = len(durs)
    print(f"ok {len(res.turns)} turns → {n_spk} speaker cluster(s) in {res.elapsed_s:.1f}s")
    for k, v in sorted(durs.items(), key=lambda x: -x[1]):
        print(f"  {k}: {v:.0f}s ({v/60:.1f}min)")
    print(f"  output: {out_path}")
    print("  next: `plaudio match` (auto voice-bank) then `plaudio label --enrol` for any SPEAKER_NN / Unknown left")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "diarise",
        help="pyannote diarisation → merge speakers onto transcript (writes .plaud.json)",
    )
    p.add_argument("audio")
    p.add_argument("transcript", nargs="?",
                   help="Whisper JSON; default <audio stem>.json next to audio (or in --out)")
    p.add_argument("--out", help="directory for the transcript/output; default: audio dir")
    p.add_argument("--num-speakers", type=int, default=None, help="exact speaker count hint")
    p.add_argument("--min-speakers", type=int, default=None)
    p.add_argument("--max-speakers", type=int, default=None)
    p.add_argument("--hf-token-file", default=DEFAULT_TOKEN)
    p.set_defaults(func=cmd_diarise)
