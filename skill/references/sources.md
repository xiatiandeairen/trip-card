# 数据来源和降级

| 要什么 | 先用 | 读不到时 | 记录 |
|---|---|---|---|
| 真实测评（中文） | agent-reach：小红书 `xiaohongshu search/read`、B 站 `bilibili search/subtitle` | 网页搜索知乎、携程、马蜂窝、穷游、机核等游记，只用去过的人写的 | 读不到的平台记 `status: "未读到"` |
| 真实测评（英文） | agent-reach：`reddit search`、`youtube subtitle` | 网页搜索 Reddit 帖子和 TripAdvisor 论坛 | 同上 |
| 机票 | 国际往返：航司官网逐个组合查含税总价（`official`），被人机验证挡住时请用户在自己的 Chrome 里过验证；国内航班：内置浏览器打开 Google Flights（`platform`），用 `q=One way flights from X to Y on YYYY-MM-DD` 的链接；点开航班看 Booking options 比官网和第三方 | 航司官网 | 价格、航班时间、查询日期 |
| 酒店 | 内置浏览器打开 Google Hotels，手动选入住和退房日期（链接参数不生效） | 酒店平台 | 每晚价、评分和点评数、查询日期 |
| ⓪ 候选地机票 | 同"机票"，每个候选地查建议日期和前后各一天的往返价 | 航司官网 | 每人往返价、查询日期；日期微调建议写明差价 |
| ⓪ 当季天气、签证 | 气象站点的月均值；目的地官方签证页 | 近一年攻略 | 来源和日期 |
| 餐厅 | agent-reach：小红书、大众点评类内容；Google 地图评分和点评数 | 网页搜索 Reddit、TripAdvisor | 同真实测评 |
| 订票截止日期 | 官方或售卖平台的提前预订说明 | 近一年攻略 | 写进 `todo[].note` |
| 门票、交通时长 | 官方或近一年的攻略文章 | 标 `estimated: true` | 来源和日期 |
| 城市间交通、一日游 | 航班同"机票"；火车、大巴查运营方官网或 12go；包车查 Daytrip、Expedia、当地车行的挂单 | 近一年攻略 | 价格分级 `price_grade`；包车类一般只到 `listing` |
| 地图底图 | 脚本自动取：OpenStreetMap Overpass 的河流水面、主干道、公园和海岸线（主站繁忙时依次换公共镜像），结果按范围缓存，已缓存的大范围能覆盖时不再请求 | 重跑；只改文字时 `--no-maps`。公共接口常超时（实测单次 1～10 分钟，偶发 502/504），首次出图放后台跑 | 图上注明 © OpenStreetMap contributors |
| 坐标 | 你确定的经纬度，或网页搜索地点坐标 | 不填坐标；地点会列入"不在地图上" | — |

- 营销和带货内容不算真实测评：只用能看出作者亲自去过的内容。
- 多个来源对同一景点说法冲突时，`review` 里写出分歧，不替用户取平均。
