# S7-1200 PLC 课程设计

20 个 TIA Portal V20 项目，使用中文 LAD 和 WinCC。每题有独立的工程归档、可编辑报告、浏览器演示和离线复算脚本。题号与任务书一致，未收录第 08、16、18、20、24 题。

[下载完整仓库 ZIP](https://github.com/corven66/s7-1200-plc-coursework/archive/refs/heads/main.zip) · [验证与段数](docs/验收记录.md) · [通用制作流程](template/从这里开始.md) · [模板包](template.zip)

## 从哪里开始

- **只想看效果**　解压仓库后双击 [打开作品集.html](打开作品集.html)，按题号或设备名搜索。选择“操作演示”可直接试运行，选择“阅读报告”查看 PDF。
- **只需要一题**　点击表格中的题名查看操作步骤，或直接下载工程。在 TIA Portal V20 中选择“项目 → 检索”，将 .zap20 恢复到空目录。恢复后即可编辑程序块和画面，无需密码。
- **准备自己的报告**　[个人作业模板](template/plc-coursework/assets/可编程控制器个人作业报告.dotx)和[小组专题模板](template/plc-coursework/assets/可编程控制器专题报告.dotx)均可另存为 Word 文档。[空白任务卡](template/plc-coursework/assets/作业任务卡.md)用于记录控制要求、程序段和课件依据。

## 项目索引

[工艺与输送（5）](#工艺与输送) · [楼宇与通行（6）](#楼宇与通行) · [灯光与互动（6）](#灯光与互动) · [供水与环境（3）](#供水与环境)

### 工艺与输送

| 项目 | 重点 | LAD 段数 | 文件 |
|---|---|---:|---|
| [04　五工位装卸料小车](project-04) | 五个工位之间的定位与呼叫 | 6 | [报告](project-04/五工位装卸料小车.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-04/五工位装卸料小车.zap20) |
| [05　五相十拍步进电动机](project-05) | 十拍励磁、调速与换向 | 6 | [报告](project-05/五相十拍步进电动机.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-05/五相十拍步进电动机.zap20) |
| [09　三件成组包装生产线](project-09) | 编码器计件与三件成组包装 | 6 | [报告](project-09/三件成组包装生产线.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-09/三件成组包装生产线.zap20) |
| [21　四节传送带](project-21) | 四段皮带的启停顺序与排料 | 8 | [报告](project-21/四节传送带.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-21/四节传送带.zap20) |
| [22　自动药片装瓶机](project-22) | 三种装量与换瓶计数 | 6 | [报告](project-22/自动药片装瓶机.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-22/自动药片装瓶机.zap20) |

### 楼宇与通行

| 项目 | 重点 | LAD 段数 | 文件 |
|---|---|---:|---|
| [03　五层电梯集选调度](project-03) | 集选调度与反向呼叫记忆 | 8 | [报告](project-03/五层电梯集选调度.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-03/五层电梯集选调度.zap20) |
| [06　十字路口交通灯与倒计时](project-06) | 红绿灯交替与两位倒计时 | 7 | [报告](project-06/十字路口交通灯与倒计时.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-06/十字路口交通灯与倒计时.zap20) |
| [11　车辆出入库管理](project-11) | 双光电辨向与两位 BCD 显示 | 5 | [报告](project-11/车辆出入库管理专题报告.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-11/车辆出入库管理.zap20) |
| [12　自动门控制装置](project-12) | 双侧感应与延时关门 | 5 | [报告](project-12/自动门控制装置.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-12/自动门控制装置.zap20) |
| [14　三层货梯外呼控制](project-14) | 三层外呼优先级与自动开关门 | 8 | [报告](project-14/三层货梯外呼控制.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-14/三层货梯外呼控制.zap20) |
| [19　双门通道](project-19) | 双门互锁与通道内外请求 | 7 | [报告](project-19/双门通道.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-19/双门通道.zap20) |

### 灯光与互动

| 项目 | 重点 | LAD 段数 | 文件 |
|---|---|---:|---|
| [01　花样喷泉](project-01) | 四组喷头的顺序与组合 | 8 | [报告](project-01/花样喷泉专题报告.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-01/花样喷泉.zap20) |
| [07　自动售货机](project-07) | 投币、选货、找零与销售统计 | 8 | [报告](project-07/自动售货机.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-07/自动售货机.zap20) |
| [10　游乐机](project-10) | 三组动物的现身时序与计分 | 8 | [报告](project-10/游乐机.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-10/游乐机.zap20) |
| [13　彩灯广告屏](project-13) | 八根中心灯与六组边框灯并行控制 | 8 | [报告](project-13/彩灯广告屏的PLC控制_专题报告.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-13/彩灯广告屏_原生梯形图与WinCC.zap20) |
| [17　自动打铃控制器](project-17) | 工作日作息表与三类铃声 | 8 | [报告](project-17/自动打铃控制器.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-17/自动打铃控制器.zap20) |
| [25　智力抢答器](project-25) | 三队抢答、限时答题与计分 | 8 | [报告](project-25/智力抢答器.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-25/智力抢答器.zap20) |

### 供水与环境

| 项目 | 重点 | LAD 段数 | 文件 |
|---|---|---:|---|
| [02　脉冲除尘器](project-02) | 五室十阀的轮换清灰 | 8 | [报告](project-02/脉冲除尘器.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-02/脉冲除尘器.zap20) |
| [15　生活与消防双恒压供水泵站](project-15) | 生活与消防切换、三泵轮换 | 7 | [报告](project-15/生活与消防双恒压供水泵站.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-15/生活与消防双恒压供水泵站.zap20) |
| [23　水塔水位](project-23) | 双液位控制与缺水停泵 | 5 | [报告](project-23/水塔水位.pdf) · [工程](https://raw.githubusercontent.com/corven66/s7-1200-plc-coursework/main/project-23/水塔水位.zap20) |

## 设备图总览

![20 个项目的离线演示画面](docs/20题设备图总览.png)

## 验证范围

每题有一个主程序 OB1、一个功能块 FB1 和一个实例数据块 DB1。段数按 OB1 与 FB1 的 Network 合计，范围为 5～8 段。20 份归档均在本机移目录复验，PLC 和 WinCC 编译均为 0 错误、0 警告。基础用例共完成 195,365 次离线扫描。

项目用于课程学习。浏览器演示独立运行，复算脚本读取导出的 XML。尚未完成 PLCSIM 动态联调、第二台电脑及实物测试。第 11 题 WinCC 用于只读监视。控制站按课程要求采用完全访问设置，演示时请保持离线。
