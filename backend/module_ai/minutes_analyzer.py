"""统一会议分析的输入证据、模型输出和可核验的时间与发言统计。"""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_ai.prompts import MINUTES_ANALYSIS_SYSTEM_PROMPT, MINUTES_ANALYSIS_USER_TEMPLATE
from module_ai.providers.factory import AIProviderFactory
from module_ai.providers.mock_providers import MockLLMProvider, build_mock_analysis
from utils.common_util import CamelCaseUtil
from utils.log_util import logger
from utils.time_util import TimezoneUtil

_ACCENTS = ('#4a9bae', '#5a7fb0', '#b08a5a', '#b06a5a', '#5a8a6e', '#7b6ca8')
_ICONS = {
    'target',
    'shield',
    'boxes',
    'gavel',
    'database',
    'robot',
    'handshake',
    'alert',
    'calendar',
    'flag',
    'chat',
    'globe',
    'chart',
    'layers',
    'clock',
}
_DIMENSIONS = ('目标清晰度', '风险识别度', '决策闭环率', '行动可执行性')
_HIGH_SEVERITY = 7
_QUOTE_STYLES = ('quote_mark', 'speaker_badge')


def _fields(value: Any) -> dict[str, Any]:
    """逐层读取模型对象，只转换当前层的键，避免透传多余字段。"""
    if not isinstance(value, dict):
        return {}
    return {CamelCaseUtil.snake_to_camel(k): v for k, v in value.items() if isinstance(k, str)}


def _records(value: Any) -> list[dict[str, Any]]:
    return [_fields(row) for row in value if isinstance(row, dict) and row] if isinstance(value, list) else []


def _text(value: object, default: str = '') -> str:
    return value.strip() if isinstance(value, str) and value.strip() else default


def _lines(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [line for entry in value if (line := _text(entry))] if isinstance(value, list) else []


def _number(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (ValueError, TypeError, OverflowError):
        return default


def _beijing_time(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return TimezoneUtil.to_business_time(value if value.tzinfo else value.replace(tzinfo=UTC), 'Asia/Shanghai')


def _final_turns(transcripts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    turns = []
    for row in _records(transcripts):
        content = _text(row.get('content'))
        if not content or str(row.get('isFinal', True)).lower() in {'false', '0', 'no', 'none'}:
            continue
        turns.append(
            {
                'speaker': _text(row.get('speakerLabel') or row.get('speaker'), '未标记发言人'),
                'content': content,
                'startMs': _number(row.get('startMs')),
                'endMs': _number(row.get('endMs')),
            }
        )
    return turns


def _speaker_stats(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """占比采用定稿字符数，发言时长按每句有效区间累计，避免将静默算入发言。"""
    totals: dict[str, dict[str, Any]] = {}
    total_chars = sum(len(turn['content']) for turn in turns)
    for turn in turns:
        speaker = turn['speaker']
        stat = totals.setdefault(
            speaker,
            {
                'speaker': speaker,
                'turnCount': 0,
                'charCount': 0,
                'durationMs': 0,
                'keyPoints': [],
            },
        )
        stat['turnCount'] += 1
        stat['charCount'] += len(turn['content'])
        stat['durationMs'] += max(0, turn['endMs'] - turn['startMs'])
        if not stat['keyPoints']:
            stat['keyPoints'].append(turn['content'][:120])
    for stat in totals.values():
        stat['ratio'] = round(100 * stat['charCount'] / total_chars, 1)
        stat['durationSec'] = stat.pop('durationMs') / 1000
    return list(totals.values())


def _important_insights(insights: list[dict[str, Any]]) -> list[str]:
    reminders = []
    for row in _records(insights):
        feedback = str(row.get('userFeedback') or '0')
        severity = _number(row.get('severity'))
        if feedback == '2' or (feedback != '1' and severity < _HIGH_SEVERITY):
            continue
        label = '已采纳' if feedback == '1' else f'高危预警({severity}分)'
        description = '：'.join(_lines([row.get('title'), row.get('content')]))
        if description:
            reminders.append(f'[{label}] {description}')
    return reminders


def build_analysis_context(
    meeting_dict: dict[str, Any],
    transcripts: list[dict[str, Any]],
    insights: list[dict[str, Any]],
    qa_logs: list[dict[str, Any]],
    action_items: list[dict[str, Any]],
    minutes_dict: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """只将分析需要的字段交给模型，排除历史报告、推送标识和临时转写。"""
    meeting, minutes = _fields(meeting_dict), _fields(minutes_dict)
    turns = _final_turns(transcripts)
    start, end = _beijing_time(meeting.get('startTime')), _beijing_time(meeting.get('endTime'))
    duration = max((turn['endMs'] for turn in turns), default=0) / 1000
    if start and end and end > start:
        duration = (end - start).total_seconds()
    elif not start and end and duration:
        start = end - timedelta(seconds=duration)
    start = start or _beijing_time(meeting.get('createTime')) or end
    questions = []
    for row in _records(qa_logs):
        if question := _text(row.get('question')):
            answer = _text(row.get('spokenAnswer') or row.get('fullAnswer'), '暂无回答')
            questions.append(f'{_text(row.get("askerLabel"), "参会人")}问：{question} ｜ 小美答：{answer}')
    actions = [
        {
            'taskTitle': title,
            'taskDetail': _text(row.get('taskDetail') or row.get('detail')),
            'assigneeName': _text(row.get('assigneeName') or row.get('assignee'), '待定'),
            'dueDate': str(row.get('dueDate') or ''),
            'priority': str(row.get('priority') or '2'),
            'status': str(row.get('status') or '0'),
        }
        for row in _records(action_items)
        if (title := _text(row.get('taskTitle') or row.get('title')))
    ]
    return {
        'title': _text(meeting.get('title'), '未命名会议'),
        'host': _text(meeting.get('hostUserName')),
        'startTime': start.isoformat() if start else '',
        'endTime': end.isoformat() if end else '',
        'durationSec': int(duration),
        'contextRules': _text(meeting.get('contextRules')),
        'sourceMinutesId': _number(minutes.get('minutesId')),
        'sourceVersion': _number(minutes.get('version')),
        'minutesSummary': _text(minutes.get('summaryMd')),
        'transcripts': turns,
        'speakerStats': _speaker_stats(turns),
        'insights': _important_insights(insights),
        'qaLogs': questions,
        'actionItems': actions,
    }


def _duration_label(seconds: int) -> str:
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours:
        return f'{hours}小时{minutes}分钟' if minutes else f'{hours}小时'
    return f'{minutes}分钟' if minutes else f'{seconds}秒'


def _timestamp(seconds: int) -> str:
    hours, remainder = divmod(seconds, 3600)
    return f'{hours:02d}:{remainder // 60:02d}:{remainder % 60:02d}'


def _group(row: dict[str, Any], default_title: str) -> dict[str, Any]:
    icon = _text(row.get('icon'))
    return {
        'title': _text(row.get('title'), default_title),
        'icon': icon if icon in _ICONS else 'target',
        'bullets': _lines(row.get('bullets')),
    }


def _speaker_module(row: dict[str, Any], originals: dict[str, list[str]], quote_index: int) -> dict[str, Any]:
    """每条金句必须能在对应发言人的某一句定稿里逐字找到。"""
    quotes = []
    for candidate in _records(row.get('quotes')):
        speaker = _text(candidate.get('speaker'))
        quote = _text(candidate.get('quote'))
        plain = quote.replace('**', '')
        if not plain or not any(plain in turn for turn in originals.get(speaker, [])):
            continue
        style = _QUOTE_STYLES[(quote_index + len(quotes)) % len(_QUOTE_STYLES)]
        quotes.append({'style': style, 'speaker': speaker, 'quote': quote})
        if len(quotes) == len(_QUOTE_STYLES):
            break
    if not quotes:
        return {}
    groups = [
        _group(group, '核心发言')
        for group in _records(row.get('groups'))
        if _text(group.get('title')) in originals and _lines(group.get('bullets'))
    ]
    if not groups:
        groups = [{'title': q['speaker'], 'icon': 'chat', 'bullets': [q['quote']]} for q in quotes]
    return {'groups': groups, 'quotes': quotes}


def _modules(rows: Any, summary: str, originals: dict[str, list[str]], quote_index: int) -> list[dict[str, Any]]:
    modules = []
    for row in _records(rows):
        kind = _text(row.get('kind'))
        title = _text(row.get('title'), '讨论要点')
        payload: dict[str, Any] = {}
        if kind in {'list_watermark', 'list_cards'}:
            groups = [_group(group, title) for group in _records(row.get('groups')) if _lines(group.get('bullets'))]
            if groups:
                payload = {'groups': groups}
        elif kind == 'compare':
            compare = _fields(row.get('compare'))
            sides = {}
            for key, label in (('left', '现状'), ('right', '目标')):
                side = _fields(compare.get(key))
                sides[key] = {'title': _text(side.get('title'), label), 'bullets': _lines(side.get('bullets'))}
            if all(side['bullets'] for side in sides.values()):
                payload = {'compare': sides}
        elif kind == 'speakers':
            payload = _speaker_module(row, originals, quote_index)
            quote_index += len(payload.get('quotes', []))
        elif kind == 'insights' and (lines := _lines(row.get('insights'))):
            payload = {'insights': lines}
        if payload:
            modules.append({'no': len(modules) + 1, 'title': title, 'kind': kind, **payload})
    return modules or [
        {
            'no': 1,
            'title': '讨论要点',
            'kind': 'list_cards',
            'groups': [{'title': '主要内容', 'icon': 'target', 'bullets': [summary]}],
        }
    ]


def _chapter_offsets(chapters: list[dict[str, Any]], duration: int) -> list[int]:
    offsets: list[int] = []
    for index, chapter in enumerate(chapters):
        stamp = _text(chapter.get('timestamp'))
        seconds = duration * index // len(chapters)
        if re.fullmatch(r'\d{1,3}:[0-5]\d:[0-5]\d', stamp):
            hours, minutes, remainder = map(int, stamp.split(':'))
            seconds = hours * 3600 + minutes * 60 + remainder
        offsets.append(max(offsets[-1] if offsets else 0, min(seconds, duration)))
    return offsets


def _segments(
    draft: dict[str, Any], context: dict[str, Any], start: datetime | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    raw_chapters = _records(draft.get('chapters'))
    rows = _records(draft.get('segments')) or raw_chapters or _records(draft.get('outline'))
    by_id = {_text(ch.get('segmentId')): ch for ch in raw_chapters if _text(ch.get('segmentId'))}
    aligned = []
    for i, row in enumerate(rows):
        key = _text(row.get('segmentId'))
        chapter = raw_chapters[i] if i < len(raw_chapters) else row
        if key and by_id:
            # 模型可能乱序或漏掉章节，避免将其他议题的摘要配给本段。
            chapter = by_id.get(key, row)
        aligned.append(chapter)
    duration = context['durationSec']
    offsets = [*_chapter_offsets(aligned, duration), duration]
    originals: dict[str, list[str]] = {}
    for turn in context['transcripts']:
        originals.setdefault(turn['speaker'], []).append(turn['content'])

    def clock(seconds: int) -> str:
        return (start + timedelta(seconds=seconds)).strftime('%H:%M') if start else _timestamp(seconds)[:5]

    segments, chapters = [], []
    quote_index = 0
    for index, (row, chapter) in enumerate(zip(rows, aligned, strict=True)):
        segment_id = f'seg-{index + 1}'
        title = _text(row.get('title')) or _text(chapter.get('title'), f'议题 {index + 1}')
        summary = _text(row.get('summary')) or _text(chapter.get('summary'), title)
        time_range = _text(row.get('timeRange'))
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d — (?:[01]\d|2[0-3]):[0-5]\d', time_range):
            time_range = f'{clock(offsets[index])} — {clock(offsets[index + 1])}'
        modules = _modules(row.get('modules'), summary, originals, quote_index)
        quote_index += sum(len(module.get('quotes', [])) for module in modules)
        segments.append(
            {
                'segmentId': segment_id,
                'title': title,
                'timeRange': time_range,
                'summary': summary,
                'accentColor': _ACCENTS[index % len(_ACCENTS)],
                'calloutParagraphs': _lines(row.get('calloutParagraphs')) or [summary],
                'modules': modules,
            }
        )
        chapters.append(
            {
                'segmentId': segment_id,
                'timestamp': _timestamp(offsets[index]),
                'title': _text(chapter.get('title'), title),
                'summary': _text(chapter.get('summary'), summary),
            }
        )
    return segments, chapters


def _include_reminders(segments: list[dict[str, Any]], reminders: list[str]) -> None:
    """保留模型未覆盖的采纳观点及高危提醒，避免只在场景评分中提及。"""
    if not reminders:
        return
    blocks = [m for s in segments for m in s['modules'] if m['kind'] == 'insights']
    current = '\n'.join(line for block in blocks for line in block['insights'])
    missing = [line for line in reminders if line.partition('] ')[-1] not in current]
    if missing and blocks:
        blocks[-1]['insights'].extend(missing)
    elif missing:
        modules = segments[-1]['modules']
        modules.append({'no': len(modules) + 1, 'title': 'AI 洞察', 'kind': 'insights', 'insights': missing})


def _scene_insight(scene: dict[str, Any], context: dict[str, Any], summary: str) -> dict[str, Any]:
    points = {_text(row.get('speaker')): _lines(row.get('keyPoints')) for row in _records(scene.get('speakerStats'))}
    stats = [
        {**stat, 'keyPoints': points.get(stat['speaker']) or stat['keyPoints']} for stat in context['speakerStats']
    ]
    scores = _records(scene.get('dimensions'))
    dimensions: list[dict[str, Any]] = []
    for index, label in enumerate(_DIMENSIONS):
        row = scores[index] if index < len(scores) else {}
        dimensions.append(
            {
                'dimension': _text(row.get('dimension'), label),
                'score': min(100, _number(row.get('score'))),
                'comment': _text(row.get('comment'), '现有记录不足，待核实'),
            }
        )
    average = round(sum(row['score'] for row in dimensions) / len(dimensions))
    return {
        'overallScore': min(100, _number(scene.get('overallScore'), average)),
        'sceneType': _text(scene.get('sceneType'), '会议讨论'),
        'executiveSummary': _text(scene.get('executiveSummary'), summary),
        'dimensions': dimensions,
        'highlights': _lines(scene.get('highlights')) or [summary],
        'risksAndGaps': _lines(scene.get('risksAndGaps')) or context['insights'] or ['建议复核会议结论和行动项'],
        'speakerStats': stats,
    }


def _normalize_analysis_report(raw: Any, context: dict[str, Any]) -> dict[str, Any]:
    """从可信输入重建来源、元数据与导航，模型仅提供分析内容。"""
    draft = _fields(raw)
    draft = _fields(draft.get('analysisReport')) or draft
    if not any(_records(draft.get(key)) for key in ('segments', 'chapters', 'outline')):
        fallback = build_mock_analysis(context)
        draft = {
            'segments': fallback['segments'],
            'hero': {**fallback['hero'], **_fields(draft.get('hero'))},
            'sceneInsight': {**fallback['sceneInsight'], **_fields(draft.get('sceneInsight'))},
        }
    start = _beijing_time(context['startTime'])
    segments, chapters = _segments(draft, context, start)
    _include_reminders(segments, context['insights'])
    scene = _scene_insight(_fields(draft.get('sceneInsight')), context, segments[0]['summary'])
    hero = _fields(draft.get('hero'))
    return {
        'schemaVersion': '1.0',
        'generatedAt': TimezoneUtil.utc_now().isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'sourceMinutesId': context['sourceMinutesId'],
        'sourceVersion': context['sourceVersion'],
        'hero': {
            'category': _text(hero.get('category'), scene['sceneType']),
            'title': _text(hero.get('title'), context['title']),
            'timeLabel': f'{start.month}月{start.day}日 {start:%H:%M}' if start else '时间未记录',
            'subtitle': _text(hero.get('subtitle'), scene['executiveSummary']),
            'tags': _lines(hero.get('tags')) or [s['title'] for s in segments[:4]],
            'meta': {
                'meetingDate': start.date().isoformat() if start else '',
                'topicCount': len(segments),
                'durationLabel': _duration_label(context['durationSec']),
                'participantCount': len(context['speakerStats']),
            },
        },
        'outline': [
            {key: segment[key] for key in ('segmentId', 'title', 'timeRange', 'accentColor')} for segment in segments
        ],
        'chapters': chapters,
        'segments': segments,
        'sceneInsight': scene,
        'disclaimer': 'AI生成可能有误，请注意核实细节',
    }


_MAX_PROMPT_TRANSCRIPT_CHARS = 10000
_MAX_PROMPT_SUMMARY_CHARS = 3500
_MIN_SPLIT_TRANSCRIPT_TURNS = 20
_MAX_NOISE_TEXT_LEN = 2
_NOISE_TURN_RE = re.compile(
    r'^(?:[嗯哦啊哈哎喂额呃好行对是的吧呀嘛呢哼]+|'
    r'(?:hello|hi|hey|ok|okay|test|testing)(?:[\s,，.。!！]*)+|'
    r'[うんはいええ]+|'
    r'我?测试(?:一下)?|等我(?:一下)?|听得见吗|喂喂|1\s*\+\s*1\s*=\s*\d+|4\s*\+\s*4\s*=\s*\d+)$',
    re.IGNORECASE,
)


def _is_noise_text(text: str) -> bool:
    """识别明显的试麦寒暄、单字口头禅、外语噪声或无意义测试句。"""
    cleaned = re.sub(r'[\s，。！？；、,.!?;:~～\-—]+', '', text or '')
    if not cleaned:
        return True
    if _NOISE_TURN_RE.match(cleaned):
        return True
    return len(cleaned) <= _MAX_NOISE_TEXT_LEN and not re.search(r'\d', cleaned)


def _compact_prompt_context(context: dict[str, Any]) -> dict[str, Any]:
    """裁剪发往模型的超长逐字稿、过滤口水噪声，控制输入 token 规模并提升总结质量。"""
    raw_turns = context.get('transcripts') or []
    filtered_turns = [t for t in raw_turns if not _is_noise_text(str(t.get('content') or ''))]
    turns = filtered_turns if filtered_turns else raw_turns

    compact_turns: list[dict[str, Any]] = []
    total_chars = 0
    for turn in turns:
        content = str(turn.get('content') or '')
        if not content:
            continue
        if total_chars + len(content) <= _MAX_PROMPT_TRANSCRIPT_CHARS:
            compact_turns.append(turn)
            total_chars += len(content)
        else:
            break

    # 若逐字稿超长，保留前半段和末尾收尾段，避免丢失最终结论与行动项
    if len(compact_turns) < len(turns) and len(turns) > _MIN_SPLIT_TRANSCRIPT_TURNS:
        head_budget = int(_MAX_PROMPT_TRANSCRIPT_CHARS * 0.65)
        tail_budget = _MAX_PROMPT_TRANSCRIPT_CHARS - head_budget
        head_turns: list[dict[str, Any]] = []
        used = 0
        for turn in turns:
            c_len = len(str(turn.get('content') or ''))
            if used + c_len > head_budget and head_turns:
                break
            head_turns.append(turn)
            used += c_len
        tail_turns: list[dict[str, Any]] = []
        used = 0
        for turn in reversed(turns[len(head_turns) :]):
            c_len = len(str(turn.get('content') or ''))
            if used + c_len > tail_budget and tail_turns:
                break
            tail_turns.append(turn)
            used += c_len
        tail_turns.reverse()
        compact_turns = head_turns + tail_turns

    summary = str(context.get('minutesSummary') or '')
    if len(summary) > _MAX_PROMPT_SUMMARY_CHARS:
        summary = summary[:_MAX_PROMPT_SUMMARY_CHARS] + '…'

    return {
        **context,
        'minutesSummary': summary,
        'transcripts': compact_turns,
    }


class MinutesAnalyzer:
    """根据会议原始记录和指定纪要版本生成深度分析。"""

    @classmethod
    async def analyze(
        cls,
        db: AsyncSession,
        meeting_dict: dict[str, Any],
        transcripts: list[dict[str, Any]],
        insights: list[dict[str, Any]],
        qa_logs: list[dict[str, Any]],
        action_items: list[dict[str, Any]],
        minutes_dict: dict[str, Any] | None = None,
        *,
        allow_mock_fallback: bool = True,
    ) -> dict[str, Any]:
        context = build_analysis_context(meeting_dict, transcripts, insights, qa_logs, action_items, minutes_dict)
        prompt_context = _compact_prompt_context(context)
        prompt = MINUTES_ANALYSIS_USER_TEMPLATE.format(meeting_data=json.dumps(prompt_context, ensure_ascii=False))
        cfg: Any = None
        try:
            cfg = await AIProviderFactory.load_config(db)
            llm = AIProviderFactory.get_llm(cfg, role='strong')
            raw = await llm.chat_json(MINUTES_ANALYSIS_SYSTEM_PROMPT, prompt, temperature=0.2)
        except Exception as exc:
            is_cloud = getattr(cfg, 'effective_mode', 'mock') == 'cloud'
            if not allow_mock_fallback and is_cloud:
                raise RuntimeError(f'云端大模型服务不可达，无法生成分享卡片排版（{type(exc).__name__}）：{str(exc)[:160]}') from exc
            logger.warning(f'纪要分析模型调用失败，使用本地分析引擎（{type(exc).__name__}）')
            raw = await MockLLMProvider().chat_json(MINUTES_ANALYSIS_SYSTEM_PROMPT, prompt, temperature=0.2)
        return _normalize_analysis_report(raw, context)
