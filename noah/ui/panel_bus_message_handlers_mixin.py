"""Composition facade for the panel's focused bus-handler groups."""
from __future__ import annotations

from noah.ui.panel_bus_chat_voice_handlers_mixin import _PanelBusChatVoiceHandlersMixin
from noah.ui.panel_bus_action_notification_handlers_mixin import _PanelBusActionNotificationHandlersMixin
from noah.ui.panel_bus_core_state_handlers_mixin import _PanelBusCoreStateHandlersMixin
from noah.ui.panel_bus_feature_result_handlers_mixin import _PanelBusFeatureResultHandlersMixin


class _PanelBusMessageHandlersMixin(
    _PanelBusChatVoiceHandlersMixin,
    _PanelBusActionNotificationHandlersMixin,
    _PanelBusCoreStateHandlersMixin,
    _PanelBusFeatureResultHandlersMixin,
):
    """Compose domain-specific message handlers without changing the Panel base list."""
