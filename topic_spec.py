"""Single source of truth for the domain micro-tutor external agent pack spec.

This module intentionally contains no LLM calls and no API credentials: it
defines the V2 JSON schema, layout/teaching budgets, the dual-level lint
checker and all human/agent readable templates rendered from the same data.
"""
from __future__ import annotations

import copy
import json
import re
from difflib import SequenceMatcher

SPEC_VERSION = '2.1'

BUDGETS = {
    'domainIdPattern': '^[a-z0-9]+(?:-[a-z0-9]+)*$',
    'tagline': {'min': 8, 'max': 60},
    'modulesPerDomain': {'min': 2, 'max': 10},
    'moduleName': {'min': 2, 'max': 24},
    'moduleShortName': {'min': 2, 'max': 8},
    'moduleSummary': {'min': 10, 'max': 60},
    'cardsPerModule': {'min': 2, 'max': 10},
    'cardTitle': {'min': 4, 'max': 22},
    'cardSummary': {'min': 50, 'max': 160},
    'cardGotcha': {'min': 24, 'max': 100},
    'exampleBad': {'min': 18, 'max': 110},
    'exampleGood': {'min': 18, 'max': 110},
    'keywordsPerCard': {'min': 2, 'max': 4},
    'keywordTerm': {'min': 2, 'max': 16},
    'keywordDef': {'min': 12, 'max': 70},
    'quizOptions': 3,
    'quizOptionKeys': ['A', 'B', 'C'],
    'quizStem': {'min': 16, 'max': 85},
    'quizOptionText': {'min': 6, 'max': 56},
    'quizExplain': {'min': 20, 'max': 95},
    'quizStemMaxSimilarity': 0.72,
    'quizAnswerLengthMin': 22,
    'quizAnswerLengthRatio': 1.85,
    'answerBalanceMinQuestions': 6,
    'answerBalanceMaxShare': 0.5,
}

_QUIZ_SCHEMA = {
    'type': 'object',
    'required': ['stem', 'options', 'answer', 'explain'],
    'properties': {
        'stem': {'type': 'string', 'minLength': 16, 'maxLength': 85,
                 'description': '题干，纯文本，不含 Markdown 标记与 URL。'},
        'options': {
            'type': 'array', 'minItems': 3, 'maxItems': 3,
            'description': '固定 3 个选项（A/B/C），保证桌面浮窗高度不超过 455px。',
            'items': {
                'type': 'object',
                'required': ['key', 'text'],
                'properties': {
                    'key': {'type': 'string', 'enum': ['A', 'B', 'C']},
                    'text': {'type': 'string', 'minLength': 6, 'maxLength': 56,
                             'description': '选项文本，纯文本，同题内不得重复。'},
                },
            },
        },
        'answer': {'type': 'string', 'enum': ['A', 'B', 'C'],
                   'description': '正确选项键，必须存在于 options 中。'},
        'explain': {'type': 'string', 'minLength': 20, 'maxLength': 95,
                    'description': '解析，纯文本，说明为何该选项正确及干扰项错在哪里。'},
    },
}

TOPIC_PACK_JSON_SCHEMA = {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    '$id': 'https://interlude.local/schemas/topic-pack-v2.json',
    'title': '幕间领域导学知识包 V2',
    'description': (
        '外部 Agent 填充「幕间」领域导学的标准 JSON 知识包（单一真源 spec v'
        + SPEC_VERSION + '）。所有文案为纯文本，面向 434px Qt.PlainText 浮窗。'),
    'type': 'object',
    'required': ['version', 'domains'],
    'properties': {
        'version': {'type': 'integer', 'const': 2,
                    'description': '知识包结构版本，固定为 2。'},
        'domains': {
            'type': 'array', 'minItems': 1,
            'items': {
                'type': 'object',
                'required': ['id', 'name', 'tagline', 'modules', 'cards'],
                'properties': {
                    'id': {'type': 'string', 'pattern': '^[a-z0-9]+(?:-[a-z0-9]+)*$',
                           'description': '方向稳定 ID，kebab-case，不得覆盖内置方向。'},
                    'name': {'type': 'string', 'minLength': 2},
                    'tagline': {'type': 'string', 'minLength': 8, 'maxLength': 60,
                                'description': '方向一句话简介，纯文本。'},
                    'modules': {
                        'type': 'array', 'minItems': 2, 'maxItems': 10,
                        'items': {
                            'type': 'object',
                            'required': ['id', 'order', 'name', 'short_name', 'summary'],
                            'properties': {
                                'id': {'type': 'string', 'minLength': 1,
                                       'description': '方向内唯一的模块 ID。'},
                                'order': {'type': 'integer', 'minimum': 1},
                                'name': {'type': 'string', 'minLength': 2, 'maxLength': 24},
                                'short_name': {'type': 'string', 'minLength': 2, 'maxLength': 8,
                                               'description': '模块简称，2 到 8 字。'},
                                'summary': {'type': 'string', 'minLength': 10, 'maxLength': 60,
                                            'description': '模块导语，纯文本。'},
                            },
                        },
                    },
                    'cards': {
                        'type': 'array', 'minItems': 4,
                        'items': {
                            'type': 'object',
                            'required': ['id', 'domain', 'module_id', 'order', 'code',
                                         'title', 'summary', 'gotcha', 'example',
                                         'related_ids', 'keywords', 'quiz_a', 'quiz_b'],
                            'properties': {
                                'id': {'type': 'string', 'pattern': '^[a-z0-9-]+:.+$',
                                       'description': '卡片稳定 ID，必须以 domain.id 加冒号开头。'},
                                'domain': {'type': 'string', 'description': '所属方向 ID。'},
                                'module_id': {'type': 'string', 'description': '所属模块 ID。'},
                                'order': {'type': 'integer', 'minimum': 1},
                                'code': {'type': 'string', 'minLength': 1,
                                         'description': '展示编号，例如 01/04。'},
                                'title': {'type': 'string', 'minLength': 4, 'maxLength': 22,
                                          'description': '卡片标题，纯文本。'},
                                'summary': {'type': 'string', 'minLength': 50, 'maxLength': 160,
                                            'description': '首学原理正文，纯文本。'},
                                'gotcha': {'type': 'string', 'minLength': 24, 'maxLength': 100,
                                           'description': '避坑提醒，不得与 summary 重复。'},
                                'example': {
                                    'type': 'object',
                                    'required': ['bad', 'good'],
                                    'properties': {
                                        'bad': {'type': 'string', 'minLength': 18,
                                                'maxLength': 110,
                                                'description': '反例，纯文本。'},
                                        'good': {'type': 'string', 'minLength': 18,
                                                 'maxLength': 110,
                                                 'description': '正解，纯文本且与反例不同。'},
                                    },
                                },
                                'related_ids': {
                                    'type': 'array', 'items': {'type': 'string'},
                                    'description': '相关卡片 ID 列表，须指向同方向已存在卡片。',
                                },
                                'keywords': {
                                    'type': 'array', 'minItems': 2, 'maxItems': 4,
                                    'items': {
                                        'type': 'object',
                                        'required': ['term', 'def'],
                                        'properties': {
                                            'term': {'type': 'string', 'minLength': 2,
                                                     'maxLength': 16,
                                                     'description': '术语，卡内不重复。'},
                                            'def': {'type': 'string', 'minLength': 12,
                                                    'maxLength': 70,
                                                    'description': '术语解释，纯文本。'},
                                        },
                                    },
                                },
                                'quiz_a': dict(
                                    _QUIZ_SCHEMA,
                                    description='首学题：检验基础概念辨识与核心直觉。'),
                                'quiz_b': dict(
                                    _QUIZ_SCHEMA,
                                    description='变式复习题：检验迁移应用、边界与排障，不得与首学题同题换皮。'),
                                'note': {'type': 'string',
                                         'description': '可选备注，不会覆盖用户已有非空个人笔记。'},
                            },
                        },
                    },
                },
            },
        },
    },
}


def _quiz(stem, options, answer, explain):
    return {
        'stem': stem,
        'options': [{'key': key, 'text': text} for key, text in options],
        'answer': answer,
        'explain': explain,
    }


GOLDEN_PACK_EXAMPLE = {
    'version': 2,
    'domains': [{
        'id': 'k8s-ops',
        'name': 'Kubernetes 运维',
        'tagline': '用四节微课掌握容器编排的调度、网络与排障直觉',
        'modules': [
            {
                'id': 'm1-core', 'order': 1, 'name': '模块一 · 调度与资源',
                'short_name': '调度资源',
                'summary': '从 Pod 请求与限制入手，理解调度器如何挑选节点并保障稳定性。',
            },
            {
                'id': 'm2-net', 'order': 2, 'name': '模块二 · 网络与发布',
                'short_name': '网络发布',
                'summary': '掌握 Service 流量转发、探针与滚动发布中的常见排障路径。',
            },
        ],
        'cards': [
            {
                'id': 'k8s-ops:01', 'domain': 'k8s-ops', 'module_id': 'm1-core',
                'order': 1, 'code': '01/04',
                'title': 'Pod 资源请求与限制',
                'summary': (
                    'requests 决定调度器为 Pod 预留的资源下限，limits 约束容器运行时上限。'
                    '只写 limits 不写 requests 会让调度器低估负载，节点超卖后容易触发驱逐与 OOM。'),
                'gotcha': (
                    '把 limits 当成 requests 会让资源紧张时 Pod 被优先驱逐，也可能因 CPU 节流导致接口延迟抖动。'),
                'example': {
                    'bad': '反例：所有 Pod 都只配置 limits 而不配置 requests，节点看起来还有很多余量就继续密集调度。',
                    'good': '正解：按压测基线填写 requests 与 limits，并为关键服务设置合理的 QoS 等级与告警阈值。',
                },
                'related_ids': ['k8s-ops:02', 'k8s-ops:04'],
                'keywords': [
                    {'term': '资源请求', 'def': '调度器为 Pod 预留的最低 CPU 与内存，是节点准入判断的依据。'},
                    {'term': '资源限制', 'def': '容器运行时允许使用的资源上限，超出内存限制会被 OOM 终止。'},
                    {'term': 'QoS 等级', 'def': '根据 requests 与 limits 配置划分的 Guaranteed、Burstable 与 BestEffort 三档。'},
                ],
                'quiz_a': _quiz(
                    '为高优先级支付服务编写 Pod 清单时，希望调度器准确预留资源并降低被驱逐风险，应优先关注哪组字段？',
                    [('A', '同时填写 requests 与 limits，并保持两者数值一致'),
                     ('B', '只填写 limits，让调度器在运行时自动推算 requests'),
                     ('C', '两项都留空，完全依赖节点剩余资源动态分配')],
                    'A',
                    'requests 参与调度准入，limits 约束运行时上限；两者同时填写且按基线对齐，可获得更稳定的 Guaranteed 或高优先级保障。'),
                'quiz_b': _quiz(
                    '线上节点频繁出现驱逐，排查发现多个业务 Pod 仅设置了 limits，最可能的原因是什么？',
                    [('A', '节点 kubelet 未安装监控插件，无法统计容器资源用量'),
                     ('B', '调度器低估了实际需求，节点发生资源超卖并触发回收'),
                     ('C', 'Service 负载均衡策略配置错误导致请求集中到单节点')],
                    'B',
                    '只写 limits 时调度器按极小或默认 requests 记账，节点实际占用远超预留，压力上来后 kubelet 会优先驱逐低优先级 Pod。'),
            },
            {
                'id': 'k8s-ops:02', 'domain': 'k8s-ops', 'module_id': 'm1-core',
                'order': 2, 'code': '02/04',
                'title': '节点亲和与污点容忍',
                'summary': (
                    'nodeSelector 只做简单标签匹配，nodeAffinity 支持更细的表达式与软硬约束，'
                    '污点与容忍则用来隔离专用节点。排障时要先确认 Pod 是否同时满足亲和与容忍条件。'),
                'gotcha': (
                    '只看节点标签却忽略污点，Pod 可能一直处于 Pending；硬亲和条件写得过窄也会让扩容无节点可选。'),
                'example': {
                    'bad': '反例：把 GPU 训练任务的硬亲和标签写死到单台机器，节点维护时任务只能长期 Pending。',
                    'good': '正解：用污点隔离专用节点并配置容忍，关键训练任务使用软亲和提高命中率而非绑定单机。',
                },
                'related_ids': ['k8s-ops:01'],
                'keywords': [
                    {'term': '节点亲和', 'def': '依据节点标签决定 Pod 可调度范围的规则，分为硬约束与软偏好。'},
                    {'term': '污点与容忍', 'def': '节点通过污点排斥 Pod，只有声明对应容忍的 Pod 才能调度到该节点。'},
                    {'term': 'NoSchedule', 'def': '污点效果之一，阻止新的 Pod 调度到节点，但已运行 Pod 不会被驱逐。'},
                ],
                'quiz_a': _quiz(
                    '集群准备了带专用污点的 GPU 节点，希望训练 Pod 只能调度其上，未配置容忍的普通服务不受影响，应如何组合配置？',
                    [('A', '给 GPU 节点打污点并让训练 Pod 声明容忍，同时用节点亲和限定目标节点'),
                     ('B', '只给训练 Pod 增加 nodeSelector 指向 GPU 标签，不处理节点污点'),
                     ('C', '移除 GPU 节点污点，并用反亲和把普通服务全部迁出该节点')],
                    'A',
                    '污点负责拒绝未声明容忍的普通 Pod，亲和负责把训练 Pod 精确引向专用节点，两者配合才能实现隔离与定向调度。'),
                'quiz_b': _quiz(
                    '一个带 nodeSelector 的 Pod 长时间 Pending，集群节点标签正确但目标节点带有 NoSchedule 污点，最直接的修复是什么？',
                    [('A', '为 Pod 增加与目标节点污点匹配的 toleration 声明'),
                     ('B', '删除 Pod 的 nodeSelector 标签并等待调度器自动选择'),
                     ('C', '把节点污点效果改为 PreferNoSchedule 后重启 kubelet')],
                    'A',
                    'NoSchedule 污点会阻止没有对应容忍的 Pod 进入节点；补齐 toleration 即可让受控工作负载调度到专用节点。'),
            },
            {
                'id': 'k8s-ops:03', 'domain': 'k8s-ops', 'module_id': 'm2-net',
                'order': 3, 'code': '03/04',
                'title': 'Service 与会话亲和',
                'summary': (
                    'Service 通过标签选择器找到后端 Pod，kube-proxy 用 ClusterIP 与 iptables 或 IPVS 规则转发流量。'
                    '默认轮询不保证会话粘滞，需要长连接或登录态时再考虑 sessionAffinity。'),
                'gotcha': (
                    '只看 Service 选择器容易忽略 EndpointSlice 是否为空；Pod 未就绪、命名空间不匹配或端口名写错都会让流量直接超时。'),
                'example': {
                    'bad': '反例：Deployment 滚动更新后 Pod 标签多加了版本号，而 Service 选择器仍只匹配旧标签，流量全部打到空端点。',
                    'good': '正解：统一使用稳定标签选择器，并用 kubectl get endpointslices 确认就绪端点在滚动发布期间持续更新。',
                },
                'related_ids': ['k8s-ops:04'],
                'keywords': [
                    {'term': 'Service 选择器', 'def': '用于匹配后端 Pod 标签的规则，匹配结果决定 Service 的转发目标。'},
                    {'term': 'EndpointSlice', 'def': '记录 Service 对应后端地址与端口的对象，由控制器随 Pod 变化自动维护。'},
                    {'term': '会话亲和', 'def': '将同一客户端请求固定转发到同一后端 Pod 的粘滞策略，可按客户端 IP 或 Cookie 实现。'},
                ],
                'quiz_a': _quiz(
                    '登录服务滚动发布后客户端大量超时，排查发现 Service 后端为空且 Pod 均为 Running，最可能的原因是？',
                    [('A', 'Pod 的 readinessProbe 未通过，尚未进入 EndpointSlice 就绪列表'),
                     ('B', 'kube-proxy 使用的转发模式从 iptables 切换成了 IPVS'),
                     ('C', 'Service 的 clusterIP 网段与节点 PodCIDR 发生重叠')],
                    'A',
                    'Running 不代表已经就绪；readinessProbe 失败时端点为 NotReady，Service 不会转发流量，补充探针配置或恢复应用健康即可。'),
                'quiz_b': _quiz(
                    '一个无状态接口偶发请求卡顿且部分连接被复用，但业务本身不依赖会话粘滞，最合理的处理方式是哪项？',
                    [('A', '把所有 Pod 的端口改名为 http，使 Service 自动启用长连接复用'),
                     ('B', '在 Deployment 中增加副本数并关闭所有探针检查'),
                     ('C', '检查后端连接池复用与超时配置，确认会话亲和保持关闭')],
                    'C',
                    '无状态服务应保持请求可分散到任意后端；排查卡顿要聚焦连接池复用与超时设置，而不是盲目开启会话亲和或关闭健康检查。'),
            },
            {
                'id': 'k8s-ops:04', 'domain': 'k8s-ops', 'module_id': 'm2-net',
                'order': 4, 'code': '04/04',
                'title': '探针与优雅终止',
                'summary': (
                    'livenessProbe 失败会重启容器，readinessProbe 失败只摘除流量，startupProbe 负责慢启动保护。'
                    'terminationGracePeriodSeconds 内的优雅终止流程决定滚动更新时是否存在请求丢失。'),
                'gotcha': (
                    '把慢启动服务的存活探针参数设得过激，容器会在预热阶段反复重启；进程提前退出又会让排空中的请求直接断连。'),
                'example': {
                    'bad': '反例：应用启动需要四十秒，livenessProbe 初始延迟却只有十秒，滚动发布时新 Pod 不断重启。',
                    'good': '正解：为慢启动服务设置 startupProbe 或足够初始延迟，并在终止钩子里先拒接新流量再排空连接。',
                },
                'related_ids': ['k8s-ops:03', 'k8s-ops:01'],
                'keywords': [
                    {'term': '就绪探针', 'def': '判断容器能否接收流量的健康检查，失败时从 Service 后端摘除而不重启容器。'},
                    {'term': '存活探针', 'def': '判断容器是否仍在正常运行的检查，连续失败会触发 kubelet 重启容器。'},
                    {'term': '优雅终止', 'def': '收到终止信号后先停止接收新请求并排空存量连接，再退出容器的优雅退出流程。'},
                ],
                'quiz_a': _quiz(
                    '一个 Java 服务启动需要四十秒，发布时容器在第十秒就被重启，最合适的调整是哪项？',
                    [('A', '调低 livenessProbe 的失败阈值并缩短探测周期'),
                     ('B', '增加 startupProbe 或提高初始延迟，为慢启动留足时间'),
                     ('C', '关闭 readinessProbe，让 Service 直接向容器转发流量')],
                    'B',
                    '启动阶段应避免存活探针误杀；使用 startupProbe 或足够的初始延迟，可以等应用真正就绪后再启用存活检查。'),
                'quiz_b': _quiz(
                    '滚动更新期间旧 Pod 收到终止信号后仍有在途请求偶发失败，哪项改动最有助于避免丢请求？',
                    [('A', '把 terminationGracePeriodSeconds 设置为零，让 Pod 立即释放资源'),
                     ('B', '提高 livenessProbe 探测频率，让容器尽快被重启以恢复流量'),
                     ('C', '在 preStop 钩子中先等待或拒绝新流量，配合就绪摘除与连接排空')],
                    'C',
                    '优雅终止依赖就绪状态摘除与 preStop 排空的配合，给在途请求留出完成时间；直接缩短终止宽限期或频繁重启只会放大失败。'),
            },
        ],
    }],
}


class PackValidationError(ValueError):
    """Raised when an imported pack fails the dual-level lint gate."""

    def __init__(self, message: str, report: dict | None = None):
        super().__init__(message)
        self.report = report or {}


# ---------------------------------------------------------------------------
# Lint helpers
# ---------------------------------------------------------------------------

_BANNED_INTERNAL_TERMS = ('A卷', 'B卷', 'A 卷', 'B 卷', '【复习变式】')
_MD_LINK_RE = re.compile(r'\[[^\]]+\]\(https?://[^)]+\)', re.IGNORECASE)
_DOMAIN_ID_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')


def _issue(domain_id, card_id, field, code, message):
    return {
        'domainId': str(domain_id or ''),
        'cardId': str(card_id or ''),
        'field': str(field or ''),
        'code': str(code or ''),
        'message': str(message or ''),
    }


def _clean(value):
    return value.strip() if isinstance(value, str) else ''


def _check_quiz_structural(raw, quiz_key, domain_id, card_id, err):
    """Level-1 structural checks for one quiz; returns a parsed descriptor."""
    label = '首学题 (quiz_a)' if quiz_key == 'quiz_a' else '变式复习题 (quiz_b)'
    result = {
        'raw': raw, 'stem': '', 'explain': '', 'options': [], 'keys': [],
        'answer': '', 'structural_bad': False,
    }
    if not isinstance(raw, dict):
        err(domain_id, card_id, quiz_key, 'MISSING_QUIZ',
            f'{label} 缺失或格式不正确，需为包含 stem/options/answer/explain 的对象')
        result['structural_bad'] = True
        return result
    bad = False
    stem = raw.get('stem')
    if not isinstance(stem, str) or not stem.strip():
        err(domain_id, card_id, f'{quiz_key}.stem', 'MISSING_FIELD',
            f'{quiz_key}.stem 题干不能为空')
        bad = True
    explain = raw.get('explain')
    if not isinstance(explain, str) or not explain.strip():
        err(domain_id, card_id, f'{quiz_key}.explain', 'MISSING_FIELD',
            f'{quiz_key}.explain 解析不能为空')
        bad = True
    options_raw = raw.get('options')
    options = []
    keys = []
    if not isinstance(options_raw, list) or not 2 <= len(options_raw) <= 4:
        err(domain_id, card_id, f'{quiz_key}.options', 'INVALID_OPTION_COUNT',
            f'{quiz_key}.options 需为 2 到 4 个选项')
        bad = True
    else:
        for idx, opt in enumerate(options_raw):
            if not isinstance(opt, dict):
                err(domain_id, card_id, f'{quiz_key}.options[{idx}]', 'INVALID_OPTION',
                    f'{quiz_key}.options[{idx}] 需为对象')
                bad = True
                continue
            key = _clean(opt.get('key'))
            text = _clean(opt.get('text'))
            if not key:
                err(domain_id, card_id, f'{quiz_key}.options[{idx}].key', 'MISSING_FIELD',
                    f'{quiz_key}.options[{idx}].key 不能为空')
                bad = True
            if not text:
                err(domain_id, card_id, f'{quiz_key}.options[{idx}].text', 'MISSING_FIELD',
                    f'{quiz_key}.options[{idx}].text 不能为空')
                bad = True
            if key:
                if key in keys:
                    err(domain_id, card_id, f'{quiz_key}.options', 'DUPLICATE_OPTION_KEY',
                        f'{quiz_key} 选项键重复：{key}')
                    bad = True
                else:
                    keys.append(key)
            options.append({'key': key, 'text': text})
    answer = _clean(raw.get('answer'))
    if not answer:
        err(domain_id, card_id, f'{quiz_key}.answer', 'MISSING_FIELD',
            f'{quiz_key}.answer 不能为空')
        bad = True
    elif answer not in keys:
        err(domain_id, card_id, f'{quiz_key}.answer', 'ANSWER_NOT_IN_OPTIONS',
            f'{quiz_key}.answer 必须对应选项键之一：{answer}')
        bad = True
    result.update(
        stem=stem.strip() if isinstance(stem, str) else '',
        explain=explain.strip() if isinstance(explain, str) else '',
        options=options, keys=keys, answer=answer, structural_bad=bad)
    return result


def _normalize_quiz(quiz):
    return {
        'stem': _clean(quiz.get('stem')),
        'options': [
            {'key': _clean(opt.get('key')), 'text': _clean(opt.get('text'))}
            for opt in (quiz.get('options') or []) if isinstance(opt, dict)
        ],
        'answer': _clean(quiz.get('answer')),
        'explain': _clean(quiz.get('explain')),
    }


def _normalize_domain(raw_domain, did, name, modules, cards):
    clean = copy.deepcopy(raw_domain)
    modules_out = []
    for mod in modules:
        item = copy.deepcopy(mod['raw'])
        item.update(
            id=mod['id'], name=mod['name'],
            order=mod['order'] if type(mod['order']) is int else mod['idx'] + 1,
            short_name=mod['short_name'] or mod['name'],
            summary=mod['summary'])
        modules_out.append(item)
    modules_out.sort(key=lambda item: (item['order'], item['id']))
    cards_out = []
    for card in cards:
        item = copy.deepcopy(card['raw'])
        example = {
            'bad': _clean(card['example'].get('bad')),
            'good': _clean(card['example'].get('good')),
        }
        keywords = [
            {'term': _clean(kw.get('term')), 'def': _clean(kw.get('def'))}
            for kw in card['keywords']
            if isinstance(kw, dict)
        ]
        item.update(
            id=card['id'], domain=did, module_id=card['module_id'],
            order=card['order'], code=card['code'],
            title=card['title'].strip(), summary=card['summary'].strip(),
            gotcha=card['gotcha'].strip(),
            example=example, related_ids=list(card['related']),
            keywords=keywords,
            quiz_a=_normalize_quiz(card['quiz_a']['raw']),
            quiz_b=_normalize_quiz(card['quiz_b']['raw']),
        )
        note = item.get('note')
        if isinstance(note, str) and note.strip():
            item['note'] = note.strip()
        else:
            item.pop('note', None)
        cards_out.append(item)
    cards_out.sort(key=lambda item: (item['order'], item['id']))
    sources = clean.get('sources')
    clean.update(
        id=did, name=name, tagline=_clean(clean.get('tagline')),
        sources=copy.deepcopy(sources) if isinstance(sources, list) else [],
        modules=modules_out, cards=cards_out)
    return clean


def lint_topic_pack(raw_input, fmt='auto', strict=False, builtin_ids=frozenset(),
                    existing_card_ids_by_domain=None, parse_markdown_fn=None,
                    sync_mode='replace') -> dict:
    """Run the dual-level consistency check and return a structured report."""
    errors = []
    warnings = []
    tagline_budget = BUDGETS['tagline']
    modules_budget = BUDGETS['modulesPerDomain']
    module_name_budget = BUDGETS['moduleName']
    module_short_budget = BUDGETS['moduleShortName']
    module_summary_budget = BUDGETS['moduleSummary']
    cards_per_module_budget = BUDGETS['cardsPerModule']
    card_title_budget = BUDGETS['cardTitle']
    card_summary_budget = BUDGETS['cardSummary']
    card_gotcha_budget = BUDGETS['cardGotcha']
    keyword_count_budget = BUDGETS['keywordsPerCard']
    keyword_term_budget = BUDGETS['keywordTerm']
    keyword_def_budget = BUDGETS['keywordDef']
    quiz_stem_budget = BUDGETS['quizStem']
    quiz_option_budget = BUDGETS['quizOptionText']
    quiz_explain_budget = BUDGETS['quizExplain']

    def err(domain_id, card_id, field, code, message):
        errors.append(_issue(domain_id, card_id, field, code, message))

    def warn(domain_id, card_id, field, code, message):
        warnings.append(_issue(domain_id, card_id, field, code, message))

    builtin_set = {item for item in (builtin_ids or ()) if isinstance(item, str)}
    existing_map = {}
    if isinstance(existing_card_ids_by_domain, dict):
        for key, value in existing_card_ids_by_domain.items():
            if not isinstance(key, str) or value is None:
                continue
            try:
                existing_map[key] = {str(item) for item in value}
            except TypeError:
                continue
    existing_card_owner = {}
    for owner_did, ids in existing_map.items():
        for cid in ids:
            existing_card_owner.setdefault(cid, owner_did)
    sync_norm = 'merge' if sync_mode == 'merge' else 'replace'

    fmt_norm = fmt.strip().lower() if isinstance(fmt, str) else ('auto' if fmt is None else '')
    if fmt_norm not in ('auto', 'json', 'md', 'markdown'):
        err('', '', 'format', 'INVALID_FORMAT', f'不支持的校验格式：{fmt}')
        fmt_norm = 'invalid'

    detected_format = 'json'
    domains_raw = []
    fatal = fmt_norm == 'invalid'

    if not fatal:
        if isinstance(raw_input, (dict, list)):
            detected_format = 'json'
            if isinstance(raw_input, list):
                candidate = raw_input
            elif 'domains' in raw_input:
                candidate = raw_input.get('domains')
            elif any(key in raw_input for key in ('id', 'cards', 'modules')):
                candidate = [raw_input]
            else:
                candidate = None
            if not isinstance(candidate, list) or not candidate:
                err('', '', 'domains', 'NO_DOMAINS', '知识包缺少有效的学习方向')
            else:
                domains_raw = candidate
        elif isinstance(raw_input, str):
            text = raw_input.strip()
            if not text:
                err('', '', 'content', 'EMPTY_INPUT', '知识包内容不能为空')
            else:
                if fmt_norm in ('md', 'markdown'):
                    mode = 'markdown'
                elif fmt_norm == 'json':
                    mode = 'json'
                else:
                    mode = 'json' if text[:1] in ('{', '[') else 'markdown'
                detected_format = mode
                candidate = None
                if mode == 'json':
                    try:
                        payload = json.loads(text)
                    except ValueError as exc:
                        err('', '', 'content', 'JSON_PARSE_ERROR',
                            f'JSON 知识包解析失败：{exc}')
                        payload = None
                        fatal = True
                    if payload is not None:
                        if isinstance(payload, list):
                            candidate = payload
                        elif isinstance(payload, dict):
                            if 'domains' in payload:
                                candidate = payload.get('domains')
                            elif any(key in payload for key in ('id', 'cards', 'modules')):
                                candidate = [payload]
                        if not isinstance(candidate, list) or not candidate:
                            err('', '', 'domains', 'NO_DOMAINS', '知识包缺少有效的学习方向')
                        else:
                            domains_raw = candidate
                else:
                    parser = parse_markdown_fn
                    if parser is None:
                        try:
                            from topic_store import _parse_markdown_pack as parser
                        except Exception as exc:  # pragma: no cover - defensive
                            err('', '', 'content', 'MARKDOWN_PARSER_UNAVAILABLE',
                                f'Markdown 解析器不可用：{exc}')
                            parser = None
                    if parser is not None:
                        try:
                            parsed = parser(raw_input)
                        except (ValueError, TypeError, KeyError, AttributeError,
                                RecursionError) as exc:
                            err('', '', 'content', 'MARKDOWN_PARSE_ERROR',
                                f'Markdown 知识包解析失败：{exc}')
                            parsed = None
                        if parsed is not None:
                            if isinstance(parsed, list):
                                candidate = parsed
                            elif isinstance(parsed, dict):
                                candidate = parsed.get('domains')
                            if not isinstance(candidate, list) or not candidate:
                                err('', '', 'domains', 'NO_DOMAINS',
                                    'Markdown 知识包缺少有效的学习方向')
                            else:
                                domains_raw = candidate
        else:
            err('', '', 'content', 'INVALID_INPUT',
                '知识包输入需为 JSON 对象、JSON 数组、JSON 字符串或 Markdown 文本')

    stats_domains = []
    normalized_domains = []
    seen_domain_ids = set()
    seen_card_owners = {}

    def scan_hygiene(text, did, cid, field):
        if not isinstance(text, str) or not text:
            return
        lower = text.lower()
        if ('**' in text or '__' in text or '```' in text
                or _MD_LINK_RE.search(text)):
            warn(did, cid, field, 'MARKDOWN_MARKUP',
                 '纯文本字段不得包含加粗、代码块或 Markdown 链接标记')
        if 'http://' in lower or 'https://' in lower:
            warn(did, cid, field, 'RAW_URL', '纯文本字段不得包含原始 URL')
        if any(term in text for term in _BANNED_INTERNAL_TERMS):
            warn(did, cid, field, 'INTERNAL_TERM',
                 '纯文本字段不得包含旧版内部卷标术语，请使用中性表述')

    for d_idx, raw_domain in enumerate(domains_raw):
        err_before = len(errors)
        if not isinstance(raw_domain, dict):
            err('', '', f'domains[{d_idx}]', 'INVALID_DOMAIN', '学习方向需为 JSON 对象')
            continue

        did = _clean(raw_domain.get('id'))
        name = _clean(raw_domain.get('name'))
        tagline = _clean(raw_domain.get('tagline')) if isinstance(raw_domain.get('tagline'), str) else ''
        id_struct_bad = False
        if not did:
            err('', '', 'domain.id', 'MISSING_FIELD', '学习方向缺少 id')
        else:
            if ('..' in did or '/' in did or '\\' in did or ':' in did
                    or re.search(r'\s', did)):
                err(did, '', 'domain.id', 'INVALID_DOMAIN_ID',
                    '方向 id 不得包含路径分隔符、冒号、空白或 ..')
                id_struct_bad = True
            if did in seen_domain_ids:
                err(did, '', 'domain.id', 'DUPLICATE_DOMAIN_ID',
                    f'同一知识包内方向编号重复：{did}')
            else:
                seen_domain_ids.add(did)
            if did in builtin_set:
                err(did, '', 'domain.id', 'BUILTIN_PROTECTED',
                    f'内置学习方向受只读保护，不能通过外部知识包覆盖：{did}')
        if not name:
            err(did, '', 'domain.name', 'MISSING_FIELD', '学习方向缺少名称')

        # ---- modules (level 1) ----
        modules_parsed = []
        module_ids = []
        raw_modules = raw_domain.get('modules')
        if not isinstance(raw_modules, list) or not raw_modules:
            err(did, '', 'modules', 'EMPTY_MODULES', '学习方向缺少非空 modules 列表')
            raw_modules = []
        else:
            seen_mids = set()
            for m_idx, raw_mod in enumerate(raw_modules):
                if not isinstance(raw_mod, dict):
                    err(did, '', f'modules[{m_idx}]', 'INVALID_MODULE', '模块需为 JSON 对象')
                    continue
                mid = _clean(raw_mod.get('id'))
                mname = _clean(raw_mod.get('name'))
                if not mid:
                    err(did, '', 'module.id', 'MISSING_FIELD',
                        f'第 {m_idx + 1} 个模块缺少 id')
                if not mname:
                    err(did, '', 'module.name', 'MISSING_FIELD',
                        f'模块 {mid or (m_idx + 1)} 缺少 name')
                if mid:
                    if mid in seen_mids:
                        err(did, '', 'module.id', 'DUPLICATE_MODULE_ID',
                            f'模块编号重复：{mid}')
                    seen_mids.add(mid)
                    module_ids.append(mid)
                order = raw_mod.get('order', m_idx + 1)
                if type(order) is not int:
                    err(did, '', 'module.order', 'INVALID_ORDER',
                        f'模块 {mid or (m_idx + 1)} 的 order 需为整数')
                short_raw = raw_mod.get('short_name')
                short_name = _clean(short_raw) if isinstance(short_raw, str) else ''
                effective_short = short_name or mname
                summary = raw_mod.get('summary')
                summary = _clean(summary) if isinstance(summary, str) else ''
                modules_parsed.append({
                    'raw': raw_mod, 'idx': m_idx, 'id': mid, 'name': mname,
                    'order': order, 'short_name': effective_short,
                    'summary': summary,
                })
        module_ids_set = {mid for mid in module_ids if mid}

        # ---- cards (level 1) ----
        cards_parsed = []
        raw_cards = raw_domain.get('cards')
        if not isinstance(raw_cards, list) or not raw_cards:
            err(did, '', 'cards', 'EMPTY_CARDS', '学习方向缺少非空 cards 列表')
            raw_cards = []
        else:
            for c_idx, raw_card in enumerate(raw_cards):
                if not isinstance(raw_card, dict):
                    err(did, '', f'cards[{c_idx}]', 'INVALID_CARD', '卡片需为 JSON 对象')
                    continue
                cid = _clean(raw_card.get('id'))
                card_bad = False
                for field in ('id', 'domain', 'module_id', 'code', 'title',
                              'summary', 'gotcha'):
                    value = raw_card.get(field)
                    if not isinstance(value, str) or not value.strip():
                        err(did, cid, field, 'MISSING_FIELD',
                            f'卡片必填字段缺失：{field}')
                        card_bad = True
                if cid:
                    owner = seen_card_owners.get(cid)
                    if owner is not None:
                        if owner != did:
                            err(did, cid, 'id', 'CARD_ID_CONFLICT',
                                f'卡片编号与其他方向冲突：{cid}（已归属 {owner or "未知方向"}）')
                        else:
                            err(did, cid, 'id', 'DUPLICATE_CARD_ID',
                                f'卡片编号重复：{cid}')
                        card_bad = True
                    else:
                        seen_card_owners[cid] = did
                    existing_owner = existing_card_owner.get(cid)
                    if existing_owner is not None and existing_owner != did:
                        err(did, cid, 'id', 'CARD_ID_CONFLICT',
                            f'卡片编号已被其他方向占用：{cid}（{existing_owner}）')
                        card_bad = True
                card_domain = _clean(raw_card.get('domain'))
                if card_domain and did and card_domain != did:
                    err(did, cid, 'domain', 'CARD_DOMAIN_MISMATCH',
                        f'卡片 domain 与所属方向不一致：{card_domain} != {did}')
                    card_bad = True
                module_id = _clean(raw_card.get('module_id'))
                if module_id and module_id not in module_ids_set:
                    err(did, cid, 'module_id', 'UNKNOWN_MODULE',
                        f'卡片所属模块不存在：{module_id}')
                    card_bad = True
                order = raw_card.get('order')
                if type(order) is not int:
                    err(did, cid, 'order', 'INVALID_ORDER', '卡片 order 需为整数')
                    card_bad = True

                # keywords structural
                kws_raw = raw_card.get('keywords')
                keywords_ok = isinstance(kws_raw, list)
                if not keywords_ok:
                    err(did, cid, 'keywords', 'INVALID_KEYWORDS', 'keywords 需为数组')
                    card_bad = True
                    kws_raw = []
                else:
                    for k_idx, kw in enumerate(kws_raw):
                        if not isinstance(kw, dict):
                            err(did, cid, f'keywords[{k_idx}]', 'INVALID_KEYWORD',
                                '关键词需为对象')
                            keywords_ok = False
                            card_bad = True
                            continue
                        if not isinstance(kw.get('term'), str) or not kw['term'].strip():
                            err(did, cid, f'keywords[{k_idx}].term', 'MISSING_FIELD',
                                '关键词缺少 term')
                            keywords_ok = False
                            card_bad = True
                        if not isinstance(kw.get('def'), str) or not kw['def'].strip():
                            err(did, cid, f'keywords[{k_idx}].def', 'MISSING_FIELD',
                                '关键词缺少 def')
                            keywords_ok = False
                            card_bad = True

                # example structural
                example_raw = raw_card.get('example')
                if example_raw is None:
                    example = {'bad': '', 'good': ''}
                elif not isinstance(example_raw, dict):
                    err(did, cid, 'example', 'INVALID_EXAMPLE',
                        'example 需为包含 bad 与 good 字符串的对象')
                    card_bad = True
                    example = {'bad': '', 'good': ''}
                else:
                    ebad = example_raw.get('bad', '')
                    egood = example_raw.get('good', '')
                    if not isinstance(ebad, str) or not isinstance(egood, str):
                        err(did, cid, 'example', 'INVALID_EXAMPLE',
                            'example.bad 与 example.good 需为字符串')
                        card_bad = True
                        ebad = ebad if isinstance(ebad, str) else ''
                        egood = egood if isinstance(egood, str) else ''
                    example = {'bad': ebad, 'good': egood}

                # related_ids structural
                rel_raw = raw_card.get('related_ids')
                related = []
                related_ok = True
                if rel_raw is None:
                    related = []
                elif not isinstance(rel_raw, list):
                    err(did, cid, 'related_ids', 'INVALID_RELATED_IDS',
                        'related_ids 需为字符串数组')
                    related_ok = False
                    card_bad = True
                else:
                    for r_idx, rid in enumerate(rel_raw):
                        if not isinstance(rid, str) or not rid.strip():
                            err(did, cid, f'related_ids[{r_idx}]', 'INVALID_RELATED_IDS',
                                'related_ids 元素需为非空字符串')
                            related_ok = False
                            card_bad = True
                        else:
                            related.append(rid.strip())

                quizzes = {}
                for quiz_key in ('quiz_a', 'quiz_b'):
                    parsed_quiz = _check_quiz_structural(
                        raw_card.get(quiz_key), quiz_key, did, cid, err)
                    quizzes[quiz_key] = parsed_quiz
                    if parsed_quiz['structural_bad']:
                        card_bad = True

                cards_parsed.append({
                    'raw': raw_card, 'idx': c_idx, 'id': cid,
                    'module_id': module_id, 'order': order,
                    'code': _clean(raw_card.get('code')),
                    'title': _clean(raw_card.get('title')),
                    'summary': _clean(raw_card.get('summary')),
                    'gotcha': _clean(raw_card.get('gotcha')),
                    'keywords': kws_raw, 'keywords_ok': keywords_ok,
                    'example': example, 'related': related, 'related_ok': related_ok,
                    'quiz_a': quizzes['quiz_a'], 'quiz_b': quizzes['quiz_b'],
                    'structural_bad': card_bad,
                })

        # ---- level 2: layout & teaching consistency warnings ----
        if did and not id_struct_bad and not _DOMAIN_ID_RE.fullmatch(did):
            warn(did, '', 'domain.id', 'DOMAIN_ID_NOT_KEBAB',
                 'domain.id 须为小写 kebab-case，仅含小写字母、数字与连字符')
        if not tagline_budget['min'] <= len(tagline) <= tagline_budget['max']:
            warn(did, '', 'domain.tagline', 'TAGLINE_LENGTH',
                 f'方向简介需为 {tagline_budget["min"]} 至 {tagline_budget["max"]} 字，当前 {len(tagline)} 字')
        scan_hygiene(name, did, '', 'domain.name')
        scan_hygiene(tagline, did, '', 'domain.tagline')
        if raw_domain.get('sources'):
            warn(did, '', 'sources', 'NOISE_REFERENCE_FIELD',
                 '请移除 sources 字段，知识包不得外露参考来源与仓库徽章')

        if isinstance(raw_modules, list) and raw_modules:
            if not modules_budget['min'] <= len(raw_modules) <= modules_budget['max']:
                warn(did, '', 'modules', 'MODULE_COUNT',
                     f'每个方向需包含 {modules_budget["min"]} 至 {modules_budget["max"]} 个模块，当前 {len(raw_modules)} 个')
        for mod in modules_parsed:
            mid = mod['id']
            if not module_name_budget['min'] <= len(mod['name']) <= module_name_budget['max']:
                warn(did, '', 'module.name', 'MODULE_NAME_LENGTH',
                     f'模块名称需为 {module_name_budget["min"]} 至 {module_name_budget["max"]} 字，当前 {len(mod["name"])} 字（{mid}）')
            if not module_short_budget['min'] <= len(mod['short_name']) <= module_short_budget['max']:
                warn(did, '', 'module.short_name', 'MODULE_SHORT_NAME_LENGTH',
                     f'模块简称需为 {module_short_budget["min"]} 至 {module_short_budget["max"]} 字，当前 {len(mod["short_name"])} 字（{mid}）')
            if not module_summary_budget['min'] <= len(mod['summary']) <= module_summary_budget['max']:
                warn(did, '', 'module.summary', 'MODULE_SUMMARY_LENGTH',
                     f'模块导语需为 {module_summary_budget["min"]} 至 {module_summary_budget["max"]} 字，当前 {len(mod["summary"])} 字（{mid}）')
            scan_hygiene(mod['name'], did, '', 'module.name')
            scan_hygiene(mod['short_name'], did, '', 'module.short_name')
            scan_hygiene(mod['summary'], did, '', 'module.summary')
        card_counts_by_module = {}
        for card in cards_parsed:
            if card['module_id']:
                card_counts_by_module[card['module_id']] = (
                    card_counts_by_module.get(card['module_id'], 0) + 1)
        for mid in module_ids:
            count = card_counts_by_module.get(mid, 0)
            if not cards_per_module_budget['min'] <= count <= cards_per_module_budget['max']:
                warn(did, '', 'cards', 'MODULE_CARD_COUNT',
                     f'模块 {mid} 需包含 {cards_per_module_budget["min"]} 至 {cards_per_module_budget["max"]} 张卡片，当前 {count} 张')

        pack_ids = {card['id'] for card in cards_parsed if card['id']}
        known_ids = (pack_ids | existing_map.get(did, set())
                     if sync_norm == 'merge' else pack_ids)
        answer_dist = {'A': 0, 'B': 0, 'C': 0, 'D': 0}
        for card in cards_parsed:
            cid = card['id']
            if cid and did and not cid.startswith(did + ':'):
                warn(did, cid, 'id', 'CARD_ID_PREFIX',
                     f'卡片 id 必须以方向前缀 {did}: 开头')
            if not card_title_budget['min'] <= len(card['title']) <= card_title_budget['max']:
                warn(did, cid, 'title', 'CARD_TITLE_LENGTH',
                     f'卡片标题需为 {card_title_budget["min"]} 至 {card_title_budget["max"]} 字，当前 {len(card["title"])} 字')
            if not card_summary_budget['min'] <= len(card['summary']) <= card_summary_budget['max']:
                warn(did, cid, 'summary', 'CARD_SUMMARY_LENGTH',
                     f'卡片原理需为 {card_summary_budget["min"]} 至 {card_summary_budget["max"]} 字，当前 {len(card["summary"])} 字')
            if not card_gotcha_budget['min'] <= len(card['gotcha']) <= card_gotcha_budget['max']:
                warn(did, cid, 'gotcha', 'CARD_GOTCHA_LENGTH',
                     f'避坑提醒需为 {card_gotcha_budget["min"]} 至 {card_gotcha_budget["max"]} 字，当前 {len(card["gotcha"])} 字')
            if card['gotcha'] and card['gotcha'] == card['summary']:
                warn(did, cid, 'gotcha', 'GOTCHA_DUPLICATE_SUMMARY',
                     '避坑提醒不得与原理正文重复')
            for side, field, budget_key in (
                    ('bad', 'example.bad', 'exampleBad'),
                    ('good', 'example.good', 'exampleGood')):
                text = card['example'].get(side, '')
                low = BUDGETS[budget_key]['min']
                high = BUDGETS[budget_key]['max']
                if not isinstance(text, str) or not (low <= len(text.strip()) <= high):
                    warn(did, cid, field, 'EXAMPLE_LENGTH',
                         f'{field} 需为 {low} 至 {high} 字，当前 {len(text.strip()) if isinstance(text, str) else 0} 字')
            bad_text = card['example'].get('bad', '').strip()
            good_text = card['example'].get('good', '').strip()
            if bad_text and good_text and bad_text == good_text:
                warn(did, cid, 'example', 'EXAMPLE_IDENTICAL',
                     'example.bad 与 example.good 不得相同')
            if card['keywords_ok']:
                keywords = card['keywords']
                if not keyword_count_budget['min'] <= len(keywords) <= keyword_count_budget['max']:
                    warn(did, cid, 'keywords', 'KEYWORD_COUNT',
                         f'每张卡片需包含 {keyword_count_budget["min"]} 至 {keyword_count_budget["max"]} 个关键词，当前 {len(keywords)} 个')
                seen_terms = set()
                for k_idx, kw in enumerate(keywords):
                    if not isinstance(kw, dict):
                        continue
                    term = _clean(kw.get('term'))
                    definition = _clean(kw.get('def'))
                    if term:
                        if term in seen_terms:
                            warn(did, cid, 'keywords', 'KEYWORD_DUPLICATE',
                                 f'卡内关键词术语重复：{term}')
                        seen_terms.add(term)
                        if not keyword_term_budget['min'] <= len(term) <= keyword_term_budget['max']:
                            warn(did, cid, f'keywords[{k_idx}].term',
                                 'KEYWORD_TERM_LENGTH',
                                 f'关键词 term 需为 {keyword_term_budget["min"]} 至 {keyword_term_budget["max"]} 字，当前 {len(term)} 字')
                    if definition and not keyword_def_budget['min'] <= len(definition) <= keyword_def_budget['max']:
                        warn(did, cid, f'keywords[{k_idx}].def',
                             'KEYWORD_DEF_LENGTH',
                             f'关键词 def 需为 {keyword_def_budget["min"]} 至 {keyword_def_budget["max"]} 字，当前 {len(definition)} 字')
                    scan_hygiene(term, did, cid, f'keywords[{k_idx}].term')
                    scan_hygiene(definition, did, cid, f'keywords[{k_idx}].def')
            if card['related_ok']:
                for rid in card['related']:
                    if rid not in known_ids:
                        warn(did, cid, 'related_ids', 'DANGLING_RELATED_ID',
                             f'关联卡片不存在于当前方向：{rid}')
            scan_hygiene(card['title'], did, cid, 'title')
            scan_hygiene(card['summary'], did, cid, 'summary')
            scan_hygiene(card['gotcha'], did, cid, 'gotcha')
            scan_hygiene(card['example'].get('bad', ''), did, cid, 'example.bad')
            scan_hygiene(card['example'].get('good', ''), did, cid, 'example.good')
            for ref_field in ('sources', 'ref_label', 'ref_url'):
                if card['raw'].get(ref_field):
                    warn(did, cid, ref_field, 'NOISE_REFERENCE_FIELD',
                         f'请移除 {ref_field} 字段，知识包不得外露参考来源与仓库徽章')

            for quiz_key in ('quiz_a', 'quiz_b'):
                quiz = card[quiz_key]
                if quiz['raw'] is None:
                    continue
                if isinstance(quiz['raw'], dict):
                    ans = quiz['answer']
                    if ans in answer_dist:
                        answer_dist[ans] += 1
                if quiz['structural_bad']:
                    continue
                if quiz['keys'] != ['A', 'B', 'C']:
                    warn(did, cid, f'{quiz_key}.options', 'QUIZ_OPTION_KEYS',
                         f'{quiz_key} 选项键必须恰好为 A、B、C 三个，当前为 {quiz["keys"]}')
                stem = quiz['stem']
                explain = quiz['explain']
                if not quiz_stem_budget['min'] <= len(stem) <= quiz_stem_budget['max']:
                    warn(did, cid, f'{quiz_key}.stem', 'QUIZ_STEM_LENGTH',
                         f'{quiz_key}.stem 需为 {quiz_stem_budget["min"]} 至 {quiz_stem_budget["max"]} 字，当前 {len(stem)} 字')
                if not quiz_explain_budget['min'] <= len(explain) <= quiz_explain_budget['max']:
                    warn(did, cid, f'{quiz_key}.explain', 'QUIZ_EXPLAIN_LENGTH',
                         f'{quiz_key}.explain 需为 {quiz_explain_budget["min"]} 至 {quiz_explain_budget["max"]} 字，当前 {len(explain)} 字')
                seen_texts = set()
                for o_idx, opt in enumerate(quiz['options']):
                    text = opt['text']
                    if not quiz_option_budget['min'] <= len(text) <= quiz_option_budget['max']:
                        warn(did, cid, f'{quiz_key}.options[{o_idx}].text',
                             'QUIZ_OPTION_LENGTH',
                             f'{quiz_key} 选项文本需为 {quiz_option_budget["min"]} 至 {quiz_option_budget["max"]} 字，当前 {len(text)} 字')
                    if text in seen_texts:
                        warn(did, cid, f'{quiz_key}.options[{o_idx}].text',
                             'QUIZ_DUPLICATE_OPTION_TEXT',
                             f'{quiz_key} 同题选项文本不得重复：{text}')
                    seen_texts.add(text)
                    scan_hygiene(text, did, cid, f'{quiz_key}.options[{o_idx}].text')
                scan_hygiene(stem, did, cid, f'{quiz_key}.stem')
                scan_hygiene(explain, did, cid, f'{quiz_key}.explain')
                correct = next((opt['text'] for opt in quiz['options']
                                if opt['key'] == quiz['answer']), '')
                wrong_lens = [len(opt['text']) for opt in quiz['options']
                              if opt['key'] != quiz['answer']]
                min_len = BUDGETS['quizAnswerLengthMin']
                ratio_limit = BUDGETS['quizAnswerLengthRatio']
                if (len(correct) >= min_len and wrong_lens
                        and max(wrong_lens) > 0
                        and len(correct) > max(wrong_lens) * ratio_limit):
                    warn(did, cid, f'{quiz_key}.answer', 'QUIZ_ANSWER_LENGTH_BIAS',
                         f'{quiz_key} 正确选项明显长于干扰项，容易靠长度猜中，请平衡选项长度')
            quiz_a = card['quiz_a']
            quiz_b = card['quiz_b']
            if not quiz_a['structural_bad'] and not quiz_b['structural_bad']:
                if quiz_a['stem'] and quiz_b['stem']:
                    similarity = SequenceMatcher(
                        None, quiz_a['stem'], quiz_b['stem']).ratio()
                    if similarity >= BUDGETS['quizStemMaxSimilarity']:
                        warn(did, cid, 'quiz_b.stem', 'QUIZ_STEM_TOO_SIMILAR',
                             f'首学题与变式复习题题干过于相似（相似度 {similarity:.2f}，需小于 0.72）')

        total_questions = sum(answer_dist.values())
        min_questions = BUDGETS['answerBalanceMinQuestions']
        if total_questions >= min_questions:
            over = [key for key in ('A', 'B', 'C')
                    if answer_dist[key] == 0
                    or answer_dist[key] > total_questions * BUDGETS['answerBalanceMaxShare']]
            if over:
                warn(did, '', 'quiz', 'QUIZ_ANSWER_IMBALANCE',
                     '单方向题量不少于 6 题时，A/B/C 每个答案至少出现一次且占比不超过 50%，'
                     f'当前分布 A={answer_dist["A"]}, B={answer_dist["B"]}, C={answer_dist["C"]}')

        stats_domains.append({
            'id': did, 'name': name,
            'moduleCount': len(raw_modules) if isinstance(raw_modules, list) else 0,
            'cardCount': len(raw_cards) if isinstance(raw_cards, list) else 0,
            'answerDistribution': answer_dist,
        })
        if len(errors) == err_before:
            normalized_domains.append(_normalize_domain(
                raw_domain, did, name, modules_parsed, cards_parsed))

    report = {
        'ok': len(errors) == 0 and (not strict or len(warnings) == 0),
        'strict': bool(strict),
        'format': detected_format,
        'domainCount': len(stats_domains),
        'cardCount': sum(item['cardCount'] for item in stats_domains),
        'errors': errors,
        'warnings': warnings,
        'stats': {'domains': stats_domains},
        'normalizedDomains': normalized_domains,
    }
    return report


def public_report(report: dict) -> dict:
    """Serialize a lint report for HTTP/UI consumption (drop normalizedDomains)."""
    stats = copy.deepcopy(report.get('stats') or {'domains': []})
    domains = [{
        'id': item.get('id', ''),
        'name': item.get('name', ''),
        'moduleCount': int(item.get('moduleCount', 0)),
        'cardCount': int(item.get('cardCount', 0)),
    } for item in stats.get('domains', [])]
    return {
        'ok': bool(report.get('ok')),
        'strict': bool(report.get('strict')),
        'format': report.get('format', 'json'),
        'domainCount': int(report.get('domainCount', 0)),
        'cardCount': int(report.get('cardCount', 0)),
        'errors': copy.deepcopy(report.get('errors') or []),
        'warnings': copy.deepcopy(report.get('warnings') or []),
        'stats': stats,
        'domains': domains,
    }


# ---------------------------------------------------------------------------
# Renderers (single source for every spec template)
# ---------------------------------------------------------------------------

def _budget_table_rows():
    def span(key):
        item = BUDGETS[key]
        return f'{item["min"]}–{item["max"]} 字'

    return [
        ('domain.tagline（方向简介）', span('tagline')),
        ('每方向模块数', f'{BUDGETS["modulesPerDomain"]["min"]}–{BUDGETS["modulesPerDomain"]["max"]} 个'),
        ('module.name（模块名称）', span('moduleName')),
        ('module.short_name（模块简称）', span('moduleShortName')),
        ('module.summary（模块导语）', span('moduleSummary')),
        ('每模块卡片数', f'{BUDGETS["cardsPerModule"]["min"]}–{BUDGETS["cardsPerModule"]["max"]} 张'),
        ('card.title（卡片标题）', span('cardTitle')),
        ('card.summary（原理正文）', span('cardSummary')),
        ('card.gotcha（避坑提醒）', span('cardGotcha') + '，且不得与 summary 重复'),
        ('example.bad（反例）', span('exampleBad')),
        ('example.good（正解）', span('exampleGood') + '，且与反例不同'),
        ('keywords（每卡关键词数）', f'{BUDGETS["keywordsPerCard"]["min"]}–{BUDGETS["keywordsPerCard"]["max"]} 个，卡内 term 不重复'),
        ('keyword.term（术语）', span('keywordTerm')),
        ('keyword.def（术语解释）', span('keywordDef')),
        ('quiz 选项数与键', '固定 3 个选项：A、B、C'),
        ('quiz.stem（题干）', span('quizStem')),
        ('quiz.options[].text（选项文本）', span('quizOptionText') + '，同题内不得重复'),
        ('quiz.explain（解析）', span('quizExplain')),
        ('quiz_a 与 quiz_b 题干相似度', '< 0.72（SequenceMatcher.ratio()）'),
        ('正确选项长度偏差', '正确选项 ≥22 字时不得超过最长错误选项长度的 1.85 倍'),
        ('单方向答案均衡', '题量 ≥6 时 A/B/C 均至少出现 1 次且任一选项占比 ≤50%'),
    ]


def _budget_table():
    lines = ['| 字段 | 字数 / 数量预算 |', '| --- | --- |']
    for name, rule in _budget_table_rows():
        lines.append(f'| {name} | {rule} |')
    return '\n'.join(lines)


def render_spec_markdown(base_url='http://127.0.0.1:4173',
                         topics_dir='%LOCALAPPDATA%\\WordPause\\topics',
                         builtin_ids=('agent-dev', 'rag-systems', 'prompt-context')) -> str:
    """Render the authoritative Markdown specification from the single source."""
    builtin_list = '、'.join(f'`{item}`' for item in (builtin_ids or ()))
    example_json = json.dumps(GOLDEN_PACK_EXAMPLE, ensure_ascii=False, indent=2)
    sections = [
        f'# 幕间 · 领域导学外部 Agent 填充规范（v{SPEC_VERSION}）',
        '',
        '本文档由 `topic_spec.py` 单一真源渲染生成，与运行时 `GET /topic-spec` 返回的契约保持一致。'
        '「幕间」本身不内置任何大模型或 API Key，只定义稳定规范、严格校验与幂等入库能力；'
        '知识包由外部 Agent 或网页端大模型按本规范生成。',
        '',
        '## 1. 架构定位与能力边界',
        '',
        '- 单一真源：`topic_spec.py` 同时定义 JSON Schema、字数预算、双级一致性体检与全部文本模板。',
        '- 运行服务：`bridge.py` 默认监听 `' + base_url + '`，提供规范发现、校验、导入与热加载接口。',
        '- 本地文件投递：服务会自动扫描 `' + topics_dir + '/*.json`（以及仓库 `topics/` 目录）。',
        f'- 内置只读方向：{builtin_list or "（无）"}。任何外部知识包使用这些方向 ID 都会被 `BUILTIN_PROTECTED` 硬错误阻断。',
        '- 零噪音原则：不内置任何大模型，不要求用户填写 API Key，不在学习工作区外露第三方开源仓库徽章或内部字段术语。',
        '- 同步语义：重新导入同一 `domain.id` 时默认 `mode: "replace"`，会清理旧卡片但完整保留用户 FSRS 复习进度、答题记录与个人笔记。',
        '',
        '## 2. 桌面 434px 浮窗与纯文本约束',
        '',
        '- 桌面浮窗宽度固定 `434px`，使用 `Qt.PlainText` 渲染中文内容，不会解析 Markdown。',
        '- 固定 3 个选项（`A` / `B` / `C`）可保证浮窗高度不超过 `455px`；禁止 4 选项。',
        '- 所有卡片与题目字段必须是纯文本，禁止出现加粗/下划线等 Markdown 标记、代码块、Markdown 链接或裸 `http://`、`https://` URL。',
        '- 禁止非空 `sources`、`ref_label`、`ref_url` 字段，禁止旧版内部卷标术语。',
        '- 两道题统一称呼为「首学题 (`quiz_a`)」与「变式复习题 (`quiz_b`)」。',
        '',
        '## 3. V2 JSON 字段契约',
        '',
        '顶层结构固定为 `{"version": 2, "domains": [...]}`。字段说明：',
        '',
        '- `domain.id`：小写 kebab-case 稳定 ID，不得含 `..`、`/`、`\\`、`:` 或空白，且不得覆盖内置方向。',
        '- `domain.name`：方向中文名；`domain.tagline`：一句话简介。',
        '- `domain.modules[]`：每项包含 `id`、`order`（整数）、`name`、`short_name`、`summary`。',
        '- `domain.cards[]`：必填 `id`（须以 `{domain.id}:` 开头）、`domain`、`module_id`、`order`（整数）、`code`、`title`、`summary`、`gotcha`。',
        '- `card.example`：`{"bad": "反例文本", "good": "正解文本"}`。',
        '- `card.keywords[]`：`{"term": "术语", "def": "解释"}`，每卡 2–4 个。',
        '- `card.quiz_a` / `card.quiz_b`：均含 `stem`、`options`（3 个 `{"key","text"}`，键固定 `A`/`B`/`C`）、`answer`、`explain`。',
        '- `card.related_ids[]`：同方向已存在卡片 ID，可引用本包或库内既有卡片。',
        '- `card.note`（可选）：初始备注，仅在用户尚未写非空个人笔记时补齐，绝不覆盖用户笔记。',
        '',
        '机器可读 JSON Schema（Draft 2020-12）可通过 `GET ' + base_url + '/topic-spec?format=schema` 获取。',
        '',
        '## 4. 字数预算表',
        '',
        '以下预算同时用于 `strict: true` 体检；所有字段均按去除首尾空白后的字符数计算。',
        '',
        _budget_table(),
        '',
        '## 5. 首学题与变式复习题的设计原则',
        '',
        '- 首学题 (`quiz_a`)：面向首次学习，检验概念辨识、核心直觉或最小判断，帮助用户建立第一印象。',
        '- 变式复习题 (`quiz_b`)：面向迁移与复习，换一个真实场景、边界条件或排障视角考查同一知识点。',
        '- 禁止同题换皮：两题题干 `SequenceMatcher.ratio()` 必须小于 `0.72`，避免只替换个别词语。',
        '- 两题都应提供完整解析 `explain`，说明正确项原因并指出干扰项为何不成立。',
        '',
        '## 6. 干扰项与答案均衡原则',
        '',
        '- 每题固定 3 个选项（A/B/C），干扰项要看似合理、代表真实误区，而不是明显凑数。',
        '- 选项文本长度应大体均衡：正确选项达到 22 字及以上时，不得比最长错误选项长 1.85 倍以上，防止靠长度猜测。',
        '- 单个方向题量达到 6 题及以上时，A/B/C 每个答案至少出现一次，且任一选项占比不超过 50%。',
        '',
        '## 7. 本地 HTTP 直连三步闭环',
        '',
        f'接口根地址：`{base_url}`。POST 请求必须携带同源请求头 `X-Word-Pause: 1` 与 `Content-Type: application/json`。',
        '',
        '1. 读取规范：',
        f'   `GET {base_url}/topic-spec?format=md`（或 `?format=json` 获取机器可读负载，`?format=schema` 获取 JSON Schema）。',
        '2. 体检自检：',
        f'   `POST {base_url}/topic-validate`，请求体 `{{"pack": <V2 JSON 对象>, "strict": true}}`。',
        '   返回 `ok`、`errors`、`warnings`、`stats` 与逐条定位（`domainId` / `cardId` / `field` / `code` / `message`）。'
        '必须迭代修改到 `errors=0` 且 `warnings=0`。',
        '3. 幂等入库：',
        f'   `POST {base_url}/topic-import`，请求体 `{{"pack": <V2 JSON 对象>, "strict": true, "mode": "replace"}}`。',
        '   `mode: "replace"` 清理该方向旧卡片并保留复习进度与笔记；`mode: "merge"` 仅增量更新本次卡片。'
        '校验未通过时接口返回 HTTP 400 与完整 `report`。',
        '',
        '示例（PowerShell）：',
        '',
        '```powershell',
        f'$body = @{{ pack = (Get-Content .\\my-pack.json -Raw | ConvertFrom-Json); strict = $true; mode = "replace" }} | ConvertTo-Json -Depth 20',
        f'Invoke-RestMethod -Method Post -Uri "{base_url}/topic-import" -Headers @{{ "X-Word-Pause" = "1" }} -ContentType "application/json; charset=utf-8" -Body $body',
        '```',
        '',
        '## 8. 本地 topics/*.json 文件投递与免重启热加载',
        '',
        f'- 将校验通过的 V2 JSON 知识包保存到 `{topics_dir}/<domain-id>.json`。',
        f'- 服务运行期间调用 `POST {base_url}/topic-reload`（请求体 `{{}}`，携带 `X-Word-Pause: 1`），无需重启即可加载新增、更新或删除文件对应的方向。',
        '- 文件有语法或结构错误时不会导致进程崩溃，会在响应的 `skippedFiles` 中报告文件名与原因。',
        '- 删除文件后再次调用 `/topic-reload`，对应文件方向会被干净卸载，当前学习偏好自动安全回退。',
        '',
        '## 9. 完整黄金示例',
        '',
        '以下知识包可直接通过 `strict: true` 校验（0 错误、0 告警），可作为字段与文风的完整参照：',
        '',
        '```json',
        example_json,
        '```',
        '',
        '## 10. 常见错误码',
        '',
        '- 硬错误（`errors`）：`EMPTY_INPUT`、`JSON_PARSE_ERROR`、`MARKDOWN_PARSE_ERROR`、`NO_DOMAINS`、`MISSING_FIELD`、`INVALID_DOMAIN_ID`、`DUPLICATE_DOMAIN_ID`、`BUILTIN_PROTECTED`、`EMPTY_MODULES`、`EMPTY_CARDS`、`DUPLICATE_MODULE_ID`、`INVALID_ORDER`、`DUPLICATE_CARD_ID`、`CARD_ID_CONFLICT`、`CARD_DOMAIN_MISMATCH`、`UNKNOWN_MODULE`、`INVALID_KEYWORDS`、`INVALID_EXAMPLE`、`INVALID_RELATED_IDS`、`MISSING_QUIZ`、`INVALID_OPTION_COUNT`、`DUPLICATE_OPTION_KEY`、`ANSWER_NOT_IN_OPTIONS`。',
        '- 告警（`warnings`）：`DOMAIN_ID_NOT_KEBAB`、`CARD_ID_PREFIX`、`MODULE_COUNT`、`MODULE_CARD_COUNT`、`TAGLINE_LENGTH`、`MODULE_NAME_LENGTH`、`MODULE_SHORT_NAME_LENGTH`、`MODULE_SUMMARY_LENGTH`、`CARD_TITLE_LENGTH`、`CARD_SUMMARY_LENGTH`、`CARD_GOTCHA_LENGTH`、`GOTCHA_DUPLICATE_SUMMARY`、`EXAMPLE_LENGTH`、`EXAMPLE_IDENTICAL`、`KEYWORD_COUNT`、`KEYWORD_DUPLICATE`、`KEYWORD_TERM_LENGTH`、`KEYWORD_DEF_LENGTH`、`QUIZ_OPTION_KEYS`、`QUIZ_STEM_LENGTH`、`QUIZ_OPTION_LENGTH`、`QUIZ_DUPLICATE_OPTION_TEXT`、`QUIZ_EXPLAIN_LENGTH`、`QUIZ_STEM_TOO_SIMILAR`、`QUIZ_ANSWER_LENGTH_BIAS`、`QUIZ_ANSWER_IMBALANCE`、`DANGLING_RELATED_ID`、`MARKDOWN_MARKUP`、`RAW_URL`、`INTERNAL_TERM`、`NOISE_REFERENCE_FIELD`。',
        '',
    ]
    return '\n'.join(sections)


def render_agent_brief(base_url='http://127.0.0.1:4173',
                       topics_dir='%LOCALAPPDATA%\\WordPause\\topics',
                       topic_hint='') -> str:
    """One-shot task brief for a local coding Agent."""
    topic_text = topic_hint.strip() if isinstance(topic_hint, str) and topic_hint.strip() else '（请以用户指定主题为准，并自行给出小写 kebab-case 的 domain.id）'
    lines = [
        '你是本地 Coding Agent（Antigravity / Claude Code / Codex / ZCode 等），请为「幕间」领域导学生成并入库一个 V2 JSON 知识包。',
        '',
        f'目标主题：{topic_text}',
        '',
        '步骤 1：读取权威规范',
        f'- 先请求 GET {base_url}/topic-spec?format=md 并完整阅读字数预算与字段契约。',
        f'- 如需机器可读结构：GET {base_url}/topic-spec?format=json 或 ?format=schema。',
        '',
        '步骤 2：按 V2 规范编写知识包',
        '- 顶层为 {"version": 2, "domains": [...]}；domain.id 使用小写 kebab-case，不得占用内置只读方向。',
        '- 每个方向 2–10 个模块，每个模块 2–10 张卡片；card.id 以 {domain.id}: 开头。',
        '- 三项核心约束：桌面 434px 浮窗纯文本（禁止 Markdown 标记、URL、sources/ref_label/ref_url）；'
        '首学题 quiz_a 与变式复习题 quiz_b 认知定位不同且题干相似度 < 0.72；每题固定 A/B/C 三选项，选项长度与答案分布均衡。',
        '- 严格遵守规范中的全部字数预算（domain.tagline、模块名称/简称/导语、card 标题/原理/避坑、example、keywords、quiz 题干/选项/解析）。',
        '',
        '步骤 3：调用校验接口自检（必须 errors=0 且 warnings=0）',
        f'- POST {base_url}/topic-validate',
        '- 请求头：X-Word-Pause: 1；Content-Type: application/json',
        '- 请求体：{"pack": <你的 V2 JSON 对象>, "strict": true}',
        '- 根据返回的 errors / warnings（含 domainId、cardId、field、code、message）逐条修改并重试，直到 ok=true。',
        '',
        '步骤 4：幂等导入',
        f'- POST {base_url}/topic-import',
        '- 请求头：X-Word-Pause: 1；Content-Type: application/json',
        '- 请求体：{"pack": <你的 V2 JSON 对象>, "strict": true, "mode": "replace"}',
        '- 成功即完成更新；再次导入同一 domain.id 会保留用户已有的复习进度与个人笔记。',
        '',
        '若本地服务尚未启动：',
        f'- 将已通过 strict 校验的 V2 JSON 写入 {topics_dir}\\<domain-id>.json（确保目录存在），',
        f'- 启动「幕间」后调用 POST {base_url}/topic-reload（请求头 X-Word-Pause: 1，请求体 {{}}）免重启加载。',
    ]
    return '\n'.join(lines)


def render_llm_prompt(topic_hint='') -> str:
    """Standalone prompt for web LLMs without local network access."""
    topic_text = topic_hint.strip() if isinstance(topic_hint, str) and topic_hint.strip() else '（由用户指定，请先结合主题确定方向名称与 kebab-case ID）'
    example_json = json.dumps(GOLDEN_PACK_EXAMPLE, ensure_ascii=False, indent=2)
    lines = [
        '你是一位课程设计与知识卡片编辑专家。请为桌面学习工具「幕间」编写一个可直接导入 V2 领域知识包 JSON。',
        '',
        f'目标主题：{topic_text}',
        '',
        '输出要求：',
        '1. 只输出一个合法的 JSON 对象，不要输出解释文字、Markdown 标题或代码块围栏。',
        '2. 顶层结构必须为 {"version": 2, "domains": [...]}，包含 1 个方向；每个方向 2–10 个模块，每个模块 2–10 张卡片。',
        '3. 每个方向、模块、卡片、示例、关键词与题目字段都必须遵守下列字数预算：',
    ]
    for name, rule in _budget_table_rows():
        lines.append(f'   - {name}：{rule}')
    lines.extend([
        '',
        '4. 字段契约：',
        '   - domain 字段：id（小写 kebab-case）、name、tagline、modules[]、cards[]。',
        '   - module 字段：id、order（整数）、name、short_name、summary。',
        '   - card 字段：id（必须以 {domain.id}: 开头）、domain、module_id、order（整数）、code、title、summary、gotcha、'
        'example{bad,good}、related_ids[]（仅指向同方向卡片）、keywords[{term,def}]、quiz_a、quiz_b。',
        '   - quiz_a 与 quiz_b 字段：stem、options（固定 3 项，key 依次为 A、B、C，每项 text）、answer（A/B/C）、explain。',
        '',
        '5. 教学内容约束：',
        '   - 所有文案必须是纯文本：禁止 ** 加粗、__ 下划线、``` 代码块、Markdown 链接、http:// 或 https:// URL。',
        '   - 禁止输出 sources、ref_label、ref_url 字段；禁止出现旧版内部卷标术语。',
        '   - 首学题 quiz_a 考查基础概念辨识与核心直觉；变式复习题 quiz_b 考查迁移应用、边界条件或排障视角；两题题干相似度必须低于 0.72，禁止同题换皮。',
        '   - 干扰项要代表真实误区，选项文本长度大体均衡：正确选项达到 22 字及以上时，不得超过最长错误选项的 1.85 倍。',
        '   - 单个方向共 4 张卡片（8 道题）时，A/B/C 每个答案至少出现 1 次且任一选项占比不超过 50%。',
        '   - gotcha 不得与 summary 重复；example.bad 与 example.good 必须不同；卡内 keywords 的 term 不得重复。',
        '   - 严禁出现内部卷标术语，统一使用「首学题」与「变式复习题」表述。',
        '',
        '6. 质量要求：每个字段都用具体、可执行、可验证的中文表达；示例与题目要贴合真实工程场景，避免空泛套话。',
        '',
        '7. 自检清单（提交前逐项核对）：errors=0、warnings=0，所有必填字段齐全，ID 稳定且以 domain.id 加冒号开头，答案分布均衡。',
        '',
        '参考黄金示例（仅作结构与文风参考，请围绕目标主题原创内容）：',
        example_json,
    ])
    return '\n'.join(lines)
