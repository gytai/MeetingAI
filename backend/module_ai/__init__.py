"""“小美同学”双脑实时 AI 引擎与可插拔供应商模块。"""

from module_ai.fast_brain import ActiveTurn, FastBrain
from module_ai.minutes_generator import MinutesGenerator
from module_ai.providers.factory import AIProviderFactory
from module_ai.session_manager import MeetingSession, MeetingSessionManager, meeting_session_manager
from module_ai.slow_brain import SlowBrain

__all__ = [
    'AIProviderFactory',
    'ActiveTurn',
    'FastBrain',
    'MeetingSession',
    'MeetingSessionManager',
    'MinutesGenerator',
    'SlowBrain',
    'meeting_session_manager',
]
