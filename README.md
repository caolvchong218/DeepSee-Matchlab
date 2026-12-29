# DeepSee Matchlab

Windows 本地 6v6 竞技实验。用巴鲁斯和伊优做禁选、出战、换人和用药决策，支持连续模拟、切换模型、断点续跑和出招头微调。**线上新增场次为 0。** 战报只反映本地模拟，未实现正式服自动匹配和排位。

[当前能力、缺口与验收标准](ROADMAP.md) · [测试记录](VALIDATION.md)

## 安装

推荐 Windows x64、带 CUDA 的 NVIDIA GPU。已验证的环境为 Python 3.13.9、NumPy 2.3.5、PyTorch 2.11.0+cu126、Tk 和 RTX 4060 Laptop。使用与显卡驱动兼容的 PyTorch 发行包。不要从不可信目录加载 Python 模块、DLL 或权重。

1. 将 [DeepSeer 上游仓库](https://github.com/twangrbag/DeepSeer/tree/506749fd23a7d5f425b01c82121bbfb3a06aa192) 放在同级目录 DeepSee-R，或配置 DEEPSEER_SOURCE 指向其根目录。需要 training/see 及其配套数据。上游的包按各自的 LICENSE、NOTICE 使用。
2. 从上游获取 [巴鲁斯推演预览 Rev2](https://github.com/twangrbag/DeepSeer/releases/tag/balusi-v1.5.0-thinking-preview-rev2) 与 [伊优 1.5](https://github.com/twangrbag/DeepSeer/releases/tag/yiyou-v1.5.0)，核对发行包校验值，分别解压。不要混装版本。模拟器使用 Rev2 引擎和策略权重，不启动实战助手。
3. 在当前项目的 runtime 目录整理下列结构，或设置 DEEPSEER_HOME 为包含这几个版本目录的路径。

~~~text
runtime/
  balusi-v1.5.0-thinking-preview-rev2/active
  balusi-v1.5.0-thinking-preview-rev2/step-.../{engine,see,build,...}
  yiyou-v1.5.0/Windows-x64/active
  yiyou-v1.5.0/Windows-x64/step-.../{engine,see,build,...}
  balusi-v1.5.0/Windows-x64/active    仅双模型只读小窗需要此稳定版
~~~

## 运行

从本仓库根目录启动 PowerShell。若不使用默认布局，按本机实际位置设置以下两个变量。

~~~powershell
$env:DEEPSEER_SOURCE = (Resolve-Path ../DeepSee-R).Path
$env:DEEPSEER_HOME = (Resolve-Path ./runtime).Path
python -B -X utf8 -m unittest test_local_series
python -B -X utf8 local_series.py --count 2 --models B --team flex --seed 31094
python -B -X utf8 series_panel.pyw
~~~

首次运行需要加载两个模型和原生引擎。关闭面板不停止后台连战。点击“局后暂停”，下次从面板继续或运行下面的命令。战报和存档只保存在 outputs 中。单局中断时从该局开头重试，已结算场次不会重算。

~~~powershell
python -B -X utf8 local_series.py --resume
~~~

模型 B 为巴鲁斯，Y 为伊优，BY 表示轮流使用。对手按 B、Y 交替。队伍 flex 和 main 使用晨曦，swift 和 relay 使用影翼裁决。默认对手由天梯权重和引擎附带的限池生成，不依赖私人战绩。版本更替时应先核对规则、模型词表与运行库。

| 入口 | 功能 |
|---|---|
| local_series.py、series_panel.pyw | 后台逐局连战、局间改队、续跑与 HTML 战报 |
| backend.py、arena_eval.py、screen.py | 载入发行包、自动 BP、批量推理和结算 |
| rush.py、rush_pressure.py | 16 种方案筛选、留出样本、换边和套装对照、强攻实验 |
| rush_verify.py | 抽样对照参考推理，检查套装面板变化 |
| tune.py --smoke | 运行 32 局，更新 256 维出招头增量，不改上游权重 |
| dual/compare.py、dual/choose.py、model_registry.py | 读取助手本地快照并比较两个模型的建议，只读 |

双模型小窗单独使用 [巴鲁斯 1.5 稳定版](https://github.com/twangrbag/DeepSeer/releases/tag/balusi-v1.5.0) 与伊优 1.5。先用 python model_registry.py check 核对版本。运行 python dual/compare.py，在已有合法快照数据源时显示建议。它不会代替玩家执行动作。小窗可选的旧增量与 Rev2 实验输出不能混用。

本仓库是从本地研究项目抽出的代码快照。未包含任何账号凭据、个人对局、桌面脚本、权重、游戏素材或第三方客户端。旧实验中涉及本地私人样本的成绩不作为本仓库复现承诺。
