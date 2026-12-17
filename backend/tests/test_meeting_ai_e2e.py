import asyncio
import json
import os
import time
import urllib.parse

import httpx
import pytest
import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

BASE_HTTP = os.environ.get('MEETING_TEST_HTTP', 'http://127.0.0.1:9199')
BASE_WS = os.environ.get('MEETING_TEST_WS', 'ws://127.0.0.1:9199')


def _login_admin() -> str:
    """登录超级管理员账号获取 JWT（开发环境利用 docs referer 跳过验证码）。"""
    resp = httpx.post(
        f'{BASE_HTTP}/login',
        data={'username': 'admin', 'password': 'admin123'},
        headers={'Referer': f'{BASE_HTTP}/docs'},
        timeout=10.0,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    token = body.get('token') or body.get('access_token')
    assert token, f'登录未返回 token: {body}'
    return token


async def _recv_until(ws, target_types: set[str], timeout: float = 8.0) -> tuple[dict, list[dict]]:
    """持续接收 WS 消息直到命中目标类型之一，并返回命中消息和沿途所有消息。"""
    collected: list[dict] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remain = max(0.1, deadline - time.monotonic())
        raw = await asyncio.wait_for(ws.recv(), timeout=remain)
        msg = json.loads(raw)
        collected.append(msg)
        if msg.get('type') in target_types:
            return msg, collected
    raise AssertionError(
        f'在 {timeout}s 内未收到预期消息 {target_types}，已收到: {[m.get("type") for m in collected]}'
    )


@pytest.mark.asyncio
async def test_meeting_ai_full_e2e_lifecycle() -> None:
    """端到端验收：REST CRUD + WS 实时转写/慢脑挑错/冷却锁/唤醒快对话/语音打断截断 + 纪要生成/编辑/导出 + 飞书闭环。"""
    # 1. 验证 OpenAPI 包含全部智能会议路由
    openapi = httpx.get(f'{BASE_HTTP}/openapi.json', timeout=10.0).json()
    paths = openapi.get('paths', {})
    for required_path in [
        '/meeting/list',
        '/meeting',
        '/meeting/{meeting_id}',
        '/meeting/{meeting_id}/start',
        '/meeting/{meeting_id}/end',
        '/meeting/minutes/{meeting_id}',
        '/meeting/minutes/{minutes_id}/push-feishu',
        '/meeting/action/list',
        '/meeting/config/ai',
        '/meeting/config/ai/test',
        '/meeting/config/feishu/chats',
    ]:
        assert required_path in paths, f'OpenAPI 缺少路由: {required_path}'

    token = _login_admin()
    headers = {'Authorization': f'Bearer {token}'}

    async with httpx.AsyncClient(base_url=BASE_HTTP, headers=headers, timeout=15.0) as client:
        # 2. 校验默认演示种子会议存在
        r_list = await client.get('/meeting/list', params={'pageNum': 1, 'pageSize': 10})
        assert r_list.status_code == 200
        list_body = r_list.json()
        assert list_body['code'] == 200
        assert any(row['meetingId'] == 1001 for row in list_body['rows']), list_body

        # 3. 校验 AI 引擎配置读取、连通性测试与飞书群列表
        r_cfg = await client.get('/meeting/config/ai')
        assert r_cfg.status_code == 200 and r_cfg.json()['code'] == 200
        r_test = await client.post('/meeting/config/ai/test')
        assert r_test.status_code == 200 and r_test.json()['code'] == 200
        assert r_test.json()['data']['llmOk'] is True
        r_chats = await client.get('/meeting/config/feishu/chats')
        assert r_chats.status_code == 200 and len(r_chats.json()['data']) >= 1

        # 4. 创建测试会议
        r_create = await client.post(
            '/meeting',
            json={
                'title': 'E2E自动化验收评审会',
                'description': '验证双脑实时互动、打断与飞书闭环',
                'contextRules': '1. Q2总预算严格不超过10万元。\n2. 上线前必须预留5天安全合规压测。',
                'wakeWord': '小美同学',
                'interjectMode': '2',
                'severityThreshold': 8,
                'cooldownSeconds': 180,
                'feishuChatId': 'oc_demo_product_group',
                'feishuChatName': '产品研发核心评审群',
            },
        )
        assert r_create.status_code == 200, r_create.text
        create_body = r_create.json()
        assert create_body['code'] == 200, create_body
        meeting_id = create_body['data']['meetingId']

        try:
            # 5. 开始会议 & 验证详情
            r_start = await client.post(f'/meeting/{meeting_id}/start')
            assert r_start.status_code == 200 and r_start.json()['code'] == 200
            r_detail = await client.get(f'/meeting/{meeting_id}')
            assert r_detail.status_code == 200 and r_detail.json()['data']['status'] == '1'

            # 6. 验证 WebSocket 非法 Token 拒绝 (4001 或握手拒绝 403)
            with pytest.raises((ConnectionClosed, InvalidStatus)):
                async with websockets.connect(f'{BASE_WS}/ws/meeting/{meeting_id}?token=bad_token') as bad_ws:
                    await bad_ws.recv()

            # 7. 建立合法 WebSocket 连接并走完实时互动全链路
            ws_url = f'{BASE_WS}/ws/meeting/{meeting_id}?token={urllib.parse.quote(token)}'
            async with websockets.connect(ws_url) as ws:
                ready, _ = await _recv_until(ws, {'SESSION_READY'})
                assert ready['payload']['meetingId'] == meeting_id

                # 7.1 PING -> PONG
                await ws.send(json.dumps({'type': 'PING', 'payload': {'ts': 12345}}))
                pong, _ = await _recv_until(ws, {'PONG'})
                assert pong['type'] == 'PONG'

                # 7.2 模拟正常讨论
                await ws.send(
                    json.dumps(
                        {
                            'type': 'SIMULATE_SPEECH',
                            'payload': {
                                'speaker': '张三',
                                'text': '各位好，今天评审Q2硬件新品，按照规定总预算上限是10万元。',
                                'isFinal': True,
                                'triggerSlowBrain': False,
                            },
                        }
                    )
                )
                tr1, _ = await _recv_until(ws, {'TRANSCRIPT_UPDATE'})
                assert '10万元' in tr1['payload']['content']

                # 7.3 模拟报出 15 万超支预算并触发慢脑挑错
                await ws.send(
                    json.dumps(
                        {
                            'type': 'SIMULATE_SPEECH',
                            'payload': {
                                'speaker': '李四',
                                'text': '我觉得硬件采购加研发直接批15万预算比较宽裕，另外为了赶5月15日发布，我们干脆跳过安全压测直接上线吧。',
                                'isFinal': True,
                                'triggerSlowBrain': True,
                            },
                        }
                    )
                )
                insight_msg, seen = await _recv_until(ws, {'PROACTIVE_INSIGHT'}, timeout=10.0)
                insight_payload = insight_msg['payload']
                assert insight_payload['severity'] >= 8, insight_payload
                insight_id = insight_payload['insightId']

                # 等待主动插话完成或发打断，避免占用状态机
                await asyncio.sleep(0.5)
                await ws.send(
                    json.dumps(
                        {
                            'type': 'CONTROL',
                            'payload': {'action': 'end_followup'},
                        }
                    )
                )

                # 7.4 语音唤醒快对话：“小美同学，刚才预算超了多少？”
                await ws.send(
                    json.dumps(
                        {
                            'type': 'SIMULATE_SPEECH',
                            'payload': {
                                'speaker': '王五',
                                'text': '小美同学，刚才李四报的预算比红线超了多少？',
                                'isFinal': True,
                                'triggerSlowBrain': False,
                            },
                        }
                    )
                )
                qa_done, qa_events = await _recv_until(ws, {'QA_DONE'}, timeout=12.0)
                event_types = {e['type'] for e in qa_events}
                assert 'QA_DELTA' in event_types
                assert 'TTS_AUDIO' in event_types
                assert len(qa_done['payload']['fullAnswer']) > 10

                # 7.5 秒级语音打断急刹车 (Barge-in) + 记忆截断验证
                await ws.send(
                    json.dumps(
                        {
                            'type': 'TEXT_QUERY',
                            'payload': {
                                'question': '请详细介绍一下目前讨论的所有风险点、预算明细和上线前的完整准备清单。',
                                'asker': '张三',
                            },
                        }
                    )
                )
                first_delta, _ = await _recv_until(ws, {'QA_DELTA'}, timeout=8.0)
                turn_id = first_delta['payload']['turnId']
                await asyncio.sleep(0.15)
                await ws.send(
                    json.dumps(
                        {
                            'type': 'INTERRUPT',
                            'payload': {
                                'turnId': turn_id,
                                'spokenCharIndex': 10,
                                'playedAudioMs': 1600,
                                'reason': 'vad_barge_in',
                            },
                        }
                    )
                )
                ack, _ = await _recv_until(ws, {'INTERRUPTED_ACK'}, timeout=8.0)
                assert ack['payload']['turnId'] == turn_id
                assert ack['payload']['state'] == 'FOLLOWUP'

            # 8. 校验数据库持久化（逐字稿、观点反馈、打断问答记录）
            r_tr = await client.get(f'/meeting/{meeting_id}/transcripts')
            assert r_tr.status_code == 200 and len(r_tr.json()['data']) >= 3

            r_fb = await client.patch(
                f'/meeting/insight/{insight_id}/feedback',
                json={'userFeedback': '1'},
            )
            assert r_fb.status_code == 200 and r_fb.json()['code'] == 200

            r_qa = await client.get(f'/meeting/{meeting_id}/qa-logs')
            qa_rows = r_qa.json()['data']
            assert any(row['wasInterrupted'] in (1, True) for row in qa_rows), qa_rows

            # 9. 结束会议并自动生成纪要与行动项
            r_end = await client.post(
                f'/meeting/{meeting_id}/end',
                json={'autoGenerateMinutes': True},
            )
            assert r_end.status_code == 200, r_end.text
            end_data = r_end.json()['data']
            assert end_data['status'] == '3'
            minutes_id = end_data['minutesId']
            assert minutes_id is not None
            assert end_data['actionCount'] >= 1

            # 10. 纪要查询、人工另存新版本、导出 Markdown、一键同步飞书
            r_min = await client.get(f'/meeting/minutes/{meeting_id}')
            assert r_min.status_code == 200
            min_data = r_min.json()['data']
            assert min_data.get('latest') is not None
            orig_md = min_data['latest']['summaryMd']

            r_upd = await client.put(
                f'/meeting/minutes/{minutes_id}',
                json={'summaryMd': orig_md + '\n\n> 主持人人工补充：已确认压测不可省略。', 'createNewVersion': True},
            )
            assert r_upd.status_code == 200 and r_upd.json()['code'] == 200
            new_minutes_id = r_upd.json()['data']['minutesId']

            r_exp = await client.get(f'/meeting/minutes/{new_minutes_id}/export')
            assert r_exp.status_code == 200
            assert '主持人人工补充' in r_exp.text

            r_push = await client.post(
                f'/meeting/minutes/{new_minutes_id}/push-feishu',
                json={
                    'feishuChatId': 'oc_demo_product_group',
                    'syncDoc': True,
                    'sendCard': True,
                    'syncActions': True,
                },
            )
            assert r_push.status_code == 200, r_push.text
            push_data = r_push.json()['data']
            assert push_data['pushStatus'] == '1'
            assert push_data['feishuDocUrl'].startswith('https://')
            assert push_data['syncedActionCount'] >= 1

            # 11. 待办中心查询与新增/同步飞书
            r_act = await client.get('/meeting/action/list', params={'meetingId': meeting_id, 'pageNum': 1, 'pageSize': 20})
            assert r_act.status_code == 200 and r_act.json()['total'] >= 1
            first_action_id = r_act.json()['rows'][0]['actionId']
            r_sync_one = await client.post(f'/meeting/action/{first_action_id}/sync-feishu')
            assert r_sync_one.status_code == 200 and r_sync_one.json()['data']['feishuTaskGuid']
        finally:
            await client.delete(f'/meeting/{meeting_id}')
