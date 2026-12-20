"""Add the voice-over to demo/lumen-rag-demo.mp4 (offline Festival 'slt' voice; needs festival, festvox-us-slt-hts, ffmpeg).

    python demo/record.py http://localhost:8000   # silent video
    python demo/narrate.py                        # mixes the narration in
"""
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VIDEO = HERE / "lumen-rag-demo.mp4"
LINES = [  # (start s, end s, text) — timed to the storyboard in record.py
    (0.4, 3.4, "Meet Lumen. Answers with receipts."),
    (4.6, 8.0, "Add your documents, and they are indexed instantly."),
    (8.5, 14.8, "Ask in plain English. Lumen searches, reads, and streams a cited answer."),
    (15.6, 19.8, "Every claim links back to its source."),
    (20.6, 25.0, "And when the answer is not there, it says so, instead of guessing."),
    (25.6, 29.7, "Built with Fast A P I and P G vector. Open source on GitHub."),
]


def duration(f: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]))


def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    silent = tmp / "silent.mp4"
    VIDEO.rename(silent)
    inputs, filters = [], []
    for i, (start, end, text) in enumerate(LINES):
        txt, wav = tmp / f"{i}.txt", tmp / f"{i}.wav"
        txt.write_text(text)
        subprocess.run(["text2wave", "-eval", "(begin (voice_cmu_us_slt_arctic_hts) (Parameter.set 'Duration_Stretch 0.82))", str(txt), "-o", str(wav)], check=True)
        tempo = max(1.0, duration(wav) / (end - start))
        assert tempo <= 1.4, f"line {i} is too long for its window"
        inputs += ["-i", str(wav)]
        filters.append(f"[{i}:a]atempo={tempo:.3f},aresample=44100,adelay={int(start * 1000)}|{int(start * 1000)}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(len(LINES)))
    fc = ";".join(filters) + f";{mix}amix=inputs={len(LINES)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=7,apad=whole_dur=30[m]"
    voice = tmp / "voice.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc, "-map", "[m]", "-t", "30", str(voice)], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(voice), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(VIDEO)], check=True)
    print("wrote", VIDEO)


if __name__ == "__main__":
    main()
