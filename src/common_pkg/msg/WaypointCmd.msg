std_msgs/Header header
uint8 UNKNOW=0
uint8 ADD_WAYPOINT=1
uint8 DEL_WAYPOINT=2
uint8 ADD_WAYPOINT_WITH_POSE=3
uint8 DEL_CURRENT_WAYPOINTS=4
uint8 DEL_INVALID_WAYPOINTS=5
uint8 RENAME_WAYPOINT=6
uint8 CONFIRM_WAYPOINT_RECALL=7
uint8 CANCEL_WAYPOINT_RECALL=8

uint8 cmd
uint16 request_id
int64 map_id
int64 id
string name
float32[] pose   # x, y, yaw
