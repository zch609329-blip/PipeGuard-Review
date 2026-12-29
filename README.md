# PipeGuard Review

给 PipelineAgentWebGIS 增加脚本执行后的独立复核、合成反例与结果纠正。扩展借用已有平台源码和可访问的 PostGIS 数据库，不附带原平台、模型密钥或业务数据。

## Windows 快速开始

1. 准备一个**可信、已配置好**的原平台目录，包含 backend/app、backend/.env、frontend/src、frontend/package-lock.json。启动 PostgreSQL。推荐 Python 3.13、Node.js 24（含 npm）、Git for Windows，需可从命令行使用。首次运行要联网安装依赖。原平台服务无需关闭，也无需提前启动。
2. 在 GitHub 选 Code → Download ZIP，解压到原平台目录**外面**，例如 D:/PipeGuard-Review-main。不要覆盖原工程。仅限本机授权测试，推荐先按下面说明指定专用只读账号。
3. 双击 **start.cmd**。如果没有自动发现原平台，请粘贴包含 backend 和 frontend 的目录，例如 D:/Design/PipelineAgentWebGIS。也可以直接把该文件夹拖到 start.cmd 上。路径有空格也可以。
4. 保持窗口打开，访问终端打印的 /workspace 网址。默认 http://127.0.0.1:5192/workspace ，被占用时顺延选取空闲端口。原平台的 5173/8000 不会自动切换。按 Ctrl+C 停止扩展。

若每次不想输入路径，复制 .env.example 为 .env，填写 PIPELINE_ROOT。Windows 资源管理器请打开文件扩展名显示，避免保存成 .env.txt。

### PowerShell 可选命令

在解压目录执行，路径换成自己的。第一条仅安装、构建、自检并只读查询数据库，不发起模型请求。第二条正常启动。

~~~powershell
.\start.cmd "D:\Design\PipelineAgentWebGIS" --check
.\start.cmd "D:\Design\PipelineAgentWebGIS"
~~~

指定库模式、端口，或重建独立副本：

~~~powershell
.\start.cmd "D:\Design\PipelineAgentWebGIS" --schema public --port 5210 --no-browser
.\start.cmd "D:\Design\PipelineAgentWebGIS" --schema GeoData --rebuild
~~~

也可将 .\start.cmd 替换成 py -3.13 -B install.py。若出现 python 未找到，请安装 3.13 并启用 Python Launcher 或把 Python 加入 PATH。

## 一键脚本做了什么

- 在扩展自身的 .runtime 下新建虚拟环境，按 requirements.txt 安装 Python 依赖。复制所需的平台源码，排除原平台 .env、node_modules、dist、模型脚本和日志。
- 只在生成的副本中校验和应用 frontend.patch。使用 npm ci 和 Vite 打包。原版 TypeScript 6 与 Cesium 类型检查有已知冲突，故快速启动跳过 vue-tsc，不代表原工程类型错误已修复。已应用过补丁的兼容版本可直接构建；补丁不匹配则停止，避免错误覆盖。
- 运行 8 项离线测试。按内容校验构建缓存，重复启动可复用。独立启动原 FastAPI 应用，优先注册 /api/agent/chat 并使用副本的前端。不会修改原工程代码、写业务表、创建视图或更改原数据库结构。
- 产物只保存在 .runtime 和 analyses。停止后可自行移除这两个目录重置缓存和运行记录。请勿把它们提交到 GitHub。

## 配置优先级与数据库适配

命令行选项优先于同名配置。环境变量优先于扩展 .env。若未设置 PIPEGUARD_READER_DSN，会读取所选原平台 backend/.env 的 DATABASE_URL；模型配置从同一文件读取 ANTHROPIC_BASE_URL、ANTHROPIC_API_KEY、AGENT_MODEL。扩展 .env 可分别覆盖。验证调用会在模型服务根地址后追加 /v1/messages，需要兼容的工具调用服务。请勿在聊天、日志或 Git 提交中提供密钥。

~~~ini
PIPELINE_ROOT=D:/Design/PipelineAgentWebGIS
PIPEGUARD_SCHEMA=auto
PIPEGUARD_PORT=5192
PIPEGUARD_READER_DSN=
ANTHROPIC_BASE_URL=
ANTHROPIC_API_KEY=
AGENT_MODEL=
~~~

使用授权的 PostgreSQL URI 设置 PIPEGUARD_READER_DSN，例 postgresql://reader:PASSWORD@127.0.0.1:5432/DB_NAME。程序将连接设置为默认只读，并限制语句时间。此设置不降低数据库角色本身的权限，生产库务必使用专用只读账号。不要向互联网开放服务。脚本执行器有限制但不是完整安全沙箱，建议仅在隔离环境中处理可信请求。模型可能接触问题、图层信息和工具结果。

| 项目 | 支持范围 |
|---|---|
| 自动发现 | public 或区分大小写的 GeoData。有两个可读 HLLINE 时须明确指定 --schema，避免选错库 |
| 图层 | 以 HLLINE 为必需入口，WSLINE、YSLINE 按实际存在情况启用。缺少的图层不会自动创建 |
| 字段 | id、geom、起点埋深、终点埋深、管线长度，数值支持 numeric、real、double precision，单位米。按材质分组还需材质字段 |
| 几何 | LineString 或 MultiLineString。端点复核要求单部件、两个顶点、SRID 4490，原始 XY 精确去重。真正多段线和其他坐标系需另行验证 |
| 回放 | 合成记录保留原表数值类型，单表查询支持 public 和 GeoData。复杂嵌套、连接或超出表达式能力的请求可能无法核实 |

## 如何验证

查看 /guard-ready 的模式、表及字段类型。再在助手中逐条提问。下表只适用于项目组的 1,306 条 HLLINE 样本，其他数据请独立核对。

| 问题 | 复核值 |
|---|---:|
| HLLINE 里，起点和终点埋深相差超过 10 厘米的管线有多少条？ | 785 |
| HLLINE 里，终点埋深减去起点埋深严格大于 10 厘米的管线有多少条？ | 626 |
| HLLINE 里，起点埋深在 1.5 米以上的管线有多少条？ | 696，包含等于 |
| HLLINE 图层里，按平面坐标去重后，所有管线的起点和终点合起来一共有多少个不同的节点？ | 1346 |

数字正确时可直接回答；出现差异时展示纠错说明。模型可能一次答对，尤其是 numeric 字段，不能以是否出现红色提示作为安装成功的标准。分析脚本和部分任务的验证记录保存在 analyses 下。

## 模块与边界

- install.py、run.py、database.py 负责隔离构建、路由和数据库发现。
- guard.py、live_agent.py、script_agent.py、script_worker.py 负责对话、工具调用和脚本执行。
- audit_scripts.py、automatic.py、endpoint_review.py、correction.py、detector.py 实现常见问题复核。
- generated_review.py、probe_worker.py 用独立生成的受限表达式、带预期标签的合成样本与边界搜索验证单图层埋深和长度条件计数。不是任意 SQL 证明器，可能共同误解问题；纠正以替换本次结果为主。历史演示另需原作者的 work/check_ws_ys_distance.py，日常提问无需提供。
- 若仅手动部署，先在独立副本中应用 frontend.patch 并生成 frontend/dist，再把 PIPELINE_ROOT 指向该副本，安装 requirements.txt 并使用 python -B run.py。启动脚本已自动完成这些步骤。
