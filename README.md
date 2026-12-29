# PipeGuard Review

PipelineAgentWebGIS 的聊天审查扩展，供项目组内部评审。基于本地原项目整理。这个仓库依赖原平台，不包含原平台、数据库、业务样本、密钥或模型服务。

## 文件介绍

- guard.py 和 live_agent.py 负责聊天入口、SDK 工具调用、流式文本和最终数字的发布。
- audit_scripts.py、automatic.py、endpoint_review.py、correction.py 和 detector.py 提供内置复核工具。
- generated_review.py 生成并检查受限验证表达式，用独立生成的带标签样本和边界搜索检验脚本。
- script_agent.py、script_worker.py 和 probe_worker.py 负责执行脚本及在合成数据上回放。database.py 仅读取接收方配置的数据库连接。
- frontend.patch 只涉及聊天面板和工作区默认打开状态。前端补丁可选。

## 本地接入

1. 在独立目录解压本仓库。准备原平台的测试副本，包含 backend/app 和 frontend。建议 Windows、Python 3.13，使用独立虚拟环境。在本仓库执行 python -m pip install -r requirements.txt。
2. 复制 .env.example 为 .env。将 PIPELINE_ROOT 填成原平台测试副本的绝对路径，指向同时包含 backend 与 frontend 的目录。在 PowerShell 中也可用 $env:PIPELINE_ROOT 设置。运行 python -B test_offline.py -v 验证路由、表达式、边界搜索和替换逻辑。离线测试不连接数据库或模型，需要原平台后端代码和依赖，原平台启动模块会读取其 backend/.env。
3. 在线运行前配置 PIPEGUARD_READER_DSN，连接具有 PostGIS 扩展的测试库。请使用只有必要数据读取权限的账号。库中应有区分大小写的 GeoData schema、HLLINE 等对应表及中文字段。只有 public 或其他表结构时需先适配。设置 ANTHROPIC_BASE_URL、ANTHROPIC_API_KEY 和 AGENT_MODEL，使用支持工具调用和 /v1/messages 的授权模型服务。确保 Claude Agent SDK 在本机可用。
4. 如需相同的聊天界面，在原平台测试副本根目录执行以下命令，将路径替换为本仓库的实际位置。先核对补丁能否应用。若原平台版本有变化，请人工检查差异后再合并。

    git apply --check "../PipeGuard-Review/frontend.patch"
    git apply "../PipeGuard-Review/frontend.patch"

5. 在测试副本的 frontend 下安装依赖并运行 npm run build，生成 frontend/dist。回到本仓库执行 python run.py，打开 http://127.0.0.1:5192/workspace 。此入口引用原平台 FastAPI 应用，优先注册受审查的聊天路由，原项目的启动脚本不会自动加载本扩展。不要与其他 5192 实例同时运行。

## 验收建议

- HLLINE 里，起点和终点埋深相差超过 10 厘米的管线有多少条？
- HLLINE 里，终点埋深减去起点埋深严格大于 10 厘米的管线有多少条？
- HLLINE 中，起点和终点的平均埋深大于 1.2 米且管线长度超过 20 米的管线有多少条？

在聊天框检查工具调用与独立复核记录。原脚本、验证表达式和样本可在本地 analyses 对应任务目录查看，记录内容随任务类型变化。模型可能直接答对，无需每次触发错误提示。历史脚本回放另需原作者的 work/check_ws_ys_distance.py，常规分析不需要它。

## 适用范围和注意事项

复杂条件的自主验证主要覆盖 HLLINE、WSLINE、YSLINE 单表埋深和长度计数。合成回放仅支持部分单表查询。检测结果不能保证所有代码正确，纠正以替换本次输出为主。离线测试只覆盖局部逻辑。

仅供可信本机开发试验。生成 Python 执行限制不等同于完整安全沙箱，应在隔离的低权限环境中使用，不对公网开放。模型和工具可能处理问题文本及数据库信息，只连接已授权的测试数据和服务。不要提交 .env、数据库、运行日志、模型生成脚本及业务记录。
