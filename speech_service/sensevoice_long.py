"""Bounded waveform processing and recording-wide CAM++ speaker clustering."""
from __future__ import annotations

import os
import subprocess
import tempfile

import numpy as np
import soundfile as sf
import torch
from funasr import AutoModel
from funasr.models.campplus.cluster_backend import ClusterBackend
from funasr.models.campplus.utils import sv_chunk, postprocess
from sklearn.cluster import AgglomerativeClustering


class SenseVoiceLongModel:
    def __init__(self, model_folder, vad_folder, speaker_folder, device):
        self.asr = AutoModel(model=model_folder, device=device, disable_update=True, disable_pbar=True)
        options = {"device": "cpu", "disable_update": True, "disable_pbar": True}
        self.vad = AutoModel(model=vad_folder, max_single_segment_time=30000, **options)
        self.speaker = AutoModel(model=speaker_folder, **options)
        self.cluster = ClusterBackend()
        self.progress = lambda **_values: None

    def generate(self, input, **_kwargs):
        descriptor, normalized = tempfile.mkstemp(prefix="voice-long-", suffix=".wav")
        os.close(descriptor)
        try:
            completed = subprocess.run([
                "ffmpeg", "-nostdin", "-y", "-i", str(input), "-vn", "-ac", "1",
                "-ar", "16000", "-c:a", "pcm_s16le", normalized,
            ], capture_output=True, timeout=3600, check=False)
            if completed.returncode:
                detail = completed.stderr.decode("utf-8", errors="replace").splitlines()
                raise RuntimeError(detail[-1] if detail else "FFmpeg 无法读取录音")
            sentences, embeddings, intervals_all = [], [], []
            with sf.SoundFile(normalized) as source:
                total_ms = int(len(source) * 1000 / source.samplerate)
                offset = 0
                while True:
                    audio = source.read(60 * 16000, dtype="float32")
                    if not len(audio):
                        break
                    vad_result = self.vad.generate(input=audio, fs=16000)
                    intervals = vad_result[0].get("value", []) if vad_result else []
                    vad_segments = [[start / 1000, end / 1000,
                                     audio[max(0, int(start * 16)):min(len(audio), int(end * 16))]]
                                    for start, end in intervals if end > start]
                    chunks = sv_chunk(vad_segments)
                    if chunks:
                        embedded = self.speaker.generate(input=[chunk[2] for chunk in chunks], fs=16000, batch_size=8)
                        embeddings.extend(value["spk_embedding"].detach().cpu() for value in embedded)
                        intervals_all.extend([chunk[0] + offset / 16000, chunk[1] + offset / 16000]
                                             for chunk in chunks)
                    offset += len(audio)
                    self.progress(stage="speakers", processed_ms=offset // 16, total_ms=total_ms)
            if embeddings:
                self.progress(stage="clustering", processed_ms=total_ms, total_ms=total_ms)
                vectors = torch.cat(embeddings, dim=0)
                count = vectors.shape[0]
                if count != len(intervals_all):
                    raise RuntimeError("说话人嵌入与音频片段数量不一致，请保留原音频并重试")
                if count < 2:
                    labels = np.zeros(count, dtype=int)
                elif count < 20:
                    # FunASR's default small-sample shortcut always returns one speaker.
                    labels = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                                     distance_threshold=0.22).fit_predict(vectors.numpy())
                else:
                    labels = self.cluster(vectors)
                turns = postprocess(intervals_all, None, labels, vectors.numpy())
                with sf.SoundFile(normalized) as source:
                    for start_s, end_s, speaker in turns:
                        for start in range(int(start_s * 16000), int(end_s * 16000), 30 * 16000):
                            source.seek(start)
                            utterance = source.read(min(30 * 16000, int(end_s * 16000) - start), dtype="float32")
                            result = self.asr.generate(input=utterance, language="auto", use_itn=True)
                            text = str(result[0].get("text") or "") if result else ""
                            if text.strip():
                                sentences.append({"start": start // 16, "end": (start + len(utterance)) // 16,
                                                  "spk": f"SPK{int(speaker)}", "text": text})
                            self.progress(stage="recognizing", processed_ms=(start + len(utterance)) // 16,
                                          total_ms=total_ms)
            return [{"text": "\n".join(item["text"] for item in sentences), "sentence_info": sentences}]
        finally:
            if os.path.exists(normalized):
                os.remove(normalized)
