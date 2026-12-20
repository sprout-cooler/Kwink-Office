# 全能办公室（OmniOffice）

> 统一的工作入口：把分散在各系统的工作内容收拢到一处。
> 飞牛 fnOS 第三方应用（`.fpk`），内置**周报模块**，支持后续扩展更多办公模块。

[![版本](https://img.shields.io/badge/version-1.0.25-blue)](releases/)
[![平台](https://img.shields.io/badge/platform-fnOS%20all-green)](https://www.fnos.cn)
[![维护者](https://img.shields.io/badge/maintainer-kwink-orange)](https://blog.kwink.cn)

---

## 更新说明

> 产品版本变更的完整历史见 `releases/build-log.json` 与 `omnioffice/manifest` 的 `changelog`。

| 版本 | 日期 | 变更要点 |
|---|---|---|
| 未发布（工具链） | 2026-12-20 | `tools/build-image.sh` **改为默认双架构**：分架构 `--load` 构建（`linux/amd64` + `linux/arm64`，带 `--network host`）→ 分别推 `:<版本>-<arch>` → `buildx imagetools create` 合成 `<版本>` 与 `latest`（同一 index digest）→ `docker manifest inspect` 回读断言。新增 `--dry-run` / `--no-push` / `--single-arch` / `--allow-overwrite`；已发布版本默认拒绝覆盖；任一架构构建或推送失败立即非零退出，`latest` 不会被降级成残缺镜像。`scripts/release.mjs` 发版链路已接入（`--no-image` 跳过） |
| 未发布（工具链） | 2026-12-20 | 修 `tools/build-image.sh` **只推版本 tag、不推 `latest`** 的缺陷（线上 `latest` 曾停在 1.0.49，而版本 tag 已到 1.0.53，用户按 compose 拉 `latest` 会拿到旧镜像）；现推完版本 tag 后用同一个本地镜像补推 `latest`，两者 digest 一致。同批把 `1.0.54` 补推为 `linux/amd64` + `linux/arm64` 多架构（`latest` 同 digest），应用代码与 fpk 无改动 |

---

## 一、这是什么

一个装在飞牛 NAS 上的 Docker 化第三方应用，用户从桌面图标点开即用，无需自建账号体系。

当前已实现两个核心模块：**周报**（把分散在各系统的工作截图/记录收拢进来 → AI 识别成结构化任务 → 人工校对 → 按公司模板填充导出 Excel 成品与区域截图）与**图片处理**（格式转换 / 拼接 / 压缩 / OCR / 编辑）。

**产物直接在 NAS 文件管理器里取用**，无需再传回电脑。

| 项 | 值 |
|---|---|
| 应用名 | 全能办公室（`omnioffice`）|
| 当前版本 | **1.0.25** |
| 包类型 | `.fpk`（fnOS 应用中心直装）|
| 平台 | fnOS 1.1.3100+，`platform=all` |
| 网关前缀 | `/app/omnioffice` |

---

## 二、核心能力（周报模块）

```
上传截图/记录 → AI 识别 → 分区归类 → 人工校对 → 绑定模板 → 导出双产物
```

- **AI 识别**：调用大模型把截图内容转成结构化任务条目，按线上/线下/培训/售前等分区归类
- **人工校对**：表格化校对，支持**可点击编辑 + 原位日历面板**选择「识别校对时间」
- **模板管理**：模板上传 → Excel 锚点结构校验 → 版本化管理（差异对比 / 一键回滚）
- **导出双产物**：① 保真 Excel 成品（按锚点填充、序列号按周期重算）② 区域截图（连续内容区 / 完整表体两套口径）
- **导出历史**：产物集中管理，支持搜索、重命名、删除
- **账号数据隔离**：多账号登录后数据按账号独立隔离

---

## 二之二、图片处理模块（`image_tool`）

```
上传图片 → 格式转换 / 拼接 / 压缩 / OCR / 编辑 → 我的图库统一管理
```

| 能力 | 说明 |
|---|---|
| **格式转换** | PNG / JPEG / WebP / GIF / BMP / TIFF 六种互转。透明度按目标格式正确处理（转 JPEG 时合成白底而非压黑）；EXIF 默认剥离，避免 GPS 坐标随图外发；手机照片横竖方向自动摆正；动图转换保留帧与时长 |
| **图片拼接** | 水平（左右）/ 垂直（上下）/ 网格三种方式，含间距、背景色、列数；尺寸不一致时可等比缩放到统一尺寸；拼接顺序可上下调整 |
| **图片压缩** | 两种模式：**质量因子**（1~100）与**目标体积**（内部二分搜索质量因子）。压不动时如实回报「该图已无压缩空间」并给出替代建议，不会给用户一个反而更大的文件 |
| **图片 OCR** | 复用本应用已配置的 AI 模型，返回**整图文本 + 每块文字的位置**（千分比坐标，可在图上叠加高亮框）。纯文字提取推荐 `qwen3.5-ocr` |
| **图片编辑** | 缩放 / 旋转 / 裁剪 / 文字水印（含位置、不透明度） |
| **我的图库** | 上传原件与各能力的加工产物统一管理，支持预览、下载、删除、按来源溯源 |

**技术要点**

- **零新增外部服务**：OCR 复用项目既有 VLM 通道（经 `settings_service.resolve_ai(db, "image_tool", owner=)` 取配置，自动获得模块级 AI 覆盖与账号隔离），不引入 tesseract/PaddleOCR
- **唯一新增依赖是 Pillow**：纯 wheel 自带 jpeg/zlib/webp/libtiff 编解码器，slim 镜像无需 `apt`
- **能力可独立调用**：`convert/stitch/compress/transform/ocr` 五个文件只依赖本包的 `constants/errors/imaging`，**不碰数据库与身份**，可直接在脚本里复用（`app/server/app/modules/image_tool/examples.py` 有七个可执行示例）
- **能力清单驱动前端**：`GET /api/image-tool/capabilities` 返回格式白名单与参数区间，前端下拉/滑块由此生成——后端新增一种格式，前端零改动
- **统一异常契约**：所有可预期错误抛 `ImageToolError`，由路由层统一翻译为 `{"detail": {"error", "message"}}`，且每条 `message` 都是**可行动的中文提示**而非英文原始异常

---

## 三、技术架构

```
fnOS 统一网关 /app/omnioffice  ← 转发 NAS 登录态（X-Trim-* Header）
        │  app.sock
        ▼
┌──────────────┐   ┌──────────┐   ┌──────────────┐
│  omnioffice  │   │postgres │   │    redis     │
│     api      │──▶│  :5432   │   │    :6379     │
└──────────────┘   └──────────┘   └──────────────┘
        │
┌──────────────┐
│  omnioffice  │  异步识别队列（AI 调用耗时，脱离请求线程）
│    worker    │
└──────────────┘
```

| 层| 技术选型 |
|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Element Plus + Pinia |
| 后端 | FastAPI + Uvicorn + SQLAlchemy 2.0 |
| 数据库 | PostgreSQL 3（真机）/ SQLite（本地开发回退）|
| 缓存/队列 | Redis |
| 文档处理 | openpyxl（Excel 填充）+ LibreOffice（区域截图渲染）|
| AI 接入 | 百炼 DashScope 等 OpenAI 兼容协议服务商（可自定义）|

**两级身份**：① fnOS 网关 Header（平台级）→ ② 应用账号 HttpOnly Cookie 会话（数据按账号隔离）。
所有业务表通过 `owner_uid` 归属，无需逐表改造。

**数据持久化**（易踩坑点）：数据库与用户文件（模板/原图/导出）**同挂 `${TRIM_PKGVAR}/data`**，
fnOS 升级保留该目录、只清空安装目录 —— 两者不同命必然产生「DB 记录在、文件没了」的脏数据。

---

## 四、目录结构

```
omnioffice/                应用包目录（fpk 打包源）
├── manifest               应用元信息（版本/平台/入口）
├── config/
│   ├── privilege          权限声明（run-as=package 最小权限）
│   └── resource           资源声明（docker-project / data-share）
├── wizard/                配置向导（AI Key 等敏感配置注入）
├── cmd/main               生命周期脚本（start / stop / status）
└── app/
    ├── ui/config          桌面入口（iframe + gatewaySocket）
    ├── docker/            Compose 编排 + Dockerfile
    ├── server/            FastAPI 后端
    │   └── app/
    │       ├── core/      配置 / 身份 / 账号 / 设置服务
    │       ├── db/        模型与会话
    │       └── modules/   业务模块（weekly_report / image_tool）
    └── web/               Vue 3 前端
        └── src/modules/   前端模块（weekly_report / image_tool）

releases/                  版本化安装包（只新增不覆盖）+ build-log.json
tools/                     打包与发布脚本
scripts/build-fpk.js       打包脚本（自动递增版本号）
build/                     打包门禁与编码归一脚本
```

---

## 五、本地开发

### 后端

```bash
cd omnioffice/app/server
# 未配置 DATABASE_URL 时自动回退 SQLite（数据落在 ./data/）
python run_tests.py       # 跑全量单测
uvicorn app.main:app --reload
```

### 前端

```bash
cd omnioffice/app/web
npm install
npm run dev
```

---

## 六、打包发布

```bash
# 自动递增版本号（默认 patch）→ 校验 → fnpack 打包 → 归档到 releases/
powershell -ExecutionPolicy Bypass -File tools\package-fpk.ps1 -Bump patch -Message "变更说明"

# 提交 + 打标签 + 推双远端
powershell -ExecutionPolicy Bypass -File tools\release.ps1
```

**打包流水线**（顺序不可调换）：
```
前端构建 → 编码归一 → 清理陈旧产物 → 单测 → slim瘦身 → 打包门禁 → fnpack
```

> ⚠️ 单测会重新生成 `__pycache__`，若 slim 在单测之前，门禁必报硬失败「`__pycache__` 会被打进 FPK」→ 无产物。

**版本号纪律**：
- 每次打包自动递增 `manifest.version`，**绝不复用版本号**（复用会撞已有 git tag 直接报错退出）
- 产物归档为 `releases/omnioffice_<版本>_<平台>_<日期>.fpk`，**只新增不覆盖**
- 版本化安装包与 `build-log.json` 一并提交进 Git，盘上不覆盖、git 里也留档

**Docker 镜像（默认双架构，铁律 0-K）**：

```bash
bash tools/build-image.sh                 # amd64 + arm64：构建并推 <版本> 与 latest
bash tools/build-image.sh --dry-run       # 只打印将执行的命令
bash tools/build-image.sh --no-push       # 只构建（本地校验）
bash tools/build-image.sh --single-arch   # 单架构快速出口（应急；会让 latest 降级）
```

> 版本取自 `omnioffice/manifest`，且必须等于 compose 里的 image tag —— 所以**先跑** `package-fpk.ps1`。
> 流程是「分架构 `--load` 构建 → 分别 push `:<版本>-<arch>` → `buildx imagetools create` 合成
> `<版本>` 与 `latest`」（`buildx --push` 在本机连不上 auth.docker.io）。任一架构失败立即非零退出，
> `latest` 不会被指向残缺镜像；已发布版本默认拒绝覆盖（`--allow-overwrite` 才放行）。
> 前置：本机 `docker login` + 能访问 `registry-1.docker.io` 的代理（`PUSH_PROXY`）。
> `node scripts/release.mjs` 发版时会自动调用（`--no-image` 跳过）。

**Git 仓库**（双远端，每版都推）：

| 远端 | 地址 |
|---|---|
| `gitee` | `git@gitee.com:cool_fashion_palace_2514978304/Kwink-Office.git` |
| `gitcode` | `git@gitcode.com:qq_38832318/Kwink-Office.git` |

### 关于与仓库地址

| 项目 | 用途 | 地址 |
|---|---|---|
| 官网 | 项目对外主页 | <https://blog.kwink.cn> |
| Gitee 仓库 | 主远端（`gitee`） | <https://gitee.com/cool_fashion_palace_2514978304/Kwink-Office> |
| GitCode 仓库 | 镜像远端（`gitcode`） | <https://gitcode.com/qq_38832318/Kwink-Office> |

> `manifest` 的 `maintainer_url` / `distributor_url` 统一填官网地址；仓库地址只在本节维护。
> 应用中心上架审核会实际抓取这些地址，留占位符或填不存在的页面一律被拒。

---

## 发行版发布（一条命令发三平台）

打包产物（`releases/` 下的 fpk 与浏览器插件 zip）通过**本地一键入口**发布到
GitHub / Gitee / GitCode 三个平台的「发行版」页面，并挂上附件供用户下载。

**开发完成的标志不是「代码写完」，而是「用户能下载到这一版」** —— 所以构建成功后
直接跑一键发布，不必停在「等你发版」。

### 用法

```bash
# 1) 构建（自动递增版本号，产物落在 releases/）
node scripts/build-fpk.js <包目录> --tag      # KwinkGuide 用：bash scripts/build.sh --tag

# 2) 一键发布：提交 → 打 tag → 推 tag 到所有远端 → 发三平台发行版
node scripts/release.mjs --dry-run     # 先预演，确认附件与平台映射
node scripts/release.mjs --yes         # 真发布
```

一键发布会做四件事：

1. **预演**：先跑一次 `--dry-run`，确认附件清单与三平台映射正确（失败即中止，不会发半成品）
2. **提交 + 打 tag**：版本号与 tag 强绑定；已有 tag 则复用，不重复打
3. **推 tag**：推到所有远端
4. **发布 + 幂等**：创建发行版并上传附件；发行版已存在就复用，同名附件跳过不覆盖 —— 重跑安全

### 令牌

令牌存在**用户级目录**（不在项目里，不可能被 git 收进去）：

```
~/.workbuddy/credentials/fpk-release/tokens.enc（Windows DPAPI 加密）
```

```bash
node scripts/release.mjs --set-token gitee <Gitee 令牌>      # 首次配置，配一次 6 个项目通用
node scripts/release.mjs --set-token gitcode <GitCode 令牌>
node scripts/release.mjs --set-token github <GitHub PAT>
node scripts/release.mjs --show-tokens                        # 查看状态（不显示内容）
```

读取优先级：环境变量 > 令牌文件。令牌**绝不写进仓库、文档、提交记录或日志**。

未配置某个平台的令牌时，该平台会被跳过（不影响其余平台），**并且会明确告诉你
「哪几个平台发了、哪几个没发」**。

> **GitCode 注意**：git 用的个人访问令牌与 API 用的 AtomGit 用户访问令牌是**两种凭证**。
> git 层能用不代表 API 能用（API 会 401）。API 令牌请到
> <https://atomgit.com/setting/token-classic> 创建。

### 常用开关

| 开关 | 作用 |
|---|---|
| `--dry-run` | 只预演，不做任何实际改动 |
| `--no-commit` | 不自动提交（自己先提交好） |
| `--no-push` | 不推 tag |
| `--no-publish` | 只提交与推 tag，不发发行版 |
| `--platform gitee` | 只发一个平台 |
| `--tag v1.2.8` | 指定 tag（默认按 manifest 版本推算） |
| `--yes` | 跳过交互确认 |

### 发布后验证

一键发布后会做验证（不是「命令没报错」就算完）：

1. **匿名**读回发行版元数据（不带任何令牌）
2. **匿名**下载每个附件，与仓库正本**比对 sha256**
3. 插件 zip 另看：条目数 / `manifest.json` 在根 / 压缩包完整性
4. **重跑一次**验证幂等（发行版数量不变、附件数不变）

### 附件体积限制

| 平台 | 单附件上限 | 仓库总额 |
|---|---|---|
| GitHub | 2 GiB | 无限制 |
| Gitee | 100 MB（GVP 200 MB） | 1 GB（GVP 20 GB） |

超过上限时脚本会在**发布前**报错，而不是上传到一半才失败。

> 注：飞牛应用中心上架是另一条链路（需人工提交审核），不由本流程覆盖。

### 踩坑与经验

22 条真坑的症状→根因→修法→判据，见项目群根目录的
`发行版发布-踩坑与经验.md`。

> **Gitee 令牌不能当 git 口令盲用**（v1.0.54 发版实测）：`git ls-remote/push https://x-access-token:<令牌>@gitee.com/...`
> 会被服务端判 `The token username invalid` 并返回 403（GitHub / GitCode 认这个用户名，Gitee 只认**令牌所属账号名**）。
> 现已改为：探测 tag 优先用**已配置的远端**（SSH），远端确实没有才退回令牌补推，且 Gitee 的用户名取令牌所属账号。
> 同一令牌调 API（`access_token` 查询参数）本来就能用 —— 失败的只是 git 口令这一条路。

## 七、安装到飞牛 NAS

1. 从 `releases/` 取对应版本的 `.fpk`
2. 上传到 NAS 后在**应用中心 → 手动安装**上传该包
3. 首次启动按向导配置大模型 API（Key / 地址 / 模型）
4. 从桌面图标「全能办公室」进入

> 同一份产出也可给第三方 NAS 用普通 Docker 部署（`app/docker/docker-compose.yaml`），镜像入口按 `SOCKET_PATH` 有无自动切换 Unix Socket / TCP 双形态。

---

## 八、更新说明

| 版本 | 日期 | 变更要点 |
|---|---|---
| 1.0.54 | 2026-12-20 | 飞牛应用中心审核驳回修复（网络）：原 `docker-compose.yaml` 没有 `networks` 段，`cmd/main` 用 `docker compose -p omnioffice up -d` 拉起时 Compose 会自动新建 `omnioffice_default` 并另占一个网段，正是驳回项。现改为复用系统网络 `trim-default`（`external: true`：网段与生命周期归系统，`compose down` 不会删它），本应用不再创建网络、不再分配网段；因该网络是多应用共用，`api`/`worker` 的 `DATABASE_URL` / `REDIS_URL` 改用全局唯一容器名 `omnioffice-postgres` / `omnioffice-redis` 并显式声明 `aliases`，避免与别的应用的服务别名撞名；`cmd/main` 启动前校验系统网络存在（缺失即写 `TRIM_TEMP_LOGFILE` 并非零退出，不再退化成自建网络）、`compose up` 失败可见，并清理旧版本遗留的空置 `omnioffice_default`；补两条契约单测锁死「禁止自建网络/网段」与「连接串用唯一容器名」。 |
| 1.0.53 | 2026-12-18 | 检查更新与共享胶囊的健壮性收口（不改版式、不改接口契约）：① 响应体加 512 KiB 上限（实测现网发行版接口响应 2820 字节），异常大响应不再无上限缓冲；② 版本段解析只认 ASCII 数字（`'²'.isdigit()` 为 True 但 `int('²')` 抛 ValueError，已实测，原来会让奇怪 tag 变成解析异常）；③ 共享脚本：点 × 或点遮罩关闭弹窗后不再残留 document 级键盘监听，版本徽章请求加 `cache: 'no-store'` 不再显示升级前的旧版本号；④ 单测 7 → 12 条（补超上限、版本比较边界、非 ASCII 数字段）。 |
| 1.0.52 | 2026-12-13 | 为 /api/update-check 补 404 / 超时 / 无版本号三条负向单测，断言"降级返回而不是抛错" |
| 1.0.51 | 2026-12-12 | 版本徽章 + 「源码 / 检查更新」胶囊：标题旁显示 `vX.Y.Z`（版本取自后端 `/api/health`），右下角旧仓库徽标换成共享脚本 `_shared/fn-app-chrome.js`（样式自注入，`index.html` 里内联的徽标 HTML/弹窗/脚本整段删除，前端不再写这类 CSS）；新增后端 `GET /api/update-check`（服务端代理 Gitee `releases/latest`，6 秒超时，版本只比数字段，任何异常都返回 HTTP 200 + `ok:false`，前端降级为「请到飞牛应用中心更新」而不白屏报错）；检查更新只走后端代理，前端不直连 Gitee，避免 CORS 与 CSP 放宽 |
| 1.0.50 | 2026-12-09 | releases/ 只保留最新版本：新增 `scripts/prune-releases.mjs`（按应用/插件分组只留最高版本，旧品牌归一，元数据不动），`release.mjs` 发布成功后自动清理（`--no-prune` 可跳过）；清理 releases/ 历史包 166 个，仅留 14 个当前版本包，三平台发行版附件不受影响 |
| 1.0.50 | 2026-12-09 | 移除 CI 发布路线，只保留本地一键发三平台：删除 `.github/workflows/publish-release.yml`（不再需要 Actions 与 Secrets），改由 `node scripts/release.mjs` 一键完成提交 → 打 tag → 推 tag → 发三平台发行版；发布流程与踩坑文档同步更新 |

| 1.0.50 | 2026-12-09 | 发版流程收拢：新增铁律 0-H「开发完直接发三平台」——开发完成的标志是用户能下载到这一版，`node scripts/release.mjs` 一键走完提交 → 打 tag → 推 tag → 发发行版；发布后强制匿名读回 + 下载比对 sha256 + 重跑验幂等；另附《发行版发布-踩坑与经验》22 条真坑文档（项目群根目录） |

| 1.0.50 | 2026-12-09 | 新增本地一键发三平台入口 `scripts/release.mjs`：一条命令完成提交 → 打 tag → 推 tag → 发三平台发行版；令牌存用户级目录（`~/.workbuddy/credentials/fpk-release/tokens.enc（Windows DPAPI 加密）`，项目内不可能被 git 收进去）；自动提交带安全护栏，工作区里「文件被删除」的项不会被顺手提交 |

| 1.0.50 | 2026-12-09 | 发行版自动发布：新增 `scripts/publish-release.mjs` 与 `.github/workflows/publish-release.yml`，推 tag 后由 CI 把 fpk 与插件 zip 发到 GitHub / Gitee / GitCode 三平台「发行版」并挂附件（幂等，不覆盖同名附件） |

| 1.0.50 | 2026-12-09 | 产物落点统一：最终打包产物（fpk / 插件分发 zip / 镜像归档）只落 `releases/`，其余目录不留最终包；构建脚本改为「移动归档 + 清理原处残骸」，落点校验覆盖 zip/tar |
| 1.0.49 | 2026-12-07 | 新增仓库入口按钮：点击跳转 Gitee 主仓库，被拦截时弹窗供复制 |
| 1.0.47 | 2026-11-30 | 导出周期按任务实际日期校正：跨周补写不再把文件名和表格日期写成今天所在周 |
| 1.0.46 | 2026-11-29 | 跨周编写周报不再被 OUT_OF_PERIOD 阻断导出，越界降级为非阻断提示 |
| 1.0.45 | 2026-11-17 | 统一图标为渐变O（桌面与软件内同源）+ 显示名改为 KwinkOffice |
| 1.0.44 | 2026-11-16 | 图片识别前智能缩放：长边超1536等比缩小+透明合成白底，本地模型上下文降回4096省显存 |
| 1.0.43 | 2026-11-15 | 周报手工补充新增结构化下周工作计划 + 修复识别校对标题可编辑 |
| 1.0.42 | 2026-11-15 | 本地大模型接入：Ollama 服务商预设 + 内网端点免填 Key + 识别超时可配置 |
| 1.0.41 | 2026-11-07 | 修复周报时间表头合并区丢失 + C列日期改用自定义格式 m月d日 |
| 1.0.40 | 2026-11-07 | 合并周报改为使用「预览与导出」已生成的产物（不再重新导出、不产截图） |
| 1.0.39 | 2026-11-07 | 修复跨天工单识别：跨天工单在覆盖的每一天各占一行 |
| 1.0.38 | 2026-10-31 | 待处理文件上传增加进度条 + 防重复上传 + 相同内容免重写 |
| 1.0.37 | 2026-10-31 | 合并周报：新增工作表名改为阶段时间区间（如 261026-261030） |

> 完整发版清单见 `releases/build-log.json`；`manifest` 的 `changelog` 字段与本表保持一致。

完整清单见 `releases/build-log.json`。

---

## 九、文档

| 文档 | 内容 |
|---|---|
| [`全能办公室_开发说明文档.md`](全能办公室_开发说明文档.md) | 项目介绍、技术方案、开发进度、Roadmap、需求记录 |
| [`全能办公室_开发约束_避坑指南落地.md`](全能办公室_开发约束_避坑指南落地.md) | 开发约束 A1–A21、踩坑记录 K1–K10（含真实事故）|
| [`全能办公室_统一开发文档.md`](全能办公室_统一开发文档.md) | 上述内容合集，供整体查阅 |
| [`飞牛开发者文档.md`](飞牛开发者文档.md) | fnOS 平台开发规范 |

---

## 十、⚠️ 已知易踩坑点

以下均为**真机踩过的坑**，改代码前务必先看：

| 坑 | 症状 | 铁律 |
|---|---|---

| **数据挂错目录** | 升级后 DB 记录还在、文件全没了 → 接口 410 | 用户文件与数据库**必须同挂 `${TRIM_PKGVAR}`**，绝不挂安装目录 |
| **SQLite 不强制外键** | 本地单测全绿、真机 PG 才报 `ForeignKeyViolation` → 500 | 测试环境约束行为必须与真机一致，`session.py` 已开 `PRAGMA foreign_keys=ON` |
| **删主表漏解绑引用表** | 删模板必 500 | 参照 kwinkstock `tags.ts`：先清引用表再删主表，且解绑**要先 `commit()`** |
| **打包顺序** | 门禁硬失败、打不出包 | 单测 → slim → 门禁 → fnpack，不可调换 |
| **版本号复用** | 构建被拒 / 覆盖历史包 | 用 `build-fpk.ps1` 自动递增，产物只新增不覆盖 |
| **升级不重建容器** | 改了代码但没生效 | compose 必须版本化 image 标签 + `up -d --build` |

---

## 十一、许可与维护

- 维护者：[kwink](https://blog.kwink.cn)
- 问题反馈：请通过仓库 Issue 反馈