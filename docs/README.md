# 项目文档

本目录包含书签视频下载器的使用、设计和维护文档。

| 文档 | 内容 |
| --- | --- |
| [使用说明](usage.md) | 安装、命令、参数、重置数据库、运行注意事项 |
| [检测规则](detection-rule.md) | HTTPS HLS 的判定条件、页面检查过程、主/子列表去重 |
| [架构与流程](architecture.md) | 模块职责、数据流、失败处理和关键设计 |
| [数据库](database.md) | 三张表的结构、状态流转、视频记录格式 |
| [开发与测试](development.md) | 依赖、环境、测试、浏览器安装、Git 忽略策略 |
| [故障排查](troubleshooting.md) | 跳转验证、404、无视频、浏览器/证书/下载问题 |

## 推荐阅读顺序

1. 第一次使用：从根目录 [README.md](../README.md) 的“快速开始”开始，然后阅读 [使用说明](usage.md)。
2. 关心为什么某页面被判为无视频：阅读 [检测规则](detection-rule.md)。
3. 修改代码前：阅读 [架构与流程](architecture.md) 和 [开发与测试](development.md)。
4. 遇到运行异常：阅读 [故障排查](troubleshooting.md)。

## 相关文件

- [项目根目录 README](../README.md)
- [示例书签](../examples/sample_bookmarks.html)
- [依赖清单](../requirements.txt)
- [Windows 安装脚本](../setup.ps1)
- [端到端测试](../tests/test_e2e.py)
