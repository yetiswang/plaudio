"""Pitch / gender inference for disambiguating unenrolled same-meeting speakers.

When two or more speakers in a meeting are absent from the voice bank, the
sliding matcher lumps them into a single "Unknown" bucket. If the expected
attendees (e.g. from the calendar invitee list) differ in gender, the
fundamental frequency (F0) of each diarised cluster lets us split them: the
higher-pitched cluster is the woman.

Absolute F0 thresholds are unreliable across recordings, microphones and codecs,
so we calibrate RELATIVELY: take the lowest-F0 cluster in the meeting as the male
baseline and flag any cluster sitting clearly above it (default +20 Hz) as
female. Constraining the detection band (fmax=300 Hz) matters: the default wide
band makes detect_pitch_frequency latch onto harmonics and inflates every
estimate (a known male read ~170 Hz at the default, ~114 Hz constrained).

Typical usage (see also the `plaudio gender` command):

    turns = diarise(audio, hf_token).turns
    y, sr = load_mono_16k(audio)
    cps = []
    for cluster in unknown_clusters:
        clip, secs = clean_solo_samples(y, sr, turns, cluster)
        cps.append(ClusterPitch(cluster, band_median_f0(clip, sr), secs))
    genders = infer_genders(cps)   # {cluster: 'male'|'female'|'unknown'}
"""
from __future__ import annotations

import pathlib
from dataclasses import dataclass

# How far (Hz) above the meeting's male baseline a cluster must sit to be called
# female. 20 Hz is conservative: real male/female F0 medians on the same
# recording typically separate by 30-60 Hz once the band is constrained.
FEMALE_MARGIN_HZ = 20.0

# Constrained voiced-pitch band. fmax=300 avoids harmonic latching.
F0_MIN_HZ = 70.0
F0_MAX_HZ = 300.0


@dataclass
class ClusterPitch:
    speaker: str
    f0_median: float  # Hz, 0.0 if no voiced frames found
    solo_seconds: float


def load_mono_16k(audio: pathlib.Path):
    """Load an audio file as a mono 16 kHz waveform tensor (1-D) plus sample rate."""
    import torchaudio

    wav, sr = torchaudio.load(str(audio))
    if wav.shape[0] > 1:
        wav = wav.mean(0, keepdim=True)
    if sr != 16000:
        wav = torchaudio.functional.resample(wav, sr, 16000)
        sr = 16000
    return wav[0], sr


def band_median_f0(samples, sr: int, fmin: float = F0_MIN_HZ, fmax: float = F0_MAX_HZ) -> float:
    """Median voiced F0 (Hz) in a constrained band. Returns 0.0 if unvoiced/empty.

    Constraining fmax is essential: the default wide band makes
    torchaudio.detect_pitch_frequency lock onto harmonics and inflate estimates.
    """
    import torch
    import torchaudio

    if samples is None:
        return 0.0
    if not isinstance(samples, torch.Tensor):
        samples = torch.tensor(samples, dtype=torch.float32)
    if samples.ndim == 1:
        samples = samples.unsqueeze(0)
    if samples.shape[-1] < sr // 2:  # need at least ~0.5 s
        return 0.0
    f0 = torchaudio.functional.detect_pitch_frequency(samples, sr, freq_low=fmin, freq_high=fmax)
    voiced = f0[(f0 > fmin) & (f0 < fmax)]
    return float(voiced.median()) if voiced.numel() else 0.0


def clean_solo_samples(y, sr: int, turns, target: str, max_sec: float = 45.0, min_turn: float = 2.0):
    """Concatenate samples where `target` speaks alone.

    `turns` is a list of (start_s, end_s, speaker) from diarisation. A turn counts
    as clean-solo when no other speaker's turn overlaps it. Returns (tensor, secs)
    or (None, 0.0). The same clip is suitable both for F0 estimation and for
    enrolment (so a single pass yields gender AND a voice profile).
    """
    import torch

    chunks = []
    total = 0.0
    for s, e, sp in turns:
        if sp != target or (e - s) < min_turn:
            continue
        overlap = any((s2 < e and e2 > s) for s2, e2, sp2 in turns if sp2 != target)
        if overlap:
            continue
        chunks.append(y[int(s * sr):int(e * sr)])
        total += e - s
        if total >= max_sec:
            break
    if not chunks:
        return None, 0.0
    return torch.cat(chunks), total


def infer_genders(clusters: list[ClusterPitch], female_margin: float = FEMALE_MARGIN_HZ) -> dict[str, str]:
    """Relative gender per cluster, calibrated to the meeting's own male baseline.

    The lowest non-zero F0 cluster is taken as the male reference; any cluster
    >= baseline + female_margin is 'female', the rest 'male'. Clusters with no
    voiced frames are 'unknown'. Returns {speaker: 'male'|'female'|'unknown'}.
    """
    valid = [c for c in clusters if c.f0_median > 0]
    if not valid:
        return {c.speaker: "unknown" for c in clusters}
    baseline = min(c.f0_median for c in valid)
    out: dict[str, str] = {}
    for c in clusters:
        if c.f0_median <= 0:
            out[c.speaker] = "unknown"
        elif c.f0_median >= baseline + female_margin:
            out[c.speaker] = "female"
        else:
            out[c.speaker] = "male"
    return out
