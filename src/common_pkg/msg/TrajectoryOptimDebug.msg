# Standard ROS message header
std_msgs/Header header

# Original trajectory data before optimization
float32[] original_x 
float32[] original_y 
float32[] original_yaw 
float32[] original_kappa

# Reference trajectory data (input to optimizer)
float32[] reference_x
float32[] reference_y
float32[] reference_yaw
float32[] reference_kappa

# Speed limits
float32[] speed_limit_vx_ub
float32[] speed_limits_vx
float32[] speed_limits_angular_z

# Multi-segment trajectory information
uint32 num_segments
bool[] segment_success
float64[] segment_cost
float64[] segment_time_cost_ms
string[] segment_error_message
int8[] segment_direction

# Overall optimization result
bool success
float64 cost
float64 time_cost_ms
string error_message
int8 direction

# Real vehicle states record
float32 current_vx
float32 current_angular_z