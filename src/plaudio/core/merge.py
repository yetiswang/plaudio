"""Merge pyannote diarisation turns onto ASR segments → plaud-shape segments.

`transcribe` emits Whisper-native segments (`text`, `start`, `end` in seconds,
no speaker). `match` / `label` / `db` expect the 'plaud' shape:
`{speaker, start_time, end_time, content}` with times in **milliseconds**.
`diarise()` returns turns `[(start_s, end_s, label)]`. This bridges them by
assigning each ASR segment the speaker whose turns overlap it most.
"""
from __future__ import annotations


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def assign_speakers(asr_segments: list[dict], turns: list[tuple[float, float, str]]) -> list[dict]:
    """Convert Whisper-native ASR segments to plaud-shape segments with speakers.

    asr_segments: dicts with `start`/`end` (seconds) + `text`.
    turns: `[(start_s, end_s, label)]` from `diarise()`.
    Returns plaud-shape segment dicts (`speaker`, `start_time`/`end_time` in ms, `content`).
    A segment with no overlapping turn is labelled "Unknown".
    """
    out: list[dict] = []
    for seg in asr_segments:
        s0 = float(seg.get("start", 0.0))
        s1 = float(seg.get("end", 0.0))
        best_label, best_ov = "Unknown", 0.0
        for (t0, t1, lab) in turns:
            ov = _overlap(s0, s1, t0, t1)
            if ov > best_ov:
                best_ov, best_label = ov, lab
        out.append({
            "speaker": best_label,
            "start_time": int(round(s0 * 1000)),
            "end_time": int(round(s1 * 1000)),
            "content": (seg.get("text") or "").strip(),
        })
    return out
