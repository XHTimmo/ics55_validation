# 来源与分发

本平台公开原创内容采用 [Apache License 2.0](LICENSE)。`benches.py` 中的 MOM 电容数值适配方法源于同项目 [ICS55 BGR 94a9212](https://github.com/XHTimmo/ics55_ecos_bgr/blob/94a9212/sim.py)，已针对验证平台修改局部模型名称及加载方式。PVD 常温门限参考 WCH CH32V103DS0 V1.0 表 3-4。验收限值为本工程预算。

`runs/`、`local.mk`、PDK、原始日志、波形、提取网表、工具和工艺模型均不随公开源码交付。仿真输入中可能包含本地模型副本与绝对路径，应保留在相应授权环境。公开报告为工程评估快照，不代表工艺厂认证、硅片良率或量产许可。
