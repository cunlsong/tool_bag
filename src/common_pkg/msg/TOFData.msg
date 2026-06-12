std_msgs/Header header
int32 tof_id
uint8 index
uint64 timestamp #这个现在使用的是回波数量
uint8[64] tof_status
float64[64] tof_dis
uint16[64] tof_sigma
uint8[64] tof_reflectance
uint32[64] singal_per_spad
uint32[64] nb_spads_enabled
uint8[64] nb_target_detected
uint32[64] ambient_per_spad


# std_msgs/Header header
# int32 tof_number
# int32 target_detect_num
# uint8[64] tof_status
# float64[64] tof_dis
# uint16[64] tof_sigma
# uint8[64] tof_reflectance