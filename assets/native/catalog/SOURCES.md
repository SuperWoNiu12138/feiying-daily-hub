# 装备选项目录

这是用于表单选择的离线数据快照，不是识别模型，也不表示实机结算筛选已经校准。

- 崩铁中文套装、部位与主副词条：Mar-7th/StarRailRes，AGPL-3.0，许可证随目录保存。
- 绝区零套装 ID、中文名称：EnkaNetwork/API-docs 的 store/zzz/equipments.json、locs.json（2026-12-02 起为 3.4 数据）。该仓库没有声明整体代码许可证；这里只提取游戏名称与 ID 等事实数据，不复制其程序。游戏名称及相关素材权利归原权利人。
- 绝区零盘位与词条关系：frzyc/genshin-optimizer 的 libs/zzz/consts/src/disc.ts，MIT，许可证随目录保存。

每个 JSON 保存导入日期、来源与固定提交。manifest.json 记录每个原始文件的下载地址、字节数及 SHA-256。所有第三方游戏资料及名称的权利归原权利人。本项目不打包角色／套装图片。

用 `.venv/Scripts/python.exe scripts/import-equipment-catalog.py` 重建同版本快照；更新时显式传入新的 40 位提交 ID（`--starrail-revision`、`--zzz-revision`、`--optimizer-revision`），核对变更后重新构建客户端。文字目录与规则运行无需联网；下述远程图标需要联网，不在后台自行改变用户规则。来源可能更新滞后，快照不保证覆盖未来版本。

规则保持现有名称值，百分比标签只改变显示。绝区零盘位规范值为字符串 1～6。旧配置里不在当前目录的值仍显示并保留，不自动删除或替换。

## 绝区零饮品列表

zzz-coffee.json 提取自 OneDragon-Anything/ZenlessZoneZero-OneDragon 的 assets/game_data/coffee_data.yml，GPL-3.0，完整许可证在 ../licenses/ZenlessZoneZero-OneDragon-GPL-3.0.txt。保存固定提交、源文件 SHA-256 和导入日期。用 scripts/import-coffee-catalog.py 从本地已提交 blob 重建；发布版不读取 external/。当前 23 种名称，常规饮品分组来自上游 schedule，活动分组来自 extra 标记，其余仅为其他目录饮品。分组不是账号今日商店的可用性检测，不能据此自动换购或开始战斗。旧目录外名称作为已保存选项保留，花费许可不自动勾选。咖啡场景仍未实机校准。

## 崩铁副本列表

starrail-stages.json 提取自 OneDragon-Anything/StarRailOneDragon 的 assets/game_data/interastral_peace_guide_data.yml，GPL-3.0；完整许可证在 ../licenses/StarRailOneDragon-GPL-3.0.txt。JSON 自带原始提交、来源文件 SHA-256 和导入日期。保留副本名称、区域和掉落说明等目录资料，不导入／运行其 Python 模块。脚本 scripts/import-stage-catalog.py 从指定本地 checkout 的已提交 blob 生成独立快照，发布包不依赖 external/。

列表限于侵蚀隧洞、饰品提取、拟造花萼和凝滞虚影，不纳入周常、高难、养成规划。条目不表示账号已解锁或自动导航已验证。同名副本用区域区分；固定目录可能遗漏新版本内容。“读取当前关卡”支持从明确挑战页读取目录外新标题，不推断其掉落。读取失败或不唯一时不改写目标、不点击挑战。

经核对的新关卡补充放在 starrail-stage-supplements.json，每条记录来源与核对日期；生成脚本会合并这些条目，原始上游快照的提交与校验值仍保留。密伶之径名称／生研院／40 开拓力来自用户 2026-10-16 游戏截图，掉落两套遗器由该文件的关卡资料链接补充核对。当前共 95 条。补充与上游同名同区域时复用相同稳定 ID，不增加重复项，不修改用户选择。

2026-10-18 实机生存索引的逐页 OCR 确认丹鼎司的名称为“药使之径”，不是上游快照误写的“幽冥之径”（后者属于绥园）。补充条目可显式提供已有 `value`，修正名称时仍保留 `sr:b6bbc43206968948`，不重写用户保存的目标或指纹。生成脚本按该 ID 覆盖原错误条目；后续上游同地同名纠正时也复用旧 ID，不生成重复项。原来源文件 SHA-256 不变。此项仅为目录纠错，不代表战斗能力获准。

## 绝区零常规材料／驱动盘副本及双游戏图标

2026-10-18 已随 v0.12.7 打包并切换。用 `.venv\Scripts\python.exe scripts\import-zzz-stages-and-icons.py` 重建：

- `zzz-stages.json`：固定 OneDragon `6c508b543dc0341b80f4d42f494553c726055e9c` 的 `assets/game_data/compendium_data.yml`（GPL-3.0，仅提取目录事实，不执行上游程序），对齐 Nanoka 正式版 3.2 材料与驱动盘 ID。共 25 个常规材料本（基础 4／晋升 7／音擎 7／技能 7）、15 个区域巡防本，每本两套，覆盖现有 30 套。专业挑战室、周常、高难和方案培养不在此范围，不称全部玩法目录。升温稳定 ID 不变；新增条目仅选择/保存，导航仍未校准。
- `catalog-icons.json`：62 套星铁遗器/饰品、30 套驱动盘及两款 95/40 个副本的原始素材 URL。装备本显示对应两套掉落图标，材料本显示代表性高阶材料图标，不冒充关卡封面，不表示必掉数量或账号已解锁。星铁使用既有 StarRailRes 固定提交 `dbe8cdfcfb0bf657b9fe1cf92d5537f118ccb487` 的 `index_new/cn/relic_sets.json`、`items.json` 与原始 PNG；绝区零使用 Nanoka 3.2 的 `equipment.json`、`zh/item.json` 与该站公开 WebP。
- `stage-icon-sources.json`：原始 URL、字节数、SHA-256、固定提交、正式版核验日期与具体凝滞虚影掉落补充参考。相同 URL 内容变化时导入停止，只有审核后显式 `--accept-source-update` 才接受。Nanoka 的 `manifest.json` 已核对 `zzz.live=3.2`，不是首页默认的最新测试数据。

2026-12-02 更新到正式版 3.4（Nanoka `manifest.json` 的 `zzz.live`；3.2 数据已不再提供）：`zzz.json` 的套装改用 EnkaNetwork/API-docs `20f2a252183db70a06bcd4efe80e3ec1e4a45492`，新增 34300 星之碑、34400 赤翼夜曲，部位与主副词条不变（genshin-optimizer 的 disc.ts 新提交内容与原固定提交逐字节相同，仍用原提交）。OneDragon 固定提交与其最新提交都还没有 3.4 的新驱动盘本，`import-zzz-stages-and-icons.py` 的 `ZZZ_SUPPLEMENTS` 补入「扈从与私兵」（掉落这两套），名称取自官方 3.4 更新公告（经巴哈姆特转载核对），未经实机核对，记录在 `zzz-stages.json` 的 `supplements`。补充条目使用上游同名时会得到的同一 ID；上游列出同名本后不再作为补充。新套装图标 `SuitMonumentoftheStar.webp`（11920 字节）、`SuitBloodwingNocturne.webp`（11694 字节）已实际 GET，均为 200 和有效 WebP。

材料来源区域会重名，不能任选一张图：锋芒/燔灼、霜晶、今宵/弦音、鸣雷按具体副本掉落补充，参考 [Stagnant Shadow 资料表](https://honkai-star-rail.fandom.com/wiki/Stagnant_Shadow) 和固定版本材料 ID。仅图标匹配消除既有掉落文本四处错字和区域写法差异；不改保存 ID、原目录、OCR 名称或导航校准。上游鸣雷的区域仍是旧/错误信息（材料源为鸽川区），图标按狂雷扫弦匹配，不据此扩大导航能力。

不打包第三方图片二进制，不代表获得任意再分发授权；权利仍归 HoYoverse 等原权利人。浏览器以 `referrerpolicy="no-referrer"` 懒加载图片，不发送用户配置或本地页面来源。无法联网/图片失败时明确显示“加载失败”，名称和选择仍可用；没有可靠映射时明确显示“暂无图标”，不使用无关图片。2026-10-18 已对全部 168 个去重 URL 实际 GET，均为 200、image MIME 及有效 PNG/WebP 文件头；这是图标可用性验证，不是游戏操作验证。
