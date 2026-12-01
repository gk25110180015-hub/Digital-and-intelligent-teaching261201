"""Compare the voiced vowel trajectory of cropped words with same-speaker AY/IY controls."""
import argparse
import json
import wave
from pathlib import Path

import numpy as np


def vowel_features(path):
    with wave.open(str(path)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (24000, 1, 2):
            raise ValueError("Expected 24 kHz mono signed 16-bit WAV")
        x = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(float)
    # Restrict analysis to strongly periodic and energetic frames to suppress
    # /f/ and terminal closures. Compare the vocal-tract envelope over time.
    idx = np.arange(-24, 25)
    filt = np.sinc(0.47 * idx) * np.hamming(len(idx))
    x = np.convolve(x, filt / filt.sum(), mode="same")[::2]
    fs, nfft = 12000, 1024
    hz = np.fft.rfftfreq(nfft, 1/fs)
    edges = np.geomspace(200, 4400, 21)
    filters = [np.maximum(0, np.minimum((hz-l)/(m-l), (h-hz)/(h-m))) for l,m,h in zip(edges,edges[1:],edges[2:])]
    rows = []
    for start in range(0, len(x)-384+1, 60):
        frame = x[start:start+384]
        frame = frame - frame.mean()
        rms = np.sqrt(np.mean(frame**2))
        if rms < 1:
            continue
        periodicity = max(float(np.dot(frame[:-t], frame[t:]) /
                                (np.linalg.norm(frame[:-t])*np.linalg.norm(frame[t:])+1e-9)) for t in range(25, 100))
        pre = np.append(0., frame[1:] - 0.96*frame[:-1]) * np.hamming(384)
        ac = np.correlate(pre, pre, "full")[383:398]
        matrix = ac[np.abs(np.arange(14)[:, None]-np.arange(14))]
        a = np.r_[1, -np.linalg.solve(matrix + np.eye(14)*ac[0]*1e-7, ac[1:15])]
        envelope = 1 / np.maximum(np.abs(np.fft.rfft(a, nfft))**2, 1e-8)
        db = 10*np.log10(np.maximum(np.array(filters) @ envelope / np.sum(filters,axis=1), 1e-9))
        roots = np.roots(a)
        peaks = sorted((np.angle(r)*fs/(2*np.pi), -fs/np.pi*np.log(abs(r))) for r in roots if r.imag>0)
        formants = [f for f,bw in peaks if 230 < f < 3800 and 0 < bw < 480]
        rows.append((start, rms, periodicity, db-db.mean(), (formants+[np.nan,np.nan])[:2]))
    peak = max((r[1] for r in rows), default=0)
    voiced = [r for r in rows if r[1] >= 0.14*peak and r[2] >= 0.55]
    if len(voiced) < 5:
        raise ValueError("Insufficient measurable voiced frames: "+path.name)
    # Compare beginning / middle / end. Each value is the median of several
    # frames; keep endpoint formants as descriptive, approximate checks.
    parts = np.array_split(np.arange(len(voiced)), 3)
    profile = np.array([np.median([voiced[i][3] for i in p], axis=0) for p in parts])
    tracks = np.array([np.nanmedian([voiced[i][4] for i in p], axis=0) for p in parts])
    return profile, dict(voiced_frames=len(voiced), formants_hz=np.round(tracks).tolist())


def score(folder):
    paths = sorted(folder.glob("*-word.wav"))
    if (folder/"archive-course-phi.wav").exists():
        paths.append(folder/"archive-course-phi.wav")
    profiles = {}
    rows = {}
    for path in paths:
        key = path.stem.removesuffix("-word")
        try:
            profiles[key], rows[key] = vowel_features(path)
        except ValueError as exc:
            rows[key] = {"error": str(exc)}
    for key, vector in profiles.items():
        for label, names in [("ay", ["reference-fight","reference-five"]), ("iy", ["reference-feet","reference-feed"])]:
            distances = [np.sqrt(np.mean((vector-profiles[n])**2)) for n in names if n != key and n in profiles]
            rows[key][label+"_rms_db"] = round(float(np.mean(distances)),2) if distances else None
        if "archive-course-phi" in profiles:
            rows[key]["archive_rms_db"] = round(float(np.sqrt(np.mean((vector-profiles["archive-course-phi"])**2))),2)
    return {"method":"32 ms LPC-14 log spectral envelopes, 5 ms hop, periodic high-energy frames, "
                     "three relative time bins, 19 triangular bands; RMS dB distance to two AY vs two IY controls. "
                     "This measures acoustic resemblance, not phonetic correctness. No human rating.", "clips":rows}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    result = json.dumps(score(args.folder), ensure_ascii=False, indent=2)
    (args.folder/"vowel-check.json").write_text(result, encoding="utf8")
    print(result)
