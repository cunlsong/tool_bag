std_msgs/Header header          # stamp / frame_id = 真实坐标系
uint32 cid                      # 帧ID（同一整帧各切片相同）
uint16 idx                      # 当前切片编号
uint16 total                    # 总切片数
sensor_msgs/PointCloud2 cloud   # 这一片点云
