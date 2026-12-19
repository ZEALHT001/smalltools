"""Pure-Python tempo (BPM) estimation on a mono PCM signal."""

from __future__ import annotations


def estimate_bpm(signal, sample_rate: int) -> int | None:
    """Estimate tempo in BPM from a 1-D float signal.

    Uses spectral-flux onset envelope with autocorrelation over plausible beat
    periods (60–200 BPM).  Returns an integer BPM rounded to the nearest beat,
    or ``None`` for silent/too-short input.
    """
    import numpy as np

    x = np.asarray(signal, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=tuple(range(x.ndim - 1)))
    if sample_rate <= 0 or x.size < sample_rate * 2:
        return None
    peak = float(np.max(np.abs(x)))
    if peak < 1e-4:
        return None

    # Work at ~11 kHz to keep the analysis cheap; music tempo lives below 200 Hz.
    target_sr = 11025
    hop = 256
    n_fft = 1024
    if sample_rate != target_sr:
        ratio = sample_rate / target_sr
        n_out = int(x.size / ratio)
        idx = np.clip((np.arange(n_out) * ratio).astype(np.int64), 0, x.size - 1)
        x = x[idx]
        sample_rate = target_sr

    if x.size < n_fft * 4:
        return None
    n_frames = 1 + (x.size - n_fft) // hop
    window = np.hanning(n_fft).astype(np.float32)
    # Vectorised framed FFT.
    stride = x.strides[0]
    frames = np.lib.stride_tricks.as_strided(x, shape=(n_frames, n_fft), strides=(hop * stride, stride))
    frames = frames * window
    spectrum = np.abs(np.fft.rfft(frames, axis=1))
    del frames

    # Spectral flux: positive magnitude differences, summed over 50 Hz..4 kHz.
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sample_rate)
    band = (freqs >= 50) & (freqs <= 4000)
    mag = np.log1p(10.0 * spectrum[:, band])
    flux = np.zeros(n_frames, dtype=np.float32)
    flux[1:] = np.maximum(0.0, np.diff(mag, axis=0)).sum(axis=1)
    # Remove slow trend.
    if n_frames > 20:
        kernel = max(3, int(sample_rate / hop * 0.5) | 1)
        padded = np.pad(flux, (kernel // 2, kernel // 2), mode="edge")
        trend = np.convolve(padded, np.ones(kernel) / kernel, mode="valid")
        flux = np.maximum(0.0, flux - trend)
    energy = float(flux.std())
    if energy < 1e-5:
        return None
    flux = (flux - flux.mean()) / (energy + 1e-9)

    frame_rate = sample_rate / hop
    min_lag = int(frame_rate * 60 / 200)
    max_lag = int(frame_rate * 60 / 60)
    max_lag = min(max_lag, n_frames // 2)
    if min_lag < 1 or max_lag <= min_lag:
        return None

    corr = np.zeros(max_lag + 1, dtype=np.float64)
    for lag in range(min_lag, max_lag + 1):
        a = flux[:-lag]
        b = flux[lag:]
        denom = np.sqrt(float((a * a).sum()) * float((b * b).sum())) + 1e-9
        corr[lag] = float((a * b).sum()) / denom

    # Weight toward the perceptual 90–180 BPM range to avoid octave errors.
    lags = np.arange(min_lag, max_lag + 1)
    bpms = 60.0 * frame_rate / lags
    center = 120.0
    prior = np.exp(-0.5 * (np.log2(bpms / center) / 0.9) ** 2)
    weighted = corr[min_lag:] * (0.5 + 0.5 * prior)
    best = int(np.argmax(weighted)) + min_lag
    # Parabolic interpolation around the best lag for sub-frame tempo precision.
    frac = 0.0
    if min_lag < best < max_lag:
        y0, y1, y2 = corr[best - 1], corr[best], corr[best + 1]
        denom = y0 - 2.0 * y1 + y2
        if abs(denom) > 1e-12:
            frac = 0.5 * (y0 - y2) / denom
            frac = max(-0.5, min(0.5, frac))
    lag = best + frac
    bpm = 60.0 * frame_rate / lag
    # Normalise into a comfortable range.
    while bpm < 70:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    return int(round(bpm))


def decode_mono(ctx, source) -> tuple["object", int]:
    """Decode the first audio stream to a mono float32 numpy array."""
    import numpy as np

    target = ctx.tmp / "bpm_mono.f32"
    args = [
        "-i", source, "-vn", "-map", "0:a:0", "-ac", "1",
        "-ar", "22050", "-f", "f32le", "-c:a", "pcm_f32le", target,
    ]
    ctx.ff(args, progress=False)
    data = np.fromfile(target, dtype=np.float32)
    try:
        target.unlink()
    except OSError:
        pass
    return data, 22050
