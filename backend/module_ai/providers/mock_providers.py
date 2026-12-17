"""
高质量本地演示 AI 引擎（MockASRProvider / MockLLMProvider / MockTTSProvider）。

在未配置云端 API Key（或显式切换为 `mock` 模式）时，完整支持：
1. 慢思考脑规则冲突检测（预算超支、上线缺少压测合规、逻辑/排期冲突）与滚动摘要；
2. 前台快对话脑流式逐字输出、上下文感知与被打断后的自然衔接，随时响应 `CancelledError`；
3. 按中文句末标点切分的流式 TTS（`browser_tts` 格式 + 逼真口型包络 + 精确字符偏移）；
4. 基于真实逐字稿、采纳观点与问答记录的会后结构化纪要与行动项生成。
"""

import asyncio
import math
import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

from module_ai.providers.base import (
    BaseASRProvider,
    BaseLLMProvider,
    BaseTTSProvider,
    TranscriptChunk,
    TTSChunk,
)
from utils.time_util import TimezoneUtil

_SENTENCE_SPLIT_RE = re.compile(r'([。！？；\n!?])')
_WAN_NUMBER_RE = re.compile(r'(\d+(?:\.\d+)?)\s*万')
_DATE_RE = re.compile(r'(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?|\d{1,2}月\d{1,2}[日号])')


def _extract_section(prompt: str, header: str, next_headers: list[str]) -> str:
    """从结构化 Prompt 中提取指定标题块下的文本内容。"""
    marker = f'【{header}】'
    start = prompt.find(marker)
    if start == -1:
        return ''
    content_start = start + len(marker)
    end = len(prompt)
    for nh in next_headers:
        idx = prompt.find(f'【{nh}】', content_start)
        if idx != -1 and idx < end:
            end = idx
    tail_idx = prompt.find('请严格按以下', content_start)
    if tail_idx != -1 and tail_idx < end:
        end = tail_idx
    tail_fast = prompt.find('请直接给出', content_start)
    if tail_fast != -1 and tail_fast < end:
        end = tail_fast
    return prompt[content_start:end].strip()


def _parse_transcript_lines(raw_transcripts: str) -> list[tuple[str, str]]:
    """将逐字稿文本解析为 `(speaker, content)` 列表。"""
    items: list[tuple[str, str]] = []
    for line in (raw_transcripts or '').splitlines():
        s = line.strip()
        if not s or s in {'暂无', '无', '(暂无发言)'}:
            continue
        # 支持 "[00:12] 张三: 内容" 或 "张三：内容"
        s = re.sub(r'^\[[^\]]+\]\s*', '', s)
        m = re.match(r'^([^:：]{1,20})[:：]\s*(.+)$', s)
        if m:
            items.append((m.group(1).strip(), m.group(2).strip()))
        else:
            items.append(('参会人', s))
    return items


def _estimate_duration_ms(text: str) -> int:
    clean_len = max(1, len(text.strip()))
    return max(600, int(clean_len * 220))


def _build_lip_sync_levels(text: str, duration_ms: int) -> list[float]:
    steps = max(5, min(32, duration_ms // 140))
    seed = sum(ord(ch) for ch in text[:16]) % 9
    levels: list[float] = []
    for i in range(steps):
        if i == steps - 1:
            levels.append(0.1)
        else:
            val = 0.5 + 0.38 * math.sin((i + seed) * 1.1) * math.cos(i * 0.42)
            levels.append(round(max(0.12, min(0.95, val)), 2))
    return levels


class MockASRProvider(BaseASRProvider):
    """本地演示用 ASR 占位实现：安全消费音频帧，演示场景配合 `SIMULATE_SPEECH` 注入发言。"""

    async def stream_transcribe(
        self,
        audio_queue: asyncio.Queue[bytes | None],
        sample_rate: int = 16000,
    ) -> AsyncIterator[TranscriptChunk]:
        try:
            while True:
                frame = await audio_queue.get()
                if frame is None:
                    break
        except asyncio.CancelledError:
            raise
        if False:  # pragma: no cover - 保持异步生成器类型
            yield TranscriptChunk()


class MockLLMProvider(BaseLLMProvider):
    """本地智能演示大模型：无需云端 Key 即可完整驱动慢脑挑错、快脑流式对话与会后纪要。"""

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        # 短暂异步让出事件循环，模拟推理耗时并支持及时取消
        await asyncio.sleep(0.12)
        if (
            '会议纪要专家' in system_prompt
            or '全程会议逐字稿' in user_prompt
            or '"action_items"' in user_prompt
        ):
            return self._generate_minutes_json(user_prompt)
        return self._inspect_slow_brain_json(user_prompt)

    async def chat_stream(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
    ) -> AsyncIterator[str]:
        reply = self._build_fast_brain_reply(user_prompt)
        chunk_size = 5
        for idx in range(0, len(reply), chunk_size):
            piece = reply[idx : idx + chunk_size]
            yield piece
            await asyncio.sleep(0.04)

    # ------------------------------------------------------------------
    # 1. 慢思考脑巡检（滚动摘要 + 规则冲突 / 风险检测）
    # ------------------------------------------------------------------

    def _inspect_slow_brain_json(self, user_prompt: str) -> dict[str, Any]:
        meeting_title = _extract_section(user_prompt, '会议主题', ['会前预设规则与红线（重要对照依据）'])
        context_rules = _extract_section(
            user_prompt,
            '会前预设规则与红线（重要对照依据）',
            ['此前滚动摘要'],
        )
        prev_summary = _extract_section(user_prompt, '此前滚动摘要', ['已提醒过的历史观点（避免重复提醒同一件事）'])
        existing_insights = _extract_section(
            user_prompt,
            '已提醒过的历史观点（避免重复提醒同一件事）',
            ['最新一段会议发言'],
        )
        recent_raw = _extract_section(user_prompt, '最新一段会议发言', [])
        turns = _parse_transcript_lines(recent_raw)
        joined_text = '\n'.join(content for _, content in turns)

        insights: list[dict[str, Any]] = []

        # 规则 1：预算超支检测
        budget_insight = self._detect_budget_overrun(context_rules, turns, existing_insights)
        if budget_insight:
            insights.append(budget_insight)

        # 规则 2：排期 / 上线缺少测试与合规审批检测
        risk_insight = self._detect_missing_compliance_risk(context_rules, turns, existing_insights)
        if risk_insight:
            insights.append(risk_insight)

        # 规则 3：逻辑 / 前后矛盾检测（仅弹窗举手，severity=7）
        conflict_insight = self._detect_logic_conflict(turns, existing_insights)
        if conflict_insight:
            insights.append(conflict_insight)

        # 生成精炼滚动摘要（<=300字）
        rolling_summary = self._build_rolling_summary(
            meeting_title=meeting_title,
            prev_summary=prev_summary,
            turns=turns,
            insights=insights,
            joined_text=joined_text,
        )

        return {
            'rolling_summary': rolling_summary[:300],
            'insights': insights,
        }

    @staticmethod
    def _detect_budget_overrun(
        context_rules: str,
        turns: list[tuple[str, str]],
        existing_insights: str,
    ) -> dict[str, Any] | None:
        if '预算超出预设红线' in existing_insights or 'rule_violation' in existing_insights and '预算' in existing_insights:
            return None

        rule_caps = [float(m.group(1)) for m in _WAN_NUMBER_RE.finditer(context_rules or '')]
        budget_cap = min(rule_caps) if rule_caps else (10.0 if '预算' in (context_rules or '') else None)

        trigger_quote = ''
        spoken_amount: float | None = None
        for speaker, content in reversed(turns):
            if any(k in content for k in ('预算', '采购', '费用', '花费', '拨款', '批', '报价', '万')):
                nums = [float(m.group(1)) for m in _WAN_NUMBER_RE.finditer(content)]
                if budget_cap is not None and nums:
                    max_num = max(nums)
                    if max_num > budget_cap:
                        spoken_amount = max_num
                        trigger_quote = f'{speaker}：{content}'[:80]
                        break
                if any(k in content for k in ('超预算', '超出预算', '预算超了', '追加预算')):
                    spoken_amount = max(nums) if nums else None
                    trigger_quote = f'{speaker}：{content}'[:80]
                    break

        if not trigger_quote:
            return None

        if budget_cap is not None and spoken_amount is not None:
            cap_str = f'{int(budget_cap)}' if budget_cap.is_integer() else f'{budget_cap:g}'
            amt_str = f'{int(spoken_amount)}' if spoken_amount.is_integer() else f'{spoken_amount:g}'
            diff = spoken_amount - budget_cap
            diff_str = f'{int(diff)}' if diff.is_integer() else f'{diff:g}'
            spoken_script = (
                f'不好意思打断一下，刚才提到的{amt_str}万预算比会前定的{cap_str}万红线超了{diff_str}万，要不要再确认一下？'
            )
            content_desc = (
                f'会前预设规则明确要求总预算控制在 {cap_str} 万元以内，但最新讨论中提出投入 {amt_str} 万元，'
                f'已超出预算红线 {diff_str} 万元。建议核对采购清单或补充财务/管理层超额审批流程。'
            )
        else:
            spoken_script = '不好意思打断一下，刚才提到的预算方案似乎超出了会前红线，要不要一起核对一下？'
            content_desc = '最新发言中的费用安排与会前预设预算红线存在冲突，建议重新核对预算上限并确认审批依据。'

        return {
            'category': 'rule_violation',
            'severity': 9,
            'title': '预算超出预设红线',
            'content': content_desc[:150],
            'spoken_script': spoken_script[:55],
            'trigger_quote': trigger_quote[:80],
        }

    @staticmethod
    def _detect_missing_compliance_risk(
        context_rules: str,
        turns: list[tuple[str, str]],
        existing_insights: str,
    ) -> dict[str, Any] | None:
        if '上线前缺少安全合规与压测预留' in existing_insights or (
            'missing_risk' in existing_insights and '压测' in existing_insights
        ):
            return None

        risk_keywords = (
            '跳过压测',
            '省掉压测',
            '不做压测',
            '取消压测',
            '直接上线',
            '压缩测试',
            '跳过测试',
            '不走审批',
            '跳过审批',
            '先上线再补',
            '5月15日',
            '5月15号',
        )
        trigger_quote = ''
        matched_kw = ''
        for speaker, content in reversed(turns):
            for kw in risk_keywords:
                if kw in content:
                    # 仅当 5月15日 与上线/发布/赶进度/压缩相关时触发，避免正常宣读规则误报
                    if kw in ('5月15日', '5月15号') and not any(
                        w in content for w in ('上线', '发布', '压缩', '直接', '跳过', '取消', '赶')
                    ):
                        continue
                    matched_kw = kw
                    trigger_quote = f'{speaker}：{content}'[:80]
                    break
            if trigger_quote:
                break

        if not trigger_quote:
            return None

        rule_hint = '至少 5 天安全合规与压测验收' if '5' in (context_rules or '') else '必要的安全合规审批与压测窗口'
        return {
            'category': 'missing_risk',
            'severity': 8,
            'title': '上线前缺少安全合规与压测预留',
            'content': (
                f'讨论中提到“{matched_kw}”相关排期安排，但未按会前要求预留{rule_hint}，'
                '直接上线存在较高稳定性与合规风险，建议锁定提测截止日并同步安全法务排期。'
            )[:150],
            'spoken_script': '提醒大家一下，刚才的上线排期好像没留出安全压测和合规审批时间，要不要把测试窗口加上？',
            'trigger_quote': trigger_quote[:80],
        }

    @staticmethod
    def _detect_logic_conflict(
        turns: list[tuple[str, str]],
        existing_insights: str,
    ) -> dict[str, Any] | None:
        if '方案存在前后矛盾或排期冲突' in existing_insights or 'logic_conflict' in existing_insights:
            return None

        conflict_keywords = ('改主意', '先不做', '时间冲突', '提前到明天', '推翻', '互相矛盾', '来不及', '人手不够')
        trigger_quote = ''
        matched_kw = ''
        for speaker, content in reversed(turns):
            for kw in conflict_keywords:
                if kw in content:
                    matched_kw = kw
                    trigger_quote = f'{speaker}：{content}'[:80]
                    break
            if trigger_quote:
                break

        if not trigger_quote:
            return None

        return {
            'category': 'logic_conflict',
            'severity': 7,
            'title': '方案存在前后矛盾或排期冲突',
            'content': (
                f'最新发言出现“{matched_kw}”表述，与会议前序议定方向或排期可能冲突，'
                '建议主持人当场对齐最终范围、优先级及资源负责人。'
            )[:150],
            'spoken_script': '提醒一下，刚才提到的调整和前面的方案好像有点冲突，大家方便再对齐一下口径吗？',
            'trigger_quote': trigger_quote[:80],
        }

    @staticmethod
    def _build_rolling_summary(
        *,
        meeting_title: str,
        prev_summary: str,
        turns: list[tuple[str, str]],
        insights: list[dict[str, Any]],
        joined_text: str,
    ) -> str:
        speakers = list(dict.fromkeys(spk for spk, _ in turns if spk))
        topics: list[str] = []
        if any(k in joined_text for k in ('预算', '采购', '费用', '万')):
            topics.append('项目预算与采购费用分配')
        if any(k in joined_text for k in ('上线', '排期', '压测', '测试', '发布', '5月')):
            topics.append('研发上线排期与压测合规')
        if any(k in joined_text for k in ('飞书', '纪要', '待办', '同步')):
            topics.append('会后飞书文档与待办联动')
        if not topics:
            topics.append(meeting_title or '核心业务方案评审')

        latest_points = '；'.join(f'{spk}提出“{txt[:26]}”' for spk, txt in turns[-3:]) if turns else '等待更多发言输入'
        pending = '、'.join(item['title'] for item in insights) if insights else '暂无新增高危分歧'
        speaker_str = '、'.join(speakers[:5]) if speakers else '参会团队'

        summary = (
            f'【当前议题】{"、".join(topics)}（主要发言：{speaker_str}）。'
            f'【讨论进展】{latest_points}。'
            f'【待确认项】{pending}。'
        )
        if not turns and prev_summary and prev_summary not in {'暂无', '无'}:
            return prev_summary[:300]
        return summary[:300]

    # ------------------------------------------------------------------
    # 2. 前台快对话脑（流式口语回复 + 被打断自然承接）
    # ------------------------------------------------------------------

    def _build_fast_brain_reply(self, user_prompt: str) -> str:
        context_rules = _extract_section(user_prompt, '会前预设规则', ['当前会议滚动摘要'])
        rolling_summary = _extract_section(user_prompt, '当前会议滚动摘要', ['最近几分钟会议原话'])
        recent_raw = _extract_section(user_prompt, '最近几分钟会议原话', ['近期与小美的对话记录（已按实际播报位置截断）'])
        qa_history = _extract_section(user_prompt, '近期与小美的对话记录（已按实际播报位置截断）', [])
        question_match = re.search(r'【参会人当前提问[^】]*】\s*([\s\S]*?)(?:\n\n请直接给出|$)', user_prompt)
        question = question_match.group(1).strip() if question_match else ''

        turns = _parse_transcript_lines(recent_raw)
        all_context = f'{context_rules}\n{rolling_summary}\n{recent_raw}'

        was_interrupted = '[小美说到此处被参会人打断' in qa_history
        prefix = '好的，我停下来听您说，针对您刚提到的这一点，' if was_interrupted else ''

        if not question:
            return '我在呢，请问有什么可以帮您？'

        # 预算相关提问
        if any(k in question for k in ('预算', '费用', '超支', '超了', '多少钱', '成本', '红线', '采购')):
            rule_nums = [m.group(1) for m in _WAN_NUMBER_RE.finditer(context_rules)]
            turn_nums = [m.group(1) for m in _WAN_NUMBER_RE.finditer(recent_raw)]
            if rule_nums and turn_nums:
                cap = rule_nums[0]
                proposed = turn_nums[-1]
                try:
                    diff = float(proposed) - float(cap)
                    if diff > 0:
                        diff_s = f'{int(diff)}' if diff.is_integer() else f'{diff:g}'
                        return (
                            f'{prefix}根据会前规则，本次总预算上限是{cap}万元，但刚才讨论里提到的方案是{proposed}万元，'
                            f'超出了{diff_s}万元。建议要么削减非核心采购项控制在{cap}万以内，要么补充财务和法务审批后再拍板。'
                        )
                except ValueError:
                    pass
                return (
                    f'{prefix}会前定的预算红线是{cap}万元，刚才讨论提到的数字是{proposed}万元，'
                    '目前还在可控范围内，不过采购前记得走完财务和法务双审批。'
                )
            return (
                f'{prefix}根据现有记录，会前明确要求严控总预算并走财务法务审批，'
                '刚才讨论里的具体拆分明细还可以再补充确认一下。'
            )

        # 总结类提问
        if any(k in question for k in ('总结', '梳理', '刚才', '回顾', '聊了什么', '讲了啥', '结论')):
            if turns:
                highlights = '，'.join(f'{spk}提到{txt[:22]}' for spk, txt in turns[-3:])
                return (
                    f'{prefix}帮大家快速梳理一下刚才的讨论重点：{highlights}。'
                    '目前最需要拍板的是预算红线控制和上线前压测合规窗口，建议逐项明确负责人和截止日期。'
                )
            if rolling_summary and rolling_summary not in {'暂无', '无'}:
                clean_sum = re.sub(r'[【】\[\]\*#]', '', rolling_summary)
                return f'{prefix}目前会议进展是这样的：{clean_sum}'
            return f'{prefix}会议刚刚开始，暂时还没有足够的讨论记录，大家继续聊，我随时帮您记着。'

        # 风险 / 排期 / 合规类提问
        if any(k in question for k in ('风险', '压测', '合规', '排期', '上线', '隐患', '漏掉', '审批', '冲突')):
            risks: list[str] = []
            if any(k in all_context for k in ('15万', '超预算', '12万', '超支')):
                risks.append('第一，预算数字已经高出会前红线，需要压缩成本或走超额审批')
            if any(k in all_context for k in ('跳过压测', '直接上线', '压缩测试', '5月15')):
                risks.append('第二，上线前必须保留安全合规和压测窗口，直接上线风险较高')
            if '法务' in context_rules or '财务' in context_rules:
                risks.append('第三，硬件采购环节要提前发起财务和法务双审批，避免卡在临上线前')
            if not risks:
                risks.append('目前没有发现明显硬伤，但建议把关键里程碑的验收标准和责任人同步明确下来')
            return f'{prefix}结合会前红线和刚才的讨论，我梳理出几个重点风险：{"；".join(risks)}。'

        # 通用问答
        if turns:
            last_spk, last_txt = turns[-1]
            return (
                f'{prefix}结合刚才{last_spk}提到的“{last_txt[:24]}”以及会前规则来看，'
                '建议先把预算上限、安全压测时间和审批负责人敲定下来，散会后我也会把结论整理进纪要并同步到飞书。'
            )
        return (
            f'{prefix}收到您的问题了。目前会议里暂时还没讨论到这部分细节，'
            '大家明确结论后我会实时记录下来，散会后一并生成待办发到飞书群。'
        )

    # ------------------------------------------------------------------
    # 3. 会后结构化纪要与行动项生成
    # ------------------------------------------------------------------

    def _generate_minutes_json(self, user_prompt: str) -> dict[str, Any]:
        title_m = re.search(r'- 会议主题：(.+)', user_prompt)
        host_m = re.search(r'- 主持人：(.+)', user_prompt)
        start_m = re.search(r'- 开始时间：(.+)', user_prompt)
        end_m = re.search(r'- 结束时间：(.+)', user_prompt)

        meeting_title = title_m.group(1).strip() if title_m else '智能会议纪要'
        host_name = host_m.group(1).strip() if host_m else '主持人'
        start_time = start_m.group(1).strip() if start_m else '-'
        end_time = end_m.group(1).strip() if end_m else '-'

        insights_raw = _extract_section(user_prompt, '会中已采纳/重要观点提醒', ['会中与小美的问答记录'])
        qa_raw = _extract_section(user_prompt, '会中与小美的问答记录', ['全程会议逐字稿'])
        transcripts_raw = _extract_section(user_prompt, '全程会议逐字稿', [])

        turns = _parse_transcript_lines(transcripts_raw)
        participants = list(dict.fromkeys(spk for spk, _ in turns if spk and spk != '参会人'))
        if host_name and host_name not in {'', '-', '主持人'} and host_name not in participants:
            participants.insert(0, host_name)
        if not participants:
            participants = ['张三', '李四', '王五']

        joined_all = f'{transcripts_raw}\n{insights_raw}\n{qa_raw}'

        # 提取议题
        topics: list[str] = []
        if any(k in joined_all for k in ('预算', '采购', '费用', '万')):
            topics.append('Q2 采购预算评估与成本控制红线对齐')
        if any(k in joined_all for k in ('上线', '排期', '压测', '测试', '发布')):
            topics.append('产品上线排期、安全合规与压测验收计划')
        if any(k in joined_all for k in ('硬件', '全向麦', '数字人', '一体机', '方案')):
            topics.append('核心产品技术方案与交付节奏评审')
        if not topics:
            topics = [f'{meeting_title} 核心方案评审', '里程碑节点与职责分工确认']

        # 提取核心结论
        decisions: list[str] = []
        if any(k in joined_all for k in ('预算', '10万', '10 万', '红线')):
            decisions.append('严格遵循会前预算红线，超支部分需重新评估采购方案或走管理层专项审批。')
        if any(k in joined_all for k in ('压测', '合规', '测试', '上线')):
            decisions.append('上线前必须完整预留安全合规审批与性能压测窗口，严禁带病上线。')
        if turns:
            decisions.append(f'由 {", ".join(participants[:3])} 牵头按议定时间节点推进各模块交付并定期同步进展。')
        else:
            decisions.append('明确本次会议各议题的责任人与里程碑节点，会后通过飞书任务闭环跟踪。')

        # 提取风险提示与待定分歧（优先纳入真实已采纳观点）
        open_questions: list[str] = []
        for line in insights_raw.splitlines():
            clean_line = line.strip().lstrip('-•* ')
            if clean_line and clean_line not in {'暂无', '无', '(无)'}:
                open_questions.append(clean_line[:120])
        if not open_questions:
            if any(k in joined_all for k in ('15万', '超预算')):
                open_questions.append('预算超支预警：讨论方案金额高于预设预算红线，需财务二次复核。')
            if any(k in joined_all for k in ('跳过压测', '直接上线', '5月15')):
                open_questions.append('上线合规风险：需补充 5 天压测与安全法务验收排期。')
        if not open_questions:
            open_questions.append('部分细化排期与外部依赖交付时间待会后二次确认。')

        # 构造 4 条结构化待办（按北京日期计算截止日）
        today = TimezoneUtil.to_business_time(TimezoneUtil.utc_now(), 'Asia/Shanghai').date()
        d1 = (today + timedelta(days=2)).isoformat()
        d2 = (today + timedelta(days=5)).isoformat()
        d3 = (today + timedelta(days=7)).isoformat()
        d4 = (today + timedelta(days=10)).isoformat()

        p0 = participants[0]
        p1 = participants[1] if len(participants) > 1 else p0
        p2 = participants[2] if len(participants) > 2 else p1

        action_items: list[dict[str, Any]] = [
            {
                'task_title': '复核项目预算明细并提交财务法务双审批',
                'task_detail': '对照会前预算红线逐项核对硬件及研发费用，确保总预算可控并完成审批签核。',
                'assignee_name': p0,
                'priority': '1',
                'due_date': d1,
            },
            {
                'task_title': '补齐上线前 5 天安全合规与性能压测排期',
                'task_detail': '输出完整提测计划、压测指标及安全合规格检查清单，锁定上线前验收节点。',
                'assignee_name': p1,
                'priority': '1',
                'due_date': d2,
            },
            {
                'task_title': '整理会议遗留分歧并完成干系人对齐确认',
                'task_detail': '针对会上待确认的风险点与范围变更形成书面确认结论，同步至项目群。',
                'assignee_name': p2,
                'priority': '2',
                'due_date': d3,
            },
            {
                'task_title': '将本版会议纪要及行动项同步飞书持续追踪',
                'task_detail': '在飞书云文档留档纪要并在飞书任务中跟进各负责人按期闭环。',
                'assignee_name': p0,
                'priority': '3',
                'due_date': d4,
            },
        ]

        priority_label = {'1': '高', '2': '中', '3': '低'}
        action_rows = '\n'.join(
            f'| {idx} | {item["task_title"]} | {item["assignee_name"]} | {item["due_date"] or "待定"} | {priority_label.get(item["priority"], "中")} |'
            for idx, item in enumerate(action_items, start=1)
        )

        # 讨论要点（结合真实逐字稿）
        discussion_lines: list[str] = []
        if turns:
            for spk, txt in turns[:10]:
                discussion_lines.append(f'- **{spk}**：{txt}')
        else:
            for topic in topics:
                discussion_lines.append(f'- 围绕「{topic}」进行了充分讨论并明确了推进方向。')

        qa_section = ''
        qa_lines = [ln.strip() for ln in qa_raw.splitlines() if ln.strip() and ln.strip() not in {'暂无', '无', '(无)'}]
        if qa_lines:
            qa_bullets = '\n'.join(f'- {ln.lstrip("-•* ")}' for ln in qa_lines[:6])
            qa_section = f'\n\n## 五、小美同学会中问答摘录\n{qa_bullets}'

        summary_md = (
            f'# {meeting_title}\n\n'
            f'> **主持人**：{host_name} ｜ **参会人**：{"、".join(participants)} ｜ '
            f'**时间**：{start_time} ~ {end_time}\n\n'
            f'## 一、核心结论\n'
            + '\n'.join(f'{i}. {d}' for i, d in enumerate(decisions, start=1))
            + '\n\n## 二、议题讨论要点\n'
            + '\n'.join(discussion_lines)
            + '\n\n## 三、风险提示与待定分歧\n'
            + '\n'.join(f'- {q}' for q in open_questions)
            + '\n\n## 四、行动项清单（Action Items）\n'
            '| 序号 | 待办事项 | 负责人 | 截止日期 | 优先级 |\n'
            '| :--- | :--- | :--- | :--- | :--- |\n'
            f'{action_rows}'
            f'{qa_section}\n'
        )

        return {
            'summary_md': summary_md,
            'structured_json': {
                'topics': topics,
                'decisions': decisions,
                'open_questions': open_questions,
                'participants': participants,
            },
            'action_items': action_items,
        }


class MockTTSProvider(BaseTTSProvider):
    """本地演示用流式 TTS：按句切分并输出 `browser_tts` 切片与平滑口型包络。"""

    async def synthesize_stream(
        self,
        text_stream: AsyncIterator[str],
        turn_id: str,
    ) -> AsyncIterator[TTSChunk]:
        buffer = ''
        char_cursor = 0
        seq = 0

        async for delta in text_stream:
            if not delta:
                continue
            buffer += delta
            while True:
                match = _SENTENCE_SPLIT_RE.search(buffer)
                if not match:
                    break
                end_pos = match.end()
                sentence = buffer[:end_pos]
                buffer = buffer[end_pos:]
                start_offset = char_cursor
                char_cursor += len(sentence)
                clean = sentence.strip()
                if not clean:
                    continue
                seq += 1
                duration_ms = _estimate_duration_ms(clean)
                yield TTSChunk(
                    turn_id=turn_id,
                    seq=seq,
                    text=clean,
                    audio_base64='',
                    audio_format='browser_tts',
                    duration_ms=duration_ms,
                    lip_sync_levels=_build_lip_sync_levels(clean, duration_ms),
                    char_start=start_offset,
                    char_end=char_cursor,
                    is_end=False,
                )

        tail = buffer.strip()
        if tail:
            start_offset = char_cursor
            char_cursor += len(buffer)
            seq += 1
            duration_ms = _estimate_duration_ms(tail)
            yield TTSChunk(
                turn_id=turn_id,
                seq=seq,
                text=tail,
                audio_base64='',
                audio_format='browser_tts',
                duration_ms=duration_ms,
                lip_sync_levels=_build_lip_sync_levels(tail, duration_ms),
                char_start=start_offset,
                char_end=char_cursor,
                is_end=True,
            )
        else:
            seq += 1
            yield TTSChunk(
                turn_id=turn_id,
                seq=seq,
                text='',
                audio_base64='',
                audio_format='browser_tts',
                duration_ms=0,
                lip_sync_levels=[],
                char_start=char_cursor,
                char_end=char_cursor,
                is_end=True,
            )
