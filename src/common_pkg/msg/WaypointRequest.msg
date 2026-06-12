# Purpose: generic algorithm-to-HMI waypoint request event.
# Current usage: RECALL uses related_id/name for the retained source map.
std_msgs/Header header

uint8 UNKNOWN=0
uint8 RECALL=1

uint8 request_type
int64 current_map_id
int64 related_id
string related_name
