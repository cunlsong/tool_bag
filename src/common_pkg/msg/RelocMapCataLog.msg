int32 map_count	          # 地图总数
int64 active_map_id       # 活跃地图id，-1表示不存在
string active_map_name    # 活跃地图名称，可以为空，能否重名请由多媒体决定
uint64 last_update_time   # 最后更新时间(ms单位的UTC时间戳)
RelocMapInfo[] maps_info  # 本地地图信息
RelocMapInfo[] retained_maps_info  # 已删除但保留waypoint的地图信息
