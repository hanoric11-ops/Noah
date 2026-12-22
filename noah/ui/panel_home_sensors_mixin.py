"""System telemetry refresh and startup progress for the home panel."""
from __future__ import annotations

from PySide6.QtCore import QTimer
import os
import psutil
import time


class _PanelHomeSensorsMixin:
    """Update system telemetry and report initial core readiness."""

    def _sensor_tick(self) -> None:
        """v0.30.2: короткий опрос CPU — пропускаем при скрытом окне для экономии idle CPU."""
        try:
            if not self.isVisible() or self.isMinimized():
                return
            self._cpu_last = psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def _update_sensors(self) -> None:
        """v0.30.1: сенсоры нагрузки (CPU/RAM/аптайм) обновляются ВСЕГДА,
        независимо от текущей страницы. Раньше _refresh_home ранним
        возвратом на PAGE_HOME пропускал обновление на других страницах —
        датчик показывал 0%/—, хотя система отаботка шла Normal.

        v0.30.2: CPU берём из _cpu_last (обновлённого таймером 500 мс),
        а не из прямого вызова cpu_percent — окно дельты короткое.
        """
        try:
            cpu = self._cpu_last if hasattr(self, "_cpu_last") else 0.0
            if cpu <= 0.0:
                cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            self.rc_cpu_bar.setValue(int(cpu))
            self.rc_cpu_lab.setText(f"CPU  {cpu:.0f}%")
            self.rc_ram_bar.setValue(int(mem.percent))
            _used_g = mem.used / (2**30)
            _tot_g = mem.total / (2**30)
            self.rc_ram_lab.setText(
                f"RAM  {mem.percent:.0f}% · {_used_g:.1f} из {_tot_g:.1f} ГБ")
            self.sys_cpu.setText(f"{cpu:.0f}%")
            self.sys_ram_lab.setText(f"{_used_g:.1f}/{_tot_g:.1f} ГБ")
            disk_seq = int(getattr(self, "_sensor_disk_seq", 0))
            self._sensor_disk_seq = (disk_seq + 1) % 5
            if disk_seq == 0:
                try:
                    import shutil as _sh
                    du = _sh.disk_usage(os.path.abspath(os.sep))
                    if hasattr(self, "sys_disk_lab"):
                        free_g = du.free / (1024 ** 3)
                        tot_g = du.total / (1024 ** 3)
                        self.sys_disk_lab.setText(f"Диск: свободно {free_g:.0f} из {tot_g:.0f} ГБ")
                except Exception:
                    pass
            try:
                up = time.time() - psutil.boot_time()
                self.sys_uptime.setText(f"{up / 3600:.1f} ч")
            except Exception:
                pass
            if self.island is not None and not getattr(self.island, "_user_hidden", False):
                try:
                    self.island.model.set_system_hint(f"CPU {cpu:.0f}% · {time.strftime('%H:%M')}")
                    if getattr(self.island, "_expanded", False) and str(getattr(self.island.model, "active_tab", "")) == "stats":
                        try:
                            from noah.island_tools import get_telemetry_sampler
                            tel = get_telemetry_sampler().sample(include_gpu=True, include_disk=True)
                            self.island.model.set_telemetry(tel)
                        except Exception:
                            pass
                    self.island.refresh_display()
                except Exception:
                    pass
        except Exception:
            pass

    def _boot_tick(self, step: str = "") -> None:
        """v0.30.1: отсчёт стартовой загрузки — каждый ответ ядра на
        начальный запрос приближает готовность. Потом полоска закрывается.
        """
        if self._boot_done or self._boot_pending <= 0:
            return
        self._boot_pending -= 1
        frac = 1.0 - self._boot_pending / 4.0
        self._dl_emit("progress", p=frac,
                      note=f"Данные ядра: {'%d/4' % (4 - self._boot_pending)}"
                           if step else "")
        if self._boot_pending <= 0:
            self._boot_done = True
            self._dl_emit("done", title="Ной готов", note="Готов — данные Ной подняты.")
            QTimer.singleShot(800, self._maybe_start_autoprovision)

    def _boot_force_done(self) -> None:
        """v0.30.1: таймаут стартового бара — ядро не ответило за 15 с."""
        if self._boot_done:
            return
        self._boot_pending = 0
        self._boot_done = True
        self._dl_emit("error", note="Ядро не ответило на стартовый запрос — "
                     "проверяйте, запущена ли служба Ной.")

    def _refresh_home(self) -> None:
        # сенсоры нагрузки — ВСЕГДА (независимо от страницы, см. #8)
        self._update_sensors()
        if not self.isVisible() or self.stack.currentIndex() != self.PAGE_HOME:
            return
        self.bus.send({"type": "stats.get"})
        self.bus.send({"type": "home.action", "action": "snapshot"})
