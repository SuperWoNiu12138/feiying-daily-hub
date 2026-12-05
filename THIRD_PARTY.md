# 第三方组件、素材与数据

本项目整体以 AGPL-3.0 发布（见 [LICENSE](LICENSE)），其中包含或在构建时下载以下第三方内容。各项目的许可证文本随附在对应目录中。

| 内容 | 来源 | 许可证 | 位置 / 用途 |
| --- | --- | --- | --- |
| 图像识别与输入框架 | [MaaXYZ/MaaFramework](https://github.com/MaaXYZ/MaaFramework)（Python 包 `maafw`） | LGPL-3.0 | 截图、OCR、模板匹配、键鼠输入 |
| OCR 模型 PP-OCRv6 medium | [MaaXYZ/MaaCommonAssets](https://github.com/MaaXYZ/MaaCommonAssets)（上游 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)） | MIT（上游 Apache-2.0） | 构建时由 `scripts/fetch-ocr-model.py` 按固定提交下载并校验，不存放在仓库 |
| 部分界面模板图、咖啡与副本目录数据 | [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)、[StarRailOneDragon](https://github.com/OneDragon-Anything/StarRailOneDragon) | GPL-3.0 | `assets/native/image`、`assets/native/catalog`；许可证见 `assets/native/licenses/` |
| 星铁套装、部位、词条与副词条档位数据 | [Mar-7th/StarRailRes](https://github.com/Mar-7th/StarRailRes) | AGPL-3.0 | `assets/native/catalog`；许可证见 `assets/native/catalog/StarRailRes-AGPL-3.0.txt` |
| 绝区零盘位与词条关系、副词条数值 | [frzyc/genshin-optimizer](https://github.com/frzyc/genshin-optimizer) | MIT | `assets/native/catalog`；许可证见 `assets/native/catalog/genshin-optimizer-LICENSE.txt` |
| 绝区零套装 ID 与中文名称 | [EnkaNetwork/API-docs](https://github.com/EnkaNetwork/API-docs) | 未声明（仅提取名称、ID 等事实数据） | `assets/native/catalog` |
| 终末地日常执行 | [MaaEnd](https://maaend.com/) | 见其项目 | 由用户自行下载，本项目只调用其已保存的实例 |

每个目录文件记录了固定的上游提交、原始文件 SHA-256 与导入日期，详见 [assets/native/SOURCES.md](assets/native/SOURCES.md) 与 [assets/native/catalog/SOURCES.md](assets/native/catalog/SOURCES.md)。

游戏名称、角色名称与形象、游戏内文字及界面素材的权利归米哈游、鹰角网络等原权利人所有。绯英表情为本项目自制的同人风格图标，仅用于界面展示。

打包版还包含 Python 运行时及 FastAPI、uvicorn、pywebview、pystray、Pillow、OpenCV、NumPy、cryptography、httpx、psutil 等开源库，各自的许可证随 PyInstaller 打包的元数据一同分发。
