# 幕间 · 领域导学外部 Agent 填充规范（v2.1）

本文档由 `topic_spec.py` 单一真源渲染生成，与运行时 `GET /topic-spec` 返回的契约保持一致。「幕间」本身不内置任何大模型或 API Key，只定义稳定规范、严格校验与幂等入库能力；知识包由外部 Agent 或网页端大模型按本规范生成。

## 1. 架构定位与能力边界

- 单一真源：`topic_spec.py` 同时定义 JSON Schema、字数预算、双级一致性体检与全部文本模板。
- 运行服务：`bridge.py` 默认监听 `http://127.0.0.1:4173`，提供规范发现、校验、导入与热加载接口。
- 本地文件投递：服务会自动扫描 `%LOCALAPPDATA%\WordPause\topics/*.json`（以及仓库 `topics/` 目录）。
- 内置只读方向：`agent-dev`、`rag-systems`、`prompt-context`。任何外部知识包使用这些方向 ID 都会被 `BUILTIN_PROTECTED` 硬错误阻断。
- 零噪音原则：不内置任何大模型，不要求用户填写 API Key，不在学习工作区外露第三方开源仓库徽章或内部字段术语。
- 同步语义：重新导入同一 `domain.id` 时默认 `mode: "replace"`，会清理旧卡片但完整保留用户 FSRS 复习进度、答题记录与个人笔记。

## 2. 桌面 434px 浮窗与纯文本约束

- 桌面浮窗宽度固定 `434px`，使用 `Qt.PlainText` 渲染中文内容，不会解析 Markdown。
- 固定 3 个选项（`A` / `B` / `C`）可保证浮窗高度不超过 `455px`；禁止 4 选项。
- 所有卡片与题目字段必须是纯文本，禁止出现加粗/下划线等 Markdown 标记、代码块、Markdown 链接或裸 `http://`、`https://` URL。
- 禁止非空 `sources`、`ref_label`、`ref_url` 字段，禁止旧版内部卷标术语。
- 两道题统一称呼为「首学题 (`quiz_a`)」与「变式复习题 (`quiz_b`)」。

## 3. V2 JSON 字段契约

顶层结构固定为 `{"version": 2, "domains": [...]}`。字段说明：

- `domain.id`：小写 kebab-case 稳定 ID，不得含 `..`、`/`、`\`、`:` 或空白，且不得覆盖内置方向。
- `domain.name`：方向中文名；`domain.tagline`：一句话简介。
- `domain.modules[]`：每项包含 `id`、`order`（整数）、`name`、`short_name`、`summary`。
- `domain.cards[]`：必填 `id`（须以 `{domain.id}:` 开头）、`domain`、`module_id`、`order`（整数）、`code`、`title`、`summary`、`gotcha`。
- `card.example`：`{"bad": "反例文本", "good": "正解文本"}`。
- `card.keywords[]`：`{"term": "术语", "def": "解释"}`，每卡 2–4 个。
- `card.quiz_a` / `card.quiz_b`：均含 `stem`、`options`（3 个 `{"key","text"}`，键固定 `A`/`B`/`C`）、`answer`、`explain`。
- `card.related_ids[]`：同方向已存在卡片 ID，可引用本包或库内既有卡片。
- `card.note`（可选）：初始备注，仅在用户尚未写非空个人笔记时补齐，绝不覆盖用户笔记。

机器可读 JSON Schema（Draft 2020-12）可通过 `GET http://127.0.0.1:4173/topic-spec?format=schema` 获取。

## 4. 字数预算表

以下预算同时用于 `strict: true` 体检；所有字段均按去除首尾空白后的字符数计算。

| 字段 | 字数 / 数量预算 |
| --- | --- |
| domain.tagline（方向简介） | 8–60 字 |
| 每方向模块数 | 2–10 个 |
| module.name（模块名称） | 2–24 字 |
| module.short_name（模块简称） | 2–8 字 |
| module.summary（模块导语） | 10–60 字 |
| 每模块卡片数 | 2–10 张 |
| card.title（卡片标题） | 4–22 字 |
| card.summary（原理正文） | 50–160 字 |
| card.gotcha（避坑提醒） | 24–100 字，且不得与 summary 重复 |
| example.bad（反例） | 18–110 字 |
| example.good（正解） | 18–110 字，且与反例不同 |
| keywords（每卡关键词数） | 2–4 个，卡内 term 不重复 |
| keyword.term（术语） | 2–16 字 |
| keyword.def（术语解释） | 12–70 字 |
| quiz 选项数与键 | 固定 3 个选项：A、B、C |
| quiz.stem（题干） | 16–85 字 |
| quiz.options[].text（选项文本） | 6–56 字，同题内不得重复 |
| quiz.explain（解析） | 20–95 字 |
| quiz_a 与 quiz_b 题干相似度 | < 0.72（SequenceMatcher.ratio()） |
| 正确选项长度偏差 | 正确选项 ≥22 字时不得超过最长错误选项长度的 1.85 倍 |
| 单方向答案均衡 | 题量 ≥6 时 A/B/C 均至少出现 1 次且任一选项占比 ≤50% |

## 5. 首学题与变式复习题的设计原则

- 首学题 (`quiz_a`)：面向首次学习，检验概念辨识、核心直觉或最小判断，帮助用户建立第一印象。
- 变式复习题 (`quiz_b`)：面向迁移与复习，换一个真实场景、边界条件或排障视角考查同一知识点。
- 禁止同题换皮：两题题干 `SequenceMatcher.ratio()` 必须小于 `0.72`，避免只替换个别词语。
- 两题都应提供完整解析 `explain`，说明正确项原因并指出干扰项为何不成立。

## 6. 干扰项与答案均衡原则

- 每题固定 3 个选项（A/B/C），干扰项要看似合理、代表真实误区，而不是明显凑数。
- 选项文本长度应大体均衡：正确选项达到 22 字及以上时，不得比最长错误选项长 1.85 倍以上，防止靠长度猜测。
- 单个方向题量达到 6 题及以上时，A/B/C 每个答案至少出现一次，且任一选项占比不超过 50%。

## 7. 本地 HTTP 直连三步闭环

接口根地址：`http://127.0.0.1:4173`。POST 请求必须携带同源请求头 `X-Word-Pause: 1` 与 `Content-Type: application/json`。

1. 读取规范：
   `GET http://127.0.0.1:4173/topic-spec?format=md`（或 `?format=json` 获取机器可读负载，`?format=schema` 获取 JSON Schema）。
2. 体检自检：
   `POST http://127.0.0.1:4173/topic-validate`，请求体 `{"pack": <V2 JSON 对象>, "strict": true}`。
   返回 `ok`、`errors`、`warnings`、`stats` 与逐条定位（`domainId` / `cardId` / `field` / `code` / `message`）。必须迭代修改到 `errors=0` 且 `warnings=0`。
3. 幂等入库：
   `POST http://127.0.0.1:4173/topic-import`，请求体 `{"pack": <V2 JSON 对象>, "strict": true, "mode": "replace"}`。
   `mode: "replace"` 清理该方向旧卡片并保留复习进度与笔记；`mode: "merge"` 仅增量更新本次卡片。校验未通过时接口返回 HTTP 400 与完整 `report`。

示例（PowerShell）：

```powershell
$body = @{ pack = (Get-Content .\my-pack.json -Raw | ConvertFrom-Json); strict = $true; mode = "replace" } | ConvertTo-Json -Depth 20
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:4173/topic-import" -Headers @{ "X-Word-Pause" = "1" } -ContentType "application/json; charset=utf-8" -Body $body
```

## 8. 本地 topics/*.json 文件投递与免重启热加载

- 将校验通过的 V2 JSON 知识包保存到 `%LOCALAPPDATA%\WordPause\topics/<domain-id>.json`。
- 服务运行期间调用 `POST http://127.0.0.1:4173/topic-reload`（请求体 `{}`，携带 `X-Word-Pause: 1`），无需重启即可加载新增、更新或删除文件对应的方向。
- 文件有语法或结构错误时不会导致进程崩溃，会在响应的 `skippedFiles` 中报告文件名与原因。
- 删除文件后再次调用 `/topic-reload`，对应文件方向会被干净卸载，当前学习偏好自动安全回退。

## 9. 完整黄金示例

以下知识包可直接通过 `strict: true` 校验（0 错误、0 告警），可作为字段与文风的完整参照：

```json
{
  "version": 2,
  "domains": [
    {
      "id": "k8s-ops",
      "name": "Kubernetes 运维",
      "tagline": "用四节微课掌握容器编排的调度、网络与排障直觉",
      "modules": [
        {
          "id": "m1-core",
          "order": 1,
          "name": "模块一 · 调度与资源",
          "short_name": "调度资源",
          "summary": "从 Pod 请求与限制入手，理解调度器如何挑选节点并保障稳定性。"
        },
        {
          "id": "m2-net",
          "order": 2,
          "name": "模块二 · 网络与发布",
          "short_name": "网络发布",
          "summary": "掌握 Service 流量转发、探针与滚动发布中的常见排障路径。"
        }
      ],
      "cards": [
        {
          "id": "k8s-ops:01",
          "domain": "k8s-ops",
          "module_id": "m1-core",
          "order": 1,
          "code": "01/04",
          "title": "Pod 资源请求与限制",
          "summary": "requests 决定调度器为 Pod 预留的资源下限，limits 约束容器运行时上限。只写 limits 不写 requests 会让调度器低估负载，节点超卖后容易触发驱逐与 OOM。",
          "gotcha": "把 limits 当成 requests 会让资源紧张时 Pod 被优先驱逐，也可能因 CPU 节流导致接口延迟抖动。",
          "example": {
            "bad": "反例：所有 Pod 都只配置 limits 而不配置 requests，节点看起来还有很多余量就继续密集调度。",
            "good": "正解：按压测基线填写 requests 与 limits，并为关键服务设置合理的 QoS 等级与告警阈值。"
          },
          "related_ids": [
            "k8s-ops:02",
            "k8s-ops:04"
          ],
          "keywords": [
            {
              "term": "资源请求",
              "def": "调度器为 Pod 预留的最低 CPU 与内存，是节点准入判断的依据。"
            },
            {
              "term": "资源限制",
              "def": "容器运行时允许使用的资源上限，超出内存限制会被 OOM 终止。"
            },
            {
              "term": "QoS 等级",
              "def": "根据 requests 与 limits 配置划分的 Guaranteed、Burstable 与 BestEffort 三档。"
            }
          ],
          "quiz_a": {
            "stem": "为高优先级支付服务编写 Pod 清单时，希望调度器准确预留资源并降低被驱逐风险，应优先关注哪组字段？",
            "options": [
              {
                "key": "A",
                "text": "同时填写 requests 与 limits，并保持两者数值一致"
              },
              {
                "key": "B",
                "text": "只填写 limits，让调度器在运行时自动推算 requests"
              },
              {
                "key": "C",
                "text": "两项都留空，完全依赖节点剩余资源动态分配"
              }
            ],
            "answer": "A",
            "explain": "requests 参与调度准入，limits 约束运行时上限；两者同时填写且按基线对齐，可获得更稳定的 Guaranteed 或高优先级保障。"
          },
          "quiz_b": {
            "stem": "线上节点频繁出现驱逐，排查发现多个业务 Pod 仅设置了 limits，最可能的原因是什么？",
            "options": [
              {
                "key": "A",
                "text": "节点 kubelet 未安装监控插件，无法统计容器资源用量"
              },
              {
                "key": "B",
                "text": "调度器低估了实际需求，节点发生资源超卖并触发回收"
              },
              {
                "key": "C",
                "text": "Service 负载均衡策略配置错误导致请求集中到单节点"
              }
            ],
            "answer": "B",
            "explain": "只写 limits 时调度器按极小或默认 requests 记账，节点实际占用远超预留，压力上来后 kubelet 会优先驱逐低优先级 Pod。"
          }
        },
        {
          "id": "k8s-ops:02",
          "domain": "k8s-ops",
          "module_id": "m1-core",
          "order": 2,
          "code": "02/04",
          "title": "节点亲和与污点容忍",
          "summary": "nodeSelector 只做简单标签匹配，nodeAffinity 支持更细的表达式与软硬约束，污点与容忍则用来隔离专用节点。排障时要先确认 Pod 是否同时满足亲和与容忍条件。",
          "gotcha": "只看节点标签却忽略污点，Pod 可能一直处于 Pending；硬亲和条件写得过窄也会让扩容无节点可选。",
          "example": {
            "bad": "反例：把 GPU 训练任务的硬亲和标签写死到单台机器，节点维护时任务只能长期 Pending。",
            "good": "正解：用污点隔离专用节点并配置容忍，关键训练任务使用软亲和提高命中率而非绑定单机。"
          },
          "related_ids": [
            "k8s-ops:01"
          ],
          "keywords": [
            {
              "term": "节点亲和",
              "def": "依据节点标签决定 Pod 可调度范围的规则，分为硬约束与软偏好。"
            },
            {
              "term": "污点与容忍",
              "def": "节点通过污点排斥 Pod，只有声明对应容忍的 Pod 才能调度到该节点。"
            },
            {
              "term": "NoSchedule",
              "def": "污点效果之一，阻止新的 Pod 调度到节点，但已运行 Pod 不会被驱逐。"
            }
          ],
          "quiz_a": {
            "stem": "集群准备了带专用污点的 GPU 节点，希望训练 Pod 只能调度其上，未配置容忍的普通服务不受影响，应如何组合配置？",
            "options": [
              {
                "key": "A",
                "text": "给 GPU 节点打污点并让训练 Pod 声明容忍，同时用节点亲和限定目标节点"
              },
              {
                "key": "B",
                "text": "只给训练 Pod 增加 nodeSelector 指向 GPU 标签，不处理节点污点"
              },
              {
                "key": "C",
                "text": "移除 GPU 节点污点，并用反亲和把普通服务全部迁出该节点"
              }
            ],
            "answer": "A",
            "explain": "污点负责拒绝未声明容忍的普通 Pod，亲和负责把训练 Pod 精确引向专用节点，两者配合才能实现隔离与定向调度。"
          },
          "quiz_b": {
            "stem": "一个带 nodeSelector 的 Pod 长时间 Pending，集群节点标签正确但目标节点带有 NoSchedule 污点，最直接的修复是什么？",
            "options": [
              {
                "key": "A",
                "text": "为 Pod 增加与目标节点污点匹配的 toleration 声明"
              },
              {
                "key": "B",
                "text": "删除 Pod 的 nodeSelector 标签并等待调度器自动选择"
              },
              {
                "key": "C",
                "text": "把节点污点效果改为 PreferNoSchedule 后重启 kubelet"
              }
            ],
            "answer": "A",
            "explain": "NoSchedule 污点会阻止没有对应容忍的 Pod 进入节点；补齐 toleration 即可让受控工作负载调度到专用节点。"
          }
        },
        {
          "id": "k8s-ops:03",
          "domain": "k8s-ops",
          "module_id": "m2-net",
          "order": 3,
          "code": "03/04",
          "title": "Service 与会话亲和",
          "summary": "Service 通过标签选择器找到后端 Pod，kube-proxy 用 ClusterIP 与 iptables 或 IPVS 规则转发流量。默认轮询不保证会话粘滞，需要长连接或登录态时再考虑 sessionAffinity。",
          "gotcha": "只看 Service 选择器容易忽略 EndpointSlice 是否为空；Pod 未就绪、命名空间不匹配或端口名写错都会让流量直接超时。",
          "example": {
            "bad": "反例：Deployment 滚动更新后 Pod 标签多加了版本号，而 Service 选择器仍只匹配旧标签，流量全部打到空端点。",
            "good": "正解：统一使用稳定标签选择器，并用 kubectl get endpointslices 确认就绪端点在滚动发布期间持续更新。"
          },
          "related_ids": [
            "k8s-ops:04"
          ],
          "keywords": [
            {
              "term": "Service 选择器",
              "def": "用于匹配后端 Pod 标签的规则，匹配结果决定 Service 的转发目标。"
            },
            {
              "term": "EndpointSlice",
              "def": "记录 Service 对应后端地址与端口的对象，由控制器随 Pod 变化自动维护。"
            },
            {
              "term": "会话亲和",
              "def": "将同一客户端请求固定转发到同一后端 Pod 的粘滞策略，可按客户端 IP 或 Cookie 实现。"
            }
          ],
          "quiz_a": {
            "stem": "登录服务滚动发布后客户端大量超时，排查发现 Service 后端为空且 Pod 均为 Running，最可能的原因是？",
            "options": [
              {
                "key": "A",
                "text": "Pod 的 readinessProbe 未通过，尚未进入 EndpointSlice 就绪列表"
              },
              {
                "key": "B",
                "text": "kube-proxy 使用的转发模式从 iptables 切换成了 IPVS"
              },
              {
                "key": "C",
                "text": "Service 的 clusterIP 网段与节点 PodCIDR 发生重叠"
              }
            ],
            "answer": "A",
            "explain": "Running 不代表已经就绪；readinessProbe 失败时端点为 NotReady，Service 不会转发流量，补充探针配置或恢复应用健康即可。"
          },
          "quiz_b": {
            "stem": "一个无状态接口偶发请求卡顿且部分连接被复用，但业务本身不依赖会话粘滞，最合理的处理方式是哪项？",
            "options": [
              {
                "key": "A",
                "text": "把所有 Pod 的端口改名为 http，使 Service 自动启用长连接复用"
              },
              {
                "key": "B",
                "text": "在 Deployment 中增加副本数并关闭所有探针检查"
              },
              {
                "key": "C",
                "text": "检查后端连接池复用与超时配置，确认会话亲和保持关闭"
              }
            ],
            "answer": "C",
            "explain": "无状态服务应保持请求可分散到任意后端；排查卡顿要聚焦连接池复用与超时设置，而不是盲目开启会话亲和或关闭健康检查。"
          }
        },
        {
          "id": "k8s-ops:04",
          "domain": "k8s-ops",
          "module_id": "m2-net",
          "order": 4,
          "code": "04/04",
          "title": "探针与优雅终止",
          "summary": "livenessProbe 失败会重启容器，readinessProbe 失败只摘除流量，startupProbe 负责慢启动保护。terminationGracePeriodSeconds 内的优雅终止流程决定滚动更新时是否存在请求丢失。",
          "gotcha": "把慢启动服务的存活探针参数设得过激，容器会在预热阶段反复重启；进程提前退出又会让排空中的请求直接断连。",
          "example": {
            "bad": "反例：应用启动需要四十秒，livenessProbe 初始延迟却只有十秒，滚动发布时新 Pod 不断重启。",
            "good": "正解：为慢启动服务设置 startupProbe 或足够初始延迟，并在终止钩子里先拒接新流量再排空连接。"
          },
          "related_ids": [
            "k8s-ops:03",
            "k8s-ops:01"
          ],
          "keywords": [
            {
              "term": "就绪探针",
              "def": "判断容器能否接收流量的健康检查，失败时从 Service 后端摘除而不重启容器。"
            },
            {
              "term": "存活探针",
              "def": "判断容器是否仍在正常运行的检查，连续失败会触发 kubelet 重启容器。"
            },
            {
              "term": "优雅终止",
              "def": "收到终止信号后先停止接收新请求并排空存量连接，再退出容器的优雅退出流程。"
            }
          ],
          "quiz_a": {
            "stem": "一个 Java 服务启动需要四十秒，发布时容器在第十秒就被重启，最合适的调整是哪项？",
            "options": [
              {
                "key": "A",
                "text": "调低 livenessProbe 的失败阈值并缩短探测周期"
              },
              {
                "key": "B",
                "text": "增加 startupProbe 或提高初始延迟，为慢启动留足时间"
              },
              {
                "key": "C",
                "text": "关闭 readinessProbe，让 Service 直接向容器转发流量"
              }
            ],
            "answer": "B",
            "explain": "启动阶段应避免存活探针误杀；使用 startupProbe 或足够的初始延迟，可以等应用真正就绪后再启用存活检查。"
          },
          "quiz_b": {
            "stem": "滚动更新期间旧 Pod 收到终止信号后仍有在途请求偶发失败，哪项改动最有助于避免丢请求？",
            "options": [
              {
                "key": "A",
                "text": "把 terminationGracePeriodSeconds 设置为零，让 Pod 立即释放资源"
              },
              {
                "key": "B",
                "text": "提高 livenessProbe 探测频率，让容器尽快被重启以恢复流量"
              },
              {
                "key": "C",
                "text": "在 preStop 钩子中先等待或拒绝新流量，配合就绪摘除与连接排空"
              }
            ],
            "answer": "C",
            "explain": "优雅终止依赖就绪状态摘除与 preStop 排空的配合，给在途请求留出完成时间；直接缩短终止宽限期或频繁重启只会放大失败。"
          }
        }
      ]
    }
  ]
}
```

## 10. 常见错误码

- 硬错误（`errors`）：`EMPTY_INPUT`、`JSON_PARSE_ERROR`、`MARKDOWN_PARSE_ERROR`、`NO_DOMAINS`、`MISSING_FIELD`、`INVALID_DOMAIN_ID`、`DUPLICATE_DOMAIN_ID`、`BUILTIN_PROTECTED`、`EMPTY_MODULES`、`EMPTY_CARDS`、`DUPLICATE_MODULE_ID`、`INVALID_ORDER`、`DUPLICATE_CARD_ID`、`CARD_ID_CONFLICT`、`CARD_DOMAIN_MISMATCH`、`UNKNOWN_MODULE`、`INVALID_KEYWORDS`、`INVALID_EXAMPLE`、`INVALID_RELATED_IDS`、`MISSING_QUIZ`、`INVALID_OPTION_COUNT`、`DUPLICATE_OPTION_KEY`、`ANSWER_NOT_IN_OPTIONS`。
- 告警（`warnings`）：`DOMAIN_ID_NOT_KEBAB`、`CARD_ID_PREFIX`、`MODULE_COUNT`、`MODULE_CARD_COUNT`、`TAGLINE_LENGTH`、`MODULE_NAME_LENGTH`、`MODULE_SHORT_NAME_LENGTH`、`MODULE_SUMMARY_LENGTH`、`CARD_TITLE_LENGTH`、`CARD_SUMMARY_LENGTH`、`CARD_GOTCHA_LENGTH`、`GOTCHA_DUPLICATE_SUMMARY`、`EXAMPLE_LENGTH`、`EXAMPLE_IDENTICAL`、`KEYWORD_COUNT`、`KEYWORD_DUPLICATE`、`KEYWORD_TERM_LENGTH`、`KEYWORD_DEF_LENGTH`、`QUIZ_OPTION_KEYS`、`QUIZ_STEM_LENGTH`、`QUIZ_OPTION_LENGTH`、`QUIZ_DUPLICATE_OPTION_TEXT`、`QUIZ_EXPLAIN_LENGTH`、`QUIZ_STEM_TOO_SIMILAR`、`QUIZ_ANSWER_LENGTH_BIAS`、`QUIZ_ANSWER_IMBALANCE`、`DANGLING_RELATED_ID`、`MARKDOWN_MARKUP`、`RAW_URL`、`INTERNAL_TERM`、`NOISE_REFERENCE_FIELD`。
