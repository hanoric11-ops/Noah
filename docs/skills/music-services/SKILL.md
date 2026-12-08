---
name: music-services
title: Музыкальные сервисы и системный плеер
description: Управление музыкой (пауза, следующий/предыдущий трек, громкость, что сейчас играет) и поиск треков в Яндекс.Музыке, VK, YouTube Music, Spotify и SoundCloud. Trigger: музыка, песня, трек, плеер, пауза, следующий трек, громкость.
---

# Музыкальные сервисы и системный плеер

## Действия
1. `music_now_playing()` — показать текущий трек, исполнителя и активный плеер (Windows GSMTC / Linux MPRIS).
2. `music_control(command, volume)` — переключить трек (`play_pause`, `next`, `prev`, `stop`, `mute`), задать громкость `0–100`.
3. `music_search_play(query, service)` — открыть поиск и воспроизведение трека/подборки в выбранном сервисе (`yandex`, `vk`, `youtube_music`, `spotify`, `soundcloud`).
