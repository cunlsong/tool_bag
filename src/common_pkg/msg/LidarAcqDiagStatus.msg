std_msgs/Header header
string lidar_name
uint8 sensor_id
string lidar_sn
uint32 raw_state_code

uint8 status              # fault level 0-5, step configured by acq_diag_status_level_sample_count, default 20
uint32 repeat_count       # fault sample count in the current reporting period
uint64 fault_sample_count # cumulative raw_state_code fault samples since startup
