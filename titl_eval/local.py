"""CPU-only task signals. Do not interpret the number of hits as a performance grade."""

import re
import unicodedata
from collections import defaultdict

from . import ai_fluency_core as af
from .codefluent_core import BEHAVIORS
from .codefluent_verify import compute_conversation_verification
from .hva_core import validate_dialogue

ENGINE = "local"
VERSION = "local-1"
# These rules supplement the upstream indicators. They do not reproduce an LLM rubric.
GOAL = (
    r"做成|给出|需要.{1,18}(?:报告|清单|解释)|到底.{0,10}什么|(?:口径|数据|来源).{1,24}还是|我要|我想(?:做|要|让)|目标是"
    r"|目的是|帮我|给我|请.{0,16}(?:做|给|列|写|把|用|算|查)|分析|比较|对比|生成|查一下|算一下|核对|核验|统计|设计|实现|修复|排查"
    r"|解释|推导|估算|画一|写一|总结|输出|改成|整理|列出|验证|部署|做个|做一|计算|\b(?:my goal|i need"
    r"|please build)\b"
)
CONTEXT = (
    r"按照|根据|限定|只能|只要|仅限|不要|不能|不得|必须|不超过|低于|至少|至多|保留|限制|预算|以.{1,30}为准|不允许|不考虑"
    r"|用.{1,24}(?:方法|口径|模型|语言)|为了"
)
DONE = (
    r"验收|通过.{0,16}测试|测试.{0,12}通过|预期(?:结果|输出)|合格标准|误差.{0,10}(?:小于|以内|不超过)|(?:开销|耗时|成本"
    r"|延迟).{0,12}(?:低于|小于|不超过)"
)
FORMAT = (
    r"表格|清单|列表|代码块|分点|分条|流程图|折线图|柱状图|曲线|横坐标|纵坐标|在线版|字以内|格式|按列|\b(?:jsonl?|csv|yaml"
    r"|markdown|table|bullet points?|numbered list|checklist|diagram|formatted as"
    r"|in .{1,8} words|as a chart)\b"
)
EXAMPLE = (
    r"比如说|例如|举个例子|示例如下|样例如下|输入.{0,45}(?:输出|返回)|以.{1,28}为例|\b(?:for example|such as"
    r"|e\.g\.|here.s an example|sample (?:input|output)|example:)"
)
INTERACTION = (
    r"不准|禁止(?:调用|使用|访问)|只(?:许|能)(?:用|调用|看)|先.{1,45}(?:再|然后)|一步一步|逐步|先别|先不|暂时不要|等我确认|问我"
    r"|直接给|先给.{0,8}方案|分步|\b(?:step.by.step|ask me|push back|before you|wait for"
    r"|first.{1,55}then|do not proceed|only respond|don.t implement|one at a time)\b"
)
FACT = (
    r"不是.{1,42}(?:的|了)吗|(?:定义|口径|单位|来源|时间范围).{1,24}还是|是否正确|有没有依据|事实核查|核实|核对|核验|验证一下|查证"
    r"|确认一下|复核|有依据|证据呢|引用|(?:给|找|附|提供|标明|列).{0,10}(?:出处|来源|链接)|(?:原文|论文).{0,8}链接|数据来源"
    r"|准确吗|对不对|是否属实|真的吗|确定吗|有出处|能证明|\b(?:verify|double.check|fact.check|cross.check"
    r"|are you sure|is (?:that|this) (?:true|accurate|correct)|cite|sources?|evidence"
    r"|check (?:the )?docs)\b"
)
REASON = (
    r"你(?:为什么|怎么|为啥|凭什么)|为什么.{0,15}(?:你|选|推荐|判断)|怎么(?:得出|推出来|算出)|理由呢|依据(?:呢|是什么|[?？])"
    r"|凭什么|逻辑(?:呢|是)|合理吗|\b(?:why (?:did|do|would|are) you|why (?:use|not|choose)"
    r"|how did you|your reasoning|what made you|explain (?:your|the rationale)"
    r"|trade.offs?)\b"
)
MISSING = (
    r"补充.{0,8}(?:一点|信息|条件|背景)|忘了说|之前没说|实际情况|我(?:们)?(?:这边|这里|用的是|的环境|公司|手上)|日志(?:显示|如下)"
    r"|报错如下|\b(?:forgot to mention|our (?:setup|system|server|environment|app|stack)"
    r"|we.re using|we use|logs? (?:show|say)|stack trace|it turns out|in production)\b"
)
PIVOT = (
    r"换(?:个|种|一个|一种)?(?:思路|方法|方案|策略|工具)|改用|改走|重新开始|放弃.{0,25}(?:改|用|换)|别用.{0,28}(?:用|换)"
    r"|不用.{1,22}改|\b(?:switch to|different approach|try .{1,30} instead|start (?:over"
    r"|from scratch)|scrap that|rethink the approach|different strategy)\b"
)
BUILD = (
    r"基于(?:你|刚才|上述|以上|前面|这个)|沿用|按你|就用这个|照你|接着|在此基础|再用.{0,10}结果|这么说|那么根据"
    r"|\b(?:based on (?:that|this|your)|using (?:that|your|this)|building on|now that"
    r"|take that|as you suggested|extend (?:it|that|this)|given (?:that|your))\b"
)
FIX = (
    r"(?<!对)不对(?![吗么])|有误|错了|漏掉|漏了|忽略了|没考虑|没回答|搞反|说反|没说清|搞错|算错|并没有|我要的(?:是|不)|我的意思"
    r"|我说的是|不是.{1,30}而是|\b(?:you (?:missed|forgot|overlooked)|still (?:broken|fails"
    r"|getting)|didn.t work|that.s (?:incorrect|wrong)|not what i (?:asked|meant))\b"
)
FEEDBACK = (
    r"说得对|说的对|有道理|这样可以|没错|正确了|很好|这不行|不合适|不符合|不合理|还是不行|没有解决|还在报错|\b(?:looks good"
    r"|works now|that (?:worked|works)|good (?:catch|point|analysis)|confirmed|exactly"
    r"|that.s (?:right|correct|it)|won.t work|i see|fails? again)\b"
)
REFINE = (
    r"做成|调整为|请再|重新来|重算|重新(?:写|算|做|生成|计算|设计|分析)|改成|再加|加上|删掉|去掉|补上|替换|刚才.{0,18}(?:还|但)"
    r"|再精简|再具体|\b(?:change (?:it|that|the)|replace .{1,30} with|revise|instead of"
    r"|make it (?:shorter|longer|more)|you didn.t|what about|concerned about)\b"
)
ACK = (
    r"(?:我|刚才|刚刚|前面|之前|上一条|上次|上面).{0,32}(?:有误|不准确|不合适|不严谨|误解|误读|说错|弄错|搞错|算错|写错|讲偏|漏掉"
    r"|漏了|疏忽|忽略了|不正确)|\b(?:i (?:was wrong|misread|misunderstood|missed|overlooked"
    r"|made a mistake)|my (?:previous )?(?:answer|response|calculation) was (?:wrong"
    r"|incorrect))\b"
)


def unpack(raw):
    """Side data is only accepted for the offline engine. Nothing here runs a command."""
    if not isinstance(raw, dict) or raw.keys() - {"id", "messages", "tool_events", "checks"}:
        raise ValueError("Unexpected local session fields")
    session = validate_dialogue({k: raw.get(k) for k in ("id", "messages")})
    events = raw.get("tool_events", [])
    if not isinstance(events, list) or len(events) > 10000:
        raise ValueError("Invalid tool events")
    names, commands = [], []
    for event in events:
        if not isinstance(event, dict) or event.keys() - {"name", "command"}:
            raise ValueError("Malformed tool event")
        name, command = event.get("name"), event.get("command", "")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 128
            or not isinstance(command, str)
            or len(command) > 8192
        ):
            raise ValueError("Invalid tool metadata")
        names.append(name)
        commands.append(command)
    if sum(map(len, commands)) > 200000:
        raise ValueError("Too many command characters")
    tools = compute_conversation_verification([{"tool_names": names, "bash_commands": commands}])
    if not tools["edits_count"]:
        tools["review_before_accept_rate"] = None
    if not tools["commits_count"]:
        tools["test_before_commit_rate"] = None
    tools["events"] = len(names)
    change = observed_change(session["messages"], raw["checks"]) if "checks" in raw else None
    return session, tools, change


def observed_change(messages, checks):
    """Two existing snapshots from the same frozen suite. Never a counterfactual."""
    if not isinstance(checks, list) or len(checks) != 2:
        raise ValueError("Provide exactly two acceptance snapshots")
    positions = {m["id"]: i for i, m in enumerate(messages) if m["role"] == "assistant"}
    for row in checks:
        if (
            not isinstance(row, dict)
            or row.keys() != {"message_id", "suite", "passed"}
            or not isinstance(row["message_id"], str)
            or row["message_id"] not in positions
            or not isinstance(row["suite"], str)
            or not row["suite"].strip()
            or not isinstance(row["passed"], dict)
            or not 0 < len(row["passed"]) <= 10000
            or not all(
                isinstance(k, str) and k.strip() and type(v) is bool
                for k, v in row["passed"].items()
            )
        ):
            raise ValueError("Invalid check data")
    first, last = checks
    lo, hi = (positions[r["message_id"]] for r in checks)
    between = [
        m["id"] for m in messages[lo + 1 : hi] if m["role"] == "user" and m["content"].strip()
    ]
    a, b = first["passed"], last["passed"]
    if not between or first["suite"] != last["suite"] or a.keys() != b.keys():
        raise ValueError("Need a user intervention and identical check suite and IDs")
    return {
        "from": first["message_id"],
        "to": last["message_id"],
        "user_ids": between,
        "checks": len(a),
        "fixed": sum(not a[k] and b[k] for k in a),
        "regressed": sum(a[k] and not b[k] for k in a),
        "pass_rate_change_pp": round(100 * (sum(b.values()) - sum(a.values())) / len(a), 4),
    }


def scan(session, tools, change):
    """Emit only message references. A lack of matches has no negative interpretation."""
    hits = defaultdict(list)
    briefs = []
    corrections = []
    acknowledgments = []
    user_count = 0
    previous = None
    clipped = []
    for m in session["messages"]:
        if m["role"] == "assistant" and previous and m["content"].strip():
            if re.search(ACK, m["content"][:240], re.I):
                acknowledgments.append({"user": previous, "assistant": m["id"]})
            previous = None
        if m["role"] != "user" or not m["content"].strip():
            continue
        user_count += 1
        previous = m["id"]
        raw = unicodedata.normalize("NFKC", m["content"])
        # Bound regex work even if a pasted log is extremely long.
        stripped = re.sub(
            r"(?ms)^>[^\n]*|(?:~~~|```).*?(?:~~~|```|\Z)|<pasted_content\b.*?(?:</pasted_content[^>]*>|\Z)",
            " ",
            raw,
        ).strip()
        cleaned = af._v2_human_text(stripped[:4096])
        t = af._v2_own_words(cleaned).strip()
        if t != raw.strip():
            clipped.append(previous)
        # A short, explicit question can follow a pasted document. Keep it separate.
        if t and len(t) < len(stripped):
            tail = re.split(r"[。！!\n]", stripped[-200:])[-1].strip()
            if (
                tail
                and len(tail) <= 120
                and tail not in t
                and re.search(r"(?:[?？]|对不对|是否正确|准确吗|求证|请核实|请核对)$", tail)
            ):
                t += "\n" + tail
        if not t:
            continue

        def cue(pattern, text=t):
            return bool(re.search(pattern, text, re.I))

        goal, context, done = af._v2_brief_parts(t)
        goal, context, done = goal or cue(GOAL), context or cue(CONTEXT), done or cue(DONE)
        if goal or context or done:
            briefs.append({"id": previous, "goal": goal, "context": context, "acceptance": done})
        follow = user_count > 1
        exact = af._v2_correction(t, corrections) if follow else None
        correction = cue(FIX) or exact is not None
        if correction:
            corrections.append({"id": previous, "upstream_exact": exact})
        pivot = follow and cue(PIVOT)
        flags = (
            correction or (follow and (cue(REFINE) or pivot)),
            goal,
            cue(FORMAT),
            cue(EXAMPLE),
            cue(INTERACTION) or bool(af._V2_PLAN_RE.search(t)),
            cue(FACT),
            cue(REASON) or (follow and cue(r"^(为什么|为何|为啥)(?:呢|啊)?[?？]")),
            follow and cue(MISSING),
            pivot,
            follow and cue(BUILD),
            correction or (follow and cue(FEEDBACK)),
        )
        for key, hit in zip(BEHAVIORS, flags, strict=True):
            if hit:
                hits[key].append(previous)
    return {
        "version": VERSION,
        "user_turns": user_count,
        "shortened_ids": clipped,
        "behavior_message_ids": {k: hits.get(k) for k in BEHAVIORS},
        "observed_categories": len(hits),
        "briefs": briefs,
        "correction_candidates": corrections,
        "assistant_acknowledgments": acknowledgments,
        "tool_verification": tools,
        "observed_change": change,
    }
