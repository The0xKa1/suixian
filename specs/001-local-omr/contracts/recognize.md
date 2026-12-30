# 本机接口
POST /api/recognize 接受 pages 的 src、width、height。
正常返回 reference、engine、notationSources，缺少结构给 notationUnavailable。
需审核时附明确标识。422 给出具体原因。GET /api/health 提供引擎状态。
