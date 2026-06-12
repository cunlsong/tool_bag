std_msgs/Header header
geometry_msgs/PoseStamped goal
nav_msgs/Path path
nav_msgs/Path twist_path
uint8 is_force_following
uint8 is_path_follow_en
uint8 is_waypoint_occ # 1代表occ 这个时候用欧式距离
uint8 is_goal_yaw_follow # 1代表终点要继续跟随yaw角 目前主要适配ramp 因此要把终止条件设狠一点，容差小一点； 0代表不跟随yaw角
uint32 path_id
float32[] left_distance  # astar path 距离最近障碍物的距离
float32[] right_distance
float32[] front_distance
float32[] back_distance
uint32[] grid_idx  # 发body系下的
float32[] grid_data  # 发body系下的
uint32[] nearest_astar_path_idx # 发body系下的 最近的astar path idx
float64[] nearest_astar_path_distance # 发body系下的 距离最近的astar path距离
geometry_msgs/Pose origin  # 发body系下的原点 不变 方向角也不变
uint32 grid_width
uint32 grid_height
float32 resolution
float32 vehicle_x
float32 vehicle_y
float32 vehicle_yaw
geometry_msgs/TwistStamped path_twist # 如果 is_path_follow_en = 0 表明不进行轨迹跟踪模式，专用于自动驾驶模式时处理倒行重规划的逻辑
float32[] path_distance_obstacle
geometry_msgs/TwistStamped planner_twist # 响应速度指令
bool astar_solved
bool use_damp
# Thread velocity-follow hint; mutually exclusive with is_path_follow_en.
# This is distinct from glide-side use_damp velocity-source override.
bool is_follow_velocity
bool is_rotate # 0 默认不rotate 1是roate local planner只在rotate发生处才考虑超时
bool is_tracking_final # Close to the target point, tracking the final path
bool is_goal_arrived # 0 default: not arrived, 1: arrived
