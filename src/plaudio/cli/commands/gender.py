"""`plaudio gender AUDIO [--num-speakers N] [--save-clips DIR]`

Disambiguate unenrolled same-meeting speakers by voice pitch. Diarises the
audio, measures band-limited median F0 per cluster, and splits male/female
RELATIVE to the meeting's own lowest (male) baseline. Use this when two or more
attendees are missing from the voice bank but differ in gender: the higher-
pitched cluster is the woman, so a single female attendee is identified
unambiguously.

With --save-clips, also writes one clean single-speaker wav per cluster, ready
to feed straight into `plaudio enrol ... --num-speakers 1`.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys

DEFAULT_TOKEN_FILE = pathlib.Path("~/.huggingface/token").expanduser()


def cmd_gender(args: argparse.Namespace) -> int:
    audio = pathlib.Path(args.audio).expanduser()
    if not audio.exists():
        print(f"audio not found: {audio}", file=sys.stderr)
        return 2
    token_file = pathlib.Path(args.hf_token_file).expanduser()
    if not token_file.exists():
        print(f"HF token not found at {token_file}; create it or pass --hf-token-file.", file=sys.stderr)
        return 2
    hf_token = token_file.read_text().strip()

    from plaudio.core.diarise import diarise
    from plaudio.core import pitch as P

    diar = diarise(audio, hf_token=hf_token, num_speakers=args.num_speakers)
    turns = diar.turns
    y, sr = P.load_mono_16k(audio)

    clusters = sorted({sp for _, _, sp in turns})
    cps: list[P.ClusterPitch] = []
    clips: dict[str, "object"] = {}
    for sp in clusters:
        clip, secs = P.clean_solo_samples(y, sr, turns, sp)
        f0 = P.band_median_f0(clip, sr) if clip is not None else 0.0
        cps.append(P.ClusterPitch(sp, f0, secs))
        if clip is not None:
            clips[sp] = clip

    genders = P.infer_genders(cps)
    baseline = min((c.f0_median for c in cps if c.f0_median > 0), default=0.0)

    print(f"diarised {len(clusters)} clusters; male baseline F0 = {baseline:.0f} Hz "
          f"(female if >= {baseline + P.FEMALE_MARGIN_HZ:.0f} Hz)")
    print(f"{'cluster':<14}{'clean-solo':>11}{'F0(Hz)':>9}  gender")
    for c in sorted(cps, key=lambda x: -x.f0_median):
        f0 = f"{c.f0_median:.0f}" if c.f0_median > 0 else "n/a"
        print(f"{c.speaker:<14}{c.solo_seconds:>9.0f}s{f0:>9}  {genders[c.speaker]}")

    if args.save_clips:
        import torchaudio

        outdir = pathlib.Path(args.save_clips).expanduser()
        outdir.mkdir(parents=True, exist_ok=True)
        for sp, clip in clips.items():
            path = outdir / f"gender_{sp}.wav"
            torchaudio.save(str(path), clip.unsqueeze(0), sr)
            print(f"  clip: {path}")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("gender", help="infer speaker gender per diarised cluster (split unenrolled voices)")
    p.add_argument("audio")
    p.add_argument("--num-speakers", type=int, default=None, help="hint to pyannote")
    p.add_argument("--save-clips", default=None, help="dir to write one clean-solo wav per cluster (for enrol)")
    p.add_argument("--hf-token-file", default=str(DEFAULT_TOKEN_FILE))
    p.set_defaults(func=cmd_gender)
