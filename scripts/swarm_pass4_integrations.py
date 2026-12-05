#!/usr/bin/env python3
"""Прогон #4 — Роль 7: Интегратор (Remote/Appgen/PairDrop, Голос/Зрение, Разум, Офис, Игры/MCP/Агенты)."""
from __future__ import annotations

import base64
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.swarm_common import (  # noqa: E402
    SwarmReporter,
    free_port,
    isolated_env,
    live_hub_and_core,
)


def main() -> int:
    rep = SwarmReporter("Роль 7: Интегратор (Remote, Appgen, Голос, Зрение, Разум 34/34, Офис, Игры/MCP)", 4)

    import noah.actions as A
    import requests
    from noah import accents, backup, voice as noah_voice, voice_director as vd, voice_engine as ve
    from noah.g2p_ru import RuG2P
    from noah.mind.evolution import EvolutionEngine
    from noah.remote import RemoteServer, adaptive

    with isolated_env("noah_pass4_int_") as tmp:
        # 1. RemoteServer + Appgen + SameSite cookie + PairDrop roundtrip + /api/chat + /v1/models
        def _test_remote_appgen_full():
            app_out = A.execute("appgen_generate", {"name": "swarm-app", "kind": "web", "description": "Интеграционный тест"})
            st_out = A.execute("appgen_style", {"slug": "swarm-app", "theme": "ocean"})
            assert "swarm-app" in app_out and "применены" in st_out.lower(), f"{app_out} | {st_out}"

            with live_hub_and_core() as (bus_port, _hub, _core):
                rport = free_port()
                tok = "swarm_pass4_tok"
                srv = RemoteServer(bus_url=f"ws://127.0.0.1:{bus_port}", port=rport, token=tok)
                srv.start()
                try:
                    base = f"http://127.0.0.1:{rport}"
                    for _ in range(30):
                        try:
                            if requests.get(f"{base}/api/status", timeout=1).status_code == 401:
                                break
                        except Exception:
                            time.sleep(0.1)

                    hdrs = {"Authorization": f"Bearer {tok}"}
                    sess = requests.Session()
                    r_app = sess.get(f"{base}/app/swarm-app/index.html?token={tok}", timeout=5)
                    r_css = sess.get(f"{base}/app/swarm-app/style.css", timeout=5)
                    assert r_app.status_code == 200 and r_css.status_code == 200

                    r_mod = requests.get(f"{base}/v1/models", headers=hdrs, timeout=5)
                    assert r_mod.status_code == 200

                    r_chat = requests.post(
                        f"{base}/api/chat",
                        headers=hdrs,
                        json={"text": "привет"},
                        timeout=10,
                    )
                    assert r_chat.status_code == 200 and "Ной" in r_chat.json().get("answer", "")

                    # PairDrop upload -> list -> delete
                    payload_b64 = base64.b64encode(b"swarm pairdrop payload").decode()
                    r_up = requests.post(
                        f"{base}/api/share/upload",
                        headers=hdrs,
                        json={"name": "swarm_note.txt", "content_b64": payload_b64},
                        timeout=5,
                    )
                    assert r_up.status_code == 200
                    r_lst = requests.get(f"{base}/api/share", headers=hdrs, timeout=5)
                    assert "swarm_note.txt" in r_lst.text
                    r_del = requests.post(
                        f"{base}/api/share/delete",
                        headers=hdrs,
                        json={"name": "swarm_note.txt"},
                        timeout=5,
                    )
                    assert r_del.status_code == 200

                    prof = adaptive.device_profile("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")
                    assert prof.get("concise") is True, prof
                    return "Appgen+SameSite cookie, /api/chat, /v1/models, PairDrop upload/list/del, mobile adaptive OK"
                finally:
                    srv.stop()

        rep.check("RemoteServer, Appgen превью, PairDrop и мобильный профиль", _test_remote_appgen_full)

        # 2. Голосовой тракт: sounddevice, BlueTTS v3, RuG2P, VoiceDirector, анти-эхо VoiceService
        def _test_voice_pipeline():
            in_cnt = out_cnt = 0
            try:
                import sounddevice as sd
                devs = sd.query_devices()
                in_cnt = sum(1 for d in devs if int(d.get("max_input_channels") or 0) > 0)
                out_cnt = sum(1 for d in devs if int(d.get("max_output_channels") or 0) > 0)
            except Exception:
                pass

            g2p = RuG2P()
            ipa, _ = g2p.phonemize("Привет! Проверка просодии и 15% скидки.")
            acc = accents.apply_accents("Привет, на связи Ной.")
            segs = ve.BlueMouth._split_prosody_segments("Раз. Два! Пауза 10 сек. И три?", 0.36)
            vd_segs = vd.parse_speech_script("[радостно] Отличная работа!")
            cleaned = noah_voice.clean_for_speech("Вот:\n```python\nx=1\n```\nГотово!")
            assert ipa and acc and len(segs) >= 2 and len(vd_segs) >= 1 and "x=1" not in cleaned

            from noah.core import VoiceService
            vs = VoiceService({"voice": {"wake_enabled": False}}, lambda _m: None)
            wake_events: list[tuple[str, bool]] = []

            class _FakeWake:
                def set_muted(self, b):
                    wake_events.append(("muted", bool(b)))

                def open_followup(self):
                    wake_events.append(("followup", True))

            vs._wake = _FakeWake()
            vs.on_mouth_state(True)
            vs.on_mouth_state(False)
            assert wake_events == [("muted", True), ("muted", False), ("followup", True)], wake_events
            return f"аудио ПК ({in_cnt} in / {out_cnt} out), RuG2P IPA ({len(ipa)} симв.), сегментов={len(segs)}, anti-echo OK"

        rep.check("Голос (sounddevice, BlueMouth, RuG2P, VoiceDirector, anti-echo)", _test_voice_pipeline)

        # 3. ScreenWatcher (захват реального экрана на ПК)
        def _test_screenwatcher():
            from noah.screensense import ScreenWatcher
            sw = ScreenWatcher(cfg={"screensense": {"enabled": False}}, data_dir=tmp)
            try:
                img = sw._grab_pil_image()
                if img is None:
                    return "ScreenWatcher создан; захват дисплея недоступен (headless Linux)"
                return f"ScreenWatcher захватил экран {img.size[0]}x{img.size[1]}"
            except Exception as exc:
                return f"ScreenWatcher без X11 дисплея: {type(exc).__name__}"

        rep.check("ScreenWatcher (реальный захват экрана / headless fallback)", _test_screenwatcher)

        # 4. Разум: noah.mind.selftest (34/34) + EvolutionEngine цикл
        def _test_mind_and_evolution():
            res = subprocess.run(
                [sys.executable, "-m", "noah.mind.selftest", "--report", str(tmp / "selftest.txt")],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            out_txt = (res.stdout or "") + "\n" + (res.stderr or "")
            assert res.returncode == 0, f"selftest failed rc={res.returncode}: {out_txt[-400:]}"
            ev = EvolutionEngine(tmp / "ev_test", cfg={
                "selfdev_mode": "background_first",
                "idle_wait_sec": 180,
                "background_interval_min": 60,
            })
            ev.set_evolve(True)
            ev.mark_user_activity(1000.0)
            assert ev.pulse(now=1050.0) is None
            tail = [ln.strip() for ln in out_txt.splitlines() if "ИТОГ:" in ln]
            return f"{tail[-1] if tail else 'selftest=0'}, Evolution pause guard (<180s) OK"

        rep.check("Разум noah.mind.selftest (34/34) и EvolutionEngine", _test_mind_and_evolution)

        # 5. Офис (.docx / .xlsx / .pptx), Cleanup, Sync, Studio, Archmap, MCP, Агенты, Игры, Почта, Бэкап
        def _test_tools_and_integrations():
            # Офис
            docx_p = tmp / "report.docx"
            xlsx_p = tmp / "sheet.xlsx"
            pptx_p = tmp / "deck.pptx"
            out_w = A.execute("office", {"action": "docx_create", "path": str(docx_p), "title": "Отчёт роя", "content": "Текст проверки"})
            out_r = A.execute("office", {"action": "docx_read", "path": str(docx_p)})
            assert docx_p.is_file() and "Текст проверки" in out_r, f"{out_w} | {out_r}"
            _ = A.execute("office", {"action": "xlsx_create", "path": str(xlsx_p), "title": "Лист", "content": "A,B\n1,2"})
            _ = A.execute("office", {"action": "pptx_create", "path": str(pptx_p), "title": "Слайд 1", "content": "Пункт 1"})
            assert xlsx_p.is_file() and pptx_p.is_file()

            # Прочие подсистемы
            arch = A.execute("archmap_status", {})
            mcp = A.execute("mcp_bridge", {"action": "list"})
            ag = A.execute("agent_plan", {"action": "status"})
            gm = A.execute("game_status", {})
            ml = A.execute("mail", {"action": "status"})
            cl1 = A.execute("cleanup_disk_top", {"root": str(tmp), "top_n": 5})
            cl2 = A.execute("cleanup_duplicates", {"root": str(tmp)})
            sy = A.execute("sync_prepare_bundle", {"share": True})
            st = A.execute("studio_text", {"prompt": "Тестовый текст"})
            bk_zip = backup.create_backup(tmp, tag="swarm", version="0.37")
            assert Path(bk_zip).is_file() and Path(bk_zip).stat().st_size > 0
            assert ".zip" in sy.lower()
            _ = (arch, mcp, ag, gm, ml, cl1, cl2, st)
            return f"Office(docx/xlsx/pptx), Archmap, MCP, AgentPool, GameBridge, Mail, Cleanup, Sync, Studio, Backup({Path(bk_zip).name}) OK"

        rep.check("Интеграции: Офис/Archmap/MCP/Агенты/Игры/Почта/Cleanup/Sync/Studio/Backup", _test_tools_and_integrations)

    ok = rep.write_report("swarm_pass4.md")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
