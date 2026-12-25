# FnMusicEnhance · 飞牛音乐增强

给飞牛音乐（trim.music）补上原生不具备的能力，一个应用包包含两部分：

- **在线音乐**：反向代理接管飞牛音乐后端 socket，把网易云音乐（唯一在线音源）注入飞牛音乐 App——在线搜索、播放、扫码登录、每日推荐、红心/歌单同步、播放历史、下载归档、播放缓存与预取、按网络音质策略、本地曲库优先。
- **移动端增强接口**：独立 unix socket + nginx `/music-enhance/`，为手机端 FeiNiuMusic 提供文件夹视图、歌词/封面/实体编辑、五平台数据源搜索与批量匹配、歌单导入。

- 依赖应用：`trim.music`、`trim.music:python312`
- 两部分互相独立：在线音乐可在安装向导 / 应用设置里关闭；关闭后不接管 socket、不安装音源依赖，只保留移动端增强接口。任一部分启动失败只回滚它自己，另一部分照常运行
- 停止 / 卸载时自动把 `/var/run/trim_music.socket` 还原给飞牛官方后端，原功能不受影响
- 桌面入口「飞牛音乐增强」：扫码登录与全部配置都在管理页完成

## 功能

### 在线音乐

| 功能 | 说明 |
| --- | --- |
| 在线搜索 | 飞牛音乐 App 搜索时并发查询网易云，在线结果注入官方结果列表（本地结果不受影响） |
| 在线播放 | 302 直连 CDN / NAS 中转落缓存 / 本地文件直出；客户端不支持的格式以 HLS 转码兜底 |
| 扫码登录 | 管理页展示二维码，手机网易云扫码；凭证只保存在本机，仅管理员可操作 |
| 每日推荐 | 抓取网易云官方日推注入歌单列表；另有「本地每日推荐」每天从曲库随机抽 N 首 |
| 歌单 | 我的歌单 / 推荐 / 排行榜 / 分类 / 新碟 / 私人 FM 等口径，支持手动排序、曲目缓存秒开、每日定时刷新 |
| 收藏与历史 | 红心同步网易云「我喜欢的音乐」；在线收藏本地归档；播放历史上报与查询 |
| 下载 | 收藏自动下载（可关）、后台下载任务、管理页查看任务 |
| 音质策略 | 局域网 / 非局域网两档独立设置，按客户端网络自动选择；账号无对应权益时自动降档，不导致播放失败 |
| 本地优先 | 在线曲目优先匹配本地同名文件，命中且音质合适时直接读本地 |
| 预取与缓存 | 下一首预取、播放缓存容量上限（默认 10GB）自动淘汰、封面 CDN 缩图 |
| 自愈 | 看门狗轮询：代理被杀 / socket 接管丢失时自动恢复 |
| 提醒 | PushPlus 推送（可选）：登录态失效、掉登录、登录成功、VIP 临期 |

### 移动端增强接口（原有能力，详见下文接口文档）

- **歌词修改**：读取 / 编辑 / 保存歌词
- **歌手 / 专辑编辑**：改名、写封面、创建实体
- **文件夹视图**：按 NAS 目录层级浏览音乐，支持排序、分页、随机播放、递归搜索、CUE 整轨拆分
- **数据源搜索**：网易云 / QQ / 酷狗 / 汽水 / Apple 五平台歌曲信息、歌词、封面一键匹配，批量匹配、播放无歌词自动搜索
- **歌单导入**：按歌单批量匹配写入曲库
- **批量刷新**：全库歌曲元数据、歌手/专辑封面批量刷新

## 运行架构

```
飞牛音乐 App ──► /var/run/trim_music.socket
                     │ 由本应用接管（官方后端被移到底下的 upstream）
                     ▼
             proxy（FastAPI，root）
              ├─ 本地曲目 / 官方接口 ──► /var/run/trim_music_upstream.socket
              ├─ 在线音源 ──► musicbox-service 127.0.0.1:8770（降权运行）
              └─ 管理页 ui.sock ──► 飞牛桌面「飞牛音乐增强」（/app/FnMusicEnhance）

手机 App（FeiNiuMusic）──► nginx /music-enhance/ ──► app/server（/var/run/fnmusic_enhance.sock）
```

- 接管是幂等的：先探测目标 socket 身份（官方 / 代理 / 残留）再动作，绝不误删官方活 socket
- 增强接口（`app/server`）只依赖 Python 标准库，不需要虚拟环境；pip 依赖装不上只影响在线音乐与管理页，不会让安装失败
- 启动时先起增强接口，再起在线部分；在线部分失败（例如飞牛音乐尚未启动）只回滚在线部分，看门狗随后自动重试
- 停止 / 卸载 / 升级前会把官方 socket 复位，不会让飞牛音乐失效
- 代理与管理页需要读写官方 socket / 网关 socket，以 root 运行；网易云音源服务降权到专用包用户

## 安装与首次使用

1. 应用中心安装本应用（依赖 `trim.music` 与 `python312`）。向导可设置：是否启用在线音乐、网易云音质、未登录降级策略、每日推荐、音源监听地址、PushPlus、pip 镜像源
   - 只想要文件夹浏览 / 歌词 / 封面 / 元数据编辑时，关闭「启用在线音乐」即可，后续步骤可跳过
2. 安装完成后，在飞牛桌面打开「飞牛音乐增强」，用手机网易云扫码登录
   - 扫码决定整个 NAS 使用哪个网易云账号的权益；未登录时默认降级为只播免费曲目
3. 打开飞牛音乐 App 正常搜索 / 播放，即可看到在线结果与歌单

### 从旧版升级

若曾使用独立的「飞牛音乐扩展（网易云）」（应用 `fnmusicext`）或脚本安装的 `fnmusic-ext.service`，请**先停止旧版**再启动本应用。安装时会自动复制旧配置、网易云登录凭证、在线收藏与播放历史，旧数据保持原样。

## 数据目录

| 路径 | 说明 |
| --- | --- |
| `$PKGVAR/app` | 运行载荷与配置：`.env`、`.venv-proxy` / `.venv-musicbox`、`cache`、`media-cache`、收藏 / 历史 / 推荐缓存 |
| `$PKGVAR/musicbox-data` | 网易云登录凭证（跨安装 / 重装持久） |
| `$PKGVAR/playlist_cache` | 歌单注册表（名称与封面） |
| `$PKGVAR/logs` | 运行日志（默认超过 10MB 截断保留尾部，超过 30 天清理） |

`$PKGVAR` 默认为 `/vol1/@appvar/FnMusicEnhance`。

## 配置

向导字段写入 `$PKGVAR/app/.env`；安装后可在管理页修改大部分配置（保存后自动重启服务）。主要环境变量：

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `FNMUSIC_ONLINE_ENABLED` | 在线音乐总开关；`false` 时不接管 socket、不启动音源服务 | `true` |
| `FNMUSIC_NETEASE_QUALITY` | 向网易云请求的音质档位 | `lossless` |
| `FNMUSIC_QUALITY_WIFI` / `FNMUSIC_QUALITY_CELLULAR` | 局域网 / 非局域网播放档位 | `lossless` / `exhigh` |
| `FNMUSIC_FREE_ONLY_ON_LOGOUT` | 未登录时降级为只播免费曲目 | `true` |
| `FNMUSIC_DAILY_ENABLED` / `FNMUSIC_DAILY_LIMIT` | 网易云每日推荐开关 / 曲目数 | `true` / `20` |
| `FNMUSIC_LOCAL_DAILY_ENABLED` / `FNMUSIC_LOCAL_DAILY_LIMIT` | 本地每日推荐开关 / 曲目数 | `true` / `50` |
| `FNMUSIC_LOCAL_FIRST` | 本地曲库优先播放 | `true` |
| `FNMUSIC_DOWNLOAD_DIR` / `FNMUSIC_DOWNLOAD_ON_FAVORITE` | 收藏归档目录 / 收藏自动下载 | 空 / `true` |
| `FNMUSIC_MEDIA_CACHE_DIR` / `FNMUSIC_MEDIA_CACHE_MAX_MB` | 播放缓存目录 / 容量上限 | `$RUN_DIR/media-cache` / `10240` |
| `FNMUSIC_TARGET_SOCK` / `FNMUSIC_UPSTREAM_SOCK` | 接管目标 / 官方后端 socket | `/var/run/trim_music.socket` / `/var/run/trim_music_upstream.socket` |
| `FNMUSIC_MUSICBOX_BIND` | 音源服务监听地址 | `127.0.0.1` |
| `FNMUSIC_PUSHPLUS_ENABLED` 等 | PushPlus 推送配置 | 关闭 / 空 |

完整键与注释见 `app/bin/setup.sh` 的 `write_env_file` 与管理页。

## 管理页

飞牛桌面「飞牛音乐增强」（微应用 iframe，走 `ui.sock`，仅管理员可访问）：

- 网易云扫码登录与登录态
- 运行状态：socket 接管、官方后端与音源服务健康、日志
- 下载任务列表
- 配置：音质策略、每日推荐、收藏下载、缓存与曲库目录授权、PushPlus
- 歌单顺序（手动排序）与歌单缓存预热

## 认证

- **在线音乐**：完全复用飞牛音乐 App 自身的登录态，proxy 透传官方接口所需请求头
- **管理页**：复用飞牛网关登录，仅管理员可扫码与改配置
- **移动端增强接口**：请求头 `X-API-Key` 携带飞牛音乐客户端登录后生成的 token（`music.db` 的 `user_token` 表），服务端校验 token 存在、关联用户未停用且未过期

```
X-API-Key: <user_token.token>
```

## 在线代理接口（接管官方 API）

proxy 对飞牛音乐 App 暴露与官方后端一致的 `/music/api/v1/*` 路径：

- 本地曲目与未改造的接口 → 原样透传到 `trim_music_upstream.socket`
- 搜索、播放流、歌词、收藏、歌单、播放历史等接口 → 在官方语义上注入在线能力
- 在线曲目 guid 形如 `online:netease:<song_id>`；本地每日推荐形如 `local:file:<sha1>`

附加的管理 / 诊断接口（无鉴权，仅监听本机 socket）：

| 接口 | 说明 |
| --- | --- |
| `GET /_ext/healthz` | 探活 + 官方后端与音源服务状态 |
| `POST /_ext/cache/invalidate` | 清进程内搜索等缓存（管理页登录成功后会调用） |
| `GET /_ext/quality` | 音质策略与客户端网络判定证据 |
| `GET /_ext/localdaily` | 本地每日推荐排障快照 |
| `GET /_ext/localfirst` | 本地优先命中统计 |
| `GET /_ext/media-cache` / `DELETE /_ext/media-cache` | 播放缓存查询 / 清理 |
| `GET /_ext/downloads` / `POST /_ext/downloads/{song_id}/retry` | 下载任务列表 / 重试 |
| `GET /_ext/prefetch` | 预取统计 |
| `GET /_ext/playstart` | 播放起步耗时记账（折叠 Range 续传） |
| `GET /_ext/streammode` | 音频分发方式统计：302 直连 / NAS 中转 / 本地 |
| `GET /_ext/failures` | 最近播放失败留证（阶段 + 原因 + 耗时） |
| `GET /_ext/authorized` | 曲库目录在飞牛「应用授权目录」中的状态 |
| `GET /_ext/playlists/preview` / `POST /_ext/playlists/warm` | 歌单清单预览 / 缓存预热 |
| `GET /_ext/hls` | HLS 转码播放入口 |

## 移动端增强接口（/music-enhance/）

统一响应信封：

```json
{ "code": 0, "msg": "", "data": { } }
```

`code == 0` 表示成功；错误时 `code` 为 400 / 401 / 404 / 500，`msg` 为中文提示。

### GET /health

探活，始终返回 HTTP 200。`data.auth` 三态：

| auth | 含义 |
| --- | --- |
| `ok` | token 有效 |
| `missing` | 未携带 X-API-Key |
| `invalid` | token 无效 / 过期 |

### GET /music/api/v1/folder/list

按 NAS 文件系统目录层级浏览音乐。**所有路径均为库内相对路径**（不含 `/vol1/...` 内部前缀）。

**参数**（query string）：

| 参数 | 说明 | 默认 |
| --- | --- | --- |
| `path` | 库内相对路径，`/` 为根；第一层是库根目录名（如 `/Music`） | `/` |
| `keyword` | 可选，在当前目录范围（含子文件夹）按文件名 / 曲目标题过滤 | 空 |
| `sort` | 排序键：`name` / `createdAt` / `duration` / `size` | `name` |
| `asc` | `true` 升序 / `false` 降序 | `true` |
| `page` | 页码（从 1 起） | `1` |
| `size` | 每页文件数，上限 500 | `50` |

**响应** `data`：

```json
{
  "libraryRoot": "Music",
  "path": "/Music/IU",
  "parent": "/Music",
  "folders": [ { "name": "A Flower Bookmark 2", "path": "/Music/IU/A Flower Bookmark 2" } ],
  "files": [
    {
      "name": "IU - 가을 아침.flac",
      "path": "/Music/IU/A Flower Bookmark 2/IU - 가을 아침.flac",
      "suffix": "flac",
      "size": 123456,
      "durationMs": 255000,
      "createdAt": 1786020546000,
      "audioSpec": { "bitrate": 768000, "sampleRate": 48000, "bitDepth": 16, "channel": 6, "codec": "eac3" },
      "tracks": [
        { "guid": "981df81d4b23479e8d733fe1e271fcfb", "title": "가을 아침",
          "durationMs": 255000, "trackNo": 1, "year": 2020, "isCue": false,
          "album": "A Flower Bookmark 2", "albumGuid": "0b24d2cd01854f35b909b83b79af7353",
          "coverId": "album_9d4c6a50609a4977a4d75f43d07cf57f",
          "artists": [ { "guid": "c6ca1fa346034a00acc46b6b0524d126", "name": "IU" } ] }
      ]
    }
  ],
  "total": 6,
  "fileTotal": 6
}
```

字段说明：

- `total`：当前目录**拆分后的歌曲总数**（CUE 整轨文件按内部曲目数计，用于显示"共 N 首"）
- `fileTotal`：当前目录**文件总数**（分页依据）
- `files[].tracks[]`：一个文件对应的全部曲目。普通文件 1 首；**CUE 整轨文件多首**（`isCue: true`），每首有独立 guid 可播放
- `coverId`：优先曲目封面 `track_<guid>`，回退专辑封面 `album_<guid>`
- 路径均为相对路径，不暴露 NAS 内部绝对路径

### POST /music/api/v1/lyric/list

歌词回写。请求体：

```json
{ "guid": "93c1eb619f0545148591c7f827225aa3", "content": "[00:25.53]不做考虑也没半点犹豫\n..." }
```

服务端按 track guid 定位曲目，**每次写入重新计算 `stored_guid`（新文件名）**：删除旧歌词文件、更新 `lyric.stored_guid`、写入 `{LYRIC_ROOT}/{stored_guid[:2]}/{stored_guid}`（首次自动新增 lyric 记录）。

### POST /music/api/v1/cover

歌手 / 专辑封面写入（base64 JSON）：

```json
{ "type": "artist", "guid": "<32hex 实体 guid>", "imageBase64": "<base64 图片字节>" }
```

仅接受 PNG / JPEG（magic-byte 校验），写入 `cover/{type}/{guid[:2]}/{guid}` 并更新 DB `cover_guid`。

### POST /music/api/v1/entity

改名（`action=update` 默认）或创建（`action=create`）：

```json
{ "type": "album", "guid": "<32hex>", "name": "新名称" }
{ "type": "album", "name": "新专辑", "action": "create" }
```

### GET /music/api/v1/search/sources

数据源平台列表。客户端据此决定启用哪些平台及顺序。

**响应** `data`：

```json
{ "sources": [
  { "id": "netease", "name": "网易云音乐",
    "capabilities": ["searchSongs", "searchCovers", "getLyrics"],
    "searchTypes": { "song": 1, "artist": 100, "album": 10 }, "defaultSearchType": 1, "config": {} },
  { "id": "qq", "name": "QQ音乐", "capabilities": ["searchSongs", "searchCovers", "getLyrics"], "searchTypes": { "song": 0, "artist": 0, "album": 0 }, "defaultSearchType": 0, "config": {} }
] }
```

### POST /music/api/v1/search/songs

多平台歌曲搜索。**结果分组顺序 = 请求 `sources` 数组顺序**（后端不自行定序，排序由客户端决定）。

**请求体**：

```json
{ "keyword": "晴天 周杰伦", "page": 1, "pageSize": 20,
  "sources": ["netease", "qq", "kugou"], "sort": "default" }
```

- `sources`：启用的平台 id 数组，**顺序即返回分组顺序**；缺省 = 全部平台；`[]` = 返回空
- `sort`：组内排序，`default`（平台返回顺序）| `duration_asc` | `duration_desc` | `title_asc` | `title_desc`
- 单平台失败静默跳过，不影响其他平台

**响应** `data`：

```json
{ "groups": [ {
    "pluginId": "netease", "pluginName": "网易云音乐",
    "items": [ { "id": "2652820720", "title": "晴天", "artist": "周杰伦", "album": "叶惠美",
        "duration": 269000, "date": "2003-07-31", "trackNumber": "3", "discNumber": "",
        "picUrl": "https://...jpg", "fields": {}, "internal": { "netease_id": "2652820720" } } ] } ],
  "total": 4 }
```

### POST /music/api/v1/search/covers

封面搜索，扁平列表。请求体：

```json
{ "keyword": "周杰伦", "searchType": 1, "sources": ["qq"], "pageSize": 5 }
```

`searchType`：0=歌曲 1=歌手 2=专辑。响应 `data`：

```json
{ "items": [ { "id": "97773", "title": "晴天", "picUrl": "https://...jpg", "pluginId": "qq", "pluginName": "QQ音乐" } ] }
```

### POST /music/api/v1/search/lyrics

歌词获取。请求体：

```json
{ "platform": "netease", "songId": "2652820720", "title": "晴天", "artist": "周杰伦", "album": "叶惠美", "duration": 269000,
  "convert": "simplifiedToTraditional", "removeBlankLines": true,
  "filterRules": ["作词", "来源 QQ音乐"] }
```

可选**客户端偏好参数**（服务端对 structured 歌词应用后返回）：

- `convert`：简繁转换，`none`（默认）| `simplifiedToTraditional` | `traditionalToSimplified`
- `removeBlankLines`：移除空行（默认 `false`）
- `filterRules`：非歌词内容过滤规则数组，命中任一规则的行被删除

响应 `data` 返回 **structured 行/词数组**（Lyrico 交换格式，`original` 行可带词级时间戳）+ 行级 LRC 降级文本（是否合并 / 渲染成逐字由客户端决定）：

```json
{ "platform": "qq", "type": "structured",
  "original": [ [0, 2250, [ [0, 160, "晴"], [160, 320, "天"], [320, 480, " "] ] ], [2250, 4000, "故事的小黄花"] ],
  "translated": [ [0, 2250, "原文对应译文"] ],
  "romanization": [],
  "rawPlainLrc": "[00:00.00]晴天 - 周杰伦\n...",
  "tags": { "ti": "晴天", "ar": "周杰伦", "al": "叶惠美" } }
```

- `original[][2]` 为**词级数组** `[wordStartMs, wordEndMs, "词"]` 时该行带逐字时间戳；为字符串时为行级
- `translated` / `romanization` 始终为行级 `[startMs, endMs, "文本"]`
- 平台逐字能力：QQ（QRC 3DES）、酷狗（KRC XOR）、汽水（timed-lyrics）带逐字；网易云（YRC 需登录，匿名降级行级）、Apple（第三方多数行级）
- 未知 `platform` 或该平台不支持歌词 → 400

### POST /music/api/v1/match/batch

**批量匹配**（服务端全自动处理）：为一批歌曲自动搜索 → 取首个候选（autoConfirm）→ 自动写入歌手 / 歌词 / 专辑 / 封面 / 曲目元数据。

**请求体**：

```json
{ "songs": [
    { "guid": "87ad4ed5...", "title": "孤雏", "artist": "AGA", "album": "Ginadoll Concert Live", "duration": 293336, "filePath": "/Music/xxx.flac" }
  ],
  "sources": ["netease", "qq", "kugou"],
  "wants": ["title", "artist", "album", "year", "trackNumber", "cover", "lyrics"],
  "writeMode": "fill",
  "preferFilename": false,
  "lyricOptions": { "convert": "none", "removeBlankLines": true, "filterRules": ["作词"] } }
```

- `songs[].guid` 必填；`filePath` 供 `preferFilename` 时构造关键词
- `wants`：要匹配的字段（默认 `["title","artist","album"]`；`cover`/`lyrics` 额外处理）
- `writeMode`：`fill`（仅空值）/ `overwrite`
- 服务端处理：歌手/专辑按名字查库幂等（不存在自动创建）、重建 `track_artist`、歌词重新计算 `stored_guid`（删除旧文件）、封面下载后重新计算 `cover_guid`（删除旧文件）

**响应** `data`：

```json
{ "results": [ { "guid": "...", "matched": true, "matchedTitle": "孤雏",
    "matchedArtist": "AGA", "matchedAlbum": "孤雏",
    "fieldsUpdated": ["album_id"], "lyricsUpdated": true, "coverUpdated": true,
    "artistGuids": ["e2b62531..."], "albumGuid": "42a3c4bf...", "error": null } ] }
```

### POST /music/api/v1/match/refresh-all-songs
### POST /music/api/v1/match/refresh-artist-covers
### POST /music/api/v1/match/refresh-album-covers

**批量刷新（高危全量操作）**，请求体均可含 `sources`（平台 id 数组）：

- `refresh-all-songs`：遍历音乐库全部歌曲，逐一搜索并自动写入（同 `/match/batch` 参数：`wants`/`writeMode`/`lyricOptions`/`preferFilename`）
- `refresh-artist-covers`：遍历全部歌手，搜索头像并替换（**新 cover_guid，删除旧封面文件**）
- `refresh-album-covers`：遍历全部专辑，搜索封面并替换（**新 cover_guid，删除旧封面文件**）

**响应** `data`：

```json
{ "total": 480, "success": 450, "failed": 30,
  "results": [ { "guid": "...", "name": "AGA", "updated": true, "error": null } ] }
```

### 增强服务环境变量

| 环境变量 | 说明 | 默认 |
| --- | --- | --- |
| `SOCK_PATH` | 增强接口 unix socket 路径（nginx 代理用） | `/var/run/fnmusic_enhance.sock` |
| `LOG_FILE` | 日志文件 | `$PKGVAR/logs/enhance.log` |
| `LYRIC_ROOT` | 歌词存放根目录 | `/var/apps/trim.music/meta/lyric` |
| `COVER_ROOT` | 封面存放根目录 | `/var/apps/trim.music/meta/cover` |
| `MUSIC_DB` | 飞牛音乐数据库 | `/usr/local/apps/@appdata/trim.music/db/music.db` |

## 开发与测试

测试全部使用 mock（网易云 / CDN / 官方后端），不联网：

```bash
uv venv .venv --python 3.12
uv pip install -r app/proxy/requirements.txt -r app/musicbox-service/requirements.txt \
    pytest pytest-asyncio
.venv/bin/python -m pytest tests/proxy
```

目录速览：

- `app/proxy/`：在线代理 + 管理页（FastAPI）；`app/proxy/run_proxy.sh` 负责 socket 接管
- `app/musicbox-service/`：网易云音源服务（FastAPI，调用 NetEase-MusicBox CLI）
- `app/server/`：移动端增强接口（标准库 HTTP 服务，v2 基线，功能保持不变）
- `app/bin/`：生命周期脚本库（`setup.sh` 建环境与 `.env`；`start.sh` / `stop.sh` / `watchdog.sh` 编排进程）

## 构建 / 发布

推 `main` / `master`（或手动触发 workflow）由 GitHub Actions 打包并发布 `.fpk`：

- 版本号从 `manifest` 的 `version` 字段读取
- 产物：`FnMusicEnhance-<version>.fpk`
- 工作流：`.github/workflows/release.yml`

本地打包：

```bash
fnpack build --directory .
```

> `fnpack.exe`、`*.fpk`、`.venv*/`、`.pytest_cache/`、`dist/` 已在 `.gitignore` 中排除。

## 项目结构

```
FnMusicEnhance/
├── app/
│   ├── proxy/                # 在线代理（socket 接管）+ 管理页 + 下载/缓存/预取
│   ├── musicbox-service/     # 网易云音源服务（127.0.0.1:8770）
│   ├── server/               # 移动端增强接口（/music-enhance/）
│   ├── bin/                  # 生命周期脚本（setup/start/stop/status/watchdog...）
│   ├── ui/                   # 桌面入口与图标
│   ├── licenses/             # 第三方许可
│   ├── netease_login.sh      # 命令行扫码登录辅助
│   └── restore.sh            # socket 复位
├── cmd/
│   ├── main                  # start / stop / status
│   └── *_init / *_callback   # 安装、升级、卸载、配置生命周期
├── config/
│   ├── privilege             # 运行用户（root，需接管 socket 与读写曲库）
│   └── resource              # 申请 trim.file.sharedAccess 授权范围
├── tests/proxy/              # 在线代理测试（pytest，全部 mock）
├── wizard/                   # 安装向导（install / config / uninstall）
├── manifest                  # 应用元数据
├── ICON.PNG / ICON_256.PNG   # 应用图标
└── .github/workflows/        # 自动打包发布
```
