# 本机接口
`POST /api/recognize` 仍接收 1–20 页，仅在回环地址传输图像。无法解析时返回 422，保留原件。

## 普通弦品
- `reference.events[]` 包含按谱行与列排序的 `frets`、标准定弦换算的 `midi`、`position` 和 `cursor`。
- `techniques?` 为逐弦提示，每项有 `string`、`kind`，同一列同一弦同类仅一次。对齐、跟随前须确认有技法的候选。
- 允许 slideUp、slideDown、hammer、pull、tie、pickUp、pickDown。连线仅提供提示，无法还原节奏或起音次数。
- 照片、混排或两识别器不一致时也强制核对。无可靠节奏时 `notationSources` 为空，无结构化重排。

## 仅预览
检出 harmonic、bend、mute，或发现非标准调弦、变调夹提示时，整份文档切换为只读预览。
- `tabPreview[]` 仅含 `frets`、`position` 与可选 `techniques`。每页至少一列，位置单调递增。不得同时出现 `reference`。
- 弦号 1–6，每列每弦至多一个品位，0–24。仅标有 mute 的弦允许 -1 表示 ×。P.M. 保留印出的品位。
- `reviewRequired=true`，有 `reviewReason` 和 `notationUnavailable`，无可用音高、节拍或音频。界面不提供确认。
- 不能在同一文档中混合仅预览结果和无弦品的五线谱事件，需按谱种分开。
