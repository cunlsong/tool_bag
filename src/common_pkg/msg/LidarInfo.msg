std_msgs/Header header
uint8 sensor_id
string lidar_sn
uint64 lidar_temp

string lidar_acq_hardware_version # 采集板硬件版本号
string lidar_bot_hardware_version # 底板硬件版本号
string lidar_acq_software_version # 采集板软件版本号
string lidar_bot_software_version # 底板软件版本号

float64[7] imu_to_lidar
float64[32] lidar_theta
float64[32] lidar_phi
uint8[32] lidar_breakdown_status
