std_msgs/Header header
uint8 MANAGER_UNKNOWN=0
uint8 MANAGER_INITING=1           # 程序初始化，无法进行定位任务
uint8 MANAGER_IDLE=2              # 空闲状态，可执行地图新建/删除/切换
uint8 MANAGER_WORKING=3           # 地图正被 global_planner 任务占用，禁止地图管理操作
uint8 MANAGER_SWITCHING=4         # 地图切换中
uint8 MANAGER_OPTIMIZING=5        # 地图优化中
uint8 MANAGER_BUSY=6              # 模块繁忙（建图/重定位等）

uint8 RELOC_UNKNOWN=0             # 未定位成功或未知状态
uint8 RELOC_IDLE=1                # 重定位未进行，并且没有定位成功
uint8 RELOC_RUNNING=2             # 重定位进行中（还未定位上，此时进度条才有意义）
uint8 RELOC_SUCCESS=3             # 重定位成功

uint8 RELOC_SUB_NONE=0            # 未定位成功或未知状态
uint8 RELOC_SUB_UNAVAILABLE=1     # 当前无法进行重定位
uint8 RELOC_SUB_NORMAL=2          # 定位成功，并且正常状态
uint8 RELOC_SUB_RESTRICTED=3      # 定位成功，但存在限制（例如不允许构建新目标点，不会更新地图，特殊场景触发，如休眠、唤醒、电梯、超出边界）

uint8 map_num                     # 本地地图数量
uint8 manager_state               # 程序状态
uint8 first_reloc_state           # 开机重定位状态
uint8 reloc_state                 # 整车定位状态
int64 map_id                      # 当前使用的地图id
float32 success_rate              # 定位进度条（0 - 100，100为定位成功）
float32 x                         # 车辆在当前地图里的坐标
float32 y
float32 yaw
geometry_msgs/Pose tf_global_local
nav_msgs/Odometry global_pose
