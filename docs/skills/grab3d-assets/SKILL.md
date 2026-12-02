---
name: grab3d-assets
description: Helps select, inspect, optimize and integrate 3D assets, avatars and textures (GLB, FBX, OBJ, blend) for desktop avatars and scenes. Use when working with 3D models, rigging, polygon budgets, or asset export.
---

Подбор и подготовка 3D-ассетов (`grab3d-assets`, паттерн `grab3d`).

1. **Совместимость формата и бюджета**:
   - Предпочитай `glTF` / `.glb` для веб- и десктоп-аватаров (включая сцену аватара Ноя); проверяй масштаб, ориентацию осей и встроенные текстуры.
   - Контролируй число полигонов и размер текстур, чтобы не перегружать видеопамять (VRAM).
2. **Анимация и риг**:
   - Проверяй наличие скелета/блендшейпов для мимики и речи (lip-sync), корректность центров вращения.
3. **Безопасность ассетов**:
   - Не запускай произвольные встроенные скрипты в `.blend`/проектных файлах без проверки и подтверждения.
