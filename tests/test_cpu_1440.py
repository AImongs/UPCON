"""내 PC CPU 1440p (2026-11-28): 그래픽카드 없이 FFmpeg 로 1440p — 실제 인코딩·라우팅·옵션 잠금."""

from __future__ import annotations

from upcon.core.config import AppConfig
from upcon.core.constants import CPU_OUTPUT_MODE, OutputMode, ProcessMode
from upcon.core.env import SystemEnv
from upcon.core.jobs import Job
from upcon.core.probe import probe_video
from upcon.core.resolution import target_size
from upcon.core.router import Router
from upcon.providers import local_cpu
from upcon.providers.local_cpu import LocalCpuProvider


def test_qhd_target_size():
    assert target_size(OutputMode.QHD, 854, 480) == (2560, 1440)
    assert target_size(OutputMode.QHD, 480, 854) == (1440, 2560)
    assert CPU_OUTPUT_MODE == OutputMode.QHD


def test_encoder_attempts_by_cpu_threads():
    assert local_cpu.encoder_attempts(16)[0][3] == "slow"
    assert local_cpu.encoder_attempts(4)[0][3] == "medium"
    assert "-threads" in local_cpu.encoder_attempts(16)[-1]       # 마지막은 메모리 적게


def test_router_cpu_mode_needs_no_gpu(tmp_path):
    cfg = AppConfig()
    cpu = LocalCpuProvider(cfg)
    d = Router(cfg, [], [], [cpu]).decide(ProcessMode.CPU, SystemEnv(), 2, OutputMode.TWO_X)
    assert d.provider is cpu and "1440p" in d.message


def test_cpu_upscale_real_ffmpeg(sample_480p, tmp_path):
    cfg = AppConfig()
    cfg.output_dir = str(tmp_path / "out")
    p = LocalCpuProvider(cfg)
    assert p.check_availability().ok
    job = Job(input_path=sample_480p, scale=2, output_mode=OutputMode.TWO_X)   # 무엇을 골라도 1440p
    seen = []
    out = p.upscale(job, seen.append)
    info = probe_video(out)
    src = probe_video(sample_480p)
    assert out.name.endswith("_1440p.mp4") and (info.width, info.height) == (2560, 1440)
    assert info.has_audio == src.has_audio
    assert job.output_mode == OutputMode.QHD and any(s.frames_done for s in seen)


def test_cpu_low_memory_retry(sample_480p, tmp_path, monkeypatch):
    """첫 설정이 실패하면 메모리를 적게 쓰는 설정으로 한 번 더."""
    monkeypatch.setattr(local_cpu, "encoder_attempts", lambda: [["-c:v", "no_such_encoder"], local_cpu.x264_args("ultrafast")])
    cfg = AppConfig()
    cfg.output_dir = str(tmp_path / "out")
    out = LocalCpuProvider(cfg).upscale(Job(input_path=sample_480p, scale=2), lambda p: None)
    assert probe_video(out).height == 1440
