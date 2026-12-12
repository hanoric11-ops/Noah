"""Тесты Блока 7: C++20 Native Core (.so / .dll) и паритет с Python fallback."""
from __future__ import annotations

import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_native_core_build_and_parity_with_python_fallback(tmp_path, monkeypatch):
    import pytest
    # Собираем C++20 библиотеки (CMake с --parallel на Windows/Linux или Makefile с g++)
    build_dir = ROOT / "native" / "build"
    if shutil.which("cmake"):
        if not (build_dir / "CMakeCache.txt").is_file():
            cfg = subprocess.run(
                ["cmake", "-S", str(ROOT / "native"), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert cfg.returncode == 0, f"cmake configure failed:\n{cfg.stdout}\n{cfg.stderr}"
        res = subprocess.run(
            ["cmake", "--build", str(build_dir), "--config", "Release", "--parallel"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, f"native build failed:\n{res.stdout}\n{res.stderr}"
    elif shutil.which("make"):
        res = subprocess.run(
            ["make", "-j4", "-C", str(ROOT / "native")],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res.returncode == 0, f"native build failed:\n{res.stdout}\n{res.stderr}"
    else:
        import noah.native_core as _nc_chk
        st_pre = _nc_chk.reload_native()
        if not (st_pre.get("io_loaded") and st_pre.get("index_loaded") and st_pre.get("game_loaded")):
            pytest.skip("cmake/make не установлены и предсобранные native-библиотеки отсутствуют")

    import noah.native_core as nc

    # Тестовые данные
    samples = [0, 500, -500, 1200, -1200, 3000, -3000, 1500]
    ref = [0, 100, -100, 200, -200, 500, -500, 300]
    pcm16le = struct.pack("<8h", *samples) + bytes([0x7F])  # odd trailing byte is ignored
    probe_dir = tmp_path / "проверка_сканера"
    (probe_dir / "sub" / "deep").mkdir(parents=True)
    (probe_dir / ".git").mkdir()
    (probe_dir / "корень.txt").write_text("hello", encoding="utf-8")
    (probe_dir / "sub" / "b.md").write_text("world", encoding="utf-8")
    (probe_dir / "sub" / "deep" / "c.txt").write_text("deep", encoding="utf-8")
    (probe_dir / ".git" / "ignored.txt").write_text("x", encoding="utf-8")

    # 1) Нативный C++20 режим
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st_nat = nc.reload_native()
    assert st_nat["io_loaded"] is True
    assert st_nat["io_pcm16le_loaded"] is True
    assert st_nat["io_pcm16le_decode_loaded"] is True
    assert st_nat["io_pcm16le_decimate_loaded"] is True
    assert st_nat["io_pcm16le_resample_loaded"] is True
    assert st_nat["index_loaded"] is True
    assert st_nat["game_loaded"] is True

    pcm_rms_nat = nc.rms_pcm16le(pcm16le)
    pcm_float_nat, pcm_decode_rms_nat = nc.pcm16le_to_float32_with_rms(pcm16le)
    assert pcm_float_nat.tolist() == [sample / 32768.0 for sample in samples]
    assert abs(pcm_decode_rms_nat - pcm_rms_nat) < 1e-9
    decimated_nat, decimated_rms_nat = nc.pcm16le_decimate_to_float32_with_rms(
        pcm16le, step=3,
    )
    selected_samples = samples[::3]
    assert decimated_nat.tolist() == [sample / 32768.0 for sample in selected_samples]
    assert abs(decimated_rms_nat - nc.rms_i16(selected_samples)) < 1e-9
    resampled_nat, resampled_rms_nat = nc.pcm16le_resample_linear_to_float32_with_rms(
        pcm16le, source_rate=44100,
    )
    assert resampled_nat.size == 3
    assert resampled_nat[0] == samples[0] / 32768.0
    assert abs(resampled_rms_nat - nc.rms_i16([0, 0, samples[-1]])) < 1e-9
    single_sample_pcm = struct.pack("<2h", 1234, -2345)
    single_resampled_nat, single_resampled_rms_nat = (
        nc.pcm16le_resample_linear_to_float32_with_rms(
            single_sample_pcm, source_rate=44100,
        )
    )
    assert single_resampled_nat.tolist() == [1234 / 32768.0]
    assert abs(single_resampled_rms_nat - 1234.0) < 1e-9
    assert nc.pcm16le_decimate_to_float32_with_rms(bytes([0x7F]), step=3)[0].size == 0
    with pytest.raises(ValueError, match="positive integer"):
        nc.pcm16le_decimate_to_float32_with_rms(pcm16le, step=0)
    assert nc.pcm16le_to_float32_with_rms(bytes([0x7F]))[0].size == 0
    assert abs(pcm_rms_nat - nc.rms_i16(samples)) < 1e-6
    assert nc.rms_pcm16le(bytes([0x7F])) == 0.0
    rms_nat = nc.rms_i16(samples)
    vad_nat = nc.vad_active_i16(samples, threshold_rms=800.0)
    aec_nat = nc.aec_subtract_i16(samples, ref, gain=0.8)
    # Python's round() uses ties-to-even; the native AEC path must match at
    # exact half-integer results instead of std::llround()'s ties-away rule.
    tie_mic = [0, 0, 1, 1, 2, 2, 3, 3]
    tie_ref = [1, -1, 1, -1, 1, -1, 1, -1]
    aec_ties_nat = nc.aec_subtract_i16(tie_mic, tie_ref, gain=0.5)
    assert aec_ties_nat == [0, 0, 0, 2, 2, 2, 2, 4]
    edge_gains = (float("nan"), float("inf"), -float("inf"))
    aec_gain_edges_nat = [
        nc.aec_subtract_i16(tie_mic, tie_ref, gain=gain)
        for gain in edge_gains
    ]
    fnv_nat = nc.fast_fnv1a("Ной Native Core 2026")
    cnt_nat = nc.count_files_fast(probe_dir)
    cnt_depth1_nat = nc.count_files_fast(probe_dir, max_depth=1)
    pos_nat = nc.smooth_pos(10.0, 20.0, 110.0, 220.0, alpha=0.25)
    clamped_nat = nc.clamp_frame(-50, 2000, 300, 400, 1920, 1080)

    # 2) Чистый Python fallback режим
    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    st_py = nc.reload_native()
    assert st_py["io_loaded"] is False
    assert st_py["io_pcm16le_loaded"] is False
    assert st_py["io_pcm16le_decode_loaded"] is False
    assert st_py["io_pcm16le_decimate_loaded"] is False
    assert st_py["io_pcm16le_resample_loaded"] is False
    assert st_py["index_loaded"] is False
    assert st_py["game_loaded"] is False

    pcm_float_py, pcm_decode_rms_py = nc.pcm16le_to_float32_with_rms(pcm16le)
    assert pcm_float_nat.tolist() == pcm_float_py.tolist()
    assert abs(pcm_decode_rms_nat - pcm_decode_rms_py) < 0.002
    decimated_py, decimated_rms_py = nc.pcm16le_decimate_to_float32_with_rms(
        pcm16le, step=3,
    )
    assert decimated_nat.tolist() == decimated_py.tolist()
    assert abs(decimated_rms_nat - decimated_rms_py) < 0.002
    resampled_py, resampled_rms_py = nc.pcm16le_resample_linear_to_float32_with_rms(
        pcm16le, source_rate=44100,
    )
    assert resampled_nat.size == resampled_py.size
    assert max(abs(float(a) - float(b)) for a, b in zip(resampled_nat, resampled_py)) < 1e-7
    assert abs(resampled_rms_nat - resampled_rms_py) < 0.002
    single_resampled_py, single_resampled_rms_py = (
        nc.pcm16le_resample_linear_to_float32_with_rms(
            single_sample_pcm, source_rate=44100,
        )
    )
    assert single_resampled_py.tolist() == [1234 / 32768.0]
    assert single_resampled_rms_py == 1234.0
    with pytest.raises(ValueError, match="sample rates must be positive"):
        nc.pcm16le_resample_linear_to_float32_with_rms(pcm16le, source_rate=0)
    assert nc.pcm16le_decimate_to_float32_with_rms(bytes([0x7F]), step=3)[0].size == 0
    assert nc.pcm16le_to_float32_with_rms(bytes([0x7F]))[0].size == 0
    assert abs(pcm_rms_nat - nc.rms_pcm16le(pcm16le)) < 1e-6
    assert abs(rms_nat - nc.rms_i16(samples)) < 1e-6
    assert vad_nat is nc.vad_active_i16(samples, threshold_rms=800.0)
    assert aec_nat == nc.aec_subtract_i16(samples, ref, gain=0.8)
    assert aec_ties_nat == nc.aec_subtract_i16(tie_mic, tie_ref, gain=0.5)
    assert aec_gain_edges_nat == [
        nc.aec_subtract_i16(tie_mic, tie_ref, gain=gain)
        for gain in edge_gains
    ]
    assert fnv_nat == nc.fast_fnv1a("Ной Native Core 2026")
    assert cnt_nat == 3
    assert cnt_nat == nc.count_files_fast(probe_dir)
    assert cnt_depth1_nat == 2
    assert cnt_depth1_nat == nc.count_files_fast(probe_dir, max_depth=1)
    assert pos_nat == nc.smooth_pos(10.0, 20.0, 110.0, 220.0, alpha=0.25)
    assert clamped_nat == (0, 680)
    assert clamped_nat == nc.clamp_frame(-50, 2000, 300, 400, 1920, 1080)

    # Восстанавливаем нормальное состояние модуля для последующих тестов
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()
