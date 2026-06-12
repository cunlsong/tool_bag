
INTERESTED_TOPICS: list[str] = [
    "/global_planner/planner_signal",
    "/local_planner/planner_signal",
    "/rst_lio/exception_status",
    "/local_map_node/local_map/elevator/elevator_points",
    "/camera_process_node/ramp_points",
]

TOPIC_MSG_DEFS: dict[str, str] = {
    "/rst_lio/exception_status": "std_msgs/UInt8",
    "/global_planner/planner_signal": "std_msgs/UInt8",
    "/local_planner/planner_signal": "std_msgs/UInt8",
    "/camera_process_node/ramp_points": "common_pkg/msg/RampPoints.msg",
    "/local_map_node/local_map/elevator/elevator_points": "sensor_msgs/PointCloud2",
}


# 异常规则：每个 topic 配置 {事件名 -> 规则项}。
# 一帧消息会对该 topic 下的每条规则求值，命中（真值）即各自生成一条记录写入 anomalies.jsonl。
# 同一帧若多条命中，会输出多条独立事件（带不同 label）。
#
# 规则项支持两种写法（同一 topic 可混用）：
#   1) 旧版字符串：     label -> "data == 1"
#   2) 新版字典（推荐）：label -> {"expr": "data == 1", "desc": "全局规划失败"}
#      desc 是中文/可读的"判定依据描述"，HTML 报告"异常事件明细"会优先展示它，
#      没填 desc 才回退显示原始表达式。
#
# 表达式可用的变量 / 函数：
#   msg     - 反序列化后的消息字段 dict（与 jsonl 顶层 `msg` 字段一致）
#   data    - msg.get("data") 的快捷变量（单值消息 std_msgs/UInt8 等用它最直接）
#   record  - 整条 jsonl 行（含 topic / msg_type / timestamp_sec / seq_index / msg / ...）
#   len, any, all, abs, min, max, sum, int, float, bool, str, round
#
# 没在这里配置的 topic 不参与异常扫描。

ANOMALY_RULES: dict[str, dict[str, dict[str, str] | str]] = {
    # /rst_lio/exception_status: std_msgs/UInt8。data == 0 视为正常；
    # 其余按位标志位（同一帧可能多位同时置 1，每位独立一条事件）。
    "/rst_lio/exception_status": {
        "left_imu_noise": {"expr": "data & 0x01", "desc": "bit0=1"},
        "right_imu_noise": {"expr": "data & 0x02", "desc": "bit1=1"},
        "slip": {"expr": "data & 0x04", "desc": "bit2=1"},
        "fly_away": {"expr": "data & 0x08", "desc": "bit3=1"},
        "narrow_environment": {"expr": "data & 0x10", "desc": "bit4=1"},
    },

    "/global_planner/planner_signal": {
        "DirectGlobalPlanFailed": {"expr": "data == 1","desc": "data=1"},
        "LocalFailureUpgradeToGlobal": {"expr": "data == 2","desc": "data=2"},
        "GlobalLocalRetryExhausted": {"expr": "data == 3","desc": "data=3"},
    },
    "/local_planner/planner_signal": {
        "Hesitation": {"expr": "data & 0x01", "desc": "bit0=1"},
        "Jerkiness":  {"expr": "data & 0x02", "desc": "bit1=1"},
        "Collision":  {"expr": "(data & 0x03) == 0x03", "desc": "bit0&bit1=1"},
        "BrakeStop":  {"expr": "data & 0x04", "desc": "bit2=1"},
    },
    "/camera_process_node/ramp_points": {
        "ramp": {"expr": "len(msg['points']) > 0","desc": "points!=None"},
    },
    "/local_map_node/local_map/elevator/elevator_points": {
        "ElevatorPoints": {"expr": "len(data) > 0", "desc": "data!=None"},
    },
}
