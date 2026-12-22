#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
search.verify - 判断搜索候选与本地歌曲是否为同一录音。

宁可漏配也不错配：标题、歌手、版本、时长任一明显冲突即拒绝，
证据不足（如歌手未知且没有时长佐证）同样拒绝。
"""

import difflib
import re
import unicodedata

from .lyric_tools import convert_text

# lyric_tools 的字表较小；这里补充歌名 / 歌手常用字，仅用于比对，不影响写入内容
_EXTRA_T2S = str.maketrans(
    "闊愛聽見戀夢淚覺憶別離歲遠邊還熱燈燒煙獨獻現環瑤畫當發盡睜礙祕種稱穩窩筆"
    "簡糾純紙結絕綠維網緊緣編緩縱總織繞繼續羅聖聲聯職腦臉與舊華葉萬蓋薩藍藝蘇"
    "蘭虛號蟲蠻衛裝補複襲觀規視親記許訴詞試詩誰課調談請論諾謊謝證識譜護變讚豈"
    "貓貝負財貧貪貴費資賓賣質賴贏趕跡踐軌軍軟較載輕輩輪轉辦農適遊運達違遲選遺"
    "邁鄧鄭醜釋針鈴鍵鎮鏡鑽開閃閱闖際隱雙雜雛靈響頭頻願顧類飄飾駛騎騙驕鬆鬥鬧"
    "魚鮮鳳鳴鴻麥黃點黨齊倫傑強彈彌後徑從復徹徵態慣慶憂懷懶應懼戰戲戶拋挾捨掃"
    "掛採揚換損搖擁擇擊擋據擺攔攝敗敘數斷無曉曆朧條楊極榮樣樹橋機檢歡歐歷殘殺"
    "決況淒淨淺湧準溫滅滿漁漸潔潛濃濕灣灑為牆獎壞壯壽夠奪奮妝婦媽嬌孫學寧寶實"
    "寫寬對尋導將屆屬島嶼帶幫幹幾庫廢廣廳異棄張塵墜場塊報壓嘆嘗嗎嘯噴囂圍園圓"
    "國圖團喚單嚇啟員問劃則剛創劇劍勁動務勝勞勢勵區協卻參叢吳呂凍凱刪兩內冊佔"
    "併侶側傘備債僅傾儘億優兒",
    "阔爱听见恋梦泪觉忆别离岁远边还热灯烧烟独献现环瑶画当发尽睁碍秘种称稳窝笔"
    "简纠纯纸结绝绿维网紧缘编缓纵总织绕继续罗圣声联职脑脸与旧华叶万盖萨蓝艺苏"
    "兰虚号虫蛮卫装补复袭观规视亲记许诉词试诗谁课调谈请论诺谎谢证识谱护变赞岂"
    "猫贝负财贫贪贵费资宾卖质赖赢赶迹践轨军软较载轻辈轮转办农适游运达违迟选遗"
    "迈邓郑丑释针铃键镇镜钻开闪阅闯际隐双杂雏灵响头频愿顾类飘饰驶骑骗骄松斗闹"
    "鱼鲜凤鸣鸿麦黄点党齐伦杰强弹弥后径从复彻征态惯庆忧怀懒应惧战戏户抛挟舍扫"
    "挂采扬换损摇拥择击挡据摆拦摄败叙数断无晓历胧条杨极荣样树桥机检欢欧历残杀"
    "决况凄净浅涌准温灭满渔渐洁潜浓湿湾洒为墙奖坏壮寿够夺奋妆妇妈娇孙学宁宝实"
    "写宽对寻导将届属岛屿带帮干几库废广厅异弃张尘坠场块报压叹尝吗啸喷嚣围园圆"
    "国图团唤单吓启员问划则刚创剧剑劲动务胜劳势励区协却参丛吴吕冻凯删两内册占"
    "并侣侧伞备债仅倾尽亿优儿",
)

_UNKNOWN_ARTISTS = {
    "", "未知", "未知歌手", "未知艺术家", "佚名", "unknown", "unknownartist",
}
VARIOUS_ARTISTS = {
    "群星", "华语群星", "合辑", "variousartists", "various", "va",
}

# 版本标记：两侧标记集合必须一致，否则视为不同录音
_VERSION_MARKERS = [
    ("live", r"\blive\b|现场|演唱会|音乐会"),
    ("instrumental", r"\binstrumental\b|\binst\b|\bkaraoke\b|\boff\s*vocal\b|伴奏|纯音乐|卡拉ok"),
    ("dj", r"\bdj\b|舞曲版"),
    ("remix", r"\bremix\b|\brmx\b|混音"),
    ("cover", r"\bcover\b|翻唱|翻自|原唱|原曲"),
    ("acoustic", r"\bacoustic\b|\bunplugged\b|不插电|吉他版|钢琴版"),
    ("demo", r"\bdemo\b|试听版|小样"),
    ("speed", r"\bsped\s*up\b|\bslowed\b|\bnightcore\b|加速|减速|慢速|倍速|\d\.\d+x"),
    ("clip", r"片段|铃声|剪辑版|抖音版|\bringtone\b"),
    ("female", r"女声|女生版|女版"),
    ("male", r"男声|男生版|男版"),
]
_VERSION_MARKERS = [(k, re.compile(p, re.ASCII)) for k, p in _VERSION_MARKERS]

_BRACKET_RE = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]|【([^【】]*)】|《([^《》]*)》|<([^<>]*)>")
# 酷我等平台的“歌名-《影视剧》插曲”
_SOUNDTRACK_RE = re.compile(r"^(.*[^\s\-–—])\s*[-–—]\s*(《[^《》]*》.*)$")
_FEAT_RE = re.compile(r"(?:^|\s)(?:feat|ft|featuring)\b\.?\s*(.*)$")
_TRAILING_MARKER_RE = re.compile(
    r"^(.+?)[\s\-_]+((?:live|remix|demo|instrumental|acoustic|karaoke)(?:\s*(?:version|ver\.?|版))?"
    r"|[^\s\-_]*(?:现场版|伴奏版?|dj版|翻唱版?|混音版?))$"
)
_ARTIST_SPLIT_RE = re.compile(
    r"\s*(?:/|、|,|;|&|\||\+|×|\s+x\s+|\s+(?:feat|ft|featuring)\b\.?\s*|\s+vs\.?\s+)\s*"
)
_PART_RE = re.compile(r"\d+|[上中下](?=$|[部集篇])")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")

DURATION_LIMIT_MS = 15000
DURATION_CLOSE_MS = 3000


def _fold(value):
    text = unicodedata.normalize("NFKC", str(value or "")).lower().strip()
    return convert_text(text, "traditionalToSimplified").translate(_EXTRA_T2S)


def _compact(text):
    """去掉标点和空白；若全为符号（如标题「?」）则保留原文。"""
    out = "".join(ch for ch in text if ch.isalnum())
    return out or re.sub(r"\s+", "", text)


def norm(value):
    return _compact(_fold(value))


class _Title:
    __slots__ = ("base", "markers", "parts")

    def __init__(self, raw):
        text = _fold(raw)
        qualifiers = []

        def _take(match):
            inner = next((g for g in match.groups() if g is not None), "")
            qualifiers.append(inner)
            return " "

        soundtrack = _SOUNDTRACK_RE.match(text)
        if soundtrack:
            text = soundtrack.group(1)
            qualifiers.append(soundtrack.group(2))
        stripped = _BRACKET_RE.sub(_take, text).strip()
        # 整个标题都在括号里（如《晴天》）：括号内才是歌名
        if not _compact(stripped) or not any(c.isalnum() for c in stripped):
            if qualifiers:
                stripped = qualifiers.pop(1 if soundtrack and len(qualifiers) > 1 else 0)
            else:
                stripped = text
        feat = _FEAT_RE.search(stripped)
        if feat and stripped[:feat.start()].strip():
            stripped = stripped[:feat.start()].strip()
        # “歌名 - Live at XX”：仅当后缀是版本说明时才剥离
        head, sep, tail = stripped.rpartition(" - ")
        if sep and head.strip() and _markers(tail):
            qualifiers.append(tail)
            stripped = head
        trailing = _TRAILING_MARKER_RE.match(stripped.strip())
        if trailing:
            stripped = trailing.group(1)
            qualifiers.append(trailing.group(2))
        self.base = _compact(stripped)
        joined = " ".join(q for q in qualifiers if not _FEAT_RE.search(q))
        self.markers = _markers(joined)
        self.parts = set(_PART_RE.findall(joined))


def _markers(text):
    return {key for key, pattern in _VERSION_MARKERS if pattern.search(text)}


def artist_set(value):
    names = set()
    for name in _ARTIST_SPLIT_RE.split(_fold(value)):
        compact = _compact(_BRACKET_RE.sub(" ", name)) or _compact(name)
        if compact and compact not in _UNKNOWN_ARTISTS:
            names.add(compact)
    return names


def _artist_score(local, remote):
    """返回 0~1；0 表示冲突，None 表示无法比较。"""
    local = local - VARIOUS_ARTISTS
    remote = remote - VARIOUS_ARTISTS
    if not local or not remote:
        return None
    common = local & remote
    if common:
        return 0.8 + 0.2 * len(common) / len(local | remote)
    # “周杰伦JayChou” 与 “周杰伦”
    for a in local:
        for b in remote:
            short, long_ = sorted((a, b), key=len)
            rest = long_.replace(short, "", 1)
            if len(short) >= 2 and short in long_ and rest and \
                    bool(_CJK_RE.search(short)) != bool(_CJK_RE.search(rest)):
                return 0.8
    # 一侧中文一侧外文，可能是同一人的译名
    if bool(_CJK_RE.search("".join(local))) != bool(_CJK_RE.search("".join(remote))):
        return None
    return 0.0


def _title_score(local, remote):
    if not local.base or not remote.base:
        return 0.0
    if local.base == remote.base:
        return 1.0
    if re.findall(r"\d+", local.base) != re.findall(r"\d+", remote.base):
        return 0.0
    if min(len(local.base), len(remote.base)) < 5:
        return 0.0
    ratio = difflib.SequenceMatcher(None, local.base, remote.base).ratio()
    return ratio if ratio >= 0.85 else 0.0


def _same_version(local, remote, local_album, remote_album):
    if local.markers - {"live"} != remote.markers - {"live"}:
        return False
    # 现场专辑里的曲目标题常不带 Live，需结合专辑名判断
    local_live = "live" in local.markers or "live" in _markers(_fold(local_album))
    remote_live = "live" in remote.markers or "live" in _markers(_fold(remote_album))
    if local_live == remote_live:
        return True
    return local.markers == remote.markers and not (local_album and remote_album)


def _to_int(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def evaluate(song, candidate):
    """返回 (score, reason)。score 为 0 表示拒绝，reason 为拒绝原因。"""
    local, remote = _Title(song.get("title")), _Title(candidate.get("title"))
    title = _title_score(local, remote)
    if not title:
        return 0.0, "标题不一致"
    if not _same_version(local, remote, song.get("album"), candidate.get("album")):
        return 0.0, "版本不一致"
    if local.parts and remote.parts and local.parts != remote.parts:
        return 0.0, "版本不一致"

    artist = _artist_score(artist_set(song.get("artist")),
                           artist_set(candidate.get("artist")))
    if artist == 0.0:
        return 0.0, "歌手不一致"

    local_album, remote_album = norm(song.get("album")), norm(candidate.get("album"))
    same_album = bool(local_album) and local_album == remote_album

    local_ms, remote_ms = _to_int(song.get("duration")), _to_int(candidate.get("duration"))
    delta = abs(local_ms - remote_ms) if local_ms > 0 and remote_ms > 0 else None
    if delta is not None and delta > DURATION_LIMIT_MS * (2 if same_album else 1):
        return 0.0, "时长不一致"
    close = delta is not None and delta <= DURATION_CLOSE_MS

    # 译名无从核对，而翻唱常用原版伴奏、时长相同：两侧歌手都已知时还须专辑一致
    both_known = bool(artist_set(song.get("artist")) - VARIOUS_ARTISTS
                      and artist_set(candidate.get("artist")) - VARIOUS_ARTISTS)
    if artist is None and not (title == 1.0 and close and (same_album or not both_known)):
        return 0.0, "歌手无法确认"
    if title < 1.0 and not close:
        return 0.0, "标题不一致"

    duration = 0.5 if delta is None else max(0.0, 1.0 - delta / (2.0 * DURATION_LIMIT_MS))
    score = (0.4 * title + 0.3 * (0.4 if artist is None else artist)
             + 0.2 * duration + 0.1 * (1.0 if same_album else 0.0))
    return score, ""


def references_from_filename(name, song):
    """文件名 → 可能的 {title, artist} 解读（歌手-歌名 / 歌名-歌手 / 仅歌名）。"""
    base = {"album": "", "duration": song.get("duration")}
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", name) if p.strip()]
    if len(parts) < 2:
        parts = [p.strip() for p in re.split(r"[-–—_]", name, maxsplit=1) if p.strip()]
    if len(parts) < 2:
        return [dict(base, title=name, artist=song.get("artist")),
                dict(base, title=name, artist="")]
    first, rest = parts[0], " - ".join(parts[1:])
    refs = [dict(base, title=rest, artist=first),
            dict(base, title=" - ".join(parts[:-1]), artist=parts[-1])]
    return refs


def best_score(references, candidate):
    """对多种解读取最高分。返回 (score, reason)。"""
    results = [evaluate(ref, candidate) for ref in references]
    return max(results, key=lambda r: r[0]) if results else (0.0, "无匹配信息")


def search_title(title):
    """重试搜索用的精简标题：去掉括号说明与 feat，保留版本标记所在的括号。"""
    text = unicodedata.normalize("NFKC", str(title or ""))

    def _strip(match):
        return match.group(0) if _markers(_fold(match.group(0))) else " "

    cleaned = re.sub(r"\s+", " ", _BRACKET_RE.sub(_strip, text)).strip()
    cleaned = re.sub(r"(?i)\s+(?:feat|ft|featuring)\b.*$", "", cleaned).strip()
    return cleaned or text.strip()
