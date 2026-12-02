"""내 PC CPU 1440p — 그래픽카드 없이 FFmpeg 만으로 키운다(무료, 2026-11-28).

DramaCon 의 '빠른 변환 1440p'와 같은 설정이다(수강생 제보, 2026-11-05):
Lanczos 1440p + 옅은 샤픈(밝기만) → libx264 crf 19. CPU 스레드 8개 이상이면 slow, 적으면 medium.
실패하면(메모리 부족으로 x264 가 0% 에서 멈추는 PC, 2026-11-11) 메모리를 적게 쓰는 설정으로 한 번 더.
AI 처리가 없어 얼굴 디테일이 새로 생기지는 않지만, 유튜브는 1440p 이상 영상에 더 좋은 압축을 쓴다.
그래픽카드가 없거나 AI 처리가 안 되는 PC(검게 나오는 RTX 40 등)·인텔 Mac 에서도 쓸 수 있다.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from upcon.core import ffmpeg as ff
from upcon.core import resolution
from upcon.core.binaries import ffmpeg_path
from upcon.core.config import AppConfig
from upcon.core.constants import CPU_OUTPUT_MODE, DEFAULT_OUTPUT_MODE, OutputMode
from upcon.core.env import SystemEnv
from upcon.core.errors import UpconError
from upcon.core.jobs import CancelledError, Job, Phase, Progress, ProgressCallback
from upcon.core.probe import VideoInfo, probe_video
from upcon.providers.base import Availability, Estimate, UpscalerProvider

log = logging.getLogger(__name__)

SHARPEN = "unsharp=5:5:0.5:5:5:0.0"          # 밝기만 옅게 — 색 번짐 없음
CRF = 19
FAST_CPU_THREADS = 8


def x264_args(preset: str) -> list[str]:
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(CRF)]


def x264_low_memory_args() -> list[str]:
    """마지막 재시도: 스레드 4개·미리 읽기 줄임 — RAM 이 모자란 PC 대비."""
    return [*x264_args("medium"), "-threads", "4", "-x264-params", "rc-lookahead=10:sync-lookahead=0"]


def encoder_attempts(cpu_threads: int | None = None) -> list[list[str]]:
    """시도할 코덱 인자 — 앞의 것이 실패하면 다음 것(마지막은 항상 메모리를 적게 쓰는 설정)."""
    n = cpu_threads if cpu_threads is not None else (os.cpu_count() or 1)
    first = x264_args("slow" if n >= FAST_CPU_THREADS else "medium")
    return [first, x264_low_memory_args()]


class LocalCpuProvider(UpscalerProvider):
    id = "local_cpu"
    name = "내 PC CPU (1440p)"
    kind = "local"
    temporal = False

    _MPIX_PER_SEC = 40.0     # 출력 메가픽셀/초 대략값(8스레드 x264 slow) — 예상 시간 안내용

    def __init__(self, config: AppConfig):
        self.config = config

    def check_availability(self, env: SystemEnv | None = None, scale: int = 2,
                           output_mode: OutputMode = DEFAULT_OUTPUT_MODE) -> Availability:
        try:
            exe = ffmpeg_path()
        except Exception as e:  # noqa: BLE001
            return Availability(False, "FFmpeg 를 찾지 못했습니다. 프로그램을 다시 설치해 주세요.", f"ffmpeg missing: {e}")
        if not Path(exe).exists():
            return Availability(False, "FFmpeg 를 찾지 못했습니다. 프로그램을 다시 설치해 주세요.", f"ffmpeg missing: {exe}")
        return Availability(True, "내 PC CPU 로 1440p 로 키웁니다(그래픽카드 불필요, 무료).", f"cpu threads={os.cpu_count()}")

    def estimate(self, info: VideoInfo, scale: int) -> Estimate:
        w, h = resolution.target_size(CPU_OUTPUT_MODE, info.width, info.height)
        mpix = w * h / 1e6 * max(info.nb_frames, 1)
        return Estimate(cost_usd=None, seconds=mpix / self._MPIX_PER_SEC, note="내 PC CPU 처리 (비용 없음)")

    def upscale(self, job: Job, progress: ProgressCallback, env: SystemEnv | None = None) -> Path:
        cancel = job.cancel
        progress(Progress(Phase.ANALYZE))
        info = job.info or probe_video(job.input_path)
        job.info = info
        cancel.raise_if_cancelled()

        mode = CPU_OUTPUT_MODE                       # 이 처리 방식은 항상 1440p
        job.output_mode = mode
        target_w, target_h = resolution.target_size(mode, info.width, info.height)
        out_dir = Path(self.config.output_dir) if self.config.output_dir else None
        output = job.output_path or ff.unique_output_path_for_mode(info.path, mode, out_dir)
        job.output_path = output
        ff.ensure_writable_dir(output.parent)

        total = max(info.nb_frames, 1)
        last = [0]

        def on_frame(n: int) -> None:
            last[0] = n
            progress(Progress(Phase.UPSCALE, n, max(total, n), f"{n} / {max(total, n)} 프레임 (1440p 변환)"))

        # 이미 1440p 이상이면 샤픈 없이 크기만(원본보다 작게 만들지는 않는다 — 목표 크기 그대로)
        sharpen = SHARPEN if (info.width < target_w or info.height < target_h) else ""
        timeout = max(600, int(info.duration_sec * 60))
        attempts = encoder_attempts()
        t0 = time.time()
        progress(Progress(Phase.PREPARE, 0, info.nb_frames, "CPU 로 1440p 변환을 준비합니다"))
        try:
            for i, codec in enumerate(attempts):
                try:
                    ff.run_plain_resize(info.path, output, info, target_w, target_h, CRF, "", "libx264", cancel,
                                        on_frame, extra_vf=sharpen, codec_args=codec, timeout=timeout)
                    progress(Progress(Phase.SAVE, last[0], last[0]))
                    from upcon.providers.local_ncnn import LocalNcnnProvider
                    LocalNcnnProvider._verify_output(output, target_w, target_h, info, "libx264")
                    break
                except CancelledError:
                    raise
                except UpconError as e:
                    if i == len(attempts) - 1:
                        raise
                    log.warning("cpu 1440p attempt %d failed (%s) → low-memory retry", i + 1, (e.detail or "")[:200])
                    if output.exists():
                        output.unlink()
                    progress(Progress(Phase.PREPARE, 0, info.nb_frames, "메모리를 적게 쓰는 설정으로 다시 변환합니다"))
        except BaseException:
            if output.exists():
                try:
                    output.unlink()
                except OSError:
                    pass
            raise
        dt = time.time() - t0
        log.info("cpu 1440p done: src=%s %dx%d → %s %dx%d | %.1fs (%.2fx realtime)", info.path.name, info.width,
                 info.height, output.name, target_w, target_h, dt, (info.duration_sec / dt) if dt else 0)
        return output
