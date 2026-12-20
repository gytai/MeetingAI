import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import MetaData, Text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.database import Base, DataSourceRegistry
from exceptions.exception import ServiceException
from module_ai.minutes_analyzer import MinutesAnalyzer, _normalize_analysis_report, build_analysis_context
from module_ai.minutes_generator import MinutesGenerator
from module_ai.prompts import MINUTES_ANALYSIS_SYSTEM_PROMPT, MINUTES_ANALYSIS_USER_TEMPLATE
from module_ai.providers.factory import AIProviderFactory
from module_ai.providers.mock_providers import MockLLMProvider
from module_meeting.controller.minutes_controller import minutes_controller
from module_meeting.dao.meeting_dao import MeetingDao
from module_meeting.entity.do.meeting_do import MtActionItem, MtInsight, MtMeeting, MtMinutes, MtQaLog, MtTranscript
from module_meeting.entity.vo.meeting_vo import MinutesAnalyzeRequestModel, MinutesUpdateModel
from module_meeting.service.minutes_service import MinutesService

_PALETTE = ['#4a9bae', '#5a7fb0', '#b08a5a', '#b06a5a', '#5a8a6e', '#7b6ca8']
_MEETING = {
    'title': '供应链自动化规划',
    'start_time': datetime(2026, 12, 17, 2, 42),
    'endTime': '2026-12-17T03:56:00Z',
    'context_rules': '预算不得超过10万元',
}
_TURNS = [
    {'speaker_label': '张三', 'content': '目前人工核对库存。', 'start_ms': 5000, 'end_ms': 9000},
    {'speakerLabel': '李四', 'content': '目标是自动化盘点。', 'startMs': 240000, 'endMs': 247000},
    {'speaker_label': '张三', 'content': '采购前要做合规检查。', 'start_ms': 600000, 'end_ms': 606000},
    {'speaker_label': '李四', 'content': '确认周五验收。', 'start_ms': 900000, 'end_ms': 905000},
    {'speaker_label': '临时', 'content': '未定稿', 'is_final': False, 'end_ms': 99999999},
]
_REMINDERS = [
    {'user_feedback': '1', 'title': '复核采购报价', 'severity': 3, 'content': '补齐运输成本'},
    {'userFeedback': '0', 'title': '合规材料缺失', 'severity': 8},
    {'user_feedback': '2', 'title': '已忽略提醒', 'severity': 10},
    {'user_feedback': '0', 'title': '普通提醒', 'severity': 6},
]
_ACTIONS = [{'taskTitle': '整理盘点清单', 'assigneeName': '李四', 'dueDate': '2026-12-18'}]
_QA = [{'asker_label': '李四', 'question': '如何抽查？', 'spoken_answer': '随机抽取十件。'}]
_MINUTES = {'minutes_id': 12, 'version': 1, 'summary_md': '盘点流程评审'}


def _assert_contract(report: dict[str, Any], count: int) -> None:
    assert set(report) == {
        'schemaVersion',
        'generatedAt',
        'sourceMinutesId',
        'sourceVersion',
        'hero',
        'outline',
        'chapters',
        'segments',
        'sceneInsight',
        'disclaimer',
    }
    assert report['schemaVersion'] == '1.0'
    assert report['generatedAt'].endswith('Z')
    assert datetime.fromisoformat(report['generatedAt']).tzinfo == UTC
    assert report['disclaimer'] == 'AI生成可能有误，请注意核实细节'
    assert report['hero']['meta']['topicCount'] == count
    for key in ('segments', 'chapters', 'outline'):
        assert [row['segmentId'] for row in report[key]] == [f'seg-{i + 1}' for i in range(count)]
    for i, segment in enumerate(report['segments']):
        assert report['outline'][i] == {k: segment[k] for k in ('segmentId', 'title', 'timeRange', 'accentColor')}
        assert segment['accentColor'] == _PALETTE[i % len(_PALETTE)]
        assert segment['calloutParagraphs'] and segment['modules']
        assert [m['no'] for m in segment['modules']] == list(range(1, len(segment['modules']) + 1))
    assert set(report['sceneInsight']) == {
        'overallScore',
        'sceneType',
        'executiveSummary',
        'dimensions',
        'highlights',
        'risksAndGaps',
        'speakerStats',
    }
    assert [row['dimension'] for row in report['sceneInsight']['dimensions']] == [
        '目标清晰度',
        '风险识别度',
        '决策闭环率',
        '行动可执行性',
    ]


@pytest.mark.asyncio
async def test_mock_report_uses_meeting_evidence() -> None:
    context = build_analysis_context(_MEETING, _TURNS, _REMINDERS, _QA, _ACTIONS, _MINUTES)
    prompt = MINUTES_ANALYSIS_USER_TEMPLATE.format(meeting_data=json.dumps(context, ensure_ascii=False))
    report = await MockLLMProvider().chat_json('', prompt)
    _assert_contract(report, 4)
    assert report['hero']['title'] == _MEETING['title']
    assert report['hero']['timeLabel'] == '12月17日 10:42'
    assert report['hero']['meta'] == {
        'meetingDate': '2026-12-17',
        'topicCount': 4,
        'durationLabel': '1小时14分钟',
        'participantCount': 2,
    }
    assert report['chapters'][0]['timestamp'] == '00:00:05'
    assert report['outline'][0]['timeRange'] == '10:42 — 10:46'
    assert report['outline'][-1]['timeRange'].endswith('11:56')
    modules = [m for s in report['segments'] for m in s['modules']]
    assert {m['kind'] for m in modules} == {'list_watermark', 'list_cards', 'compare', 'speakers', 'insights'}
    quotes = [q for m in modules for q in m.get('quotes', [])]
    assert [q['style'] for q in quotes] == ['quote_mark', 'speaker_badge'] * 2
    assert [q['quote'] for q in quotes] == [t['content'] for t in _TURNS[:4]]
    assert [q['speaker'] for q in quotes] == ['张三', '李四'] * 2
    contents = json.dumps(modules, ensure_ascii=False)
    for term in (
        '预算不得超过10万元',
        '复核采购报价',
        '合规材料缺失',
        '如何抽查',
        '随机抽取十件',
        '整理盘点清单',
        '2026-12-18',
    ):
        assert term in contents
    for term in ('已忽略提醒', '普通提醒', '未定稿'):
        assert term not in contents


@pytest.mark.asyncio
async def test_long_meeting_prefers_topic_changes_near_chapter_boundaries() -> None:
    changes = {2: '接下来讨论预算。', 5: '再来看合规要求。', 10: '最后，我们确认交付时间。'}
    turns = [
        {
            'content': changes.get(i, f'第 {i} 次进展汇报'),
            'speakerLabel': '小周',
            'startMs': i * 60000,
            'endMs': (i + 1) * 60000,
        }
        for i in range(12)
    ]
    context = build_analysis_context(_MEETING, turns, [], [], [])
    prompt = MINUTES_ANALYSIS_USER_TEMPLATE.format(meeting_data=json.dumps(context, ensure_ascii=False))
    report = await MockLLMProvider().chat_json(MINUTES_ANALYSIS_SYSTEM_PROMPT, prompt)
    _assert_contract(report, 4)
    assert [c['timestamp'] for c in report['chapters']] == ['00:00:00', '00:02:00', '00:05:00', '00:10:00']
    assert all(
        keyword in segment['title']
        for keyword, segment in zip(('预算', '合规', '交付'), report['segments'][1:], strict=True)
    )


@pytest.mark.asyncio
async def test_mock_supports_original_chinese_prompt_sections() -> None:
    prompt = """- 会议主题：仓储周例会
- 开始时间：2026-12-17 10:00:00（北京时间）
- 结束时间：2026-12-17 10:30:00（北京时间）
【会中已采纳/重要观点提醒】
补齐入库凭据
【会中与小美的问答记录】
小美答：需要双人签收
【全程会议逐字稿】
[00:04] 陈工：今天审核入库单。
[12:00] 小王：明天抽查三件。
【行动项清单】
小王跟进抽查
请严格按以下 JSON 输出 "calloutParagraphs" """
    report = await MockLLMProvider().chat_json('', prompt)
    _assert_contract(report, 3)
    assert report['hero']['timeLabel'] == '12月17日 10:00'
    assert report['chapters'][1]['timestamp'] == '00:12:00'
    for term in ('仓储周例会', '补齐入库凭据', '双人签收', '小王跟进抽查', '今天审核入库单'):
        assert term in str(report)


@pytest.mark.asyncio
async def test_cloud_failure_uses_mock_and_real_statistics(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud = AsyncMock()
    cloud.chat_json.side_effect = TimeoutError
    load_config = AsyncMock(return_value=object())
    get_llm = Mock(return_value=cloud)
    monkeypatch.setattr(AIProviderFactory, 'load_config', load_config)
    monkeypatch.setattr(AIProviderFactory, 'get_llm', get_llm)
    db = AsyncMock(spec=AsyncSession)
    report = await MinutesAnalyzer.analyze(db, _MEETING, _TURNS, _REMINDERS, _QA, _ACTIONS, _MINUTES)
    load_config.assert_awaited_once_with(db)
    get_llm.assert_called_once_with(load_config.return_value, role='strong')
    prompt = cloud.chat_json.await_args.args[1]
    assert '盘点流程评审' in prompt and '已忽略提醒' not in prompt and '未定稿' not in prompt
    assert '2026-12-17T10:42:00+08:00' in prompt
    _assert_contract(report, 4)
    assert (report['sourceMinutesId'], report['sourceVersion']) == (12, 1)
    stats = report['sceneInsight']['speakerStats']
    assert [(s['speaker'], s['turnCount'], s['charCount'], s['ratio'], s['durationSec']) for s in stats] == [
        ('张三', 2, 19, 54.3, 10),
        ('李四', 2, 16, 45.7, 12),
    ]


@pytest.mark.asyncio
async def test_short_transcripts_and_beijing_midnight() -> None:
    context = build_analysis_context(
        {'startTime': '2026-12-16T16:04:00Z', 'title': '招标评审'},
        [{'speakerLabel': '赵工', 'content': '采购清单待确认。', 'endMs': 95000}, {'content': '临时', 'isFinal': 0}],
        [],
        [],
        [],
    )
    report = await MockLLMProvider().chat_json(MINUTES_ANALYSIS_SYSTEM_PROMPT, '【会议资料】' + json.dumps(context))
    _assert_contract(report, 3)
    assert report['hero']['timeLabel'] == '12月17日 00:04'
    assert report['hero']['meta']['durationLabel'] == '1分钟'
    assert report['sceneInsight']['speakerStats'][0]['speaker'] == '赵工'
    assert any(m['kind'] == 'speakers' for s in report['segments'] for m in s['modules'])


@pytest.mark.parametrize('invalid', [None, 'not JSON', [], {'segments': [None, 9, {}], 'hero': False}])
def test_invalid_envelopes_and_no_invented_speakers(invalid: object) -> None:
    context = build_analysis_context(_MEETING, [], [], [], [])
    report = _normalize_analysis_report(invalid, context)
    _assert_contract(report, 3)
    assert report['sceneInsight']['speakerStats'] == []
    assert not any(m.get('quotes') for s in report['segments'] for m in s['modules'])


def test_snake_case_misaligned_model_output_and_color_cycle() -> None:
    context = build_analysis_context(_MEETING, _TURNS, _REMINDERS, [], [], _MINUTES)
    segments: list[dict[str, Any]] = [
        {'title': f'议题{i}', 'accent_color': 'red', 'segment_id': '重复', 'modules': [False, {'kind': []}]}
        for i in range(7)
    ]
    segments[0].update(
        {
            'segment_id': 'first',
            'callout_paragraphs': ['**重点**', None],
            'modules': [
                {'kind': 'compare', 'compare': {'left': []}},
                {'kind': 'list_cards', 'groups': [{'icon': 'invalid', 'bullets': ['保留', 4]}]},
                {'kind': 'speakers', 'quotes': [{'speaker': '张三', 'quote': '编造原话'}]},
            ],
        }
    )
    raw = {
        'analysis_report': {
            'source_minutes_id': 99,
            'hero': {'meta': {'participant_count': 999}},
            'segments': segments,
            'outline': [None],
            'chapters': [
                {'segment_id': 'other', 'title': '错序'},
                {'segment_id': 'first', 'title': '第一章', 'timestamp': 'bad'},
            ],
            'scene_insight': {
                'speaker_stats': [{'speaker': '张三', 'turn_count': 800, 'key_points': ['合规']}, {'speaker': '假人'}],
                'overall_score': '122',
                'dimensions': [False, {'score': -9, 'comment': []}],
            },
        },
    }
    report = _normalize_analysis_report(raw, context)
    _assert_contract(report, 7)
    assert report['sourceMinutesId'] == _MINUTES['minutes_id']
    assert report['chapters'][0]['title'] == '第一章'
    first = report['segments'][0]
    assert first['calloutParagraphs'] == ['**重点**']
    assert first['modules'][0]['groups'] == [{'title': '讨论要点', 'icon': 'target', 'bullets': ['保留']}]
    assert '编造原话' not in str(report)
    assert '复核采购报价' in str(report['segments'])
    scene = report['sceneInsight']
    assert (scene['overallScore'], scene['dimensions'][0]['score']) == (100, 0)
    assert [(s['speaker'], s['turnCount']) for s in scene['speakerStats']] == [('张三', 2), ('李四', 2)]
    assert scene['speakerStats'][0]['keyPoints'] == ['合规']


def test_analysis_openapi() -> None:
    app = FastAPI()
    app.include_router(minutes_controller)
    routes = app.openapi()['paths']
    query = routes['/meeting/minutes/{meeting_id}/analysis']['get']['parameters']
    assert any(p['name'] == 'minutesId' and not p['required'] for p in query)
    body = routes['/meeting/minutes/{meeting_id}/analyze']['post']['requestBody']
    assert not body.get('required')
    assert MinutesAnalyzeRequestModel().model_dump(by_alias=True) == {
        'minutesId': None,
        'forceRegenerate': True,
        'background': False,
    }


@pytest_asyncio.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    """只复制会议相关表到内存库，后台分析仍使用独立会话。"""
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tables = MetaData()
    for model in (MtMeeting, MtMinutes, MtTranscript, MtInsight, MtQaLog, MtActionItem):
        Base.metadata.tables[model.__tablename__].to_metadata(tables)
    # 本地开发可能使用 MySQL 的 LONGTEXT，在 SQLite 测试库中映射为 TEXT。
    tables.tables['mt_minutes'].c.summary_md.type = Text()
    async with engine.begin() as conn:
        await conn.run_sync(tables.create_all)

    def detached_session(*, log_sql: bool) -> AsyncSession:
        assert not log_sql
        return sessions()

    monkeypatch.setattr(DataSourceRegistry, 'session', detached_session)
    monkeypatch.setattr(AIProviderFactory, 'load_config', AsyncMock(return_value=object()))
    monkeypatch.setattr(AIProviderFactory, 'get_llm', Mock(return_value=MockLLMProvider()))
    try:
        async with sessions() as session:
            session.add_all(
                [
                    MtMeeting(meeting_id=1, title='库存评审'),
                    MtMeeting(meeting_id=2, title='其他会议'),
                    MtTranscript(meeting_id=1, seq_no=1, speaker_label='谢工', content='目标是降低库存。', end_ms=7000),
                ]
            )
            await session.commit()
            yield session
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(('key', 'new_version'), [('analysisReport', False), ('analysis_report', True)])
async def test_edit_keeps_analysis_and_source(db: AsyncSession, key: str, new_version: bool) -> None:
    previous = {key: {'sourceVersion': 1}, '_source_meta': {'max_transcript_id': 1}}
    db.add(MtMinutes(minutes_id=12, meeting_id=1, version=1, summary_md='旧正文', structured_json=previous))
    await db.commit()
    saved = await MinutesService.update_minutes_services(
        db,
        12,
        MinutesUpdateModel(summary_md='新正文', structured_json={'topics': ['新议题']}, create_new_version=new_version),
    )
    assert saved['structuredJson'] == {**previous, 'topics': ['新议题']}
    status = await MinutesService.get_minutes_analysis_services(db, 1)
    assert status['analysisReport'] == previous[key]
    assert status['minutesId'] == saved['minutesId']
    replaced = await MinutesService.update_minutes_services(
        db, saved['minutesId'], MinutesUpdateModel(summary_md='替换正文', structured_json={'analysisReport': None})
    )
    assert replaced['structuredJson'] == {'analysisReport': None, '_source_meta': previous['_source_meta']}


@pytest.mark.asyncio
async def test_first_analysis_saves_v1_with_actions_and_reuses_cache(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = await MinutesService.get_minutes_analysis_services(db, 1)
    assert empty['needsMinutesRegenerate'] and not empty['hasAnalysis'] and empty['minutesId'] is None
    generator = AsyncMock(
        return_value={
            'summary_md': '整理盘点清单',
            'structured_json': {'topics': ['盘点']},
            'action_items': _ACTIONS,
        }
    )
    monkeypatch.setattr(MinutesGenerator, 'generate', generator)
    analyze = AsyncMock(wraps=MinutesAnalyzer.analyze)
    monkeypatch.setattr(MinutesAnalyzer, 'analyze', analyze)
    generated = await MinutesService.analyze_minutes_services(db, 1, MinutesAnalyzeRequestModel(), 'operator')
    assert generated['hasAnalysis'] and not generated['analyzing']
    assert generated['version'] == 1
    report = generated['analysisReport']
    assert report['sourceMinutesId'] == generated['minutesId']
    assert '整理盘点清单' in str(report['segments'])
    versions = await MinutesService.get_minutes_list_services(db, 1)
    assert not versions['analyzing'] and len(versions['versions']) == 1
    structured = versions['latest']['structuredJson']
    assert structured['analysisReport'] == report and structured['_source_meta']['transcript_count'] == 1
    assert len(await MeetingDao.get_actions_by_meeting(db, 1)) == 1
    cached = await MinutesService.analyze_minutes_services(db, 1, MinutesAnalyzeRequestModel(force_regenerate=False))
    assert cached == generated
    generator.assert_awaited_once()
    analyze.assert_awaited_once()


@pytest.mark.asyncio
async def test_report_failure_does_not_rollback_minutes(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MinutesAnalyzer, 'analyze', AsyncMock(side_effect=ValueError('异常结果')))
    generated = await MinutesService.generate_minutes_services(db, 1)
    assert generated['summaryMd'] and generated['actionCount']
    assert 'analysisReport' not in generated['structuredJson']
    status = await MinutesService.get_minutes_analysis_services(db, 1)
    assert status['minutesId'] == generated['minutesId'] and not status['hasAnalysis']


@pytest.mark.asyncio
async def test_reanalysis_keeps_other_fields_and_is_version_scoped(db: AsyncSession) -> None:
    source = {'_source_meta': {'max_transcript_id': 1, 'max_qa_id': 0}, 'custom': {'key': ['保留']}}
    db.add_all(
        [
            MtMinutes(
                meeting_id=1,
                minutes_id=12,
                version=1,
                summary_md='旧版本',
                structured_json={**source, 'analysis_report': {'old': 1}},
            ),
            MtMinutes(meeting_id=1, minutes_id=13, version=2, summary_md='新版本'),
            MtActionItem(meeting_id=1, minutes_id=12, task_title='核对旧批次'),
            MtActionItem(meeting_id=1, minutes_id=13, task_title='新批次打样'),
            MtTranscript(meeting_id=1, seq_no=2, speaker_label='周工', content='后来补录的发言'),
            MtQaLog(meeting_id=1, question='后来提问', full_answer='后来回答', spoken_answer='后来回答'),
        ]
    )
    await db.commit()
    request = MinutesAnalyzeRequestModel.model_validate({'minutesId': 12, 'forceRegenerate': True})
    with pytest.raises(ServiceException):
        await MinutesService.analyze_minutes_services(db, 2, request)
    with pytest.raises(ServiceException):
        await MinutesService.get_minutes_analysis_services(db, 1, 999)
    with pytest.raises(ServiceException):
        await MinutesService.analyze_minutes_services(db, 999, MinutesAnalyzeRequestModel())
    generated = await MinutesService.analyze_minutes_services(db, 1, request)
    report = generated['analysisReport']
    assert (report['sourceMinutesId'], report['sourceVersion']) == (12, 1)
    assert '核对旧批次' in str(report) and '新批次打样' not in str(report)
    assert '后来' not in str(report) and '谢工' in str(report)
    db.expire_all()
    previous = await MeetingDao.get_minutes_by_id(db, 12)
    assert previous and previous.structured_json == {**source, 'analysisReport': report}
    latest = await MinutesService.get_minutes_analysis_services(db, 1)
    assert not latest['hasAnalysis']
    assert (latest['minutesId'], latest['version']) == (13, 2)


@pytest.mark.asyncio
async def test_detached_analysis_survives_disconnect_and_merges_current_json(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.add(MtMinutes(meeting_id=1, minutes_id=12, version=1, summary_md='开始分析'))
    await db.commit()
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_analyze(detached: AsyncSession, *args: Any, **kwargs: Any) -> dict[str, Any]:
        assert detached is not db
        started.set()
        await release.wait()
        return {'sourceMinutesId': 12}

    analyze = AsyncMock(side_effect=slow_analyze)
    monkeypatch.setattr(MinutesAnalyzer, 'analyze', analyze)
    request = asyncio.create_task(MinutesService.analyze_minutes_services(db, 1, MinutesAnalyzeRequestModel()))
    async with asyncio.timeout(5):
        await started.wait()
        running = MinutesService._running_analysis_tasks[1]
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert (await MinutesService.get_minutes_list_services(db, 1))['analyzing']
        await MinutesService.update_minutes_services(
            db, 12, MinutesUpdateModel(summary_md='编辑中', structured_json={'topics': ['修改']})
        )
        release.set()
        completed = await running
    assert completed['hasAnalysis'] and not MinutesService.is_analyzing(1)
    db.expire_all()
    saved = await MeetingDao.get_minutes_by_id(db, 12)
    assert saved and saved.summary_md == '编辑中'
    assert saved.structured_json == {'topics': ['修改'], 'analysisReport': completed['analysisReport']}
    analyze.assert_awaited_once()


@pytest.mark.asyncio
async def test_concurrent_requests_share_only_the_same_version(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.add_all(
        [
            MtMinutes(meeting_id=1, minutes_id=12, version=1, summary_md='第一版'),
            MtMinutes(meeting_id=1, minutes_id=13, version=2, summary_md='第二版'),
        ]
    )
    await db.commit()
    analyze = AsyncMock(wraps=MinutesAnalyzer.analyze)
    monkeypatch.setattr(MinutesAnalyzer, 'analyze', analyze)

    async def request(minutes_id: int) -> dict[str, Any]:
        async with DataSourceRegistry.session(log_sql=False) as session:
            return await MinutesService.analyze_minutes_services(
                session, 1, MinutesAnalyzeRequestModel(minutes_id=minutes_id)
            )

    first, second, repeated = await asyncio.gather(request(12), request(13), request(12))
    assert first == repeated
    assert [s['analysisReport']['sourceMinutesId'] for s in (first, second)] == [12, 13]
    assert analyze.await_count == len({12, 13})
    assert not MinutesService.is_analyzing(1)
    assert (1, 12) not in MinutesService._analysis_by_version


@pytest.mark.asyncio
async def test_background_analyze_returns_immediately_and_persists(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.add(MtMinutes(meeting_id=1, minutes_id=12, version=1, summary_md='异步分析测试'))
    await db.commit()
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_analyze(detached: AsyncSession, *args: Any, **kwargs: Any) -> dict[str, Any]:
        started.set()
        await release.wait()
        return {'sourceMinutesId': 12, 'hero': {'title': '异步完成'}}

    monkeypatch.setattr(MinutesAnalyzer, 'analyze', AsyncMock(side_effect=slow_analyze))
    immediate = await MinutesService.analyze_minutes_services(
        db, 1, MinutesAnalyzeRequestModel(minutes_id=12, force_regenerate=True, background=True)
    )
    assert immediate['analyzing'] is True
    assert immediate['hasAnalysis'] is False
    running = MinutesService._running_analysis_tasks[1]
    async with asyncio.timeout(5):
        await started.wait()
        release.set()
        completed = await running
    assert completed['hasAnalysis'] is True
    assert completed['analysisReport']['hero']['title'] == '异步完成'
    assert not MinutesService.is_analyzing(1)
