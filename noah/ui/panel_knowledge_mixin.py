"""Compatibility composition facade for Mind knowledge and skills mixins."""
from __future__ import annotations

from noah.ui.panel_mind_knowledge_mixin import _PanelMindKnowledgeMixin
from noah.ui.panel_skills_mixin import _PanelSkillsMixin


class _PanelKnowledgeMixin(_PanelMindKnowledgeMixin, _PanelSkillsMixin):
    """Legacy composition name retained for compatibility."""
