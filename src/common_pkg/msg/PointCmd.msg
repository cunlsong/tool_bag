std_msgs/Header header
uint8 current_mode # Manual = 0, Co-Pilot = 1, Co-pilot+ = 2, Pathfinder = 3, Waypoint = 4, Ramp = 5, Follow = 6, Demonstration = 7
uint8 cmd #autodrive
float32 x
float32 y
float32 yaw
geometry_msgs/PoseStamped screenpoint#pathfinder