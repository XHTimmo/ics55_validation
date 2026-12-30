# ICS55 独立模拟 IP 验收 · 0.1.0

首批覆盖 BGR、CMP、PVD。平台从各 IP 的 `views/ics55_<ip>.sp` 读取设计，自行生成 ngspice 激励、采集波形和计算指标。验收代码不导入被测仓库的仿真、测量或判定函数。电路实现仍在各自子仓库维护。

[规格与锁定摘要](specs/) · [验收看板 HTML](reports/dashboard.html) · [结构化结果](reports/dashboard.json) · [故障注入记录](reports/mutations.json) · [历史反例](reports/history.json)

## 本轮结论

| 被测提交 | 新前仿 | 原始波形复算 | 本地物理证据 | 工程判定 |
|---|---|---|---|---|
| [BGR 94a9212](https://github.com/XHTimmo/ics55_ecos_bgr/tree/94a9212) | 45 组选码，135 条温扫，另测启动及 PSRR | 256 组失配、15 条后仿温扫 | 9 条 PNP 接地 ERC | **BLOCKED** |
| [CMP bd91a52](https://github.com/XHTimmo/ics55_ecos_cmp/tree/bd91a52) | 180 条独立输入轨迹 | 128 组失配、10 组后仿 | ERC 零标记 | **PASS** |
| [PVD 641237e](https://github.com/XHTimmo/ics55_ecos_pvd/tree/641237e) | 45 条轨迹，360 个档位测试 | 64 个失配种子、40 组后仿、144 组联合边沿 | 23 条参考梯供电路径 ERC | **BLOCKED** |

三项均通过本轮独立电气检查和指定波形复算。`PASS` 仅表示本版测试范围内工程检查通过。尚无工艺签核、可靠性评级或硅片良率结论。查看 HTML 请下载到本地打开。`reports/` 是发布快照，运行命令只更新 `runs/`。

## 执行

从 [A-IP](https://github.com/XHTimmo/A-IP) 递归克隆，进入 `ics55_ecos_validation/`。离线自检需要 Python 3.10+ 和 GNU Make。模拟还需要本地授权模型和 ngspice，按 `local.mk.example` 配置 `local.mk`，使用绝对路径。

```sh
make test
make smoke IP=cmp
make validate IP=bgr JOBS=8
make regression
make mutation-test
make dashboard
make gate IP=cmp
```

| 命令 | 执行范围 |
|---|---|
| `make test` | 15 个离线自检，含合成波形、缺失数据、重复交点、标签、修调、摘要和伪造报告 |
| `make smoke` | TT 典型点快速检查。CMP 两档迟滞，PVD 八档，BGR TT 固定选码后仍做三档温扫 |
| `make validate IP=pvd` | 指定 IP 的标准前仿。`IP` 默认 `all`，可取 `bgr`、`cmp`、`pvd` |
| `make regression` | 平台自检和首批三项标准前仿 |
| `make replay RUN=runs/cmp/<运行目录>` | 校验文件集合与 SHA-256，重建预期激励，核对工艺角、修调码并从波形复算。无需 ngspice 或 PDK |
| `make audit` | 复算已有本地失配、后仿及 PVD 联测波形，检查版图和物理报告。缺失材料或未关闭 ERC 均返回非零 |
| `make mutation-test` | 分别在临时目录模拟正常及被改坏的三个网表，只有命中指定指标才算检出 |
| `make history` | 检查历史 BGR 越界与 PVD 重复翻转。后者需旧开发波形 `ics55_ecos_pvd/build/chain_v0` |
| `make dashboard` | 复算最近的标准前仿、读取当前本地物理及波形证据，生成 `runs/dashboard.html` 和 `.json` |
| `make gate` | 和看板使用相同判据；任意一项未通过则返回非零。冒烟和故障注入运行不能替代标准前仿 |
| `make qualify IP=cmp` | 自检、重新运行指定标准前仿、执行工程判定。不会重建被测仓库的历史证据 |

新克隆没有 `build/` 历史证据。需要在相应 IP 目录单独配置环境并执行 `make verify`。PVD 联合记录还需要同级 BGR、VREF 的 `make pex` 产物及 PVD 的 `make chain`。若复建后提取网表存在数值漂移，`audit.py` 对发布 CSV 严格比对会报差异，需查看原始样本和版本，禁止自动覆盖基线。

## 规格与测量边界

规格采用 JSON，限定值来自各项目的工程预算。`specs/lock.json` 固定三个文件的内容。规格或测试方法变更须说明来源与影响、更新版本和锁文件并单独评审。该锁可发现意外变化；独立审批、分支保护、签名归档仍需要仓库权限及 CI 配置支持。当前项目内的代码和执行环境并未进行组织权限隔离。

- **BGR** 在 3.3 V、27 °C 逐工艺组合遍历 32 码，选取最接近 1.2 V 的代码。5 个 MOS 角 × 3 个 BJT 角 × 3 个电阻角，MOM 跟随电阻。供电取 3.0/3.3/3.6 V，每档 −40 至 125 °C、步长 5 °C。温漂用峰峰值除以 165 °C 和 1.2 V，最差 47.433 ppm/°C。最大静态电流 27.467 µA，最大线性调整率 1.151 mV/V。`output_V` 记录每条温扫偏离标称最远的样点，原始极值另存 `min_V` 与 `max_V`。启动及 1 kHz PSRR 在 3.3 V、27 °C、1 pF 下逐角测试；只测 10 µs 电源斜坡，建立时间从斜坡结束起算，继续观察至 140 µs。启动峰值另记，未设峰值合格限。各分析在不同进程中执行以隔离分析状态。
- **CMP** 5 个 MOS 角、3.0/3.6 V、−40/27/125 °C、0.6/1.0/1.4 V 共模、两种反馈。100 fF 下以 0.1 mV/µs 斜坡和 ±40 mV 阶跃激励。以半电源交点测量动态门限、阶跃延时和边沿次序。最差延时 710.20 ns 以内，非静态失调测试。
- **PVD** 5 个 MOS 角、三档供电和温度。外部分压 30 kΩ / 10 kΩ，独立供电，理想 1.2 V 参考，扫描速度 1 mV/µs。按 `7,0,5,2,6,1,4,3` 切换，逐档只接受一次上升和一次下降。最大绝对门限误差 9.28 mV 以内。板级分压不证明片内宽压能力。
- 三者均使用社区 ngspice 44.2 适配模型。存在忽略部分模型参数、KVSAT 限幅等告警。告警按日志出现次数统计，不能当作独立故障数。独立规则使用包含端点的数值区间，微小正下限用于要求正值。

## 复算与可信度

`audit.py` 逐个重新读取已生成的局部失配和降阶后仿波形。BGR 核对失配校准码、最小步进和温扫极值、温漂、电流。CMP 核对翻转次数、门限、回差和延时。PVD 核对失配、后仿与三宏联测的边沿次序和门限。要求发布表行键完整唯一，采用 `rel_tol=abs_tol=1e-7` 的数值比对。该项没有重新抽样、提取寄生或重跑版图规则。物理证据核对原理图与 GDS 指纹、629 条块级 DRC、28 条天线规则、LVS 日志和 ERC XML。发现 ERC 标记时明确阻断。缺资料为 `BLOCKED`，数据不完整或证据冲突为 `ERROR`，指标越界为 `FAIL`，缺标准仿真为 `NOT_RUN`。

三项真实网表故障分别为 PTAT 电阻长度增加约 20%、CMP 反馈钳低、PVD 第零档上升抽头错接。三项均由预期指标检出。仿真报错或未生成数据不能算检出。历史 BGR 种子 31 仅存报告极值，复算为 57.09 ppm/°C；旧 PVD 原始波形检出 CBEST 档 5、6 和 RCWORST 档 5 的额外翻转。没有将这些故障样本计入现版通过率。

每次前仿单独保存输入网表、规格、工艺角、模型目录指纹、ngspice 版本、激励、原始波形、日志、指标、裕量和文件清单。回放要求原版测量与仿真代码。`manifest.json` 和公开摘要用于一致性检查，不能防止拥有全部文件写权限的人整体替换证据。其他 IP 暂未接入，暂不授予 L0–L6 成熟度。

公开原创材料采用 [Apache-2.0](LICENSE)，工艺相关资料见 [NOTICE.md](NOTICE.md)。
